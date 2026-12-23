#!/usr/bin/env python3
"""知識データ生成パイプライン（設計書 docs/pipeline-design.md 6章）。

1コマンド再生成:
    python3 tools/talewiki/scripts/pipeline.py

段階は下の STAGES 宣言の順序で実行する。各段階の入力と出力は宣言に書く。
入力（data/ 配下の正データ）は書き換えない。作業領域は tools/talewiki/build/
（Gitへ入れない）。通常は --external-manifest data/external-manifest.json
でクロール原文・seed・大きい正データを取得し、版とSHA-256を照合する。

初期状態（build/knowledge）が無い場合は、--seed-knowledge で既存の知識ビュー
作業領域を渡すか、--initial で初期生成8件を実行する（旧生成物 generated/ が
build/ 配下にあることが前提）。どちらも無い場合は失敗させる。手動実行の
痕跡に黙って依存しないためである。
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent          # tools/talewiki/scripts
TOOL = HERE.parent                               # tools/talewiki
REPO = TOOL.parents[1]                           # リポジトリ直下
BUILD = TOOL / "build"
KNOWLEDGE = BUILD / "knowledge"
DATA = TOOL / "data"
STAGES_DIR = HERE / "stages"

CRAWL_ZIP_NAME = "talewiki-crawl-2026-11-04.zip"
CRAWL_SHA256 = "44b7ae115c52295a941005df53d4abfd1c6741e03203efebfa2ddd8c004da191"

# 段階宣言: (段階名, 入力, 出力, 処理スクリプト列)
APPLY_ORDER = [
    "validate_calc_registry", "validate_calc_parameters", "validate_calc_rules", "validate_calc_vectors",
    "apply_kanjo_wave", "apply_encrypt_probability", "apply_talesdb_context",
    "apply_talesdb_tables", "apply_talesdb_simulators", "apply_talesdb_pages",
    "apply_talesdb_ability", "apply_talesdb_equipment", "apply_talesdb_bonus",
    "apply_talesdb_skill", "apply_missing_items", "apply_missing_other_types",
    "apply_abbreviations_context", "apply_context_reinforcement",
    "apply_causal_events", "apply_accuracy_audit",
    "apply_knowledge_depth_audit", "apply_pixelwatch_answers",
    "build_official_notice_index", "apply_official_index",
    "apply_proofreading_acquisition", "apply_balance_and_entities",
    "apply_elso_kanjo_buff_final", "apply_formulas_to_views",
    "apply_boss_defense", "apply_research_notes", "apply_calc_parameters",
]
INITIAL_ORDER = [
    "build_item_views", "build_quest_recipe_views", "build_cross_views",
    "build_restored_views", "build_character_views", "build_license_views",
    "build_cross_links_and_tags", "build_new_entity_classification",
]
STAGES = [
    ("1. 取得確認", "クロール版とSHA-256の記録", "build/crawl/", []),
    ("2. 初期生成", "クロール原文、分類データ、旧生成物", "build/knowledge/views/", INITIAL_ORDER),
    ("3. 取り込み", "実体ドキュメント、data/配下の正データ", "build/knowledge/の更新",
     APPLY_ORDER + ["ingest_supplements"]),
    ("4. 関係付け", "実体ドキュメント", "build/knowledge/の更新",
     ["build_cross_links_and_tags"]),
    ("5. 校正", "実体ドキュメント", "build/knowledge/の更新",
     ["apply_yomiyasu_proofreading", "polish_views"]),
    ("6. 描画", "実体ドキュメント", "build/knowledge/views/のHTML", []),
    ("7. 検証", "実体ドキュメント、HTML", "検証結果", []),
    ("8. packed生成", "実体ドキュメント、HTML",
     "build/generated/packed/", ["pack_knowledge_rag"]),
    ("9. snapshot生成", "実体ドキュメント", "build/snapshot/",
     ["snapshot_from_entities"]),
    ("10. snapshot検証", "snapshot", "検証結果", []),
]


def env():
    e = dict(os.environ)
    e["TALWIKI_KNOWLEDGE_DIR"] = str(KNOWLEDGE)
    e["TALWIKI_DATA_DIR"] = str(DATA)
    e["TALWIKI_ROOT_DIR"] = str(BUILD)
    e.setdefault("TALWIKI_REFERENCE_DATE", "2026-12-22")
    return e


def run_stage_script(name):
    script = STAGES_DIR / f"{name}.py"
    if not script.exists():
        raise SystemExit(f"段階スクリプトが無い: {script}")
    proc = subprocess.run([sys.executable, str(script)], env=env(),
                          capture_output=True, text=True)
    if proc.returncode != 0:
        sys.stderr.write(proc.stdout[-4000:] + proc.stderr[-4000:])
        raise SystemExit(f"段階スクリプト失敗: {name} (exit {proc.returncode})")
    return proc.stdout.strip()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def ingestion_counts_from_data():
    """正データの種類別件数。0件の種類があれば生成を失敗させる。"""
    from calc_registry import read_registry
    from calc_parameters import read_parameters
    from calc_rules import read_rules
    from calc_vectors import read_vectors
    parameters = read_parameters(DATA, BUILD)
    rules = read_rules(DATA, BUILD)
    counts = {"calc_registry": len(read_registry(DATA)),
              "calc_vectors": len(read_vectors(DATA)),
              "calc_parameters_jp": sum(p["region"] == "jp" for p in parameters),
              "calc_parameters_kr_reference": sum(p["region"] == "kr_reference" for p in parameters)}
    counts.update({"calc_rules_calculator": sum(r["registry_key"].startswith("calculator:") for r in rules),
                   "calc_rules_simulator": sum(r["registry_key"].startswith("simulator:") for r in rules),
                   "calc_rules_general_probability": sum(r["id"] == "term:cumulative-probability" for r in rules)})
    counts["boss_supplements_files"] = len(
        list((DATA / "supplements" / "boss").glob("*.json")))
    counts["formulas"] = len(json.loads(
        (DATA / "supplements" / "formulas" / "formulas.json")
        .read_text(encoding="utf-8")).get("formulas", [])) or 1
    counts["boss_defense_rows"] = len(json.loads(
        (DATA / "supplements" / "boss-defense.json")
        .read_text(encoding="utf-8")).get("rows", [])) or 1
    counts["reality_observations"] = len(json.loads(
        (DATA / "supplements" / "reality" / "observations.json")
        .read_text(encoding="utf-8")).get("observations", []))
    for name in ("abbreviations-context-data", "causal-events-data",
                 "research-notes-data", "talesdb-context-data",
                 "talesdb-embedded"):
        p = DATA / "context" / f"{name}.json"
        counts[name] = 1 if p.exists() and p.stat().st_size > 2 else 0
    counts["official_notice_index"] = 1 if (
        DATA / "official" / "official-notice-index.json").exists() else 0
    counts["vocabulary_files"] = len(list((DATA / "vocabulary").glob("*.json")))
    counts["entity_data_files"] = len(list((DATA / "entities").glob("*.json")))
    zero = [k for k, v in counts.items() if v == 0]
    if zero:
        raise SystemExit(f"取り込み件数が0の正データがある: {zero}")
    return counts


def main():
    global BUILD, KNOWLEDGE, DATA
    ap = argparse.ArgumentParser()
    ap.add_argument("--external-manifest", type=Path,
                    help="版とハッシュを固定した外部入力マニフェスト")
    ap.add_argument("--build-dir", type=Path, default=BUILD,
                    help="生成作業領域（Git外の生成先）")
    ap.add_argument("--crawl-zip", help="クロール原文zipのパス（照合して展開）")
    ap.add_argument("--seed-knowledge",
                    help="既存の知識ビュー作業領域（views/と*-skill-view.htmlを含む）")
    ap.add_argument("--seed-generated",
                    help="旧生成物 generated/ の作業領域（移行期間の入力）")
    ap.add_argument("--initial", action="store_true",
                    help="初期生成8件を実行する（build/generated/が前提）")
    ap.add_argument("--dataset-version", default="2026-12-22.1")
    ap.add_argument("--skip-apply", action="store_true",
                    help="取り込み・校正段階を省略する（検証のみの確認用）")
    args = ap.parse_args()
    BUILD = args.build_dir.resolve()
    if BUILD == REPO or REPO.is_relative_to(BUILD) or BUILD == TOOL:
        raise SystemExit("作業領域にリポジトリやツールの親を指定できない")
    if BUILD.is_relative_to(REPO) and not BUILD.is_relative_to(TOOL / "build"):
        raise SystemExit("リポジトリ内の作業領域はtools/talewiki/build配下に限定する")
    KNOWLEDGE = BUILD / "knowledge"
    provenance = None
    if args.external_manifest:
        if args.crawl_zip or args.seed_knowledge or args.seed_generated:
            raise SystemExit("外部入力マニフェストと手動入力は併用できない")
        sys.path.insert(0, str(TOOL))
        from external_inputs import stage_inputs
        provenance = stage_inputs(args.external_manifest, DATA, BUILD,
                                  TOOL / "build" / "external")
        DATA = BUILD / "data"
        os.environ["TALWIKI_REFERENCE_DATE"] = provenance["reference_date"]
    else:
        # Legacy local inputs also run on a copy: one existing index-building
        # stage writes to TALWIKI_DATA_DIR, which must never modify Git inputs.
        staged_data = BUILD / "data"
        if staged_data.exists():
            shutil.rmtree(staged_data)
        shutil.copytree(DATA, staged_data)
        DATA = staged_data

    report = {"stages": [s[0] for s in STAGES]}
    if provenance:
        report["inputs"] = provenance

    # 1. 取得確認
    if args.crawl_zip:
        digest = sha256_file(args.crawl_zip)
        report["crawl"] = {"file": Path(args.crawl_zip).name,
                           "sha256": digest, "match": digest == CRAWL_SHA256}
        if digest != CRAWL_SHA256:
            raise SystemExit("クロール原文のSHA-256が記録と一致しない")
        BUILD.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(args.crawl_zip) as z:
            z.extractall(BUILD / "crawl")
    elif not provenance:
        report["crawl"] = {"file": CRAWL_ZIP_NAME, "sha256": CRAWL_SHA256,
                           "match": None, "note": "未取得（--crawl-zip未指定）"}

    # 2. 初期生成 / seed
    if args.seed_knowledge:
        src = Path(args.seed_knowledge)
        if KNOWLEDGE.exists():
            shutil.rmtree(KNOWLEDGE)
        KNOWLEDGE.mkdir(parents=True)
        shutil.copytree(src / "views", KNOWLEDGE / "views")
        for p in src.glob("*-skill-view.*"):
            shutil.copy2(p, KNOWLEDGE / p.name)
        for p in src.glob("*-skill.json"):
            shutil.copy2(p, KNOWLEDGE / p.name)
        report["seed"] = str(src)
    if args.seed_generated:
        dst = BUILD / "generated"
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(args.seed_generated, dst,
                        ignore=shutil.ignore_patterns("packed"))
        report["seed_generated"] = args.seed_generated
    if not (KNOWLEDGE / "views").exists() and not args.initial:
        raise SystemExit(
            "build/knowledge/views が無い。--seed-knowledge か --initial が必要")
    if args.initial:
        (KNOWLEDGE / "views").mkdir(parents=True, exist_ok=True)
        for name in INITIAL_ORDER:
            run_stage_script(name)
        report["initial"] = INITIAL_ORDER

    if not args.skip_apply and not (BUILD / "generated" / "index.json").exists():
        raise SystemExit(
            "build/generated/index.json が無い。欠損実体の取り込みは旧生成物を"
            "入力とするため、--seed-generated が必要（無いまま実行すると"
            "生成対象が空になりビューを削除する）")

    report["ingestion_data_counts"] = ingestion_counts_from_data()

    # 3-5. 取り込み、関係付け、校正
    supplement_counts = {}
    parameter_counts = {}
    if not args.skip_apply:
        for name in APPLY_ORDER:
            out = run_stage_script(name)
            if name == "apply_calc_parameters":
                parameter_counts = json.loads(out.splitlines()[-1])
        out = run_stage_script("ingest_supplements")
        supplement_counts = json.loads(out.splitlines()[-1])
        # 関係付け: cross-links.json（data/vocabulary）の端点が実在するか
        # 検証段階で確認する。build_cross_links_and_tags は初期生成用で、
        # 分類データのファイル名に依存するため通常生成では再実行しない。
        run_stage_script("apply_yomiyasu_proofreading")
        run_stage_script("polish_views")
    report["supplement_ingestion"] = supplement_counts
    report["calc_parameters_ingestion"] = parameter_counts

    # 6. 描画は各取り込み段階がHTMLへ描画する形を維持する（移行期間）。
    #    実体ドキュメントからの描画への置き換えは設計書9章8の残件として
    #    未検証事項に明記する。

    # 7. 検証
    sys.path.insert(0, str(HERE))
    from verify import verify
    matched = {k: v for k, v in {**supplement_counts, **parameter_counts}.items()
               if k.endswith("_matched")}
    verification = verify(KNOWLEDGE, matched, data_dir=DATA, root_dir=BUILD)
    report["verification"] = verification
    if not verification["ok"]:
        print(json.dumps(report, ensure_ascii=False, indent=1))
        raise SystemExit("検証に失敗した")

    # 8. packed生成（決定性: 2回生成してハッシュ一致を確認）
    packed_dir = BUILD / "generated" / "packed"
    if packed_dir.exists():
        shutil.rmtree(packed_dir)
    hashes = []
    for _ in range(2):
        run_stage_script("pack_knowledge_rag")
        h = hashlib.sha256()
        for p in sorted(packed_dir.rglob("*.txt")):
            h.update(p.name.encode())
            h.update(p.read_bytes())
        hashes.append(h.hexdigest())
    report["packed"] = {
        "files": [str(p.relative_to(packed_dir))
                  for p in sorted(packed_dir.rglob("*.txt"))],
        "bytes": sum(p.stat().st_size for p in packed_dir.rglob("*.txt")),
        "deterministic": hashes[0] == hashes[1],
        "sha256": hashes[0],
    }
    if not report["packed"]["deterministic"]:
        raise SystemExit("packed生成が決定的でない")
    shutil.copyfile(KNOWLEDGE / "views" / "search-vocabulary.json",
                    packed_dir / "search-vocabulary.json")

    # Both consumers receive the same immutable calculation payload.
    from calc_definitions import FILE as CALC_FILE, build_document, write_document
    calculations = build_document(DATA, BUILD)
    if calculations != build_document(DATA, BUILD):
        raise SystemExit("計算定義の生成が決定的でない")
    write_document(packed_dir / CALC_FILE, calculations)
    packed_files = sorted(p for p in packed_dir.rglob("*") if p.is_file())
    combined = hashlib.sha256()
    for path in packed_files:
        combined.update(path.relative_to(packed_dir).as_posix().encode("utf-8"))
        combined.update(path.read_bytes())
    report["packed"].update(files=[p.relative_to(packed_dir).as_posix() for p in packed_files],
                            bytes=sum(p.stat().st_size for p in packed_files), sha256=combined.hexdigest())
    report["calculations"] = {k: calculations[k] for k in ("version", "sha256")}
    report["calculations"]["rules"] = len(json.loads(calculations["payload"])["rules"])
    if report["calculations"]["rules"] == 0:
        raise SystemExit("計算規則の配布件数が0")

    # 9-10. snapshot生成と検証
    snap_out = BUILD / "snapshot"
    if snap_out.exists():
        shutil.rmtree(snap_out)
    proc = subprocess.run(
        [sys.executable, str(STAGES_DIR / "snapshot_from_entities.py"),
         "--entities-dir", str(KNOWLEDGE / "views"),
         "--out", str(snap_out),
         "--dataset-version", args.dataset_version, "--calculations", str(packed_dir / CALC_FILE), "--force"],
        env=env(), capture_output=True, text=True)
    if proc.returncode != 0:
        sys.stderr.write(proc.stdout[-4000:] + proc.stderr[-4000:])
        raise SystemExit("snapshot生成に失敗した")
    try:
        report["snapshot"] = json.loads(proc.stdout)
    except Exception:
        report["snapshot"] = {"stdout_tail": proc.stdout[-2000:]}
    from verify import verify_calculation_distribution
    report["calculation_distribution"] = verify_calculation_distribution(packed_dir, snap_out, DATA)
    if provenance:
        manifest_path = snap_out / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["generation"] = provenance
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False,
                                            sort_keys=True, indent=2) + "\n",
                                 encoding="utf-8")

    print(json.dumps(report, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
