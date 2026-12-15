"""Tests for the proposed identity rules and the crosswalk checker.

Run from the repository root:  python -m unittest discover -s identity/tests -v
Set PYA_SOURCE_MANIFEST to a {"<repo>": {"root": path}} file to also reproduce
the committed report against the real pinned repositories.
"""
from __future__ import annotations

import json
import os
import random
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import check_crosswalk as cc  # noqa: E402
import pya_identity as pid  # noqa: E402


class Grammar(unittest.TestCase):
    def test_canonical_is_subset_of_v1(self):
        rng = random.Random(40)
        alphabet = 'abcz019._-:@/A'
        hits = 0
        for _ in range(20000):
            s = ''.join(rng.choice(alphabet) for _ in range(rng.randint(1, 14)))
            s = rng.choice(list(pid.NAMESPACES)) + '.' + s if rng.random() < .6 else s
            if pid.is_canonical(s):
                hits += 1
                self.assertTrue(pid.is_v1_id(s), s)
        self.assertGreater(hits, 100)

    def test_accepts_existing_conforming_ids(self):
        for value in ('cat.model.gpt54_openai', 'cat.context_policy.gpt54_published_ceiling',
                      'dataset.synthetic-example-corpus', 'paper.arxiv.1803.09010',
                      'paper.arxiv.1803.09010.v8', 'cat.cpu.amd-epyc-9555', 'app.immaculate-sdk-agent-builder'):
            self.assertTrue(pid.is_canonical(value), value)

    def test_rejects(self):
        for value in ('dataset.x@1.0.0', 'app:foo', 'Cat.model.x', 'cat..x', 'cat.x.', 'cat.x-',
                      'cat.-x', 'cat.x__y', 'foo.bar', 'cat', 'urn:pya:synthetic:x', 'cat.model.a/b',
                      'cat.model.' + 'a' * 111, 'nvidia-a100-80gb'):
            self.assertFalse(pid.is_canonical(value), value)
        self.assertTrue(pid.is_canonical('cat.model.' + 'a' * 110))

    def test_ref_round_trip_keeps_version_bytes(self):
        for text in ('dataset.x', 'dataset.x@1.0.0', 'dataset.x@V2+Build.7', 'paper.arxiv.1@v8'):
            self.assertEqual(pid.parse_ref(text).ref(), text)
        for bad in ('dataset.x@', 'dataset.x@a b', 'app:x@1', 'dataset.X@1'):
            with self.assertRaises(ValueError):
                pid.parse_ref(bad)

    def test_schema_sql_uses_same_grammar(self):
        sql = (HERE / 'schema.sql').read_text()
        self.assertIn(f"id ~ '{pid.PYA_ID_BODY}'", sql)
        self.assertIn('char_length(id) BETWEEN 3 AND 120', sql)
        self.assertEqual(pid.PYA_ID_PATTERN.replace('(?=.{3,120}$)', ''), pid.PYA_ID_BODY)


class Rules(unittest.TestCase):
    CASES = [
        ('identity', 'dataset.synthetic-example-corpus', None, 'dataset.synthetic-example-corpus'),
        ('cat_checked', 'cat.model.gpt54_openai', 'model', 'cat.model.gpt54_openai'),
        ('cat_prepend', 'tool.anthropic.web-fetch', 'tool', 'cat.tool.anthropic.web-fetch'),
        ('kind_prefix', 'nvidia-a100-80gb', 'accelerator', 'cat.accelerator.nvidia-a100-80gb'),
        ('kind_prefix', 'amd-epyc-9555', 'cpu', 'cat.cpu.amd-epyc-9555'),
        ('colon_namespace', 'app:immaculate-sdk-agent-builder', None, 'app.immaculate-sdk-agent-builder'),
        ('colon_namespace', 'release:v1.0.0-gnome-tavern', None, 'release.v1.0.0-gnome-tavern'),
        ('at_version', 'dataset.synthetic-example-corpus@1.0.0', None, 'dataset.synthetic-example-corpus@1.0.0'),
    ]

    def test_mint_and_round_trip(self):
        for rule, value, kind, ref in self.CASES:
            with self.subTest(rule=rule, value=value):
                c = pid.mint(rule, value, kind)
                self.assertEqual(c.ref(), ref)
                self.assertTrue(pid.is_v1_id(c.id))
                self.assertTrue(pid.round_trips(rule, value, kind))
        self.assertEqual(pid.mint('at_version', 'dataset.x@1.0.0'), pid.Canonical('dataset.x', '1.0.0'))

    def test_refusals(self):
        refused = [
            ('cat_checked', 'cat.model.x', 'tool'),            # kind segment disagrees
            ('cat_checked', 'cat.model', 'model'),             # no slug
            ('cat_prepend', 'tool.x', 'mcp_server'),           # first segment is not the kind
            ('kind_prefix', 'Power-Raw-A', 'accelerator'),     # uppercase never lowercased
            ('kind_prefix', 'x', None),                        # no kind, no mint
            ('kind_prefix', 'a' * 100, 'training_framework'),  # prefix overflows 120
            ('colon_namespace', 'app:vendor/product', None),   # '/' allowed by applications, not here
            ('colon_namespace', 'claim:identity-name', None),  # record-scoped prefix
            ('at_version', 'dataset.x', None),
            ('at_version', 'dataset.x@a b', None),
            ('identity', 'edge.1803.09010.has_revision', None),  # unregistered namespace
            ('alias_only', 'urn:pya:synthetic:hardware:x:1', None),
            ('scoped', 'source:repo', None),
            ('not_identity', 'RF-DETR Nano', None),
        ]
        for rule, value, kind in refused:
            with self.subTest(rule=rule, value=value):
                with self.assertRaises(pid.Unmappable):
                    pid.mint(rule, value, kind)
                self.assertFalse(pid.round_trips(rule, value, kind))

    def test_cross_rule_collision_is_possible_and_must_be_detected(self):
        # The two research conventions can mint the same id; the checker must flag it.
        self.assertEqual(pid.mint('kind_prefix', 'x', 'tool'), pid.mint('cat_prepend', 'tool.x', 'tool'))

    def test_separator_rewrite_is_not_invertible(self):
        v = 'urn:pya:catalog:offline-disposition-draft:0.1'
        self.assertNotEqual(pid.separator_unrewrite(pid.separator_rewrite(v)), v)
        self.assertEqual(pid.separator_rewrite('urn:pya:a:b.c'), pid.separator_rewrite('urn:pya:a:b:c'))


