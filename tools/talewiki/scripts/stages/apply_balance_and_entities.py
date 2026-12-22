#!/usr/bin/env python3
"""2026-11-18バランス調整転記＋未実体化3件＋recipe/quest officialCheck（冪等）。

正データは balance-entities-officialcheck-data.json。
- 対象11キャラ: 公式2026-11-18告知本文の数値を character ビューへ反映する。
  性能一覧表の行（ランジエ／ロアミニの威力、マキシミン／ミラの段数）は
  旧値が公式の変更前と一致する場合のみ差し替え、総攻撃力も再計算値へ替える。
  既に新値の場合は何もしない。旧値でも新値でもない場合は上書きせず
  gap として記録する（推測で埋めない）。
- 未実体化3件（ネニャフル記念コイン／継承の結晶体／
  おすすめインファーナル選択ボックス）を item ビューとして作成・更新する。
  継承の結晶体は（武器、盾）／（防具）2種の集約実体として作り、
  relations と HTML リンクで個別実体へつなぐ（リンク先の実在を確認する）。
- recipe（views/recipe/recipes.json）・quest（views/quest/quests.json）の
  全件へ officialCheck を付ける。公式告知本文で当該レシピ／クエスト自体が
  言及されているものだけ confirmed（正データに根拠を明記）、
  出力アイテム名の言及のみ・言及なしは talewiki-basis とする。
  既存実体の officialCheck 形式（status/indexVersion/checkedAt/note）に合わせる。

生成フローへの組み込み前提: apply_official_index の後（officialCheck を
上書きしないため本スクリプトは recipe/quest と新規3件にのみ付ける）、
polish_views の前が想定位置。単体実行でも反映される。
プッシュはしない。build_single_file_viewer.py は編集・実行しない。
"""
import collections
import html as html_mod
import json
import re
from pathlib import Path

import apply_accuracy_audit as acc

import os
_KNOWLEDGE_DIR = Path(os.environ.get("TALWIKI_KNOWLEDGE_DIR")
                      or Path(__file__).resolve().parents[2] / "build" / "knowledge")
_DATA_DIR = Path(os.environ.get("TALWIKI_DATA_DIR")
                 or Path(__file__).resolve().parents[2] / "data")
HERE = _KNOWLEDGE_DIR
VIEWS = HERE / "views"
DATA = json.loads((_DATA_DIR / "context" / "balance-entities-officialcheck-data.json")
                  .read_text(encoding="utf-8"))
BALANCE_HEADING = "2026-11-18バランス調整"
OLD_GAP_MARK = "調整後の数値への差し替えが済むまで旧値として扱う"
OLD_GAP_MARK2 = "性能一覧表は2026/1/28時点の数値で、以後のバランス調整は個別確認が必要"
NEW_GAP = ("性能一覧表は2026/1/28時点を基礎とし、2026-11-18キャラクター"
           "バランス調整分は公式告知の数値へ差し替え済み。"
           "それ以外の以後のバランス調整は個別確認が必要")
OLD_SUMMARY = "性能一覧表（2026/1/28アップデート後の数値）"
NEW_SUMMARY = "性能一覧表（2026/1/28時点を基礎に2026-11-18バランス調整を反映）"


def render_html(entity, sections, links):
    body = ""
    for heading, blocks in sections.items():
        body += f'<div class="card"><h2>{html_mod.escape(heading)}</h2>'
        for b in blocks:
            if b.get("sub"):
                body += f"<h3>{html_mod.escape(b['sub'])}</h3>"
            if b.get("text"):
                body += f"<p>{html_mod.escape(b['text'])}</p>"
            if b.get("table"):
                rows = ""
                for i, r in enumerate(b["table"]):
                    tag = "th" if i == 0 else "td"
                    rows += "<tr>" + "".join(
                        f"<{tag}>{html_mod.escape(str(c))}</{tag}>"
                        for c in r) + "</tr>"
                body += f"<table>{rows}</table>"
        body += "</div>"
    if links:
        items = "".join(
            f'<li><a href="{html_mod.escape(l["file"])}">'
            f'{html_mod.escape(l["label"])}</a></li>' for l in links)
        body += f'<div class="card"><h2>関連</h2><ul>{items}</ul></div>'
    src = ""
    for s in entity.get("sources") or []:
        if s.get("url"):
            src += (f'<li><a href="{html_mod.escape(s["url"])}">'
                    f'{html_mod.escape(s["name"])}</a></li>')
        else:
            src += f"<li>{html_mod.escape(s['name'])}</li>"
    if src:
        body += f'<div class="card"><h2>出典</h2><ul>{src}</ul></div>'
    return ('<!DOCTYPE html>\n<html lang="ja"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f"<title>{html_mod.escape(entity['name'])}</title></head><body>"
            f"<div class=\"wrap\"><h1>{html_mod.escape(entity['name'])}</h1>"
            f"<p>{html_mod.escape(entity.get('summary') or '')}</p>{body}"
            "</div></body></html>\n")


