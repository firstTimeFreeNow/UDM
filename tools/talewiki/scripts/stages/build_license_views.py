#!/usr/bin/env python3
"""ライセンススキル知識ビュー生成（釣り・漁獲・料理・採集・AF製造）。
型：概要／何に使うか／取得からMAXまでのロードマップ／仕組み／レベル別にできること／関連／出典。
不足情報セクションはビューに出さない（JSONのgapsに内部メモとして残す）。
ビューには現行情報のみを載せる。旧仕様・削除済み経路・旧数値への注記や
「現行経路ではない」式の説明、変更経緯の説明は表示しない（内部データにのみ残す）。"""
import json, html, os

_KNOWLEDGE_DIR = (os.environ.get("TALWIKI_KNOWLEDGE_DIR")
                  or os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  "..", "..", "build", "knowledge"))
OUT = _KNOWLEDGE_DIR
CSS = """body{font-family:-apple-system,"Hiragino Kaku Gothic ProN","Noto Sans JP",sans-serif;margin:0;background:#f6f7f9;color:#1c2430;line-height:1.65}
.wrap{max-width:880px;margin:0 auto;padding:24px 16px 64px}
.badge{display:inline-block;padding:1px 8px;border-radius:999px;font-size:12px;background:#e8ecf3;color:#445;margin-right:6px}
.badge.now{background:#dcefe2;color:#175c2e}.badge.unknown{background:#f3e8d8;color:#7a5410}
h1{font-size:28px;margin:8px 0 4px}h2{font-size:19px;margin:32px 0 10px;border-bottom:2px solid #d5dbe6;padding-bottom:4px}
h3{font-size:15px;margin:18px 0 6px}
.card{background:#fff;border:1px solid #dde3ec;border-radius:12px;padding:16px 18px;margin:12px 0}
.step{display:flex;gap:14px}.stepno{flex:0 0 34px;height:34px;border-radius:50%;background:#2f5fb3;color:#fff;font-weight:700;display:flex;align-items:center;justify-content:center}
.stepbody{flex:1}.stepbody h3{margin-top:4px}
table{width:100%;border-collapse:collapse;background:#fff}th,td{border:1px solid #dde3ec;padding:8px 10px;text-align:left;vertical-align:top;font-size:14px}
th{background:#eef1f6;white-space:nowrap}
ul{margin:6px 0;padding-left:20px}li{margin:3px 0}
.src{font-size:12px;color:#667}.total{background:#eef4ff;border-color:#c3d4f5}"""

def esc(s): return html.escape(str(s))

def render(v):
    e = v["entity"]
    parts = [f"""<!DOCTYPE html>
<html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(e['name'])}</title><style>{CSS}</style></head>
<body><div class="wrap">
<div><span class="badge">スキル</span><span class="badge">ライセンススキル</span><span class="badge unknown">鮮度：{esc(e['freshness'])}</span><span class="badge">実用度：{esc(e['reach'])}</span></div>
<h1>{esc(e['name'])}</h1><p>{esc(e['summary'])}</p>"""]
    parts.append("<h2>何に使うか（現行の用途）</h2><div class=\"card\"><ul>")
    for u in v["currentUses"]:
        parts.append(f"<li>{u['html']} <span class=\"src\">出典：{esc(u['source'])}</span></li>")
    parts.append("</ul></div>")
    parts.append("<h2>取得からMAXまでのロードマップ</h2>")
    for i, s in enumerate(v["roadmap"], 1):
        parts.append(f"<div class=\"card step\"><div class=\"stepno\">{i}</div><div class=\"stepbody\">")
        parts.append(f"<h3>{esc(s['step'])}：クエスト「{esc(s['quest'])}」</h3>")
        meta = "／".join(x for x in [s.get("npc",""), s.get("conditions","")] if x)
        if meta: parts.append(f"<p>{esc(meta)}</p>")
        if s.get("procedure"):
            parts.append("<ul>" + "".join(f"<li>{esc(p)}</li>" for p in s["procedure"]) + "</ul>")
        if s.get("table"):
            t = s["table"]
            parts.append("<table><tr>" + "".join(f"<th>{esc(h)}</th>" for h in t["head"]) + "</tr>")
            for row in t["rows"]:
                parts.append("<tr>" + "".join(f"<td>{esc(c)}</td>" for c in row) + "</tr>")
            parts.append("</table>")
        if s.get("rewards"):
            parts.append(f"<p>報酬：{esc('、'.join(s['rewards']))}</p>")
        if s.get("note"): parts.append(f"<p>{esc(s['note'])}</p>")
        parts.append(f"<p class=\"src\">出典：{esc(s['source'])}</p></div></div>")
    t = v["totalMaterialsToMax"]
    parts.append("<div class=\"card total\"><h3>MAXまでの合計</h3><ul>")
    for it in t["items"]: parts.append(f"<li>{esc(it)}</li>")
    parts.append("</ul>")
    if t.get("note"): parts.append(f"<p>{esc(t['note'])}</p>")
    parts.append("</div>")
    parts.append("<h2>仕組み</h2><div class=\"card\"><ul>")
    for m in v["mechanics"]: parts.append(f"<li>{m}</li>")
    parts.append("</ul></div>")
    lv = v["byLevel"]
    parts.append(f"<h2>{esc(lv['title'])}</h2><table><tr>" + "".join(f"<th>{esc(h)}</th>" for h in lv["head"]) + "</tr>")
    for row in lv["rows"]:
        parts.append("<tr>" + "".join(f"<td>{esc(c)}</td>" for c in row) + "</tr>")
    parts.append("</table>")
    if lv.get("note"): parts.append(f"<p>{esc(lv['note'])}</p>")
    parts.append("<h2>関連</h2><div class=\"card\">")
    for k, val in v["related"].items():
        parts.append(f"<p>{esc(k)}：{esc(val)}</p>")
    parts.append("</div>")
    parts.append(f"<p class=\"src\">出典：{esc(v['sourceLine'])}。知識ビュー（2026-12-18）。</p>")
    parts.append("</div></body></html>")
    return "\n".join(parts)

