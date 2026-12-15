#!/usr/bin/env python3
"""Reproducible identity crosswalk over the pinned public repositories.

Reads every record set in ``crosswalk.json`` from the exact commits it pins
(``git show <sha>:<path>``; nothing is checked out or written to the source
repositories), classifies each identifier against the registered grammars,
applies the proposed adoption rule and reports v1 validity, round trips,
collisions, duplicates, ambiguous or dangling references and the measured cost
of rejected alternatives.

Usage (from the repository root):

    python identity/check_crosswalk.py --root research=/path/to/research ... --check
    python identity/check_crosswalk.py --manifest sources.json --write

``--manifest`` accepts ``{"<repo>": {"root": "<path>", ...}}``. ``--write``
regenerates ``crosswalk-report.json`` and ``alias-seed.jsonl``; ``--check``
regenerates them in memory and fails on any difference. Exit status 1 also
signals a hard failure: an unknown commit, an unclassified identifier, a
minted id that is not canonical/v1-valid or does not round-trip, or two
distinct legacy values minted to the same canonical reference.
"""
from __future__ import annotations

import argparse
import collections
import json
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import pya_identity as pid  # noqa: E402

CONFIG = HERE / 'crosswalk.json'
REPORT = HERE / 'crosswalk-report.json'
ALIASES = HERE / 'alias-seed.jsonl'
EXAMPLES = 12


class Source:
    """Read-only access to pinned commits of one repository."""

    def __init__(self, root: str):
        self.root = root
        self._trees: dict[str, list[str]] = {}

    def git(self, *args: str) -> bytes:
        return subprocess.run(['git', '-C', self.root, *args], check=True,
                              capture_output=True).stdout

    def has_commit(self, sha: str) -> bool:
        return subprocess.run(['git', '-C', self.root, 'cat-file', '-e', f'{sha}^{{commit}}'],
                              capture_output=True).returncode == 0

    def files(self, sha: str) -> list[str]:
        if sha not in self._trees:
            self._trees[sha] = self.git('ls-tree', '-r', '--name-only', '-z', sha).decode().split('\0')
        return self._trees[sha]

    def read(self, sha: str, path: str) -> str:
        return self.git('show', f'{sha}:{path}').decode('utf-8')


def glob_regex(pattern: str) -> re.Pattern:
    parts = []
    for alt in pattern.split('|'):
        parts.append(''.join('[^/]*' if ch == '*' else re.escape(ch) for ch in alt))
    return re.compile('^(?:' + '|'.join(parts) + ')$')


def select(doc, path: str):
    """Yield records at a path such as '', '[]', 'items[]', 'versions[].splits[]', '*[]'."""
    for alt in path.split('|'):
        nodes = [doc]
        for step in [s for s in alt.split('.') if s] if alt else []:
            nxt = []
            for node in nodes:
                if step == '[]':
                    nxt.extend(node if isinstance(node, list) else [])
                elif step == '*[]':
                    if isinstance(node, dict):
                        for value in node.values():
                            if isinstance(value, list):
                                nxt.extend(value)
                elif step.endswith('[]'):
                    value = node.get(step[:-2]) if isinstance(node, dict) else None
                    nxt.extend(value if isinstance(value, list) else [])
                else:
                    value = node.get(step) if isinstance(node, dict) else None
                    if value is not None:
                        nxt.append(value)
            nodes = nxt
        yield from (n for n in nodes if isinstance(n, dict))


def field(record: dict, path: str):
    for alt in path.split('|'):
        value = record
        for step in alt.split('.'):
            value = value.get(step) if isinstance(value, dict) else None
        if value is not None:
            return alt, value
    return None, None


def ref_values(record, keys):
    """Yield (key, value) for reference-like strings under the given keys, any depth."""
    if isinstance(record, dict):
        for key, value in record.items():
            if key in keys:
                for item in value if isinstance(value, list) else [value]:
                    if isinstance(item, str) and '://' not in item:
                        yield key, item
            if isinstance(value, (dict, list)):
                yield from ref_values(value, keys)
    elif isinstance(record, list):
        for item in record:
            yield from ref_values(item, keys)