def git(root, *args):
    subprocess.run(['git', '-C', str(root), *args], check=True, capture_output=True,
                   env={**os.environ, 'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@example.invalid',
                        'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@example.invalid'})


class CheckerEndToEnd(unittest.TestCase):
    """Synthetic repositories exercise the normal path and each failure class."""

    def build(self, files):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        git(root, 'init', '-q')
        for path, doc in files.items():
            p = root / path
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(doc))
        git(root, 'add', '-A')
        git(root, 'commit', '-q', '-m', 'fixture')
        sha = subprocess.run(['git', '-C', str(root), 'rev-parse', 'HEAD'], capture_output=True, text=True).stdout.strip()
        base = json.loads((HERE / 'crosswalk.json').read_text())
        config = {'repos': {'r': {'url': 'https://example.invalid', 'refs': {'main': sha}}},
                  'grammars': base['grammars'],
                  'record_sets': [
                      {'name': 'cat', 'repo': 'r', 'ref': 'main', 'glob': 'cat/*.json', 'records': '',
                       'id_field': 'id', 'kind_field': 'kind', 'unique': 'set',
                       'grammars': ['v1.cat', 'research.kind_dot', 'research.bare_slug'],
                       'ref_keys': ['provider_ref', 'item_ref'], 'ref_targets': ['cat', 'hw']},
                      {'name': 'hw', 'repo': 'r', 'ref': 'main', 'glob': 'hw/*.json', 'records': '',
                       'id_field': 'id', 'kind_field': 'kind', 'unique': 'set', 'grammars': ['hardware.slug']},
                      {'name': 'ds', 'repo': 'r', 'ref': 'main', 'glob': 'ds/*.json', 'records': 'versions[]',
                       'id_field': 'version_id', 'unique': 'set', 'grammars': ['datasets.version_id']},
                  ]}
        return config, {'r': str(root)}

    def test_normal_path(self):
        config, roots = self.build({
            'cat/a.json': {'id': 'cat.model_provider.acme', 'kind': 'model_provider'},
            'cat/b.json': {'id': 'tool.acme.search', 'kind': 'tool', 'provider_ref': 'cat.model_provider.acme'},
            'cat/c.json': {'id': 'gpu-one', 'kind': 'accelerator', 'item_ref': 'gpu-one'},
            'hw/d.json': {'id': 'board-one', 'kind': 'motherboard'},
            'ds/e.json': {'versions': [{'version_id': 'dataset.e@2.0.0+B'}]},
        })
        report, aliases, fatal = cc.run(config, roots)
        self.assertEqual(fatal, [])
        self.assertEqual((report['references']['resolved'], report['references']['total']), (2, 2))
        self.assertEqual(report['references']['resolved_rewritten'], 1)  # gpu-one -> cat.accelerator.gpu-one
        got = {a['legacy']: (a['canonical_id'], a['version']) for a in aliases}
        self.assertEqual(got, {
            'cat.model_provider.acme': ('cat.model_provider.acme', None),
            'tool.acme.search': ('cat.tool.acme.search', None),
            'gpu-one': ('cat.accelerator.gpu-one', None),
            'board-one': ('cat.motherboard.board-one', None),
            'dataset.e@2.0.0+B': ('dataset.e', '2.0.0+B'),
        })
        self.assertEqual(report['findings']['legacy_v1_invalid']['count'], 1)
        self.assertEqual(cc.serialize(report, aliases), cc.serialize(*cc.run(config, roots)[:2]))

    def test_failure_classes(self):
        config, roots = self.build({
            'cat/a.json': {'id': 'tool.x', 'kind': 'tool', 'item_ref': 'shared-slug'},
            'cat/b.json': {'id': 'x', 'kind': 'tool', 'provider_ref': 'missing'},
            'cat/c.json': {'id': 'cat.model.y', 'kind': 'tool'},
            'cat/d.json': {'id': 'Bad Id', 'kind': 'tool'},
            'cat/e.json': {'id': 'shared-slug', 'kind': 'accelerator'},
            'cat/f.json': {'id': 'shared-slug', 'kind': 'accelerator'},
            'hw/g.json': {'id': 'shared-slug', 'kind': 'gpu'},
            'ds/h.json': {'versions': [{'version_id': 'dataset.h@1'}]},
        })
        report, _, fatal = cc.run(config, roots)
        f = report['findings']
        self.assertTrue(any('canonical collision on cat.tool.x' in x for x in fatal))
        self.assertEqual(f['unclassified']['count'], 1)
        self.assertEqual(f['mint_refused']['examples'][0]['value'], 'cat.model.y')
        self.assertEqual(f['dangling_reference']['examples'][0]['value'], 'missing')
        self.assertEqual(f['ambiguous_reference']['examples'][0]['candidates'],
                         ['cat.accelerator.shared-slug', 'cat.gpu.shared-slug'])
        self.assertEqual(f['duplicate_in_scope']['examples'][0]['value'], 'shared-slug')
        self.assertEqual(f['slug_in_multiple_kinds']['count'], 1)

    def test_missing_commit_is_fatal(self):
        config, roots = self.build({'cat/a.json': {'id': 'cat.tool.x', 'kind': 'tool'}})
        config['repos']['r']['refs']['main'] = '0' * 40
        report, _, fatal = cc.run(config, roots)
        self.assertIsNone(report)
        self.assertTrue(fatal)

    def test_unclassified_identifier_is_fatal(self):
        config, roots = self.build({
            'cat/a.json': {'id': 'Fixture Name', 'kind': 'tool'},
            'hw/b.json': {'id': 'fixture-board', 'kind': 'motherboard'},
            'ds/c.json': {'versions': [{'version_id': 'dataset.fixture-dataset@1'}]},
        })
        report, _, fatal = cc.run(config, roots)
        self.assertEqual(report['findings']['unclassified']['count'], 1)
        self.assertEqual(fatal, ["unclassified identifier 'Fixture Name' in cat:cat/a.json"])