SKILLS = {}

SKILLS["tsuri"] = {
 "entity": {"id":"skill:tsuri","type":"skill","name":"釣りスキル","aliases":["釣り"],
   "summary":"ライセンススキルの1つ。釣り場でエサを使って魚を釣る。レベルが上がると使えるエサの種類が増える。最大Lv6。漁獲スキルと連動する。",
   "freshness":"時期不明","reach":"汎用",
   "attributes":{"maxLevel":6,"system":"ライセンススキル（スペシャルタブのライセンス系列）"},
   "sources":[{"name":"Skill/ライセンススキル/釣りスキル","snapshot":"2026-11-04","type":"talewiki"},
              {"name":"Quest/龍泉郷","snapshot":"2026-11-04","type":"talewiki"},
              {"name":"Quest/カンタパルス","snapshot":"2026-11-04","type":"talewiki"}]},
 "currentUses":[
   {"html":"<b>ステータスアップ系料理の材料集め</b>：「胡麻練り餌・えごま練り餌」をエサにすると料理材料や宝箱「古いひつ」が釣れる。両エサは龍泉郷NPC文里から1個5,500SEEDで購入できる。","source":"Skill/ライセンススキル/釣りスキル＋公式2023-10-25告知"},
   {"html":"<b>おかしな魚→宝箱</b>：おかしな魚はダブルクリックで宝箱に変わる（エサのSLvに応じて さびた箱〜鉄の箱）。","source":"Skill/ライセンススキル/釣りスキル"},
   {"html":"習得だけならアイテムショップの「習得スクロール(釣り)」（500ポイント）でも可能。","source":"公式アイテムショップ"}],
 "roadmap":[
   {"step":"習得（Lv1）","quest":"釣り針を求めて","npc":"NPC：佳実（龍泉郷の泉の上側）","conditions":"条件：Quest Lv:70（Lv67以下で発生65?）",
    "procedure":["佳実→姜太公（泉中央）→千枝の順に話しかけ、精霊草x1（グリンツ鉱山）を渡して青い薔薇x3を獲得","粉伊（武器屋の手前）のクイズに答える（答え：①コマセ／①あたり）","文里（道具屋）に話しかけ、イベントゾーンでスクープ（強）x5を倒す","文里に再度話しかけチョコを獲得し、武器婆婆に渡す","賢威に青い薔薇x3を渡して釣り針を入手し、姜太公に渡す","佳実に話しかけて完了"],
    "rewards":["釣りスキルLv1習得","釣りざお","経験値6,500","50,000SEED","青い薔薇x3","疾風の薬草x10"],
    "note":"スクープ戦は最低Lv20〜30程度が必要とされる。習得と同時に漁獲もできるようになる。",
    "source":"Quest/龍泉郷"},
   {"step":"Lv1→5","quest":"あわてないあわてない","npc":"NPC：姜太公（龍泉郷の泉の中央）",
    "table":{"head":["段階","渡すもの","入手の目安"],"rows":[
      ["Lv1→2","かわいい魚x3","釣り（エサ：小さな魚）／漁獲（ハゼ等）"],
      ["Lv2→3","派手な魚x3","釣り（エサ：かわいい魚）／漁獲（巫女ハゼ）"],
      ["Lv3→4","猛魚x3","釣り（エサ：派手な魚）"],
      ["Lv4→5","進化した魚x3","釣り（エサ：凶暴な魚）／漁獲（グレートハゼ等）"]]},
    "rewards":["釣りスキルLvUP（各段階）"],
    "note":"猛魚は釣り、他は漁獲で集めるとよいとされる。",
    "source":"Quest/龍泉郷"},
   {"step":"Lv5→6（MAX）","quest":"釣りスキルクエスト","npc":"NPC：レブレック（カンタパルス）","conditions":"条件：Lv40以上",
    "procedure":["レブレックからクエストを受け、羽根付き魚x5を渡す"],
    "rewards":["釣りスキルLv6","経験値5,000"],
    "note":"羽根付き魚は漁獲スキル習得済みで囁きの海岸(2)のシャピアーを倒すと集まる。",
    "source":"Quest/カンタパルス"}],
 "totalMaterialsToMax":{"items":["精霊草x1（習得）","かわいい魚x3・派手な魚x3・猛魚x3・進化した魚x3（Lv1→5）","羽根付き魚x5（Lv5→6）"],
   "note":"魚は釣り・漁獲の両方で集められる。青い薔薇・チョコ・釣り針はクエスト内で入手・消費する。"},
 "mechanics":[
   "釣竿を装備し、釣りスキルをセットして水面にスキル使用すると釣りミニゲームが起動する。エサを選んで開始し、浮きが左右に揺れた後にクリックすると釣れる（ハズレあり）。",
   "釣り場は淡水（龍泉郷の釣り堀、ナルビク等）・海（パレンシア海岸、カンタパルス等）・寒冷地（白い森、酷寒の地等）・忍桜の里で、エサと地域によって釣れる魚が異なる。",
   "釣竿で成功率が上がる：†漁師の釣りざお5%／†名人の釣りざお10%／†名匠釣りざお15%／†神仙の釣りざお25%。課金アイテム「†リール釣り竿」でも成功率がアップする。",
   "釣りエサは親方（龍泉郷）・レブレック（カンタパルス）が販売。米虫は池神（忍桜の里）が販売。"],
 "byLevel":{"title":"レベル別に使えるエサ（代表）","head":["Lv","エサ","釣れる魚の例"],"rows":[
   ["1","釣りエサ／小さな魚／カニカマ／胡麻練り餌／えごま練り餌","小さな魚、かわいい魚、派手な魚、猛魚、金の魚、銀の魚、古いひつ 等"],
   ["2","かわいい魚／マダイのエサ","派手な魚、トゲある魚／マダイ、アダイ（ハゼのアイランド）"],
   ["3","派手な魚／つぶれた魚／むきみ／透き通った魚／うなぎ","猛魚、大きな魚、人面魚"],
   ["4","猛魚／大きな魚／凶暴な魚","凶暴な魚、進化した魚"],
   ["5","進化した魚／羽根付き魚／人面魚","羽根付き魚、出目金、水晶の魚、金の魚、銀の魚"],
   ["6","水晶の魚／巨大な魚","出目金、金の魚、銀の魚／鉄甲鮫、巨大なヒトデ"]],
   "note":"エサ×地域の対応表の全容は元ページ（Skill/ライセンススキル/釣りスキル）の表を参照。"},
 "related":{"NPC":"佳実・姜太公・文里（龍泉郷）、レブレック（カンタパルス）",
   "場所":"龍泉郷の釣り堀、ナルビク、パレンシア海岸、カンタパルス、白い森、忍桜の里",
   "関連スキル":"漁獲スキル（同時習得）、料理スキル（魚が材料）",
   "アイテム":"釣りざお、釣りエサ、胡麻練り餌、えごま練り餌、おかしな魚"},
 "gaps":["習得クエスト条件「Quest Lv:70（Lv67以下で発生65?）」は元データ表記が不確か","釣れる魚の割合データは古い観測が中心で現行の正確な確率は不明","鮮度は時期不明判定"],
 "sourceLine":"TaleWikiクロール（2026-11-04）Skill/ライセンススキル/釣りスキル、Quest/龍泉郷、Quest/カンタパルス／公式2023-10-25告知／公式アイテムショップ"}