def classify(value: str, kind, grammar_keys, grammars):
    for key in grammar_keys:
        g = grammars[key]
        if not re.search(g['match'], value):
            continue
        if g.get('kind_segment') and value.split('.', 1)[0] != kind:
            continue
        return key
    return None


def capped(items):
    items = sorted(items, key=lambda x: json.dumps(x, sort_keys=True))
    return {'count': len(items), 'examples': items[:EXAMPLES]}


def run(config: dict, roots: dict[str, str]):
    grammars = config['grammars']
    fatal: list[str] = []
    sources = {}
    for repo, spec in config['repos'].items():
        if repo not in roots:
            fatal.append(f'no root given for {repo}')
            continue
        sources[repo] = Source(roots[repo])
        for ref, sha in spec['refs'].items():
            if not sources[repo].has_commit(sha):
                fatal.append(f'{repo}@{ref}: commit {sha} is not available')
    if fatal:
        return None, None, fatal

    occurrences = []   # one per identifier occurrence
    raw_refs = []      # (set, file, key, value)
    files_read = collections.Counter()
    ignored_refs = collections.Counter()  # prose or "<id> <json path>" locators under ref keys
    for rs in config['record_sets']:
        repo, sha = rs['repo'], config['repos'][rs['repo']]['refs'][rs['ref']]
        src = sources[repo]
        rx = glob_regex(rs['glob'])
        paths = sorted(p for p in src.files(sha) if rx.match(p))
        if not paths:
            fatal.append(f'{rs["name"]}: glob {rs["glob"]} matched no files at {sha}')
        for path in paths:
            text = src.read(sha, path)
            docs = [json.loads(line) for line in text.splitlines() if line.strip()] if rs.get('jsonl') else [json.loads(text)]
            files_read[(repo, rs['ref'], path)] += 1
            for doc in docs:
                for record in select(doc, rs['records']):
                    used, value = field(record, rs['id_field'])
                    if not isinstance(value, str):
                        continue
                    kind = field(record, rs['kind_field'])[1] if rs.get('kind_field') else None
                    occurrences.append({'set': rs['name'], 'repo': repo, 'ref': rs['ref'], 'path': path,
                                        'field': used, 'value': value, 'kind': kind})
                    ignore = re.compile(rs['ref_ignore']) if rs.get('ref_ignore') else None
                    for key, target in ref_values(record, set(rs.get('ref_keys', []))):
                        if ignore and ignore.search(target):
                            ignored_refs[rs['name']] += 1
                        elif not (key == used and target == value):
                            raw_refs.append((rs['name'], path, key, target))

    set_cfg = {rs['name']: rs for rs in config['record_sets']}
    by_grammar = collections.defaultdict(collections.Counter)
    findings = collections.defaultdict(list)
    aliases = {}
    canon_sources = collections.defaultdict(set)
    for occ in occurrences:
        g_key = classify(occ['value'], occ['kind'], set_cfg[occ['set']]['grammars'], grammars)
        occ['grammar'] = g_key
        if g_key is None:
            findings['unclassified'].append({'set': occ['set'], 'path': occ['path'], 'value': occ['value']})
            fatal.append(f'unclassified identifier {occ["value"]!r} in {occ["set"]}:{occ["path"]}')
            continue
        g = grammars[g_key]
        stats = by_grammar[g_key]
        stats['occurrences'] += 1
        v1_ok = pid.is_v1_id(occ['value'])
        stats['v1_valid' if v1_ok else 'v1_invalid'] += 1
        if not v1_ok:
            findings['legacy_v1_invalid'].append({'grammar': g_key, 'value': occ['value']})
        pub = g.get('published')
        if pub and not re.search(pub['pattern'], occ['value']):
            findings['fails_own_published_pattern'].append({'grammar': g_key, 'value': occ['value']})
        if pub and not pub['pattern'].startswith('^'):
            stats['published_pattern_unanchored'] = 1
        if g['rule'] not in pid.MINTING_RULES:
            stats[f'not_minted:{g["rule"]}'] += 1
            continue
        try:
            c = pid.mint(g['rule'], occ['value'], occ['kind'])
        except pid.Unmappable as exc:
            stats['mint_refused'] += 1
            findings['mint_refused'].append({'grammar': g_key, 'value': occ['value'], 'kind': occ['kind'], 'reason': str(exc)})
            continue
        stats['minted'] += 1
        occ['canonical'] = c.ref()
        if not (pid.is_canonical(c.id) and pid.is_v1_id(c.id)):
            fatal.append(f'minted id is not canonical and v1-valid: {c.id}')
        if not pid.round_trips(g['rule'], occ['value'], occ['kind']):
            fatal.append(f'round trip failed: {occ["value"]} -> {c.ref()}')
        if c.ref() != occ['value']:
            stats['changed'] += 1
        canon_sources[c.ref()].add((occ['repo'], occ['value']))
        key = (occ['value'], c.ref())
        row = aliases.setdefault(key, {'legacy': occ['value'], 'canonical_id': c.id, 'version': c.version,
                                       'rule': g['rule'], 'grammar': g_key, 'repo': occ['repo'], 'occurrences': []})
        row['occurrences'].append(f'{occ["repo"]}@{occ["ref"]}:{occ["path"]}')

    for ref, srcs in sorted(canon_sources.items()):
        if len({v for _, v in srcs}) > 1:
            findings['canonical_collision'].append({'canonical': ref, 'legacy': sorted(v for _, v in srcs)})
            fatal.append(f'canonical collision on {ref}: {sorted(srcs)}')

    # Duplicate own ids inside their declared uniqueness scope.
    scopes = collections.Counter()
    for occ in occurrences:
        unique = set_cfg[occ['set']].get('unique', 'none')
        if unique == 'set':
            scopes[(occ['set'], '', occ['value'])] += 1
        elif unique == 'file':
            scopes[(occ['set'], occ['path'], occ['value'])] += 1
    for (s, p, v), n in sorted(scopes.items()):
        if n > 1:
            findings['duplicate_in_scope'].append({'set': s, 'path': p, 'value': v, 'count': n})

    # Identifiers that differ only by letter case (folding would merge them).
    folded = collections.defaultdict(set)
    for occ in occurrences:
        if occ['grammar'] not in (None, 't1.candidate_name', 't1.recorded_ref'):
            folded[(occ['set'], occ['value'].lower())].add(occ['value'])
    for (s, _), vals in sorted(folded.items()):
        if len(vals) > 1:
            findings['case_fold_collision'].append({'set': s, 'values': sorted(vals)})

    # The same local slug minted under different cat kinds: two ids, never merged.
    slug_kinds = collections.defaultdict(set)
    for occ in occurrences:
        if occ.get('canonical', '').startswith('cat.'):
            parts = occ['canonical'].split('.', 2)
            slug_kinds[parts[2]].add((occ['repo'], parts[1]))
    for slug, kinds in sorted(slug_kinds.items()):
        if len({k for _, k in kinds}) > 1:
            findings['slug_in_multiple_kinds'].append({'slug': slug, 'repo_kinds': sorted(kinds)})

    # Reference resolution by exact legacy value only.
    index = collections.defaultdict(list)
    for occ in occurrences:
        index[(occ['set'], occ['value'])].append(occ)
    ref_stats = collections.Counter()
    dangling = collections.Counter()
    for set_name, path, key, target in raw_refs:
        hits = [o for t in set_cfg[set_name].get('ref_targets', []) for o in index.get((t, target), [])]
        canon = sorted({o.get('canonical') or f'alias:{o["value"]}' for o in hits})
        if not hits:
            ref_stats['dangling'] += 1
            dangling[(set_name, key, target)] += 1
        elif len(canon) > 1:
            ref_stats['ambiguous'] += 1
            findings['ambiguous_reference'].append({'set': set_name, 'key': key, 'value': target, 'candidates': canon})
        else:
            ref_stats['resolved'] += 1
            if canon[0] != target:
                ref_stats['resolved_rewritten'] += 1
    for (set_name, key, target), n in dangling.items():
        findings['dangling_reference'].append({'set': set_name, 'key': key, 'value': target, 'count': n})
    ref_stats['total'] = len(raw_refs)
    ref_stats['ignored_not_identifier'] = sum(ignored_refs.values())

    # Measured cost of the rejected separator-rewrite alternative.
    colon = sorted({o['value'] for o in occurrences if ':' in o['value'] and o['grammar'] not in (None, 't1.candidate_name', 't1.recorded_ref')})
    rewrite_fail = [v for v in colon if v.startswith('urn:pya:') and pid.separator_unrewrite(pid.separator_rewrite(v)) != v]
    rewritten = collections.defaultdict(set)
    for v in colon:
        rewritten[pid.separator_rewrite(v)].add(v)

    per_set = collections.OrderedDict()
    for rs in config['record_sets']:
        occs = [o for o in occurrences if o['set'] == rs['name']]
        per_set[rs['name']] = {
            'repo': rs['repo'], 'ref': rs['ref'], 'own_id_field': rs['id_field'],
            'grammars': rs['grammars'], 'occurrences': len(occs), 'distinct': len({o['value'] for o in occs}),
            'v1_invalid': sum(1 for o in occs if not pid.is_v1_id(o['value'])),
            'minted': sum(1 for o in occs if 'canonical' in o),
        }

    report = {
        'format': 'pya-identity-crosswalk-report-v1',
        'status': 'proposal-not-adopted',
        'canonical_pattern': pid.PYA_ID_PATTERN,
        'v1_id_pattern': pid.V1_ID_PATTERN,
        'repos': {r: s['refs'] for r, s in config['repos'].items()},
        'files_read': len(files_read),
        'occurrences': len(occurrences),
        'distinct_values': len({o['value'] for o in occurrences}),
        'record_sets': per_set,
        'grammars': {k: dict(sorted(v.items())) for k, v in sorted(by_grammar.items())},
        'references': dict(sorted(ref_stats.items())),
        'rejected_alternatives': {
            'separator_rewrite_urn_round_trip_failures': capped(rewrite_fail),
            'separator_rewrite_collisions': capped([sorted(v) for v in rewritten.values() if len(v) > 1]),
            'separator_rewrite_v1_invalid': capped([v for v in colon if not pid.is_v1_id(pid.separator_rewrite(v))]),
        },
        'findings': {k: capped(v) for k, v in sorted(findings.items())},
        'alias_rows': len(aliases),
        'fatal': sorted(set(fatal)),
    }
    alias_rows = []
    for (_, _), row in sorted(aliases.items()):
        row['occurrences'] = sorted(set(row['occurrences']))
        alias_rows.append(row)
    return report, alias_rows, sorted(set(fatal))


