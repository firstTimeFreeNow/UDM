"""Migration regression checks, without database writes or LLM/API calls.

The representative-question score is the existing local lexical proxy, not
the Neon ranking or the model's answer. Existing failures remain visible.
"""
from __future__ import annotations

import argparse
import collections
import importlib.util
import json
from pathlib import Path

from talewiki_snapshot import load_snapshot, validate_snapshot

TOOL = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("knowledge_evaluation", TOOL / "scripts/eval.py")
evaluation = importlib.util.module_from_spec(spec)
spec.loader.exec_module(evaluation)


def question_results(records, questions):
    bodies = {row["entity_key"]: json.dumps(row["document"], ensure_ascii=False)
              for row in records["views.jsonl"]}
    aliases = collections.defaultdict(list)
    for alias in records["aliases.jsonl"]:
        aliases[alias["entity_key"]].append(alias["alias"])
    vocabulary = {row["term"]: row["expansion"] for row in records["vocabulary.jsonl"]}
    entities = [{"name": row["name"], "summary": row["summary"],
                 "body": bodies.get(row["stable_key"], ""),
                 "aliases": aliases[row["stable_key"]],
                 "freshness": {"current": "現行", "near_current": "準現行"}.get(row["freshness"], row["freshness"]),
                 "reach": {"mainstream": "主流層", "top": "最上位層"}.get(row["reach"], row["reach"])}
                for row in records["entities.jsonl"] if row["visibility"] == "public"]
    by_name = collections.defaultdict(list)
    for entity in entities:
        by_name[entity["name"]].append(entity)
    results = []
    for question in questions["questions"]:
        terms = evaluation.terms(question["question"], vocabulary)
        top = sorted(entities, key=lambda entity: (
            -evaluation.score(entity, question["question"], terms), entity["name"]))[:questions.get("top_k", 8)]
        titles = [entity["name"] for entity in top]
        expected = question.get("expected_titles") or []
        body = "\n".join(entity["body"] for title in question.get("fact_titles") or expected
                         for entity in by_name.get(title, []))
        results.append({"id": question["id"], "hit": not expected or any(t in titles for t in expected),
                        "missing": [v for v in question.get("expected_facts") or [] if v not in body],
                        "forbidden": [v for v in question.get("forbidden") or [] if v in body],
                        "top": titles[:3]})
    return results


def compare(before, after, questions):
    for directory in (before, after):
        report = validate_snapshot(directory)
        if not report["ok"]:
            raise ValueError(f"invalid snapshot {directory}: {report['errors'][:3]}")
    _, old = load_snapshot(before)
    _, new = load_snapshot(after)
    return compare_records(old, new, questions)


def compare_records(old, new, questions):
    old_entities = {row["stable_key"]: row for row in old["entities.jsonl"]}
    new_entities = {row["stable_key"]: row for row in new["entities.jsonl"]}
    old_keys, new_keys = set(old_entities), set(new_entities)
    urls = lambda records: {row["url"] for row in records["sources.jsonl"] if row.get("url")}
    edges = lambda records: {(row["from_key"], row["to_key"]) for row in records["relations.jsonl"]}
    old_questions, new_questions = question_results(old, questions), question_results(new, questions)
    regressions = []
    for a, b in zip(old_questions, new_questions):
        missing = sorted(set(b["missing"]) - set(a["missing"]))
        forbidden = sorted(set(b["forbidden"]) - set(a["forbidden"]))
        if (a["hit"] and not b["hit"]) or missing or forbidden:
            regressions.append({"id": b["id"], "lost_candidate_hit": a["hit"] and not b["hit"],
                                "new_missing_facts": missing, "new_forbidden": forbidden})
    changed = [key for key in sorted(old_keys & new_keys)
               if any(old_entities[key][field] != new_entities[key][field]
                      for field in ("name", "visibility", "slug", "type"))]
    report = {"measurement": "local lexical proxy; Neon and Gemini are not exercised",
              "entities_before": len(old_keys), "entities_after": len(new_keys),
              "missing_entities": sorted(old_keys - new_keys),
              "extra_entities": sorted(new_keys - old_keys), "changed_identity_or_visibility": changed,
              "source_urls_lost": sorted(urls(old) - urls(new)),
              "relationship_pairs_lost": sorted(edges(old) - edges(new)),
              "questions": len(old_questions),
              "candidate_hits_before": sum(q["hit"] for q in old_questions),
              "candidate_hits_after": sum(q["hit"] for q in new_questions),
              "question_regressions": regressions,
              "before": old_questions, "after": new_questions}
    report["ok"] = not any(report[key] for key in (
        "missing_entities", "extra_entities", "changed_identity_or_visibility", "source_urls_lost",
        "relationship_pairs_lost", "question_regressions"))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--questions", type=Path, default=TOOL / "eval/questions.json")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = compare(args.before, args.after, json.loads(args.questions.read_text(encoding="utf-8")))
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in report.items() if key not in ("before", "after")}, ensure_ascii=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
