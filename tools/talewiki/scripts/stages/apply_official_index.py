#!/usr/bin/env python3
"""公式告知索引 (official-notice-index.json) を全実体へ照合反映する (冪等)。

- 確認根拠として採用する basis: body / discovered-excerpt / title(URL付き) /
  alias / existing-source。research-line (調査記録でURLと同行に言及) と
  URLなしタイトル一致は候補として索引に残すだけで confirmed にしない。
- 同名実体 (ambiguousName) は、包含一致のみの場合と、他種別と同名の
  quest / characterと同名の npc を confirmed にしない (候補として残す)。
- 公式出典は entity.sources へ最大3件まで追加する (既存URLは重複追加しない)。
- 過去の実行で調査記録の節見出しをタイトルと誤認して付けた出典
  (ラベルが「公式 <番号>. …」形式) は除去する。見出しは公式タイトルではなく、
  そのURLが当該実体に言及する根拠にならないため。
- 矛盾修正: 2026-11-18キャラクターバランス調整対象11キャラの
  「性能一覧表は2026/1/28時点」gap を、調整があった事実を明記する文へ差し替える。
  数値そのものは公式本文の全件転記が済むまで変更しない。
"""
import collections
import json
import re
from pathlib import Path

import os
_KNOWLEDGE_DIR = Path(os.environ.get("TALWIKI_KNOWLEDGE_DIR")
                      or Path(__file__).resolve().parents[2] / "build" / "knowledge")
_DATA_DIR = Path(os.environ.get("TALWIKI_DATA_DIR")
                 or Path(__file__).resolve().parents[2] / "data")
HERE = _KNOWLEDGE_DIR
VIEWS = HERE / "views"
CONFIRMABLE = {"body", "discovered-excerpt", "title", "alias", "existing-source"}
RANK = {"body": 0, "discovered-excerpt": 1, "title": 2, "alias": 3,
        "existing-source": 4, "research-line": 5}
BALANCE_CHARS = ["ランジエ", "ロアミニ", "マキシミン", "ミラ", "イスピン",
                 "シベリン", "ジョシュア", "ノクターン", "イサック",
                 "クロエ", "ティチエル"]
OLD_GAP = "性能一覧表は2026/1/28時点の数値で、以後のバランス調整は個別確認が必要"
NEW_GAP = ("性能一覧表は2026/1/28時点の数値。2026-11-18アップデートで"
           "キャラクターバランス調整の対象となったため、調整後の数値への"
           "差し替えが済むまで旧値として扱う")


def norm_url(u):
    return (u or "").replace(":443", "").replace("https://", "http://")


# 調査記録の節見出し (例: 「9. バフ濃縮液（取引可否）○」) を公式タイトルと
# 誤認して生成された出典ラベル。公式告知の実タイトルがこの形式になることはない。
BOGUS_LABEL_RE = re.compile(r"^公式 \d{1,2}\. ")


