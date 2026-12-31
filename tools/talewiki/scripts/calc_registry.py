"""Stage-one calculation registry: validate references and generated wording.

Standard-library schema/enum checks follow talewiki_snapshot.FILES. This
registry is neither an entity collection nor executable calculation rules.
"""
import html
import json
from pathlib import Path
import sys
import unicodedata

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent
REPO = TOOL.parents[1]
sys.path.insert(0, str(HERE / "stages"))
sys.path.insert(0, str(TOOL))
from talewiki_snapshot import VOCABULARY_CONFIDENCE

# Required fields and their JSON types (None means explicitly unconfirmed).
REGISTRY_FIELDS = {
    "stable_key": str, "kind": str, "label": str, "status": str,
    "entity_ref": (str, type(None)), "kr_name": (str, type(None)),
    "jp_name": (str, type(None)), "forbidden_names": list,
    "vocabulary_refs": list, "source": list,
    "confidence": (str, type(None)), "simulator_id": (str, type(None)),
    "calc_rule_ids": list, "formula_refs": list, "note": str,
}
KINDS = ("calculator", "simulator", "term")
STATUSES = ("pending", "deferred", "excluded")
# Only product text: do not scan the registry/README containing prohibitions.
PRODUCT_PATHS = (
    "apps/web/app/talewiki", "apps/web/components/talewiki",
    "apps/web/lib/talewiki", "apps/bff/internal/application/talewiki",
)


def read_registry(data_dir):
    path = Path(data_dir) / "calc/registry/entries.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    entries = data.get("entries")
    if not isinstance(entries, list) or not entries:
        raise ValueError("calc registry: entries must be a nonempty list")
    rule_path = Path(data_dir) / "calc/rules/entries.json"
    rules = json.loads(rule_path.read_text(encoding="utf-8")).get("rules", [])
    if not isinstance(rules, list) or any(not isinstance(r, dict) or not isinstance(r.get("id"), str) for r in rules):
        raise ValueError("calc registry: invalid rules catalog")
    rule_keys = {r["id"]: r.get("registry_key") for r in rules}
    seen = set()
    for row in entries:
        if not isinstance(row, dict) or set(row) != set(REGISTRY_FIELDS):
            raise ValueError("calc registry: unexpected or missing fields")
        key = row["stable_key"]
        for field, expected in REGISTRY_FIELDS.items():
            value = row[field]
            if not isinstance(value, expected) or isinstance(value, str) and not value.strip():
                raise ValueError(f"calc registry {key}: invalid {field}")
        if key in seen or ":" not in key or any(c.isspace() for c in key):
            raise ValueError(f"calc registry: duplicate or invalid stable_key {key}")
        seen.add(key)
        if row["kind"] not in KINDS or row["status"] not in STATUSES:
            raise ValueError(f"calc registry {key}: invalid kind/status")
        if row["confidence"] not in (*VOCABULARY_CONFIDENCE, None):
            raise ValueError(f"calc registry {key}: invalid confidence")
        if bool(row["jp_name"]) != bool(row["confidence"]):
            raise ValueError(f"calc registry {key}: unconfirmed jp_name/confidence")
        for field in ("forbidden_names", "vocabulary_refs", "formula_refs", "calc_rule_ids"):
            values = row[field]
            if any(not isinstance(v, str) or not v.strip() for v in values) \
                    or len(values) != len(set(values)):
                raise ValueError(f"calc registry {key}: invalid {field}")
        if any(rule_keys.get(ref) != key for ref in row["calc_rule_ids"]):
            raise ValueError(f"calc registry {key}: unresolved calc_rule_ids")
        if not row["source"] or any(
                not isinstance(s, dict) or set(s) != {"type", "ref"}
                or s["type"] not in ("external", "talewiki", "existing")
                or not isinstance(s["ref"], str) or not s["ref"].strip()
                for s in row["source"]):
            raise ValueError(f"calc registry {key}: invalid source")
        if row["jp_name"] and any(v in row["jp_name"] for v in row["forbidden_names"]):
            raise ValueError(f"calc registry {key}: forbidden jp_name")
    for kind in KINDS:
        if not any(row["kind"] == kind for row in entries):
            raise ValueError(f"calc registry: zero {kind} registrations")
    simulators = [r["simulator_id"] for r in entries if r["kind"] == "simulator"]
    if None in simulators or len(simulators) != len(set(simulators)):
        raise ValueError("calc registry: missing/duplicate simulator ID")
    for row in entries:
        if row["simulator_id"] and row["simulator_id"] not in simulators:
            raise ValueError(f"calc registry {row['stable_key']}: unknown simulator")
    return entries