def patch_card(hp, heading, texts, table=None):
    """HTMLへバランス調整カードを冪等に差し込む（既存カードは置換）。"""
    if not hp.exists():
        return False
    text = hp.read_text(encoding="utf-8", errors="ignore")
    before = text
    text = re.sub(r"<!-- balance-2026-11-18:start:" + re.escape(heading) +
                  r" -->.*?<!-- balance-2026-11-18:end:" + re.escape(heading)
                  + r" -->", "", text, flags=re.S)
    body = "".join(f"<p>{html_mod.escape(t)}</p>" for t in texts)
    if table:
        rows = ""
        for i, r in enumerate(table["rows"]):
            tag = "th" if i == 0 else "td"
            rows += "<tr>" + "".join(
                f"<{tag}>{html_mod.escape(str(c))}</{tag}>" for c in r) + "</tr>"
        body += (f"<h3>{html_mod.escape(table['sub'])}</h3>"
                 f"<table>{rows}</table>")
    card = (f"<!-- balance-2026-11-18:start:{heading} -->"
            f'<div class="card"><h2>{html_mod.escape(heading)}</h2>{body}</div>'
            f"<!-- balance-2026-11-18:end:{heading} -->")
    anchor = "<!-- cross-links:start -->"
    if anchor in text:
        text = text.replace(anchor, card + anchor, 1)
    elif "</div></body>" in text:
        text = text.replace("</div></body>", card + "</div></body>", 1)
    else:
        text += card
    if text != before:
        hp.write_text(text, encoding="utf-8")
        return True
    return False