def main():
    index = json.loads((_DATA_DIR / "official" / "official-notice-index.json").read_text(
        encoding="utf-8"))
    version = index["indexVersion"]
    checked = index["checkedAt"]

    # 実体 -> 告知候補
    cand = collections.defaultdict(list)
    for n in index["notices"]:
        for m in n["matchedEntities"]:
            cand[(m["id"], m["name"], m["type"])].append((n, m))

    # 同名グループの種別集合
    name_types = collections.defaultdict(set)
    files = []
    for f in sorted(VIEWS.glob("*/*.json")):
        if f.name in ("index.json", "quests.json", "archive.json",
                      "recipes.json"):
            continue
        d = json.loads(f.read_text(encoding="utf-8"))
        e = d.get("entity")
        if isinstance(e, dict) and e.get("name"):
            files.append((f, d))
            name_types[e["name"]].add(e.get("type"))

    stats = collections.Counter()
    for f, d in files:
        e = d["entity"]
        key = (e.get("id"), e["name"], e.get("type"))
        before = json.dumps(d, ensure_ascii=False, sort_keys=True)
        prev_status = (e.get("officialCheck") or {}).get("status")

        confirmable, candidates = [], []
        for n, m in cand.get(key, []):
            # research-line 告知は節見出しタイトルであり、existing-source
            # マッチが付いていても confirmed 根拠にしない (見出しラベルの
            # 出典再追加と誤出典除去の振動を防ぐ)。
            if (not n.get("url") or m["basis"] not in CONFIRMABLE
                    or n.get("basis") == "research-line"):
                candidates.append((n, m))
                continue
            if m["ambiguousName"]:
                types = name_types[e["name"]]
                exact = m["matched"] == e["name"].replace("†", "").replace(
                    "‡", "")
                if not exact:
                    candidates.append((n, m))
                    stats["skippedAmbiguousContainment"] += 1
                    continue
                if e.get("type") == "quest" and len(types) > 1:
                    candidates.append((n, m))
                    stats["skippedAmbiguousQuest"] += 1
                    continue
                if e.get("type") == "npc" and "character" in types:
                    candidates.append((n, m))
                    stats["skippedAmbiguousNpc"] += 1
                    continue
            confirmable.append((n, m))
        if any(m["basis"] != "existing-source" for _, m in confirmable):
            confirmable = [(n, m) for n, m in confirmable
                           if m["basis"] != "existing-source"]
        confirmable.sort(key=lambda nm: (RANK[nm[1]["basis"]],
                                         nm[0].get("date") or ""))
        confirmable = confirmable[::-1]  # 同basis内は新しい日付を先に
        confirmable.sort(key=lambda nm: RANK[nm[1]["basis"]])

        sources = e.setdefault("sources", [])
        kept = []
        for s in sources:
            if isinstance(s, dict) and BOGUS_LABEL_RE.match(s.get("name") or ""):
                stats["bogusSourcesRemoved"] += 1
                continue
            if isinstance(s, dict) and (s.get("name") or "").startswith(
                    "公式 公式 "):
                s = {**s, "name": s["name"][len("公式 "):]}
                stats["sourceLabelsFixed"] += 1
            kept.append(s)
        if len(kept) != len(sources) or kept != sources:
            e["sources"] = sources = kept
        have = {norm_url(s.get("url")) for s in sources
                if isinstance(s, dict)}
        added = 0
        for n, m in confirmable[:3]:
            if norm_url(n["url"]) in have:
                continue
            label = n["title"] if n["title"].startswith("公式") \
                else f"公式 {n['title']}"
            if n.get("date") and n["date"] not in label:
                label += f"（{n['date']}）"
            sources.append({"name": label, "url": n["url"]})
            have.add(norm_url(n["url"]))
            added += 1
        stats["sourcesAdded"] += added

        has_official = any(
            isinstance(s, dict) and (s.get("type") == "official"
                                     or "nexon.co.jp" in (s.get("url") or ""))
            for s in sources)
        if confirmable or has_official:
            bases = sorted({m["basis"] for _, m in confirmable},
                           key=lambda b: RANK[b])
            note = ("公式告知索引で照合済み。根拠: "
                    + (", ".join(bases) if bases else "existing-source")
                    + f"（告知{len(confirmable)}件）。")
            if candidates:
                note += f"未確定候補{len(candidates)}件は索引に記録。"
            e["officialCheck"] = {"status": "confirmed",
                                  "indexVersion": version,
                                  "checkedAt": checked, "note": note}
            stats["confirmed"] += 1
            if prev_status != "confirmed":
                stats["newlyConfirmed"] += 1
        else:
            note = "公式告知索引で公式出典は付かなかった。Tale Wiki基準。"
            if candidates:
                note += (f"未確定候補{len(candidates)}件"
                         "（調査記録同行言及・URLなしタイトル一致・同名曖昧）"
                         "は索引に記録。")
                stats["candidateOnly"] += 1
            e["officialCheck"] = {"status": "talewiki-basis",
                                  "indexVersion": version,
                                  "checkedAt": checked, "note": note}
            stats["talewikiBasis"] += 1

        if e.get("type") == "character" and e["name"] in BALANCE_CHARS:
            gaps = d.get("gaps") or []
            if OLD_GAP in gaps:
                d["gaps"] = [NEW_GAP if g == OLD_GAP else g for g in gaps]
                stats["balanceGapFixed"] += 1

        after = json.dumps(d, ensure_ascii=False, sort_keys=True)
        if after != before:
            f.write_text(json.dumps(d, ensure_ascii=False, indent=1),
                         encoding="utf-8")
            stats["changedFiles"] += 1
    stats["entities"] = len(files)
    print(json.dumps(dict(stats), ensure_ascii=False))


if __name__ == "__main__":
    main()
