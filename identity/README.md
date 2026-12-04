# Catalog identity and adoption crosswalk (proposal)

**Status: proposal for research #40. Not adopted.** Frozen `contracts/v1` is not changed.
Everything here is a vNext proposal plus a check you can rerun against the pinned public
repositories. It builds on research PR #526 (T1 identity crosswalk) and datasets PR #90
(identity model) and keeps their rule: **identity is never inferred from spelling, titles
or external identifiers.**

| File | What it is |
| --- | --- |
| `pya_identity.py` | Canonical grammar, `<id>@<version>` reference syntax, adoption rules (mint + inverse) |
| `crosswalk.json` | Pinned repos/commits, every observed ID grammar, and the record sets read |
| `check_crosswalk.py` | Reproducible check over the real repositories (read-only `git show <sha>:<path>`) |
| `crosswalk-report.json` | Generated: counts, v1 validity, collisions, references, findings |
| `alias-seed.jsonl` | Generated: legacy value → canonical `(id, version)` for every value a rule can mint |
| `schema.sql` | Proposed PostgreSQL 15+ identity tables, beside (not inside) v1 |
| `tests/schema_smoke.sql` | Self-checking PostgreSQL smoke test: valid seed rows load, 12 invalid rows are refused |
| `tests/test_identity.py` | Unit, end-to-end (synthetic git repos) and reproduction tests |

## Proposal

1. **One field name: `id`.** That is the v1 name. `record_id` is accepted only by import
   adapters as a legacy name and is never emitted. Note: the name does not mean the same
   thing everywhere. In datasets and applications `record_id` is the record's own id. In
   the papers graph, `nodes[].record_id` is the *containing* record (a revision node
   `paper.arxiv.1803.09010.v8` has `record_id: paper.arxiv.1803.09010`). An adapter has
   to map it by its meaning, not rename it blindly. References keep the v1 style
   `<role>_ref` / `<role>_refs`.
2. **One grammar: dot-separated lowercase segments in a registered namespace.**
   `^[a-z][a-z0-9]*(?:[_-][a-z0-9]+)*(?:\.[a-z0-9]+(?:[_-][a-z0-9]+)*)+$`, 3–120 characters.
   This is a strict subset of the v1 pattern `^[a-z][a-z0-9._:-]{2,119}$`, so every
   canonical id is also a valid v1 `id` and **v1 needs no change** (the test checks this on
   20,000 random strings). No `:`, `@`, `/`, uppercase, empty segments or doubled separators.
3. **Namespaces are exclusive, and each has one owner** (`pya_identity.NAMESPACES`):
   `cat.<kind>.<slug>` for v1 CatalogItems and proposed catalog kinds (hardware `cpu`,
   `motherboard`, …); `dataset`, `benchmark`; `paper`, `manifestation`; `app`, `offering`,
   `release`, `vendor`, `integration`, `family`, `price`; `org`, `region` (#42 registries
   draft). Ids minted by different repositories cannot collide.
4. **Versions never go inside `id`.** An exact reference is the v1
   `entity_ref {id, version}`. Written as one string it is `<id>@<version>`. Because the
   id cannot contain `@`, the split is lossless, and version labels keep their exact bytes
   (`2.0.0+B` stays `2.0.0+B`). Datasets' `dataset.x@1.0.0` already uses this syntax, so
   it stays as reference text and stops being an `id`.
5. **Legacy values are aliases, kept byte for byte.** They resolve by exact match within
   their grammar (`alias.scheme`), never by case folding or separator rewriting. The same
   spelling in two schemes is two rows.
6. **External identifiers** (DOI, arXiv, HF repo, API selector, snapshot name) live in
   their own table and are deliberately not unique across entities. A match is a signal
   for review, not a merge. A reviewed merge adds a `redirect` row. Ids are never reused.