def main():
    ents = acc.load()
    by = {}
    for item in ents:
        e = item[2]["entity"]
        by.setdefault((e.get("type"), e["name"]), []).append(item)
    changed = 0
    stats = collections.Counter()

    def get(typ, name):
        hits = by.get((typ, name)) or []
        return hits[0] if hits else None

    def update(item, fn):
        nonlocal changed
        before = json.dumps(item[2], ensure_ascii=False, sort_keys=True)
        fn(item[2])
        if json.dumps(item[2], ensure_ascii=False, sort_keys=True) != before:
            item[0].write_text(
                json.dumps(item[2], ensure_ascii=False, indent=1),
                encoding="utf-8")
            changed += 1
            return True
        return False

    # ============ 1. キャラクターバランス調整（11キャラ） ============
    for name, spec in DATA["characters"].items():
        item = get("character", name)
        if item is None:
            stats["balance-missing"] += 1
            continue
        html_replacements = [(OLD_SUMMARY, NEW_SUMMARY)]

        def fn(d, spec=spec, html_replacements=html_replacements):
            e = d["entity"]
            acc.add_source(e, DATA["balanceSource"])
            if e.get("summary"):
                e["summary"] = e["summary"].replace(OLD_SUMMARY, NEW_SUMMARY)
            blocks = [{"sub": "", "text": t} for t in spec["texts"]]
            if spec.get("table"):
                blocks.append({"sub": spec["table"]["sub"],
                               "table": spec["table"]["rows"]})
            d.setdefault("sections", {})[BALANCE_HEADING] = blocks
            # 性能一覧表の行差し替え（旧値一致時のみ）
            for upd in spec.get("rowUpdates") or []:
                found = False
                for sec_blocks in (d.get("sections") or {}).values():
                    for b in sec_blocks or []:
                        for row in b.get("table") or []:
                            if row and row[0] == upd["skill"] \
                                    and len(row) >= 9:
                                found = True
                                if row[6] == upd["oldAttack"]:
                                    row[6] = upd["newAttack"]
                                    if row[8] == upd["oldTotal"]:
                                        row[8] = upd["newTotal"]
                                    html_replacements.append(
                                        (upd["oldAttack"], upd["newAttack"]))
                                    html_replacements.append(
                                        (upd["oldTotal"], upd["newTotal"]))
                                    stats["balance-row-updated"] += 1
                                elif row[6] == upd["newAttack"]:
                                    stats["balance-row-already"] += 1
                                else:
                                    acc.add_gap(
                                        d, f"性能一覧表「{upd['skill']}」の行が"
                                        f"公式変更前（{upd['oldAttack']}）とも"
                                        f"変更後（{upd['newAttack']}）とも一致"
                                        f"しない（現在{row[6]}）ため差し替えて"
                                        "いない。個別確認が必要（2026-12-22）")
                                    stats["balance-row-mismatch"] += 1
                if not found:
                    acc.add_gap(d, f"性能一覧表に「{upd['skill']}」の行が無く、"
                                   "2026-11-18調整後の数値を表へ反映できて"
                                   "いない。本文の調整内容が正（2026-12-22）")
                    stats["balance-row-notfound"] += 1
            gaps = [g for g in (d.get("gaps") or [])
                    if OLD_GAP_MARK not in g and OLD_GAP_MARK2 not in g]
            d["gaps"] = gaps
            acc.add_gap(d, NEW_GAP)
            for g in spec.get("gaps") or []:
                acc.add_gap(d, g)

        if update(item, fn):
            stats["balance-changed"] += 1
        # HTML側: summary文言と表の旧値を差し替え、調整カードを差し込む
        hp = item[1]
        if hp.exists():
            ht = hp.read_text(encoding="utf-8", errors="ignore")
            orig = ht
            for old, new in html_replacements:
                ht = ht.replace(old, new)
            if ht != orig:
                hp.write_text(ht, encoding="utf-8")
                changed += 1
                stats["balance-html-table"] += 1
        if patch_card(hp, BALANCE_HEADING, spec["texts"], spec.get("table")):
            changed += 1
            stats["balance-html-card"] += 1
        stats["balance-characters"] += 1

    # ============ 2. 未実体化3件の実体化 ============
    for spec in DATA["newEntities"]:
        entity = spec["entity"]
        links = []
        for link in spec.get("links") or []:
            if (VIEWS / entity["type"] / link["file"]).exists():
                links.append(link)
            else:
                stats["entity-link-missing"] += 1
        item = get(entity["type"], entity["name"])
        if item is None:
            jf = VIEWS / entity["type"] / f"{spec['slug']}.json"
            hf = VIEWS / entity["type"] / f"{spec['slug']}.html"
            d = {"entity": entity, "sections": spec["sections"],
                 "acquisition": spec.get("acquisition") or [],
                 "relations": spec.get("relations") or [],
                 "gaps": spec.get("gaps") or []}
            jf.write_text(json.dumps(d, ensure_ascii=False, indent=1),
                          encoding="utf-8")
            hf.write_text(render_html(entity, spec["sections"], links),
                          encoding="utf-8")
            item = [jf, hf, d]
            ents.append(item)
            by.setdefault((entity["type"], entity["name"]), []).append(item)
            changed += 2
            stats["entity-created"] += 1
        else:
            def fn(d, spec=spec, entity=entity):
                d["entity"].update(entity)
                d["sections"] = spec["sections"]
                d["acquisition"] = spec.get("acquisition") or []
                d["relations"] = spec.get("relations") or []
                for g in spec.get("gaps") or []:
                    acc.add_gap(d, g)
            if update(item, fn):
                item[1].write_text(
                    render_html(entity, spec["sections"], links),
                    encoding="utf-8")
                changed += 1
                stats["entity-updated"] += 1
            else:
                # JSON無変更でもHTMLが無い・古い場合は作り直す（冪等判定付き）
                rendered = render_html(entity, spec["sections"], links)
                if not item[1].exists() or item[1].read_text(
                        encoding="utf-8", errors="ignore") != rendered:
                    # 既存HTMLが生成フロー側で作り直された形の場合は上書き
                    # しない（単体実行時の欠落補完のみ）
                    if not item[1].exists():
                        item[1].write_text(rendered, encoding="utf-8")
                        changed += 1
                        stats["entity-html-created"] += 1
        stats["entity-total"] += 1

    # ============ 3. recipe / quest officialCheck 拡張 ============
    index_version = DATA["version"]
    checked_at = DATA["checkedAt"]
    idx_path = _DATA_DIR / "official" / "official-notice-index.json"
    if idx_path.exists():
        try:
            idx = json.loads(idx_path.read_text(encoding="utf-8"))
            index_version = idx.get("indexVersion") or index_version
            checked_at = idx.get("checkedAt") or checked_at
        except Exception:
            pass

    def apply_official_check(path, key, curated, key_field, label):
        nonlocal changed
        data = json.loads(path.read_text(encoding="utf-8"))
        before = json.dumps(data, ensure_ascii=False, sort_keys=True)
        for entry in data.get(key) or []:
            hit = curated.get(entry.get(key_field))
            if hit:
                check = {"status": "confirmed",
                         "indexVersion": index_version,
                         "checkedAt": checked_at,
                         "note": "公式告知索引で照合済み。根拠: body（告知1件）。"
                                 + hit["note"]}
                sources = entry.setdefault("sources", [])
                src = {"name": hit["name"], "type": hit["type"],
                       "url": hit["url"]}
                if not any(isinstance(s, dict)
                           and s.get("url") == src["url"] for s in sources):
                    sources.append(src)
                stats[f"{label}-confirmed"] += 1
            else:
                check = {"status": "talewiki-basis",
                         "indexVersion": index_version,
                         "checkedAt": checked_at,
                         "note": "公式告知索引で公式出典は付かなかった。"
                                 "Tale Wiki基準。"}
                stats[f"{label}-talewiki-basis"] += 1
            entry["officialCheck"] = check
        if json.dumps(data, ensure_ascii=False, sort_keys=True) != before:
            path.write_text(json.dumps(data, ensure_ascii=False, indent=1),
                            encoding="utf-8")
            changed += 1
            stats[f"{label}-file-changed"] += 1

    apply_official_check(VIEWS / "recipe" / "recipes.json", "recipes",
                         DATA["recipeOfficial"], "slug", "recipe")
    apply_official_check(VIEWS / "quest" / "quests.json", "quests",
                         DATA["questOfficial"], "name", "quest")

    print(json.dumps({"changed": changed, "stats": dict(stats)},
                     ensure_ascii=False))
    return changed, stats


if __name__ == "__main__":
    main()