SKILLS["gyokaku"] = {
 "entity": {"id":"skill:gyokaku","type":"skill","name":"漁獲スキル","aliases":["漁獲"],
   "summary":"ライセンススキルの1つ。釣りスキル習得と同時にできるようになり、モンスターを倒すと自動的に魚を取得する。レベルは釣りスキルと連動して上がる。最大Lv6。",
   "freshness":"時期不明","reach":"汎用",
   "attributes":{"maxLevel":6,"system":"ライセンススキル（釣りスキルと連動）"},
   "sources":[{"name":"Skill/ライセンススキル/漁獲スキル","snapshot":"2026-11-04","type":"talewiki"},
              {"name":"Quest/龍泉郷","snapshot":"2026-11-04","type":"talewiki"},
              {"name":"Quest/カンタパルス","snapshot":"2026-11-04","type":"talewiki"}]},
 "currentUses":[
   {"html":"<b>釣りレベルアップ用・料理材料の魚集め</b>：対象モンスターを倒すだけで魚が自動で入るため、釣りミニゲームなしで魚を集められる。釣りLv6クエストの羽根付き魚x5も、シャピアー（囁きの海岸(2)）の漁獲で集めるのが定石。","source":"Skill/ライセンススキル/漁獲スキル＋Quest/カンタパルス"},
   {"html":"金の魚・銀の魚はポセイロン等から漁獲できる。","source":"Skill/ライセンススキル/漁獲スキル"}],
 "roadmap":[
   {"step":"習得（Lv1）","quest":"釣り針を求めて（釣りスキル習得）","npc":"NPC：佳実（龍泉郷）",
    "procedure":["釣りスキル習得クエストを達成すると、漁獲も同時にできるようになる（単独の習得クエストはない）"],
    "rewards":["漁獲スキルLv1（釣りスキルと同時）"],
    "note":"手順の詳細は釣りスキルビューを参照。",
    "source":"Skill/ライセンススキル/漁獲スキル"},
   {"step":"Lv1→5","quest":"あわてないあわてない（釣りスキルレベルアップ）","npc":"NPC：姜太公（龍泉郷）",
    "procedure":["釣りスキルのレベルアップに連動して漁獲レベルも上がる。クエストで渡す魚（かわいい魚・派手な魚・進化した魚）は漁獲で集められる"],
    "rewards":["漁獲スキルLvUP（釣りと連動）"],
    "source":"Quest/龍泉郷"},
   {"step":"Lv5→6（MAX）","quest":"釣りスキルクエスト（釣りLv6）","npc":"NPC：レブレック（カンタパルス）","conditions":"条件：Lv40以上",
    "procedure":["羽根付き魚x5を渡す（シャピアーの漁獲で集まる）"],
    "rewards":["漁獲スキルLv6（釣りと連動）","経験値5,000"],
    "source":"Quest/カンタパルス"}],
 "totalMaterialsToMax":{"items":["釣りスキル習得〜Lv6のクエスト分と共通（精霊草x1、魚各種x3、羽根付き魚x5）"],
   "note":"漁獲単独で必要な素材はない。釣りスキルと一体で上げる。"},
 "mechanics":[
   "習得後は自動で発動する。対象モンスターを倒すと魚が勝手にインベントリに入る（取得表示はない）。",
   "取得できる魚はモンスターと漁獲レベルで決まる。レベルが上がるほど上位の魚を取得できるようになる。"],
 "byLevel":{"title":"モンスター別に取得できる魚","head":["モンスター","取得できる魚","必要Lv"],"rows":[
   ["ハゼ／武士ハゼ","かわいい魚","Lv1以上"],
   ["巫女ハゼ","派手な魚","Lv2以上？"],
   ["イジワル","猛魚","Lv3以上？"],
   ["ボクサーハゼ","凶暴な魚","Lv4以上？（Lv2でドロップ確認あり）"],
   ["グレートハゼ／バイキングハゼ","進化した魚","Lv4以上？"],
   ["ボクサーハゼCP／巫女ハゼ(CPエフェクト付)","銀の魚","-"],
   ["ポセイロン","金の魚、銀の魚","-"],
   ["ピティチャップ／サザエキャップ／海岸ダックウォーリア","マダイのエサ","-"],
   ["シャピアー","羽根付き魚","-"]],
   "note":""},
 "related":{"NPC":"佳実・姜太公（龍泉郷）、レブレック（カンタパルス）",
   "場所":"囁きの海岸（シャピアー）ほか、対象モンスターの出現場所",
   "関連スキル":"釣りスキル（連動）、料理スキル（魚が材料）",
   "アイテム":"かわいい魚、派手な魚、羽根付き魚、金の魚、銀の魚、マダイのエサ"},
 "gaps":["必要漁獲レベルの一部が元データで「？」付きの未確定情報","取得確率の記載なし","鮮度は時期不明判定"],
 "sourceLine":"TaleWikiクロール（2026-11-04）Skill/ライセンススキル/漁獲スキル、Quest/龍泉郷、Quest/カンタパルス"}

