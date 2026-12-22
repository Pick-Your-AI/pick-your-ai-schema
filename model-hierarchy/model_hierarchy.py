"""Reference implementation of the model-hierarchy vNext proposal.

Standard library only. A hierarchy document is a JSON object holding one array
of row objects per table in sql/001_model_hierarchy.sql, with the same column
names. Storage work can load those rows into the normalized tables unchanged or
keep the document as a JSON snapshot.

Functions:
  load(path)                    -> document
  validate(doc)                 -> list of problems (empty when valid)
  resolve_engine_support(...)   -> (support, basis), mirrors the SQL view
  artifact_identity_state(...)  -> mirrors the SQL view model_artifact_identity
  import_v1_model(doc, item)    -> backward mapping of a frozen-v1 `model` item
  project_v1_model(doc, link)   -> (v1 item or None, problems)
  table_rows(doc, table)        -> rows ready for INSERT (JSON columns encoded)

Proposal only: nothing here changes the frozen research contracts/v1.
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path

DOCUMENT_FORMAT = "pya-model-hierarchy-draft-0.1"

STATUS = ("active", "preview", "deprecated", "retired")
MODEL_TYPES = ("generative", "multimodal", "reranker", "embedding")
MODALITIES = ("text", "image", "audio", "video", "structured")
ACCESS_MODES = ("api", "weights")
WEIGHT_ACCESS = ("open", "restricted", "none")
V1_FORMATS = ("safetensors", "gguf", "onnx", "pytorch", "api_only", "other")
ARTIFACT_FORMATS = ("safetensors", "gguf", "onnx", "pytorch", "other")
PRECISIONS = ("fp32", "tf32", "bf16", "fp16", "fp8", "int8", "int4")
BACKENDS = ("cuda", "rocm", "oneapi", "metal", "tpu", "cpu", "other")
V1_ID = re.compile(r"^[a-z][a-z0-9._:-]{2,119}$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")

# Column definitions: name -> (kind, required, allowed values or None).
# kinds: text, int, num, bool, ts, json_list, json_obj
TABLES: dict[str, dict[str, tuple]] = {
    "model_family": {
        "family_id": ("text", True, None),
        "display_name": ("text", True, None),
        "publisher_ref": ("text", False, None),
        "description": ("text", False, None),
        "provenance": ("json_list", False, None),
    },
    "model_release": {
        "release_id": ("text", True, None),
        "family_id": ("text", False, None),
        "display_name": ("text", True, None),
        "version": ("text", True, None),
        "publisher_ref": ("text", False, None),
        "publisher_model_id": ("text", False, None),
        "source_revision": ("text", False, None),
        "derived_from_release_id": ("text", False, None),
        "status": ("text", False, STATUS),
        "model_type": ("text", False, MODEL_TYPES),
        "modalities_in": ("json_list", False, MODALITIES),
        "modalities_out": ("json_list", False, MODALITIES),
        "context_window_tokens": ("int", False, None),
        "max_output_tokens": ("int", False, None),
        "supports_tool_calling": ("bool", False, None),
        "supports_json_schema": ("bool", False, None),
        "supports_fine_tuning": ("bool", False, None),
        "access_modes": ("json_list", False, ACCESS_MODES),
        "weight_access": ("text", False, WEIGHT_ACCESS),
        "declared_formats": ("json_list", False, V1_FORMATS),
        "declared_precisions": ("json_list", False, PRECISIONS),
        "min_weights_vram_gb": ("num", False, None),
        "license_spdx": ("text", False, None),
        "license_ref": ("text", False, None),
        "description": ("text", False, None),
        "provenance": ("json_list", False, None),
        "updated_at": ("ts", False, None),
    },
    "model_artifact": {
        "artifact_id": ("text", True, None),
        "release_id": ("text", True, None),
        "parent_artifact_id": ("text", False, None),
        "derivation": ("text", True, ("original", "converted", "quantized", "merged", "adapter")),
        "lineage_evidence": ("text", True, ("publisher", "distributor_declared", "independently_verified", "unknown")),
        "distributor_ref": ("text", False, None),
        "repository_uri": ("text", False, None),
        "repository_revision": ("text", False, None),
        "format": ("text", True, ARTIFACT_FORMATS),
        "quantization": ("text", False, None),
        "v1_precision": ("text", False, PRECISIONS),
        "license_spdx": ("text", False, None),
        "total_bytes": ("int", False, None),
        "provenance": ("json_list", False, None),
    },
    "model_artifact_file": {
        "artifact_id": ("text", True, None),
        "path": ("text", True, None),
        "role": ("text", True, ("weights", "weights_index", "config", "tokenizer", "license", "readme", "other")),
        "size_bytes": ("int", False, None),
        "sha256": ("text", False, None),
        "hash_source": ("text", False, ("local_observation", "publisher_metadata", "local_and_publisher")),
        "source_uri": ("text", False, None),
    },
    "model_offering": {
        "offering_link_id": ("text", True, None),
        "release_id": ("text", True, None),
        "artifact_id": ("text", False, None),
        "provider_ref": ("text", True, None),
        "offering_ref": ("text", False, None),
        "display_name": ("text", False, None),
        "api_selector": ("text", False, None),
        "selector_kind": ("text", True, ("pinned_snapshot", "rolling_alias", "not_applicable", "unknown")),
        "access_mode": ("text", True, ("api", "weights", "unknown")),
        "region": ("text", False, None),
        "status": ("text", False, STATUS),
        "capability_basis": ("text", True, ("offering_evidence", "release_default", "unknown")),
        "spec_overrides": ("json_obj", False, None),
        "origin": ("text", True, ("curated", "v1_import")),
        "v1_catalog_id": ("text", False, None),
        "v1_carry": ("json_obj", False, None),
        "provenance": ("json_list", False, None),
        "updated_at": ("ts", False, None),
    },
    "engine_format_list": {
        "engine_ref": ("text", True, None),
        "engine_version": ("text", True, None),
        "list_complete": ("bool", True, None),
        "source_uri": ("text", False, None),
    },
    "engine_format": {
        "engine_ref": ("text", True, None),
        "engine_version": ("text", True, None),
        "format": ("text", True, V1_FORMATS),
    },
    "artifact_engine_support": {
        "artifact_id": ("text", True, None),
        "engine_ref": ("text", True, None),
        "engine_version": ("text", True, None),
        "backend": ("text", True, BACKENDS + ("unscoped",)),
        "support": ("text", True, ("supported", "unsupported", "unknown")),
        "basis": ("text", True, ("documented", "reproduced", "conflicting_sources")),
        "verification": ("text", True, ("not_verified", "independently_reproduced")),
        "source_uri": ("text", True, None),
        "checked_at": ("ts", True, None),
        "notes": ("text", False, None),
    },
}

PRIMARY_KEYS = {
    "model_family": ("family_id",),
    "model_release": ("release_id",),
    "model_artifact": ("artifact_id",),
    "model_artifact_file": ("artifact_id", "path"),
    "model_offering": ("offering_link_id",),
    "engine_format_list": ("engine_ref", "engine_version"),
    "engine_format": ("engine_ref", "engine_version", "format"),
    "artifact_engine_support": ("artifact_id", "engine_ref", "engine_version", "backend"),
}

ID_COLUMNS = {"family_id", "release_id", "artifact_id", "offering_link_id"}
TABLE_ORDER = tuple(TABLES)  # parent tables first; safe INSERT order

# v1 spec_model keys stored as release columns (same names unless mapped).
V1_SPEC_COLUMNS = {
    "model_type": "model_type",
    "modalities_in": "modalities_in",
    "modalities_out": "modalities_out",
    "context_window_tokens": "context_window_tokens",
    "max_output_tokens": "max_output_tokens",
    "supports_tool_calling": "supports_tool_calling",
    "supports_json_schema": "supports_json_schema",
    "supports_fine_tuning": "supports_fine_tuning",
    "access_modes": "access_modes",
    "weight_access": "weight_access",
    "model_formats": "declared_formats",
    "supported_precisions": "declared_precisions",
    "min_weights_vram_gb": "min_weights_vram_gb",
    "license_ref": "license_ref",
}
V1_SPEC_REQUIRED = ("provider_ref", "model_type", "modalities_in", "modalities_out",
                    "context_window_tokens", "max_output_tokens", "access_modes", "model_formats")
V1_SPEC_ORDER = ("provider_ref",) + tuple(V1_SPEC_COLUMNS)
# v1 item keys carried verbatim on the offering because vNext has no column.
V1_CARRY_KEYS = ("billing_class", "tags", "license", "extensions")


def empty_document(synthetic: bool) -> dict:
    doc = {"format": DOCUMENT_FORMAT, "synthetic": synthetic}
    for table in TABLES:
        doc[table] = []
    return doc


def load(path: str | Path) -> dict:
    with open(path, encoding="utf-8") as handle:
        doc = json.load(handle)
    for table in TABLES:
        doc.setdefault(table, [])
    return doc


def _index(rows, key):
    return {row.get(key): row for row in rows}


def _check_value(kind, value, allowed):
    if kind == "text":
        if not isinstance(value, str) or not value:
            return "must be a non-empty string"
        if allowed and value not in allowed:
            return f"must be one of {', '.join(allowed)}"
    elif kind == "int":
        if not isinstance(value, int) or isinstance(value, bool):
            return "must be an integer"
    elif kind == "num":
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            return "must be a number"
    elif kind == "bool":
        if not isinstance(value, bool):
            return "must be a boolean"
    elif kind == "ts":
        if not isinstance(value, str) or not re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$", value):
            return "must be a UTC RFC 3339 timestamp ending in Z"
    elif kind == "json_list":
        if not isinstance(value, list):
            return "must be a JSON array"
        if allowed:
            bad = [v for v in value if v not in allowed]
            if bad:
                return f"has values outside {', '.join(allowed)}: {bad}"
        if any(isinstance(v, str) for v in value) and len(set(map(json.dumps, value))) != len(value):
            return "must not repeat values"
    elif kind == "json_obj":
        if not isinstance(value, dict):
            return "must be a JSON object"
    return None


def _columns_problems(doc):
    problems = []
    for table, columns in TABLES.items():
        rows = doc.get(table, [])
        if not isinstance(rows, list):
            problems.append(f"{table}: must be an array")
            continue
        seen = set()
        for pos, row in enumerate(rows):
            where = f"{table}[{pos}]"
            if not isinstance(row, dict):
                problems.append(f"{where}: must be an object")
                continue
            for extra in sorted(set(row) - set(columns)):
                problems.append(f"{where}: unknown column {extra}")
            for name, (kind, required, allowed) in columns.items():
                value = row.get(name)
                if value is None:
                    if required:
                        problems.append(f"{where}.{name}: required")
                    continue
                err = _check_value(kind, value, allowed)
                if err:
                    problems.append(f"{where}.{name}: {err}")
                if name in ID_COLUMNS and isinstance(value, str) and not 3 <= len(value) <= 120:
                    problems.append(f"{where}.{name}: length must be 3..120 (v1 id limit)")
            key = tuple(row.get(k) for k in PRIMARY_KEYS[table])
            if key in seen:
                problems.append(f"{where}: duplicate primary key {key}")
            seen.add(key)
    return problems


def _chain_has_cycle(start, parent_of):
    seen = set()
    node = start
    while node is not None:
        if node in seen:
            return True
        seen.add(node)
        node = parent_of.get(node)
    return False


def validate(doc: dict) -> list[str]:
    """Return problems; an empty list means the document is valid.

    Covers every SQL constraint plus cross-row rules SQL cannot express:
    lineage cycles, parent-artifact release scope and revision/hash confusion.
    """
    problems = []
    if doc.get("format") != DOCUMENT_FORMAT:
        problems.append(f"format: must be {DOCUMENT_FORMAT}")
    problems += _columns_problems(doc)
    if problems:
        return problems

    families = _index(doc["model_family"], "family_id")
    releases = _index(doc["model_release"], "release_id")
    artifacts = _index(doc["model_artifact"], "artifact_id")
    lists = {(r["engine_ref"], r["engine_version"]) for r in doc["engine_format_list"]}

    for rel in releases.values():
        rid = rel["release_id"]
        if rel.get("family_id") is not None and rel["family_id"] not in families:
            problems.append(f"model_release {rid}: unknown family_id {rel['family_id']}")
        base = rel.get("derived_from_release_id")
        if base is not None and base not in releases:
            problems.append(f"model_release {rid}: unknown derived_from_release_id {base}")
        for col in ("context_window_tokens", "max_output_tokens"):
            if rel.get(col) is not None and rel[col] <= 0:
                problems.append(f"model_release {rid}.{col}: must be positive")
        if rel.get("min_weights_vram_gb") is not None and rel["min_weights_vram_gb"] < 0:
            problems.append(f"model_release {rid}.min_weights_vram_gb: must be >= 0")
    derived = {rid: r.get("derived_from_release_id") for rid, r in releases.items()}
    for rid in releases:
        if _chain_has_cycle(rid, derived):
            problems.append(f"model_release {rid}: derived_from_release_id forms a cycle")

    parents = {aid: a.get("parent_artifact_id") for aid, a in artifacts.items()}
    for art in artifacts.values():
        aid = art["artifact_id"]
        if art["release_id"] not in releases:
            problems.append(f"model_artifact {aid}: unknown release_id {art['release_id']}")
            continue
        parent_id = art.get("parent_artifact_id")
        if art["derivation"] == "original":
            if parent_id is not None:
                problems.append(f"model_artifact {aid}: an original artifact has no parent")
            if art["lineage_evidence"] != "publisher":
                problems.append(f"model_artifact {aid}: an original artifact needs lineage_evidence publisher")
        if parent_id is not None:
            parent = artifacts.get(parent_id)
            if parent is None:
                problems.append(f"model_artifact {aid}: unknown parent_artifact_id {parent_id}")
            else:
                allowed = {art["release_id"], releases[art["release_id"]].get("derived_from_release_id")}
                if parent["release_id"] not in allowed:
                    problems.append(
                        f"model_artifact {aid}: parent must belong to the same release or the release it derives from")
        if _chain_has_cycle(aid, parents):
            problems.append(f"model_artifact {aid}: parent_artifact_id forms a cycle")
        if art.get("total_bytes") is not None and art["total_bytes"] < 0:
            problems.append(f"model_artifact {aid}.total_bytes: must be >= 0")

    hashes_by_artifact = {}
    for f in doc["model_artifact_file"]:
        where = f"model_artifact_file {f['artifact_id']}:{f['path']}"
        if f["artifact_id"] not in artifacts:
            problems.append(f"{where}: unknown artifact_id")
        sha, src = f.get("sha256"), f.get("hash_source")
        if sha is not None and not SHA256.match(sha):
            problems.append(f"{where}: sha256 must be 64 lowercase hex characters")
        if (sha is None) != (src is None):
            problems.append(f"{where}: sha256 and hash_source must be given together")
        if f.get("size_bytes") is not None and f["size_bytes"] < 0:
            problems.append(f"{where}: size_bytes must be >= 0")
        if sha:
            hashes_by_artifact.setdefault(f["artifact_id"], set()).add(sha)
    for aid, art in artifacts.items():
        rev = art.get("repository_revision")
        if rev and rev.lower() in hashes_by_artifact.get(aid, set()):
            problems.append(f"model_artifact {aid}: repository_revision repeats a file sha256; "
                            "a revision is not a content hash")

    v1_ids = {}
    for off in doc["model_offering"]:
        oid = off["offering_link_id"]
        if off["release_id"] not in releases:
            problems.append(f"model_offering {oid}: unknown release_id {off['release_id']}")
        aid = off.get("artifact_id")
        if aid is not None:
            art = artifacts.get(aid)
            if art is None:
                problems.append(f"model_offering {oid}: unknown artifact_id {aid}")
            elif art["release_id"] != off["release_id"]:
                problems.append(f"model_offering {oid}: artifact {aid} belongs to another release")
        if off.get("api_selector") is None and off["selector_kind"] not in ("not_applicable", "unknown"):
            problems.append(f"model_offering {oid}: selector_kind {off['selector_kind']} needs api_selector")
        vid = off.get("v1_catalog_id")
        if vid is not None:
            if not V1_ID.match(vid):
                problems.append(f"model_offering {oid}: v1_catalog_id does not match the v1 id pattern")
            if vid in v1_ids:
                problems.append(f"model_offering {oid}: v1_catalog_id {vid} already used by {v1_ids[vid]}")
            v1_ids[vid] = oid
        unknown = sorted(set(off.get("spec_overrides") or {}) - set(V1_SPEC_COLUMNS) - {"provider_ref"})
        if unknown:
            problems.append(f"model_offering {oid}: spec_overrides has non-v1 keys {unknown}")

    for ef in doc["engine_format"]:
        if (ef["engine_ref"], ef["engine_version"]) not in lists:
            problems.append(f"engine_format {ef['engine_ref']}@{ef['engine_version']}: no engine_format_list row")

    for s in doc["artifact_engine_support"]:
        where = f"artifact_engine_support {s['artifact_id']}@{s['engine_ref']}:{s['engine_version']}:{s['backend']}"
        if s["artifact_id"] not in artifacts:
            problems.append(f"{where}: unknown artifact_id")
        if s["basis"] == "reproduced" and s["verification"] != "independently_reproduced":
            problems.append(f"{where}: basis reproduced needs verification independently_reproduced")
        if s["basis"] == "conflicting_sources" and s["support"] != "unknown":
            problems.append(f"{where}: conflicting sources resolve to unknown")
    return problems


def artifact_identity_state(doc: dict, artifact_id: str) -> str:
    art = _index(doc["model_artifact"], "artifact_id")[artifact_id]
    files = [f for f in doc["model_artifact_file"] if f["artifact_id"] == artifact_id]
    if files and all(f.get("sha256") for f in files):
        return "pinned_files"
    if art.get("repository_revision"):
        return "pinned_revision"
    return "locator_only"


def resolve_engine_support(doc: dict, artifact_id: str, engine_ref: str, engine_version: str,
                           backend: str = "unscoped") -> tuple[str, str]:
    """Return (support, basis) for an artifact on an engine release.

    A backend-scoped explicit statement wins for that backend; otherwise the
    backend-unscoped resolution of the SQL view artifact_engine_resolution applies.
    """
    art = _index(doc["model_artifact"], "artifact_id")[artifact_id]
    explicit = {(s["backend"]): s for s in doc["artifact_engine_support"]
                if s["artifact_id"] == artifact_id and s["engine_ref"] == engine_ref
                and s["engine_version"] == engine_version}
    for key in (backend, "unscoped"):
        if key in explicit:
            return explicit[key]["support"], "explicit_" + explicit[key]["basis"]
    lst = next((row for row in doc["engine_format_list"]
                if row["engine_ref"] == engine_ref and row["engine_version"] == engine_version), None)
    if lst is None:
        return "unknown", "engine_not_catalogued"
    listed = any(row["engine_ref"] == engine_ref and row["engine_version"] == engine_version
                 and row["format"] == art["format"] for row in doc["engine_format"])
    if not listed and lst["list_complete"]:
        return "unsupported", "complete_list_omission"
    return "unknown", "format_listed_only" if listed else "unmarked_list_omission"


def engine_rows_from_v1(item: dict, list_complete: bool, source_uri: str | None = None):
    """Project a v1 inference_engine CatalogItem into engine_format_list/engine_format rows."""
    if item.get("kind") != "inference_engine":
        raise ValueError("expected a v1 inference_engine item")
    head = {"engine_ref": item["id"], "engine_version": item["version"],
            "list_complete": list_complete, "source_uri": source_uri}
    formats = [{"engine_ref": item["id"], "engine_version": item["version"], "format": f}
               for f in item["spec"]["model_formats"]]
    return head, formats


def import_v1_model(doc: dict, item: dict, release_id: str | None = None) -> dict:
    """Backward mapping: add one frozen-v1 `model` CatalogItem to the document.

    A v1 model item binds a model to one serving/source provider, so it becomes
    one model_offering row (keyed by the v1 id) plus a model_release. When
    release_id names an existing release, differing spec values are stored as
    that offering's spec_overrides instead of overwriting the release.
    Family stays unresolved (NULL); a name is not evidence of membership.
    Returns {"release_id", "offering_link_id", "overrides"}.
    """
    if item.get("kind") != "model" or item.get("schema_version") != "1.0.0":
        raise ValueError("expected a v1.0.0 CatalogItem of kind model")
    spec = item["spec"]
    rid = release_id or f"{item['id']}.release"
    releases = _index(doc["model_release"], "release_id")
    v1_values = {col: copy.deepcopy(spec[key]) for key, col in V1_SPEC_COLUMNS.items() if key in spec}
    license_spdx = (item.get("license") or {}).get("spdx_id")
    overrides = {}
    if rid in releases:
        rel = releases[rid]
        for key, col in V1_SPEC_COLUMNS.items():
            if key in spec and rel.get(col) != spec[key]:
                overrides[key] = copy.deepcopy(spec[key])
        if rel["version"] != item["version"]:
            raise ValueError(f"release {rid} has version {rel['version']}, v1 item has {item['version']}")
    else:
        rel = {"release_id": rid, "family_id": None, "display_name": item["name"],
               "version": item["version"], "status": item["status"],
               "license_spdx": license_spdx, "description": None,
               "provenance": [], "updated_at": None}
        rel.update(v1_values)
        doc["model_release"].append({k: v for k, v in rel.items() if v is not None or k in ("provenance",)})
    carry = {k: copy.deepcopy(item[k]) for k in V1_CARRY_KEYS if k in item}
    if "description" in item:
        carry["description"] = item["description"]
    offering = {
        "offering_link_id": item["id"],
        "release_id": rid,
        "provider_ref": spec["provider_ref"],
        "display_name": item["name"],
        "selector_kind": "unknown",
        "access_mode": "unknown",
        "status": item["status"],
        "capability_basis": "offering_evidence",
        "spec_overrides": overrides,
        "origin": "v1_import",
        "v1_catalog_id": item["id"],
        "v1_carry": carry,
        "provenance": copy.deepcopy(item.get("provenance", [])),
        "updated_at": item.get("updated_at"),
    }
    doc["model_offering"].append(offering)
    return {"release_id": rid, "offering_link_id": item["id"], "overrides": overrides}


def _ordered_union(*lists):
    out = []
    for values in lists:
        for v in values or []:
            if v not in out:
                out.append(v)
    return out


def project_v1_model(doc: dict, offering_link_id: str) -> tuple[dict | None, list[str]]:
    """Forward projection of one offering to a frozen-v1 `model` CatalogItem.

    Never fabricates a required value: missing facts are reported as problems
    and no item is returned. Lossy by design (see README "Projection losses").
    """
    offerings = _index(doc["model_offering"], "offering_link_id")
    if offering_link_id not in offerings:
        return None, [f"unknown offering {offering_link_id}"]
    off = offerings[offering_link_id]
    rel = _index(doc["model_release"], "release_id")[off["release_id"]]
    problems = []
    if off["capability_basis"] != "offering_evidence":
        problems.append("release capabilities are not established for this offering "
                        f"(capability_basis {off['capability_basis']})")
    item_id = off.get("v1_catalog_id") or off["offering_link_id"]
    if not V1_ID.match(item_id):
        problems.append(f"id {item_id} does not match the v1 id pattern")

    artifacts = sorted((a for a in doc["model_artifact"] if a["release_id"] == rel["release_id"]),
                       key=lambda a: a["artifact_id"])
    if off.get("artifact_id"):
        artifacts = [a for a in artifacts if a["artifact_id"] == off["artifact_id"]]
    overrides = off.get("spec_overrides") or {}

    spec = {"provider_ref": overrides.get("provider_ref", off["provider_ref"])}
    for key, col in V1_SPEC_COLUMNS.items():
        value = overrides[key] if key in overrides else rel.get(col)
        if key == "model_formats" and key not in overrides:
            value = _ordered_union(rel.get(col), [a["format"] for a in artifacts]) or None
        if key == "supported_precisions" and key not in overrides:
            value = _ordered_union(rel.get(col), [a["v1_precision"] for a in artifacts if a.get("v1_precision")]) or None
        if value is not None:
            spec[key] = copy.deepcopy(value)
    for key in V1_SPEC_REQUIRED:
        if key not in spec:
            problems.append(f"spec.{key} is not established")
    spec = {k: spec[k] for k in V1_SPEC_ORDER if k in spec}

    status = off.get("status") or rel.get("status")
    if status is None:
        problems.append("status is not established")
    provenance = copy.deepcopy(off.get("provenance") or [])
    for entry in rel.get("provenance") or []:
        if entry not in provenance:
            provenance.append(copy.deepcopy(entry))
    if not provenance:
        problems.append("provenance is empty")
    updated_at = off.get("updated_at") or rel.get("updated_at")
    if updated_at is None:
        problems.append("updated_at is not established")
    if problems:
        return None, problems

    carry = off.get("v1_carry") or {}
    item = {"schema_version": "1.0.0", "id": item_id, "kind": "model", "tier": "T1",
            "name": off.get("display_name") or rel["display_name"], "version": rel["version"],
            "status": status, "billing_class": carry.get("billing_class", "unknown"), "spec": spec}
    description = carry.get("description", rel.get("description"))
    if description is not None:
        item["description"] = description
    if "tags" in carry:
        item["tags"] = copy.deepcopy(carry["tags"])
    item["provenance"] = provenance
    if "license" in carry:
        item["license"] = copy.deepcopy(carry["license"])
    elif rel.get("license_spdx"):
        item["license"] = {"spdx_id": rel["license_spdx"]}
    item["updated_at"] = updated_at
    if "extensions" in carry:
        item["extensions"] = copy.deepcopy(carry["extensions"])
    return item, []


def table_rows(doc: dict, table: str) -> list[dict]:
    """Rows for INSERT: every column present, JSON columns encoded as text."""
    out = []
    for row in doc.get(table, []):
        encoded = {}
        for name, (kind, _req, _allowed) in TABLES[table].items():
            value = row.get(name)
            if value is None and kind == "json_list" and name == "provenance":
                value = []
            if value is None and kind == "json_obj":
                value = {}
            if kind in ("json_list", "json_obj") and value is not None:
                value = json.dumps(value, sort_keys=True, ensure_ascii=False)
            encoded[name] = value
        out.append(encoded)
    return out


if __name__ == "__main__":  # pragma: no cover - convenience CLI
    import sys

    status = 0
    for arg in sys.argv[1:]:
        found = validate(load(arg))
        print(f"{arg}: {'ok' if not found else f'{len(found)} problem(s)'}")
        for p in found:
            print(f"  {p}")
        status |= bool(found)
    sys.exit(status)