class CommittedOutputs(unittest.TestCase):
    """Offline checks of the committed mapping; no source repositories needed."""

    def setUp(self):
        self.report = json.loads((HERE / 'crosswalk-report.json').read_text())
        self.rows = [json.loads(line) for line in (HERE / 'alias-seed.jsonl').read_text().splitlines()]

    def test_report_has_no_fatal_and_no_unclassified(self):
        self.assertEqual(self.report['fatal'], [])
        self.assertNotIn('unclassified', self.report['findings'])
        self.assertNotIn('canonical_collision', self.report['findings'])

    def test_alias_rows_are_canonical_injective_and_round_trip(self):
        seen = {}
        kinds = {}
        for row in self.rows:
            c = pid.Canonical(row['canonical_id'], row['version'])
            self.assertTrue(pid.is_canonical(c.id) and pid.is_v1_id(c.id), row)
            self.assertNotIn(c.ref(), seen, f'{row["legacy"]} and {seen.get(c.ref())} collide')
            seen[c.ref()] = row['legacy']
            kind = c.id.split('.')[1] if c.id.startswith('cat.') else None
            kinds[row['legacy']] = kind
            self.assertEqual(pid.legacy(row['rule'], c, kind), row['legacy'], row)
        self.assertEqual(len(self.rows), self.report['alias_rows'])

    def test_config_pins_full_shas(self):
        config = json.loads((HERE / 'crosswalk.json').read_text())
        for repo, spec in config['repos'].items():
            for ref, sha in spec['refs'].items():
                self.assertRegex(sha, r'^[0-9a-f]{40}$', f'{repo}@{ref}')
        for rs in config['record_sets']:
            self.assertIn(rs['ref'], config['repos'][rs['repo']]['refs'])
            for g in rs['grammars']:
                self.assertIn(config['grammars'][g]['rule'], pid.RULES)
                re.compile(config['grammars'][g]['match'])


@unittest.skipUnless(os.environ.get('PYA_SOURCE_MANIFEST'), 'set PYA_SOURCE_MANIFEST to reproduce against real repositories')
class Reproduce(unittest.TestCase):
    def test_committed_outputs_match_a_fresh_run(self):
        self.assertEqual(cc.main(['--manifest', os.environ['PYA_SOURCE_MANIFEST'], '--check']), 0)


if __name__ == '__main__':
    unittest.main()