7. **Record-scoped ids stay local.** Claims, sources, splits, configs, pricebook rates and
   pipeline claim URNs are addressed as `<owner id>#<kind>/<local>` (PR #90's form) and are
   not minted.

## Mapping from every observed format

All counts come from `crosswalk-report.json` at the pinned commits: 434 files,
2,458 identifier occurrences, 413 alias rows minted.

| Grammar (repo, where) | Published pattern | Example | Rule → canonical | v1-valid |
| --- | --- | --- | --- | --- |
| `v1.cat` research proposals + v1 examples | v1 `id` | `cat.model.gpt54_openai` | kept; kind segment must equal `kind` | 47/47 |
| `research.kind_dot` research proposals | v1 `id` (convention only) | `tool.anthropic.web-fetch` | `cat.` + value, first segment = kind | 38/38 |
| `research.bare_slug` research proposals | v1 `id` (convention only) | `nvidia-a100-80gb` | `cat.<kind>.<slug>` | 68/68 |
| `hardware.slug` hardware PR #2 | v1 `id` (README) | `amd-epyc-9555` | `cat.<kind>.<slug>` | 240/240 |
| `datasets.record_id` | `(dataset\|benchmark)\.…` (unanchored) | `dataset.synthetic-example-corpus` | kept | 2/2 |
| `datasets.version_id` | `…@[A-Za-z0-9._+-]+` | `dataset.synthetic-example-corpus@1.0.0` | `(id, version)` | **0/2** |
| `applications.entity` | `^[a-z][a-z0-9_-]*:[a-z0-9][a-z0-9._/-]*$` | `app:immaculate-sdk-agent-builder` | `app.immaculate-sdk-agent-builder` (`/` refused) | 6/6 |
| `papers.entity` | `^[a-z][a-z0-9_.:-]*$` | `paper.arxiv.1803.09010.v8` | kept; `.vN` is **not** parsed as a version | 16/16 |
| `pipeline.urn` catalog-pipeline main + PR #114 | `^urn:pya:[a-z0-9][a-z0-9:._-]+$` | `urn:pya:synthetic:hardware:synthetic-hardware:1` | alias only (all synthetic) | 18/18 |
| `research.evidence_slug` (at PR #533) | none | `power-raw-capture-A` | alias only (no kind) | 27/29 |
| `research.pricebook_id` (PR #532) | v1 `id` | `t2-compute-gpu-hour-2026-12-03` | kept as a v1 document id | 5/5 |
| `papers.register` (edges, checks, sources, rights) | papers pattern | `check.arxiv.1803.09010.v8` | kept in their own register | 20/20 |
| Scoped: applications `claim:`/`source:`/`rights:`/`sighting:`, datasets `source.`/splits, pricebook rates, pipeline claim URNs | various | `claim:identity-name` | `<owner>#<kind>/<local>` | 84/84 |
| `website.demo_key` website PR #365 demo | none | `lambda:b200:1-click-cluster-2wk-1yr,-16-GPUs` | alias only; not catalog records | **840/1542** |
| `t1.candidate_name` PR #526 | none | `RF-DETR Nano` | not an identifier | 107/248 by accident |
| `t1.recorded_ref` PR #526 | none | `facebook/sam3.1`, `gen4_turbo` | external identifier | 12/93 |

Not counted: the android and apple repos only hold vendored copies of the v1 fixtures. The
market, cloud-agents, voice-builder and data-quality repos hold no catalog identities at
the pinned commits. Planning and tracker keys (`CP-…`, `DATA-…`, `PAPER-…`, `APP-…`, GitHub
node ids) are not catalog identities.

## What the check found in the real repositories

- **No collision and no round-trip failure** among the 413 minted mappings. Each one
  inverts back to its exact legacy bytes.
- **One ambiguous cross-repo reference.** PR #532 `catalog_item_id:
  nvidia-rtx-pro-6000-blackwell-workstation` matches both a research `accelerator` and a
  hardware PR #2 `gpu` with the same slug. These become two canonical ids
  (`cat.accelerator.…`, `cat.gpu.…`). Bare-slug references cannot pick between them, which
  is why references must carry canonical ids once adopted. Whether the two are one product
  is a review decision. Spelling does not settle it.
- **The two research conventions can collide.** A bare `x` with kind `tool` and a
  `tool.x` would both mint `cat.tool.x`. No such pair exists today. The checker treats it
  as fatal, and the tests cover it.
- **Dangling references.** `vendor:arobi-technology-alliance` (applications) has no record.
  In hardware PR #2 the key `module` holds both record refs and memory-type prose (`RDIMM`,
  `DDR5`), and `ref` sometimes holds a `<id> <json path>` locator. The 40 values that
  contain whitespace are counted as ignored.
- **v1-invalid legacy values: 928 occurrences.** That is 2 datasets version ids (`@`),
  2 research evidence ids (uppercase), 702 website demo keys (uppercase, `,`, `+`, `q9`
  too short), and 222 PR #526 names and locators, which are not ids anyway.
- **107 of the 248 T1 candidate names happen to pass the v1 pattern.** Matching the
  pattern does not make something an identity.
- **Datasets' published patterns are unanchored.** Its own validator uses `re.fullmatch`,
  but a standard JSON Schema validator searches, so it would accept `xdataset.foo`. Anchor
  them in vNext.
- **Rejected alternative, measured:** rewriting `:` to `.`. It cannot be inverted once a
  value contains `.` (`urn:pya:catalog:offline-disposition-draft:0.1`; tested). It also
  merges `urn:pya:a:b.c` with `urn:pya:a:b:c`, and still leaves 701 website keys v1-invalid.

## Migration impact (vNext, nothing applied)

| Repo | Change |
| --- | --- |
| research | 106 proposal ids gain `cat.` or `cat.<kind>.`. Refs resolve through the alias seed (327 of 367 resolved refs get rewritten). PR #532 rate refs must name the canonical id. |
| hardware PR #2 | 240 ids become `cat.<kind>.<slug>`. File names can stay. Split the overloaded `module`/`ref` keys. |
| datasets | `record_id` → `id`. `version_id` becomes `{id, version}` (the `@` string is display text only). Anchor patterns. |
| applications | `record_id` → `id`. `prefix:` → `prefix.`. The schema must stop admitting `/`. Claims and sources stay scoped. |
| papers | No id change. `record_id` on graph nodes needs a field name that means "containing record". |
| catalog-pipeline | URNs stay aliases until the pipeline decides whether the trailing `:<n>` is identity or revision. Then mint `cat.<kind>.<slug>`. |
| website demo | Demo keys are not imported as ids. Any promoted offer gets a minted id plus an alias. |

## Decisions still required (owner: research #40 lead)

1. Accept `id` + the dot grammar + exclusive namespaces, or name another scheme.
2. Accept that versions are separate (`entity_ref`) and `<id>@<version>` is reference text.
3. Namespace for applications entities: their own (`app.…`, proposed) or under `cat.`.
4. The meaning of the catalog-pipeline URN's trailing `:<n>`.
5. Whether `nvidia-rtx-pro-6000-blackwell-workstation` (research accelerator) and the
   hardware PR #2 gpu are one entity. Same question for future cross-repo slug overlaps.
6. Namespaces for license and currency entities (#42), if they get ids.
7. Sibling drafts should take the 120-character cap once adopted. #43 currently allows
   opaque ids of 3–160 characters, and anything over 120 would fail v1.

## Run

```bash
python -m unittest discover -s identity/tests -v          # offline: rules, synthetic e2e, committed outputs
python identity/check_crosswalk.py --root research=PATH --root hardware=PATH ... --check
PYA_SOURCE_MANIFEST=sources.json python -m unittest discover -s identity/tests   # also reproduce
psql -X -v ON_ERROR_STOP=1 -d <scratch db> -f identity/tests/schema_smoke.sql    # PostgreSQL 15+
```

`--manifest` takes `{"<repo>": {"root": "<local clone>"}}`. Each clone only needs the
pinned commits fetched. Nothing is checked out or written in it. Stdlib Python 3.11 and
git are the only dependencies. To change inputs, edit `crosswalk.json`, rerun with
`--write`, and review the diff of the generated files.
