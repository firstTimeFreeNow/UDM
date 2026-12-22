#!/usr/bin/env python3
"""代表質問評価（ローカル知識ビュー版）。

候補の当たり: タイトル完全一致 > alias > 検索語彙展開 > 本文言及 の簡易スコアで
top_k に expected_titles のいずれかが入るか。
回答の正確さの代理指標: expected_titles の知識本文に expected_facts が根拠として
存在するか、forbidden（旧仕様・誤断定）が現行本文に残っていないか。
実環境の検索順位・LLM回答そのものは測らない（Actions測定が別途必要）。
"""
import json, re, sys
from pathlib import Path

import os
HERE = Path(__file__).resolve().parent
VIEWS = Path(os.environ.get("TALWIKI_KNOWLEDGE_DIR") or HERE.parent / "build" / "knowledge") / "views"
TYPES = ["character","content","item","monster","npc","place","quest","skill","system"]

def load():
    ents = []
    for t in TYPES:
        for p in sorted((VIEWS/t).glob("*.json")):
            if p.name in ("index.json","quests.json","archive.json"): continue
            try: d = json.loads(p.read_text(encoding="utf-8"))
            except Exception: continue
            e = d.get("entity") or {}
            if not e.get("name"): continue
            dd = {k:v for k,v in d.items() if k != "gaps"}
            body = json.dumps(dd, ensure_ascii=False)
            ents.append({"type":t,"name":e["name"],"aliases":e.get("aliases") or [],
                         "summary":e.get("summary") or "","body":body,
                         "freshness":e.get("freshness"),"reach":e.get("reach")})
    # recipe は HTML のみ
    for p in sorted((VIEWS/"recipe").glob("*.html")):
        if p.name=="index.html": continue
        ents.append({"type":"recipe","name":p.stem,"aliases":[],"summary":"",
                     "body":p.read_text(encoding="utf-8",errors="ignore"),
                     "freshness":None,"reach":None})
    vocab = {}
    vf = VIEWS/"search-vocabulary.json"
    if vf.exists():
        v = json.loads(vf.read_text(encoding="utf-8"))
        items = v.get("vocabulary") or v.get("items") or (v if isinstance(v,list) else [])
        for it in items:
            if isinstance(it,dict) and it.get("term"):
                vocab[it["term"]] = it.get("expansion") or it.get("expandsTo") or ""
    return ents, vocab

def terms(q, vocab):
    ts = [q]
    for term, exp in vocab.items():
        if term and term in q and exp:
            ts.append(exp)
            ts += re.findall(r"[ァ-ヶー]{2,}|[一-龥]{2,}|[A-Za-z]{2,}", exp)
    # 2文字以上の連続するカタカナ/漢字/英数字を語として拾う
    ts += re.findall(r"[ァ-ヶー]{2,}|[一-龥]{2,}|[A-Za-z]{2,}", q)
    return [t for t in dict.fromkeys(ts) if t]

def score(ent, q, ts):
    s = 0
    if ent["name"] in q: s += 100
    for t in ts:
        if len(t) >= 3 and t in ent["name"]: s += 40
    for a in ent["aliases"]:
        if a and a in q: s += 90
    for t in ts:
        if t == ent["name"]: s += 80
        elif t in ent["name"]: s += 30
        if t in ent["summary"]: s += 10
        elif t in ent["body"]: s += 2
    if ent["freshness"] == "現行": s += 3
    if ent["reach"] in ("主流層","最上位層"): s += 2
    return s

def main():
    data = json.loads((HERE.parent/"eval"/"questions.json").read_text(encoding="utf-8"))
    top_k = data.get("top_k", 8)
    ents, vocab = load()
    by_name = {}
    for e in ents: by_name.setdefault(e["name"], []).append(e)
    results, hit, fact_ok, fact_total, forb_hits = [], 0, 0, 0, []
    for q in data["questions"]:
        ts = terms(q["question"], vocab)
        ranked = sorted(ents, key=lambda e: -score(e, q["question"], ts))[:top_k]
        titles = [e["name"] for e in ranked]
        exp = q.get("expected_titles") or []
        ok = (not exp) or any(t in titles for t in exp)
        hit += ok
        # facts/forbidden は期待実体の本文で判定
        bodies = "\n".join(e["body"] for t in (q.get("fact_titles") or exp) for e in by_name.get(t, []))
        missing = [f for f in q.get("expected_facts") or [] if f not in bodies]
        fact_total += len(q.get("expected_facts") or [])
        fact_ok += len(q.get("expected_facts") or []) - len(missing)
        bad = [f for f in q.get("forbidden") or [] if f in bodies]
        if bad: forb_hits.append((q["id"], bad))
        results.append({"id":q["id"],"category":q["category"],"hit":ok,
                        "top":titles[:3],"missing_facts":missing,"forbidden_found":bad,
                        "expected_missing_entities":[t for t in exp if t not in by_name]})
    n = len(data["questions"])
    print(f"questions={n} candidate_hit={hit}/{n} facts={fact_ok}/{fact_total} forbidden_questions={len(forb_hits)}")
    for r in results:
        if not r["hit"] or r["missing_facts"] or r["forbidden_found"] or r["expected_missing_entities"]:
            print(r["id"], r["category"], "hit" if r["hit"] else "MISS",
                  "top=", r["top"], "missing_facts=", r["missing_facts"],
                  "forbidden=", r["forbidden_found"],
                  "no_entity=", r["expected_missing_entities"])
    out = HERE.parent/"build"/"eval-last-result.json"
    out.write_text(json.dumps({"candidate_hit":hit,"questions":n,
        "facts_ok":fact_ok,"facts_total":fact_total,"results":results},
        ensure_ascii=False, indent=1), encoding="utf-8")
    return 0 if hit==n and not forb_hits else 1

if __name__ == "__main__":
    sys.exit(main())
