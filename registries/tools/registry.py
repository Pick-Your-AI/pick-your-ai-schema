#!/usr/bin/env python3
"""Registry seed generator and v1 crosswalk for the PYA registries proposal.

Standard library only. Subcommands:

  check                       validate seed CSVs (formats and references)
  seed-sql [--out FILE]       write migrations/0002_seed.sql from seed/*.csv
  crosswalk --git-root R --rev SHA [--out FILE]
  crosswalk --dir D [--out FILE]
                              classify every organization, license, region,
                              currency and meter value found in public JSON
                              documents and print a deterministic report
  backfill-sql --crosswalk FILE [--out FILE]
                              write the 0003 backfill migration from a report

The crosswalk never edits its inputs. With --git-root it reads objects via
`git show REV:PATH`, so the source checkout stays read-only.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
SEED = HERE / "seed"
TOOL_VERSION = "registries-crosswalk-0.1.0"
DEFAULT_PATHS = ("catalog/proposals", "pricing/proposals", "contracts/v1/examples")
FIXTURE_PREFIXES = ("contracts/v1/examples/",)

RESOLUTIONS = (
    "resolved", "resolved_alias", "unknown", "unrecognized", "invalid",
    "unscoped", "fictional_fixture", "historic", "special_code", "vnext_only",
)
WITH_ID = {"resolved", "resolved_alias", "historic", "special_code", "vnext_only"}

ORG_ID_RE = re.compile(r"^[a-z][a-z0-9._:-]{2,119}$")
CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
SPDX_ID_RE = re.compile(r"^(?:LicenseRef-)?[A-Za-z0-9][A-Za-z0-9.-]*\+?$")
URI_RE = re.compile(r"^https?://", re.I)

REGION_KEYS = {"region", "regions", "supported_regions", "allowed_regions"}
TRANSFER_RE = re.compile(r"\b(egress|transfer|bandwidth)\b", re.I)


# ---------------------------------------------------------------- seeds
def load_csv(name: str, seed_dir: Path = SEED) -> list[dict]:
    with open(seed_dir / f"{name}.csv", newline="", encoding="utf-8") as fh:
        return [{k: (v if v != "" else None) for k, v in row.items()}
                for row in csv.DictReader(fh)]


class Registry:
    def __init__(self, seed_dir: Path = SEED):
        self.orgs = {r["id"]: r for r in load_csv("organizations", seed_dir)}
        self.aliases = load_csv("organization_aliases", seed_dir)
        self.links = load_csv("catalog_organization_links", seed_dir)
        self.licenses = {r["id"]: r for r in load_csv("licenses", seed_dir)}
        self.regions = {r["id"]: r for r in load_csv("regions", seed_dir)}
        self.currencies = {r["code"]: r for r in load_csv("currencies", seed_dir)}
        self.meters = {r["id"]: r for r in load_csv("rate_meters", seed_dir)}
        self.license_ci = {k.lower(): k for k in self.licenses}
        self.license_uri = {_norm_uri(r["reference_uri"]): k
                            for k, r in self.licenses.items() if r["kind"] == "license_ref"}
        self.region_by_scope = {(r["scope_organization_id"], r["provider_code"]): k
                                for k, r in self.regions.items()}

    # -- validation of the seed files themselves
    def problems(self) -> list[str]:
        out = []
        for oid, o in self.orgs.items():
            if not ORG_ID_RE.match(oid) or not oid.startswith("org."):
                out.append(f"organization id {oid!r} not an org.* v1-compatible id")
            if o["status"] not in ("active", "inactive", "merged"):
                out.append(f"organization {oid}: bad status")
            if (o["status"] == "merged") != bool(o["merged_into_id"]):
                out.append(f"organization {oid}: merged_into_id mismatch")
        seen = set()
        for a in self.aliases:
            key = (a["alias_kind"], a["alias"].lower())
            if key in seen:
                out.append(f"duplicate alias {key}")
            seen.add(key)
            if a["organization_id"] not in self.orgs:
                out.append(f"alias {a['alias']!r} -> unknown org")
        for l in self.links:
            if l["organization_id"] not in self.orgs:
                out.append(f"link {l['catalog_item_id']} -> unknown org")
        for lid, l in self.licenses.items():
            is_ref = lid.startswith("LicenseRef-")
            if is_ref != (l["kind"] == "license_ref"):
                out.append(f"license {lid}: kind/prefix mismatch")
            if not SPDX_ID_RE.match(lid) or lid.endswith("+"):
                out.append(f"license {lid}: not a valid SPDX identifier")
            pub = l["publisher_organization_id"]
            if pub and pub not in self.orgs:
                out.append(f"license {lid}: unknown publisher")
            if is_ref and not pub:
                out.append(f"license {lid}: LicenseRef needs a publisher")
        for rid, r in self.regions.items():
            if r["scope_organization_id"] not in self.orgs:
                out.append(f"region {rid}: unknown scope org")
        if len(self.region_by_scope) != len(self.regions):
            out.append("duplicate (scope, provider_code) region")
        nums = Counter(c["numeric_code"] for c in self.currencies.values())
        for code, c in self.currencies.items():
            if not CURRENCY_RE.match(code):
                out.append(f"currency {code}: not ISO alpha-3 shape")
            if not re.fullmatch(r"[0-9]{3}", c["numeric_code"] or ""):
                out.append(f"currency {code}: bad numeric code")
            if nums[c["numeric_code"]] > 1:
                out.append(f"currency {code}: duplicate numeric code")
            if (c["status"] == "historic") != bool(c["withdrawn"]):
                out.append(f"currency {code}: withdrawn/status mismatch")
            mu = c["minor_units"]
            if mu is not None and mu not in "01234":
                out.append(f"currency {code}: bad minor units")
        for mid, m in self.meters.items():
            transfer = m["quantity_kind"] == "data_transfer"
            if transfer != bool(m["transfer_direction"]) or transfer != bool(m["transfer_scope"]):
                out.append(f"meter {mid}: transfer fields inconsistent")
        return out

    # -- lookups
    def scope_org(self, catalog_item_id: str | None) -> str | None:
        """Organization whose region codes apply to a catalog item.

        An explicit infrastructure host wins over the operator, e.g. AWS region
        codes on Hugging Face Endpoints on AWS."""
        if not catalog_item_id:
            return None
        roles = {l["role"]: l["organization_id"] for l in self.links
                 if l["catalog_item_id"] == catalog_item_id}
        return roles.get("infrastructure_host") or roles.get("operator")

    def org_alias(self, raw: str):
        exact = [a for a in self.aliases if a["alias"] == raw]
        if exact:
            return exact[0]["organization_id"], True
        folded = [a for a in self.aliases if a["alias"].lower() == raw.lower()]
        return (folded[0]["organization_id"], False) if folded else (None, False)


def _norm_uri(u: str) -> str:
    return u.strip().rstrip("/").lower()


# ---------------------------------------------------------------- classifiers
def R(resolution, resolved_id=None, reason=""):
    assert resolution in RESOLUTIONS
    assert (resolution in WITH_ID) == (resolved_id is not None), (resolution, resolved_id)
    return {"resolution": resolution, "resolved_id": resolved_id, "reason": reason}


def classify_currency(reg: Registry, raw, fixture=False):
    if not isinstance(raw, str) or not raw:
        return R("invalid", reason="currency is not a non-empty string")
    if not CURRENCY_RE.match(raw):
        if CURRENCY_RE.match(raw.upper()):
            return R("invalid", reason="lower-case code; v1 pattern ^[A-Z]{3}$ rejects it")
        return R("invalid", reason="not an ISO 4217 alpha-3 shape")
    c = reg.currencies.get(raw)
    if c is None:
        return R("unrecognized", reason="passes the v1 pattern but is not in the currency registry")
    if c["status"] == "historic":
        return R("historic", raw, f"ISO 4217 code withdrawn {c['withdrawn']}; keep for legacy documents only")
    if c["status"] == "special":
        return R("special_code", raw, "ISO 4217 special code; not a price currency")
    return R("resolved", raw, "ISO 4217 active code")


def classify_meter(reg: Registry, raw, fixture=False):
    if not isinstance(raw, str) or not raw:
        return R("invalid", reason="meter is not a non-empty string")
    m = reg.meters.get(raw)
    if m is None:
        return R("unrecognized", reason="not in the v1 enum or any vNext proposal")
    if m["contract_status"] == "vnext_proposed":
        return R("vnext_only", raw, "proposed vNext meter; rejected by the v1 pricebook enum")
    return R("resolved", raw, f"meter status {m['contract_status']}")


def classify_org(reg: Registry, raw, fixture=False):
    if not isinstance(raw, str) or not raw.strip():
        return R("invalid", reason="vendor is not a non-empty string")
    oid, exact = reg.org_alias(raw)
    if oid:
        return R("resolved_alias", oid,
                 "exact alias match" if exact else "case-insensitive alias match")
    if fixture:
        return R("fictional_fixture", reason="v1 synthetic example value")
    return R("unrecognized", reason="no organization alias; needs review before an organization row is added")


def parse_spdx(expr: str):
    """Return (terms, error). terms = list of (id, or_later, exception).

    Small SPDX 2.3 license-expression reader: identifiers, '+', WITH,
    AND/OR (upper case only) and parentheses. It checks shape, not meaning."""
    toks = re.findall(r"\(|\)|[^\s()]+", expr)
    if not toks:
        return None, "empty expression"
    pos = 0
    terms = []

    def peek():
        return toks[pos] if pos < len(toks) else None

    def simple():
        nonlocal pos
        t = peek()
        if t is None:
            raise ValueError("unexpected end")
        if t == "(":
            pos += 1
            compound()
            if peek() != ")":
                raise ValueError("missing ')'")
            pos += 1
            return
        if t in ("AND", "OR", "WITH", ")") or t.lower() in ("and", "or", "with"):
            raise ValueError(f"unexpected operator {t!r}" + ("" if t.isupper() else " (operators must be upper case)"))
        if not SPDX_ID_RE.match(t):
            raise ValueError(f"bad identifier {t!r}")
        pos += 1
        exc = None
        if peek() == "WITH":
            pos += 1
            e = peek()
            if e is None or not SPDX_ID_RE.match(e) or e.endswith("+"):
                raise ValueError("bad exception after WITH")
            exc = e
            pos += 1
        terms.append((t.rstrip("+"), t.endswith("+"), exc))

    def compound():
        nonlocal pos
        simple()
        while peek() in ("AND", "OR"):
            pos += 1
            simple()
        if peek() is not None and peek() != ")" and peek().lower() in ("and", "or"):
            raise ValueError(f"operator {peek()!r} must be upper case")

    try:
        compound()
        if pos != len(toks):
            raise ValueError(f"trailing token {toks[pos]!r}")
    except ValueError as e:
        return None, str(e)
    return terms, None


def canonical_expression(reg: Registry, expr: str):
    """Rewrite identifiers to their registry spelling; keep structure."""
    def fix(tok):
        if tok in ("(", ")", "AND", "OR", "WITH"):
            return tok
        plus = tok.endswith("+")
        base = tok.rstrip("+")
        return reg.license_ci.get(base.lower(), base) + ("+" if plus else "")
    toks = re.findall(r"\(|\)|[^\s()]+", expr)
    out = " ".join(fix(t) for t in toks)
    return out.replace("( ", "(").replace(" )", ")")


def classify_license(reg: Registry, raw, fixture=False):
    if not isinstance(raw, str) or not raw.strip():
        return R("invalid", reason="license value is not a non-empty string")
    raw = raw.strip()
    if raw == "NOASSERTION":
        return R("unknown", reason="SPDX NOASSERTION: the source makes no license determination")
    if raw == "NONE":
        return R("unknown", reason="SPDX NONE needs review: no license vs. unlicensed terms is not a registry row")
    if URI_RE.match(raw):
        lid = reg.license_uri.get(_norm_uri(raw))
        if lid:
            return R("resolved_alias", lid, "terms URI matches a LicenseRef reference_uri")
        return R("unrecognized", reason="terms URI has no LicenseRef row yet")
    terms, err = parse_spdx(raw)
    if err:
        if fixture:
            return R("fictional_fixture", reason=f"v1 synthetic example value ({err})")
        return R("invalid", reason=f"not an SPDX license expression: {err}")
    missing = sorted({t for t, _, _ in terms if t.lower() not in reg.license_ci})
    if missing:
        if fixture:
            return R("fictional_fixture", reason="v1 synthetic example value")
        return R("unrecognized", reason="identifier(s) not in license registry: " + ", ".join(missing))
    canon = canonical_expression(reg, raw)
    if canon == raw:
        return R("resolved", canon, "SPDX expression; every identifier registered")
    return R("resolved_alias", canon, "SPDX identifiers matched case-insensitively")


def classify_region(reg: Registry, raw, scope, fixture=False):
    if not isinstance(raw, str) or not raw.strip():
        return R("invalid", reason="region is not a non-empty string")
    if fixture:
        return R("fictional_fixture", reason="v1 synthetic example value")
    if scope is None:
        return R("unscoped", reason="no operator or infrastructure host link for the subject; code cannot be scoped")
    rid = reg.region_by_scope.get((scope, raw))
    if rid:
        return R("resolved", rid, f"code scoped to {scope}")
    folded = [k for (s, c), k in reg.region_by_scope.items() if s == scope and c.lower() == raw.lower()]
    if folded:
        return R("resolved_alias", folded[0], f"case-insensitive code match within {scope}")
    return R("unrecognized", reason=f"no region row for code within {scope}")


# ---------------------------------------------------------------- sources
def git_source(root: str, rev: str, paths):
    names = subprocess.check_output(
        ["git", "-C", root, "ls-tree", "-r", "--name-only", rev, "--", *paths], text=True).split()
    for name in sorted(names):
        if name.endswith(".json"):
            yield name, subprocess.check_output(["git", "-C", root, "show", f"{rev}:{name}"])


def dir_source(root: str, paths):
    base = Path(root)
    for p in paths:
        for f in sorted((base / p).rglob("*.json")) if (base / p).exists() else []:
            yield f.relative_to(base).as_posix(), f.read_bytes()


# ---------------------------------------------------------------- crosswalk
def _walk(node, path, subject, subject_version, emit, item_ctx):
    if isinstance(node, dict):
        if "catalog_item_id" in node:
            subject = node["catalog_item_id"]
            subject_version = node.get("catalog_item_version")
        elif "kind" in node and "id" in node and "version" in node:
            subject, subject_version = node["id"], node["version"]
            item_ctx.append((subject, subject_version, node))
        for k in sorted(node):
            v = node[k]
            p = f"{path}.{k}"
            if k in REGION_KEYS:
                vals = v if isinstance(v, list) else [v]
                for i, x in enumerate(vals):
                    emit("region", k, p + (f"[{i}]" if isinstance(v, list) else ""), x, subject, subject_version)
                continue
            if k in ("currency", "default_currency"):
                emit("currency", k, p, v, subject, subject_version)
            elif k == "meter":
                emit("rate_meter", k, p, v, subject, subject_version)
            elif k == "vendor" and not isinstance(v, (dict, list)):
                emit("organization", k, p, v, subject, subject_version)
            elif k in ("spdx_id", "license_ref"):
                emit("license", k, p, v, subject, subject_version)
            _walk(v, p, subject, subject_version, emit, item_ctx)
    elif isinstance(node, list):
        for i, x in enumerate(node):
            _walk(x, f"{path}[{i}]", subject, subject_version, emit, item_ctx)


def crosswalk(reg: Registry, docs, source_meta: dict) -> dict:
    rows, egress, license_absent = [], [], Counter()
    items_with_license = set()
    all_items = []
    for name, blob in docs:
        try:
            doc = json.loads(blob)
        except ValueError as e:
            rows.append({"file": name, "json_path": "$", "registry": None, "field": None,
                         "raw_value": None, "subject": None, "subject_version": None,
                         "scope": None, "resolution": "invalid", "resolved_id": None,
                         "reason": f"JSON parse error: {e}"})
            continue
        fixture = name.startswith(FIXTURE_PREFIXES)

        def emit(registry, field, path, raw, subject, version):
            scope = None
            if registry == "region":
                scope = reg.scope_org(subject)
                res = classify_region(reg, raw, scope, fixture)
            elif registry == "currency":
                res = classify_currency(reg, raw, fixture)
            elif registry == "rate_meter":
                res = classify_meter(reg, raw, fixture)
            elif registry == "organization":
                res = classify_org(reg, raw, fixture)
            else:
                res = classify_license(reg, raw, fixture)
                if subject:
                    items_with_license.add((name, subject))
            rows.append({"file": name, "json_path": path, "registry": registry,
                         "field": field, "raw_value": raw, "subject": subject,
                         "subject_version": version, "scope": scope, **res})

        item_ctx = []
        _walk(doc, "$", None, None, emit, item_ctx)
        all_items += [(name, i, v, n) for i, v, n in item_ctx]
        # v1 has no transfer meter: surface rates whose conditions mention it.
        if isinstance(doc, dict) and isinstance(doc.get("rates"), list):
            for i, rate in enumerate(doc["rates"]):
                hits = [c for c in rate.get("conditions", []) if TRANSFER_RE.search(c)]
                if hits:
                    egress.append({"file": name, "json_path": f"$.rates[{i}]",
                                   "rate_id": rate.get("id"), "meter": rate.get("meter"),
                                   "catalog_item_id": rate.get("catalog_item_id"),
                                   "conditions": hits,
                                   "status": "transfer_mentioned_no_v1_meter"})
    for name, item_id, _, node in all_items:
        if (name, item_id) not in items_with_license and not name.startswith(FIXTURE_PREFIXES):
            license_absent[node.get("kind", "?")] += 1
    rows.sort(key=lambda r: (r["file"], r["json_path"]))
    summary = Counter((r["registry"] or "-", r["resolution"]) for r in rows)
    return {
        "tool": TOOL_VERSION,
        "source": source_meta,
        "summary": {f"{k[0]}:{k[1]}": n for k, n in sorted(summary.items())},
        "license_no_assertion_by_kind": dict(sorted(license_absent.items())),
        "rows": rows,
        "transfer_coverage": egress,
    }


# ---------------------------------------------------------------- SQL output
def q(v) -> str:
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, int):
        return str(v)
    return "'" + str(v).replace("'", "''") + "'"


def insert(table: str, cols, rows) -> str:
    if not rows:
        return ""
    vals = ",\n".join("    (" + ", ".join(q(r[c]) for c in cols) + ")" for r in rows)
    return f"INSERT INTO {table} ({', '.join(cols)}) VALUES\n{vals};\n"


def seed_sql(reg: Registry) -> str:
    def srt(d, key):
        return [d[k] for k in sorted(d)] if isinstance(d, dict) else sorted(d, key=key)
    orgs = srt(reg.orgs, None)
    # merged organizations reference others: insert targets first
    orgs.sort(key=lambda o: (o["merged_into_id"] is not None, o["id"]))
    aliases = [dict(a, alias_normalized=a["alias"].lower()) for a in reg.aliases]
    aliases.sort(key=lambda a: (a["alias_kind"], a["alias_normalized"]))
    links = sorted(reg.links, key=lambda l: (l["catalog_item_id"], l["organization_id"], l["role"]))
    currencies = [dict(c, minor_units=int(c["minor_units"]) if c["minor_units"] is not None else None)
                  for c in srt(reg.currencies, None)]
    parts = [
        "-- GENERATED by registries/tools/registry.py seed-sql from registries/seed/*.csv.\n"
        "-- Do not edit; change the CSV files and regenerate. Requires 0001.\n",
        insert("organization", ["id", "display_name", "homepage_uri", "status", "merged_into_id", "source_uri", "notes"], orgs),
        insert("organization_alias", ["alias_kind", "alias", "alias_normalized", "organization_id"], aliases),
        insert("catalog_organization_link", ["catalog_item_id", "organization_id", "role", "source_uri"], links),
        insert("license", ["id", "name", "kind", "document_kind", "reference_uri", "publisher_organization_id"], srt(reg.licenses, None)),
        insert("region", ["id", "scope_organization_id", "provider_code", "region_kind", "status", "source_uri", "notes"], srt(reg.regions, None)),
        insert("currency", ["code", "numeric_code", "minor_units", "name", "status", "withdrawn"], currencies),
        insert("rate_meter", ["id", "quantity_kind", "unit_label", "contract_status", "transfer_direction", "transfer_scope", "description"], srt(reg.meters, None)),
    ]
    return "\n".join(p for p in parts if p)


def backfill_sql(report: dict) -> str:
    """Legacy mappings, license expressions and per-item license assertions."""
    reg = Registry()
    mappings = {}
    for r in report["rows"]:
        if r["registry"] is None or not isinstance(r["raw_value"], str):
            continue
        key = (r["registry"], r["field"], r["raw_value"], r["scope"] or "")
        cur = {"registry": key[0], "source_field": key[1], "raw_value": key[2], "scope_key": key[3],
               "resolution": r["resolution"], "resolved_id": r["resolved_id"], "reason": r["reason"]}
        prev = mappings.get(key)
        if prev and (prev["resolution"], prev["resolved_id"]) != (cur["resolution"], cur["resolved_id"]):
            # same raw value classified differently (fixture vs. public); keep the public one
            if cur["resolution"] == "fictional_fixture":
                continue
        mappings[key] = cur
    exprs, terms, assertions = {}, [], {}
    for r in report["rows"]:
        if r["registry"] != "license" or r["file"].startswith(FIXTURE_PREFIXES) or not r["subject"]:
            continue
        field = "license.spdx_id" if r["field"] == "spdx_id" else "spec.license_ref"
        known = r["resolution"] in ("resolved", "resolved_alias")
        if known and r["resolved_id"] not in exprs:
            parsed, _ = parse_spdx(r["resolved_id"])
            exprs[r["resolved_id"]] = {"id": r["resolved_id"], "is_simple": len(parsed) == 1}
            for lid, later, exc in parsed:
                terms.append({"expression_id": r["resolved_id"], "license_id": reg.license_ci[lid.lower()],
                              "or_later": later, "exception_id": exc})
        assertions[(r["subject"], r["subject_version"], field)] = {
            "catalog_item_id": r["subject"], "catalog_item_version": r["subject_version"],
            "source_field": field,
            "state": "known" if known else ("unknown" if r["resolution"] == "unknown" else "legacy_unresolved"),
            "expression_id": r["resolved_id"] if known else None,
            "raw_value": r["raw_value"], "reason": None if known else r["reason"],
            "source_uri": f"{report['source'].get('repository', '')}@{report['source'].get('rev', '')}:{r['file']}",
        }
    src = report["source"]
    head = (f"-- GENERATED by registries/tools/registry.py backfill-sql from the crosswalk of\n"
            f"-- {src.get('repository')} at {src.get('rev')} ({TOOL_VERSION}).\n"
            "-- Demonstration backfill: requires 0001 and 0002. Raw v1 documents are not modified.\n")
    return "\n".join(p for p in [
        head,
        insert("legacy_value_mapping", ["registry", "source_field", "raw_value", "scope_key", "resolution", "resolved_id", "reason"],
               [mappings[k] for k in sorted(mappings)]),
        insert("license_expression", ["id", "is_simple"], [exprs[k] for k in sorted(exprs)]),
        insert("license_expression_term", ["expression_id", "license_id", "or_later", "exception_id"],
               sorted(terms, key=lambda t: (t["expression_id"], t["license_id"]))),
        insert("catalog_license_assertion", ["catalog_item_id", "catalog_item_version", "source_field", "state",
                                             "expression_id", "raw_value", "reason", "source_uri"],
               [assertions[k] for k in sorted(assertions)]),
    ] if p)


# ---------------------------------------------------------------- CLI
def _write(text: str, out: str | None):
    if out:
        Path(out).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check")
    s = sub.add_parser("seed-sql")
    s.add_argument("--out")
    c = sub.add_parser("crosswalk")
    c.add_argument("--git-root")
    c.add_argument("--rev")
    c.add_argument("--dir")
    c.add_argument("--repository", default="pick-your-ai-research")
    c.add_argument("--paths", nargs="*", default=list(DEFAULT_PATHS))
    c.add_argument("--out")
    b = sub.add_parser("backfill-sql")
    b.add_argument("--crosswalk", required=True)
    b.add_argument("--out")
    a = ap.parse_args(argv)
    reg = Registry()
    if a.cmd == "check":
        probs = reg.problems()
        for p in probs:
            print("ERROR", p)
        print(f"{len(probs)} problem(s)")
        return 1 if probs else 0
    if a.cmd == "seed-sql":
        _write(seed_sql(reg), a.out)
        return 0
    if a.cmd == "crosswalk":
        if a.git_root and a.rev:
            rev = subprocess.check_output(["git", "-C", a.git_root, "rev-parse", a.rev], text=True).strip()
            docs = list(git_source(a.git_root, rev, a.paths))
            meta = {"repository": a.repository, "rev": rev, "paths": a.paths}
        elif a.dir:
            docs = list(dir_source(a.dir, a.paths))
            meta = {"repository": a.repository, "rev": None, "paths": a.paths}
        else:
            ap.error("crosswalk needs --git-root and --rev, or --dir")
        _write(json.dumps(crosswalk(reg, docs, meta), indent=1, ensure_ascii=False) + "\n", a.out)
        return 0
    if a.cmd == "backfill-sql":
        report = json.loads(Path(a.crosswalk).read_text(encoding="utf-8"))
        _write(backfill_sql(report), a.out)
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