SKILLS["ryori"] = {
 "entity": {"id":"skill:ryori","type":"skill","name":"料理スキル","aliases":["料理"],
   "summary":"ライセンススキルの1つ。料理書に記録したレシピで回復・ステータスアップ料理を製造する。最大Lv6。生産ポイント（P.P）を調合・AF製造と共有する。",
   "freshness":"時期不明","reach":"汎用",
   "attributes":{"maxLevel":6,"recipeBookCapacity":100,
     "productionPoint":{"recoveryOnline":"約10秒で1P.P（360P.P/1h）","recoveryOffline":"約10分で1P.P（6P.P/1h）","sharedWith":["調合","AF製造"]},
     "system":"ライセンススキル（スペシャルタブのライセンス系列）"},
   "sources":[{"name":"Skill/ライセンススキル/料理スキル","snapshot":"2026-11-04","type":"talewiki"},
              {"name":"Quest/龍泉郷","snapshot":"2026-11-04","type":"talewiki"},
              {"name":"Quest/サンスル","snapshot":"2026-11-04","type":"talewiki"}]},
 "currentUses":[
   {"html":"<b>ステータスアップ料理・持続回復料理の自作</b>：料理は使用で特殊効果が発動し、3秒毎にHP・MPが回復する（移動中でも回復）。持続回復料理の後にステータス増加料理を使う場合のみ重複可。","source":"Skill/ライセンススキル/料理スキル"},
   {"html":"<b>挑戦課題の料理カテゴリ</b>：挑戦課題に「採集 or 料理カテゴリ」があり、日常の課題消化にも関わる。","source":"公式2026-06-17挑戦課題改編告知"},
   {"html":"習得・レベルアップだけならアイテムショップの習得スクロール（料理Lv1は500ポイント、Lv2〜6用スクロールも販売）でも可能。","source":"公式アイテムショップ"}],
 "roadmap":[
   {"step":"習得（Lv1）","quest":"回る回る口車","npc":"NPC：親方（龍泉郷）","conditions":"条件：Quest Lv:70（Lv67以下で発生65?）",
    "procedure":["5,000SEEDを用意してクエスト完了","20,000SEEDを用意してクエスト完了","30,000SEEDを用意してクエスト完了","クイズに3回正解する（1回毎のクエストで、連続正解でなくてよい）","ワインx10を用意してクエスト完了"],
    "rewards":["料理スキルLv1習得","料理書","レシピ：ワインソース","経験値5,000"],
    "note":"クイズの答えは元ページ（Quest/龍泉郷）に一覧がある。料理書を無くしたら習得クエストNPCとの会話で再入手可能。",
    "source":"Quest/龍泉郷"},
   {"step":"Lv1→5","quest":"料理道","npc":"NPC：親方（龍泉郷）",
    "table":{"head":["段階","渡すもの","料理素材"],"rows":[
      ["Lv1→2","ワインソースx5","ワインx5、牛乳x5"],
      ["Lv2→3","チョコソースx5","ココアx15（チョコx5経由）"],
      ["Lv3→4","ワインペーストx5","ワインx5、牛乳x5、ココアx15"],
      ["Lv4→5","天涼香x5","ワインx5、牛乳x5、ココアx15、忘れ草x5"]]},
    "rewards":["料理スキルLvUP（各段階）"],
    "note":"ワイン・牛乳・ココアはナルビク等で購入可能。忘れ草はカンタパルスのデルビアの闇商品（好感度250）。",
    "source":"Quest/龍泉郷"},
   {"step":"Lv5→6（MAX）","quest":"料理スキルクエスト（1）・（2）","npc":"NPC：エクメック（サンスルの旅館）","conditions":"条件：Lv40以上、（2）は（1）達成後",
    "procedure":["（1）四味仙霊芝草x5を渡す（材料：古臭いキノコx5、精製された炭x5、リバイブパウダーx5、ワインx5、牛乳x5、ココアx15）","（2）水仙x5・オリーブ油x5・マスタードx5を渡す（マスタード材料：蜂蜜x15、ポイズンゼリーx15）"],
    "rewards":["料理スキルLv6","特大野菜サラダ","レシピ：特大野菜サラダ","経験値5,000"],
    "note":"古臭いキノコはペットフードボックス（レベル2）、精製された炭はビターソース作成時の副産物。水仙は採集Lv6（精霊の森）か購入、オリーブ油はエクメックから購入。",
    "source":"Quest/サンスル"}],
 "totalMaterialsToMax":{"items":["55,000SEED＋ワインx10（習得）","ワインx15、牛乳x15、ココアx45、忘れ草x5（Lv1→5の料理素材）","古臭いキノコx5、精製された炭x5、リバイブパウダーx5、ワインx5、牛乳x5、ココアx15（Lv6クエスト(1)）","水仙x5、オリーブ油x5、蜂蜜x15、ポイズンゼリーx15（Lv6クエスト(2)）"],
   "note":"前提：採集スキルLv6（水仙の採集。購入で代替可）。"},
 "mechanics":[
   "料理書に記録できるレシピは100種類まで。不要レシピは削除ボタンで削除可能。",
   "製造に生産ポイント（P.P）を消費する。P.Pは調合・AF製造と共有し、ログイン中は約10秒で1P.P、ログアウト時は約10分で1P.P回復する。",
   "記述がないレシピは調理費用100SEED・消費P.Pなし。",
   "料理によって副産物（精製された炭など）が低確率で生成される。まとめて料理しても判定は1度なので、副産物が欲しい場合は1個ずつ調理する。",
   "レシピの購入先は親方（龍泉郷）、シゼル（カンタパルス旅館）、エクメック（サンスルホテル）等。"],
 "byLevel":{"title":"レベル別に作れるもの（代表例）","head":["Lv","代表例"],"rows":[
   ["1","ハニーパン、チーズ、ワインソース、チョコ、ミックスベリー、クリームケーキ、味噌汁、漬物"],
   ["2","チョコソース、マスタード、ロイヤルゼリー、パフェ、チーズサンド、海鮮グラタン"],
   ["3〜4","ソース・ペースト系を経由する中級料理（詳細はレシピ表）"],
   ["5","四味仙霊芝草（Lv6クエスト用）ほか上級料理"],
   ["6","特大野菜サラダ、ヒトデの煮物、エスカルゴ 等"]],
   "note":"レシピ表の全容は元ページ（Skill/ライセンススキル/料理スキル）を参照。"},
 "related":{"NPC":"親方（龍泉郷）、エクメック（サンスル）、シゼル（カンタパルス）、デルビア（カンタパルス、闇商品）",
   "場所":"龍泉郷、サンスル、カンタパルス",
   "関連スキル":"釣り・漁獲（魚が材料）、採集（水仙等）、調合・AF製造（P.P共有）",
   "アイテム":"料理書、ワインソース、特大野菜サラダ"},
 "gaps":["習得クエスト条件の表記が不確か","Lv3・4の代表レシピは未整理（レシピ表の抽出はrecipe展開で対応）","鮮度は時期不明判定"],
 "sourceLine":"TaleWikiクロール（2026-11-04）Skill/ライセンススキル/料理スキル、Quest/龍泉郷、Quest/サンスル／公式2026-06-17告知／公式アイテムショップ"}