def serialize(report, alias_rows):
    r = json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False) + '\n'
    a = ''.join(json.dumps(row, sort_keys=True, ensure_ascii=False, separators=(',', ':')) + '\n' for row in alias_rows)
    return r, a


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--root', action='append', default=[], metavar='REPO=PATH')
    ap.add_argument('--manifest', help='JSON object mapping repo names to {"root": path}')
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument('--write', action='store_true', help='regenerate the committed report and alias seed')
    mode.add_argument('--check', action='store_true', help='fail if the committed outputs differ')
    args = ap.parse_args(argv)

    roots = {}
    if args.manifest:
        for repo, spec in json.loads(Path(args.manifest).read_text()).items():
            roots[repo] = spec['root']
    for item in args.root:
        repo, _, path = item.partition('=')
        roots[repo] = path
    config = json.loads(CONFIG.read_text())
    report, alias_rows, fatal = run(config, roots)
    if report is None:
        print('\n'.join(f'FATAL {f}' for f in fatal), file=sys.stderr)
        return 1
    r_text, a_text = serialize(report, alias_rows)
    status = 0
    if args.write:
        REPORT.write_text(r_text)
        ALIASES.write_text(a_text)
    elif args.check:
        for path, text in ((REPORT, r_text), (ALIASES, a_text)):
            if not path.exists() or path.read_text() != text:
                print(f'DRIFT {path.name} differs from a fresh run; review, then --write', file=sys.stderr)
                status = 1
    print(f"{report['files_read']} files, {report['occurrences']} identifier occurrences, "
          f"{report['distinct_values']} distinct, {report['alias_rows']} alias rows")
    for name, s in report['record_sets'].items():
        print(f"  {name:32} {s['occurrences']:5} ids  v1-invalid {s['v1_invalid']:4}  minted {s['minted']:4}")
    for name, f in report['findings'].items():
        print(f"  finding {name:30} {f['count']}")
    for f in fatal:
        print(f'FATAL {f}', file=sys.stderr)
    return 1 if fatal else status


if __name__ == '__main__':
    sys.exit(main())