def validate_registry(data_dir, knowledge_dir):
    """Use exactly the same stable keys as snapshot generation (including routes)."""
    from snapshot_from_entities import assign_stable_keys, load_input
    entries = read_registry(data_dir)
    docs, _, _, _, _ = load_input(Path(knowledge_dir) / "views")
    assign_stable_keys(docs, {"slug_collisions": []})
    keys = {d.stable_key for d in docs}
    vocabulary = json.loads((Path(data_dir) / "vocabulary/search-vocabulary.json")
                            .read_text(encoding="utf-8"))
    terms = {r["term"] for r in vocabulary["vocabulary"]}
    formulas = json.loads((Path(data_dir) / "supplements/formulas/formulas.json")
                          .read_text(encoding="utf-8"))
    formula_ids = {r["id"] for r in formulas["formulas"]}
    for row in entries:
        key = row["stable_key"]
        if row["entity_ref"] and row["entity_ref"] not in keys:
            raise ValueError(f"calc registry {key}: unresolved entity_ref {row['entity_ref']}")
        # vocabulary_refs are chat candidate words. Abbreviations resolve
        # in the search vocabulary; general words (エタ, 経験値, ...) are
        # not abbreviation entries and must not be forced into it, so they
        # are admitted only when the note documents them as candidate
        # words for this entry's context.
        if any(ref not in terms and not ("候補語彙" in row["note"]
               and f"「{ref}」" in row["note"])
               for ref in row["vocabulary_refs"]):
            raise ValueError(f"calc registry {key}: unresolved vocabulary_refs")
        if set(row["formula_refs"]) - formula_ids:
            raise ValueError(f"calc registry {key}: unresolved formula_refs")
        for source in row["source"]:
            if source["type"] == "talewiki" and source["ref"] not in keys:
                raise ValueError(f"calc registry {key}: unresolved source entity")
            if source["type"] == "existing":
                path = (Path(data_dir) / source["ref"]).resolve()
                if not path.is_relative_to(Path(data_dir).resolve()) or not path.is_file():
                    raise ValueError(f"calc registry {key}: unresolved source file")
    return {"registrations": len(entries),
            "by_kind": {kind: sum(r["kind"] == kind for r in entries) for kind in KINDS},
            "entity_refs_matched": sum(bool(r["entity_ref"]) for r in entries),
            "vocabulary_refs_matched": sum(len(r["vocabulary_refs"]) for r in entries),
            "unconfirmed_names": sum(r["jp_name"] is None for r in entries)}


def forbidden_occurrences(entries, paths):
    """Inspect decoded JSON and HTML entities too, so escapes cannot hide a label."""
    names = {v for row in entries for v in row["forbidden_names"]}
    found = []
    for path in sorted(set(paths)):
        text = path.read_text(encoding="utf-8")
        if path.suffix in (".json", ".jsonl"):
            values = ([json.loads(line) for line in text.splitlines() if line.strip()]
                      if path.suffix == ".jsonl" else json.loads(text))
            text = json.dumps(values, ensure_ascii=False)
        text = unicodedata.normalize("NFKC", html.unescape(text))
        for name in sorted(names):
            if unicodedata.normalize("NFKC", name) in text:
                found.append({"path": str(path), "name": name})
    return found


def verify_registry(data_dir, knowledge_dir, repo=REPO):
    counts = validate_registry(data_dir, knowledge_dir)
    entries = read_registry(data_dir)
    paths = [p for p in Path(knowledge_dir).rglob("*")
             if p.suffix in (".json", ".html")]
    for rel in PRODUCT_PATHS:
        paths.extend(p for p in (Path(repo) / rel).rglob("*")
                     if p.suffix in (".ts", ".tsx", ".go", ".json", ".html"))
    paths.append(Path(data_dir) / "calc/rules/entries.json")
    occurrences = forbidden_occurrences(entries, paths)
    return {**counts, "forbidden_occurrences": occurrences,
            "ok": not occurrences}