SKILLS["saishu"] = {
 "entity": {"id":"skill:saishu","type":"skill","name":"採集スキル","aliases":["採集","採取"],
   "summary":"ライセンススキルの1つ。マップ中の薬草等を採集する。レベルが上がると採集できる植物の種類が増える。最大Lv6。調合・料理の材料集めの前提スキル。",
   "freshness":"現行","reach":"汎用",
   "attributes":{"maxLevel":6,"system":"ライセンススキル（スペシャルタブのライセンス系列）"},
   "sources":[{"name":"Skill/ライセンススキル/採集スキル","snapshot":"2026-11-04","type":"talewiki"},
              {"name":"Quest/龍泉郷","snapshot":"2026-11-04","type":"talewiki"},
              {"name":"Quest/サンスル","snapshot":"2026-11-04","type":"talewiki"}]},
 "currentUses":[
   {"html":"<b>調合材料の自給</b>：活力草・生命草・蘇生草・空の花（龍泉P材料）から、虞美人草花（調合Lv6クエスト・グレートP材料）まで、調合の前提になる。","source":"Skill/ライセンススキル/採集スキル＋Quest/龍泉郷・サンスル"},
   {"html":"<b>挑戦課題の採集カテゴリ</b>：挑戦課題に採集課題（黄金クローバー20個、氷の花20個、蘇生草20個等）がある。","source":"公式2026-06-17挑戦課題改編告知"},
   {"html":"<b>神秘の採掘地の自生草類</b>：自生草・青い自生草・双緑草・茶色岩草・長い茶色草が神秘の採掘地で採集できる（Lv6表）。","source":"Skill/ライセンススキル/採集スキル"},
   {"html":"ティチエルは最初から採集SLv3まで習得している。","source":"Skill/ライセンススキル/採集スキル"}],
 "roadmap":[
   {"step":"習得（Lv1）","quest":"瀬のおつかい","npc":"NPC：瀬（龍泉郷の魔法商店）","conditions":"条件：Quest Lv:70（Lv67以下で発生65?）",
    "procedure":["竹筒x10を渡す（山麓の竹薮のブルームバンブー）→10,000SEED","のどアメx10を渡す（カウル魔法商店ジャバライ）→15,000SEED","万能薬x10を渡す→20,000SEED","河童のくちばしx10を渡す（山麓の竹薮の河童）→200,000SEED・経験値6,000・採集スキルLv1習得"],
    "rewards":["採集スキルLv1習得","245,000SEED","経験値6,000"],
    "source":"Quest/龍泉郷"},
   {"step":"Lv1→5","quest":"野に咲く宝","npc":"NPC：瀬（龍泉郷の魔法商店）",
    "table":{"head":["段階","渡すもの","採集場所の例"],"rows":[
      ["Lv1→2","活力草x10","ペナイン森、クライデン平原、セルバス平原"],
      ["Lv2→3","生命草x10","ペナイン森、クライデン平原、セルバス平原、混乱の洞窟"],
      ["Lv3→4","蘇生草x10","ペナイン森、クライデン平原、セルバス平原、混乱の洞窟"],
      ["Lv4→5","空の花x10","クライデン平原、セルバス平原、囁きの海岸、山麓の竹薮 等"]]},
    "rewards":["採集スキルLvUP（各段階）"],
    "source":"Quest/龍泉郷"},
   {"step":"Lv5→6（MAX）","quest":"採集スキルクエスト","npc":"NPC：シャフメ（サンスルの花屋アネモネ）","conditions":"条件：Lv40以上",
    "procedure":["石鹸の木x5（岩石高原）、洞窟苔x5（デリンセヒル一般フィールド）を渡す"],
    "rewards":["採集スキルLv6","経験値5,000"],
    "source":"Quest/サンスル"}],
 "totalMaterialsToMax":{"items":["竹筒x10、のどアメx10、万能薬x10、河童のくちばしx10（習得）","活力草x10、生命草x10、蘇生草x10、空の花x10（Lv1→5）","石鹸の木x5、洞窟苔x5（Lv5→6）"],
   "note":"習得クエストの報酬SEED（245,000）が大きく、費用面の負担は小さい。"},
 "mechanics":[
   "採集スキルをセットし、マップ中に散らばっている薬草にカーソルを合わせて右クリックで採集する。",
   "ルーンの庭園の作物栽培でも採集可能（相応のルーンレベルと時間が掛かる）。",
   "1スロット上限数は大多数が999。",
   "※印の草は取引不可で、床置きすると削除される。フォレストから購入できる植物ボックスからも入手可能。"],
 "byLevel":{"title":"レベル別に採集できるもの","head":["Lv","採集対象（出現マップ例）"],"rows":[
   ["1","活力草（ペナイン森等）、夜光草（名もなき森）、きゅうり・稲穂（呪われた墓地）、桜の花・お茶の葉（桜咲く森）"],
   ["2","生命草、石キノコ、弾力苔、氷の花（白い森等）、炎の花"],
   ["3","蘇生草、岩キノコ、雲の茎、とげ蔓、影の花・影の根・影の幹（影の塔）"],
   ["4","空の花、亡霊草（黄泉路等）、野生チューリップ（精霊の森）、アロエ（岩石高原）"],
   ["5","太陽草、仙人根、地獄蔓、石鹸の木・洞窟苔（Lv6に必要）、幻影草（精霊の森）"],
   ["6","スミレ・精霊花・水仙・虞美人草花（精霊の森）、回転草・岩ブラシ・千年蕉（岩石高原）、黄金クローバー・黄金トゲ・魔法草・夕日草（デリンセヒル）、虹色に輝く水晶（レンム軍の前哨基地）、自生草類（神秘の採掘地）"]]},
 "related":{"NPC":"瀬（龍泉郷）、シャフメ（サンスル）",
   "場所":"ペナイン森、クライデン平原、セルバス平原、精霊の森、岩石高原、デリンセヒル、神秘の採掘地",
   "関連スキル":"調合スキル（材料供給）、料理スキル（水仙等）",
   "アイテム":"活力草、生命草、虞美人草花、黄金クローバー、自生草"},
 "gaps":["習得クエスト条件の表記が不確か","採集数の表記は1回あたりの取得数と推定されるが明記なし"],
 "sourceLine":"TaleWikiクロール（2026-11-04）Skill/ライセンススキル/採集スキル、Quest/龍泉郷、Quest/サンスル／公式2026-06-17告知"}

SKILLS["af-seizo"] = {
 "entity": {"id":"skill:af-seizo","type":"skill","name":"AF製造スキル","aliases":["AF製造","アーティファクト製造"],
   "summary":"ライセンススキルの1つ。AF製造書に記録したレシピでアーティファクト（†AF）を製造する。最大Lv6。生産ポイント（P.P）を料理・調合と共有する。",
   "freshness":"時期不明","reach":"汎用",
   "attributes":{"maxLevel":6,
     "productionPoint":{"recoveryOnline":"約10秒で1P.P（360P.P/1h）","recoveryOffline":"約10分で1P.P（6P.P/1h）","sharedWith":["料理","調合"]},
     "system":"ライセンススキル（スペシャルタブのライセンス系列）"},
   "sources":[{"name":"Skill/ライセンススキル/AF製造スキル","snapshot":"2026-11-04","type":"talewiki"},
              {"name":"Quest/カンタパルス","snapshot":"2026-11-04","type":"talewiki"}]},
 "currentUses":[
   {"html":"<b>†AFの製造</b>：カンタパルス・デリンセヒル・サンスル・夜明けの塔のレシピで†アーティファクトを製造できる（全27レシピ、装備補正付き）。上位は†霊魂の涙（S/H/I+25〜30等、消費700P.P、好感度20,000）。","source":"Skill/ライセンススキル/AF製造スキル"},
   {"html":"現行主流のAF帯はプシーキー→アークロン→セイクリッド／エーテリアルチューブで、こちらはAF製造スキルではなくコンテンツ報酬・アップグレードで入手する。AF製造で作る†AFはそれとは別系統。","source":"VIP Wiki装備基準表＋公式アークロン地下要塞告知"},
   {"html":"<b>習得・レベルアップの現行経路</b>：公式アイテムショップで「ライセンス習得スクロール(アーティファクト)」（Lv1習得）と「アーティファクトレベル2〜6習得スクロール」が販売されている。","source":"公式アイテムショップ販売アイテム（2026-12-18確認）"}],
 "roadmap":[
   {"step":"習得（Lv1）","quest":"アーティファクト製造スキル習得(1)(2)","npc":"NPC：デルビア（カンタパルスの魔法商店）","conditions":"条件：Quest Lv:70（Lv6?で発生）",
    "procedure":["（1）アレネの骨x5を渡す","（2）ゴーレムの石x2を渡す"],
    "rewards":["AF製造スキルLv1習得","AF製造書","レシピ：†古い遺物","アレネの骨x5・ゴーレムの石x2（返却）"],
    "note":"AF製造書を無くしたら習得クエストNPCとの会話で再入手可能。",
    "source":"Quest/カンタパルス"},
   {"step":"Lv1→6（MAX）","quest":"アーティファクト製造スキル(1)〜(5)","npc":"NPC：デルビア（カンタパルスの魔法商店）",
    "table":{"head":["段階","渡すもの（製造材料）","報酬レシピ"],"rows":[
      ["Lv1→2","†古い遺物x1（アレネの骨x10、ゴーレムの石x5）","†褪せし遺物"],
      ["Lv2→3","†褪せし遺物x1（霊魂玉x5、クリセラの粉x1）","†妖しい遺物"],
      ["Lv3→4","†妖しい遺物x1（ムスケルの鎖x5、デーモンの角x1、†古い遺物x1）","†怒りの文様"],
      ["Lv4→5","†怒りの文様x1（カナカの毒針x1、デビルナイトの指輪x1）","†幸運の狐尻尾"],
      ["Lv5→6","†幸運の狐尻尾x1（金色の鈴x5、きつねのしっぽx1、なめらかな毛皮x1）","†無限のこま"]]},
    "rewards":["AF製造スキルLvUP（各段階）","経験値5,000×5"],
    "note":"クエストで渡すアイテムはインベントリ内のもののみ。",
    "source":"Quest/カンタパルス"}],
 "totalMaterialsToMax":{"items":["アレネの骨x20、ゴーレムの石x10（習得分は返却されるため実質は製造分）","霊魂玉x5、クリセラの粉x1","ムスケルの鎖x5、デーモンの角x1","カナカの毒針x1、デビルナイトの指輪x1","金色の鈴x5、きつねのしっぽx1、なめらかな毛皮x1"],
   "note":"製造時の消費P.PはLv1レシピ50〜Lv6レシピ500。"},
 "mechanics":[
   "製造に生産ポイント（P.P）を消費する。P.Pは料理・調合と共有し、ログイン中は約10秒で1P.P、ログアウト時は約10分で1P.P回復する。P.PはAF製造書の下部に表示される。",
   "レシピの入手先は店売り・店売り（闇、NPC好感度が必要）・クエスト。不要レシピは選択後DELボタンで削除可能。",
   "製造Lvが上がるほど上位の†AFを作れるようになり、消費P.Pも増える（50→100→200→300→400→500、†霊魂の涙は700）。"],
 "byLevel":{"title":"レベル別に作れるもの（代表例）","head":["製造Lv","レシピ例（入手場所）","消費P.P"],"rows":[
   ["1","†古い遺物（カンタパルス）、†荒い品物、†粗悪な文様（サンスル）、†未完成お守り（デリンセヒル）","50"],
   ["2","†安全の文様、†褪せし遺物、†清潔な文様、†祈願のお守り（闇・好感度3,000）","100"],
   ["3","†回避のトーテム、†妖しい遺物、†恩寵の紋様、†古風な文様（闇・好感度5,000）","200"],
   ["4","†呪人形、†怒りの文様、†珍しい遺物、†忍耐のお守り（闇・好感度8,000）","300"],
   ["5","†輝く紋様、†幸運の狐尻尾、†機械心臓、†呪われた品物（闇・好感度10,000）","400"],
   ["6","†加護のお守り、†無限のこま、†輝く隕石かけら（サンスル・闇・ヒエラ好感度30,000）、†キャッツアイ、†黄金聖杯（闇・好感度15,000）、†霊魂の涙（夜明けの塔・闇・好感度20,000、700P.P）","500〜700"]]},
 "related":{"NPC":"デルビア（カンタパルス）、ヒエラ（サンスル）",
   "場所":"カンタパルス、デリンセヒル、サンスル、夜明けの塔",
   "関連スキル":"料理・調合（P.P共有）",
   "アイテム":"AF製造書、†古い遺物、†無限のこま、†霊魂の涙"},
 "gaps":["習得クエスト条件の表記が不確か","AF製造書のレシピ記録上限数が元データで欠落（「種類まで」）","鮮度は時期不明判定"],
 "sourceLine":"TaleWikiクロール（2026-11-04）Skill/ライセンススキル/AF製造スキル、Quest/カンタパルス／VIP Wiki装備基準表／公式告知"}

if __name__ == "__main__":
    for slug, v in SKILLS.items():
        with open(os.path.join(OUT, f"{slug}-skill-view.html"), "w") as f:
            f.write(render(v))
        data = dict(v)
        with open(os.path.join(OUT, f"{slug}-skill.json"), "w") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        print("wrote", slug)
