"""Stage-two parameter data, pinned-source checks, and entity attachments.

No calculation rules or calculation engine are defined here. Numeric parsing
only normalizes source tables into typed values; it never infers missing cells.
"""
from collections import Counter
from datetime import date
from decimal import Decimal, InvalidOperation
import hashlib
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "stages"))
from build_character_views import TableParser, expand, perf_rows
from calc_registry import read_registry
from talewiki_snapshot import canonical_json

# Same required-field/type declaration style as the snapshot and registry.
PARAMETER_FIELDS = {
    "id": str, "rule_id": str, "entity_refs": list, "region": str,
    "values": dict, "source": list, "observed_at": str, "confidence": str,
    "field_confidence": dict, "status": str, "blocked_reasons": list,
}
CONFIDENCE = ("confirmed", "observed", "inferred")  # context/research-notes-data.json
REGIONS = ("jp", "kr_reference")
FAILURE = ("retain_level", "unknown", "not_applicable")
STARTED_ENTITY_TYPES = ("system", "item", "character")
PRIORITY_TYPES = ("siena_options", "siena_amplification", "core_enhancement",
                  "equipment_enhancement", "weekly_seed", "eta_growth")


def safe_path(root, relative):
    if not isinstance(relative, str) or not relative or Path(relative).is_absolute():
        raise ValueError("calc parameters: source path must be relative")
    path = (Path(root) / relative).resolve()
    if not path.is_relative_to(Path(root).resolve()):
        raise ValueError("calc parameters: source path escapes input directory")
    return path


def number(value):
    """Source literals only: commas, Japanese currency units, percent signs."""
    text = str(value).strip().replace(",", "")
    if text in ("-", "—", ""):
        raise ValueError("calc parameters: missing numeric value")
    text = re.sub(r"\s*\([^)]*\)", "", text)
    match = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)(億|万|個|%)?", text)
    if not match:
        raise ValueError(f"calc parameters: unrecognized number {value!r}")
    value = Decimal(match[1]) * {"億": 100000000, "万": 10000}.get(match[2], 1)
    if match[2] == "%":
        return str(value / 100)
    if value != value.to_integral_value():
        return str(value)
    return int(value)


def quantity(value, allow_blank=False):
    # In a reviewed material-count column only, '-' explicitly means none.
    return 0 if value == "-" or allow_blank and value == "" else number(value)


def parse_probability(value):
    if not isinstance(value, str) or not value.strip().endswith("%"):
        raise ValueError("calc parameters: probability requires an explicit percent value")
    return number(value)


def tables(text):
    parser = TableParser()
    parser.feed(text)
    return [expand(t) for t in parser.tables]


def source_text(source, data_dir, root_dir):
    if source["input"] not in ("crawl", "data"):
        raise ValueError("calc parameters: unknown source input")
    root = Path(root_dir) / "crawl" if source["input"] == "crawl" else Path(data_dir)
    path = safe_path(root, source["path"])
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != source["sha256"]:
        raise ValueError(f"calc parameters: source hash mismatch {source['path']}")
    return raw.decode("utf-8")


def confirmed_failure(spec):
    """Explicit player confirmations supplement source tables, never rewrite them."""
    confirmation = spec['source'][0].get('confirmations', {}).get('failure_behavior')
    if confirmation is None:
        return 'unknown'
    if not isinstance(confirmation, dict) or set(confirmation) != {'basis', 'confirmed_at', 'value', 'statement'} \
            or confirmation['basis'] != 'user_confirmed' or confirmation['value'] != 'retain_level' \
            or not isinstance(confirmation['statement'], str) or not confirmation['statement'].strip() \
            or date.fromisoformat(confirmation['confirmed_at']).isoformat() != confirmation['confirmed_at'] \
            or spec['field_confidence'].get('failure_behavior') != 'confirmed':
        raise ValueError('calc parameters: invalid failure confirmation')
    return confirmation['value']


def extract_values(spec, data_dir, root_dir):
    """Re-read reviewed source cells at generation, including merged HTML cells."""
    source = spec["source"][0]
    text = source_text(source, data_dir, root_dir)
    kind = spec["values"]["type"]
    if source["input"] == "crawl":
        grid = tables(text)[source["table_index"]] if "table_index" in source else None
    if kind == "encrypt_probability":
        grids = tables(text)
        if grids[2][0] != ["インクリ回数", "確率"] or grids[2][-1][0] != "12+":
            raise ValueError("calc parameters: changed encrypt probability table")
        # The mode table (grids[1]) lists every mode's probability in the
        # same column as エタインクリ. The four legacy modes destroy the
        # equipment on failure; their protection caps are from the Korean
        # official probability page recorded as the corroborating source
        # (JP Wiki lists the same probabilities), observed 2026-12-25.
        legacy = {"ロードのインクリ": 60, "加護のインクリ": 50,
                  "祝福のインクリ": 40, "王室のインクリ": 30}
        modes = {
            "ビアヌのインクリ": {
                "rows": [{"stage": int(r[0].rstrip("+")),
                          "probability": parse_probability(r[1])} for r in grids[2][1:]],
                "applicability": "enchantable_equipment"},
            "エタインクリ": {
                "rows": [{"stage": 0, "probability": parse_probability(
                    next(r[2] for r in grids[1] if r[0] == "エタインクリ"))}],
                "applicability": "eta_level_required"}}
        for name, cap in legacy.items():
            row = next((r for r in grids[1] if r[0] == name), None)
            if row is None:
                raise ValueError(f"calc parameters: missing encrypt mode {name}")
            modes[name] = {
                "rows": [{"stage": 0, "probability": parse_probability(row[2])}],
                "applicability": "enchantable_equipment",
                "destruction_on_failure": True, "protection_cap": cap}
        return {"type": kind, "modes": modes, "failure_behavior": "retain_level"}
    if kind == "siena_options":
        rows = []
        for name, span, probability, *_ in grid[1:]:
            ends = span.rstrip("%").split("〜")
            rows.append({"name": name, "min": str(Decimal(ends[0])),
                         "max": str(Decimal(ends[-1])),
                         "unit": "percent" if span.endswith("%") else "points",
                         "probability": parse_probability(probability)})
        # Slot/reroll facts: JP official developer note and reroll item notice,
        # observed 2026-12-25. Band step/distribution and renormalisation
        # after excluding an existing type remain unresolved.
        return {"type": kind, "rows": rows, "slots_at_amplification": [3, 7, 10],
                "max_slots": 3, "duplicate_same_type": False,
                "reroll": [{"item": "還流の書", "scope": "all_slots", "price_nexon_points": 90},
                           {"item": "精還の書", "scope": "selected_slot", "price_nexon_points": 200}],
                "unresolved": ["band_step_and_distribution",
                               "excluded_type_probability_renormalization",
                               "reroll_item_count_and_additional_cost",
                               "evasion_option_presence"],
                "failure_behavior": "not_applicable"}
    if kind == "siena_amplification":
        rows = []
        for stage, powder, soul, seed, probability, *_ in grid[2:]:
            before, after = map(int, stage.split("→"))
            rows.append({"from": before, "to": after, "ヒンデンの粉": quantity(powder),
                         "職人の魂": quantity(soul), "seed_cost": number(seed),
                         "probability": parse_probability(probability)})
        return {"type": kind, "rows": rows, "currency": "SEED",
                "failure_behavior": confirmed_failure(spec)}
    if kind == "core_enhancement":
        rows = []
        for index, r in enumerate(grid[3:]):  # initial unenhanced state is not an attempt
            rows.append({"from": index, "to": index + 1,
                         "evolution": int(r[0].replace("進化", "")),
                         "enhancement": int(r[1].replace("強化", "")),
                         "core_powder": quantity(r[5]), "core_crystal": quantity(r[6]),
                         "seed_cost": number(r[7]),
                         "probability_mercurial_abyss": parse_probability(r[8]),
                         "probability_other": parse_probability(r[9])})
        # Auxiliary cost rule from JP Tale Wiki テシスコア, observed
        # 2026-12-25: powder/crystal/SEED are floor(base / 2). Magic defence
        # and experience cores are not auxiliary for this rule.
        return {"type": kind, "core_class": "attack", "rows": rows,
                # Dungeon category 0 is マーキュリアル洞窟・アビス, 1 is other;
                # the rule binding must keep this column order.
                "dungeon_category_probability_fields":
                    ["probability_mercurial_abyss", "probability_other"],
                "auxiliary_abilities": ["物理防御力", "回避率補正", "敏捷性補正", "命中率補正"],
                "auxiliary_cost_transform": "floor(base/2)",
                "auxiliary_cost_fields": ["core_powder", "core_crystal", "seed_cost"],
                "excluded_from_auxiliary": ["魔法防御力", "経験値獲得量"],
                "currency": "SEED", "failure_behavior": confirmed_failure(spec)}
    if kind == "equipment_enhancement":
        if spec["region"] == "kr_reference":
            embedded = json.loads(text)["apply_talesdb_simulators"]["SECTIONS"]
            grid = tables(embedded["system-2d9008870b"])[0]
            rows = [{"from": int(r[0].split("→")[0].strip("+")),
                     "to": int(r[0].split("→")[1].strip("+")),
                     "probability": parse_probability(r[1]), "輝く強化の石": number(r[2]),
                     "seed_cost": number(r[3])} for r in grid[1:]]
        else:
            rows = [{"from": int(r[0].strip("+")) - 1, "to": int(r[0].strip("+")),
                     "seed_cost": number(r[2]), "輝く強化の石": number(r[3]),
                     "probability": parse_probability(r[4])} for r in grid[1:]]
        return {"type": kind, "equipment_level": 310, "rows": rows,
                "currency": "SEED", "failure_behavior": "retain_level"}
    if kind == "weekly_seed":
        impacts = [i["statement"] for e in json.loads(text)["events"]
                   for i in e["impacts"] if i["target"] == "Elso"]
        joined = "\n".join(impacts)
        all_impacts = "\n".join(i["statement"] for e in json.loads(text)["events"]
                                for i in e["impacts"])
        base = re.search(r"基本(\d+億)", joined)
        maximum = re.search(r"最大(\d+億)", joined)
        separate = re.search(r"週(\d+億)枠", joined)
        bonus = re.search(r"最大\+(\d+億)", all_impacts)
        if not all((base, maximum, separate, bonus)):
            raise ValueError("calc parameters: missing weekly SEED source components")
        return {"type": kind, "base": number(base[1]),
                "corridor_bonus": number(bonus[1]), "with_corridor": number(maximum[1]),
                "separate": number(separate[1]),
                "currency": "SEED", "failure_behavior": "not_applicable"}
    if kind == "eta_growth":
        rows = []
        for r in grid[3:]:
            before = int(r[0].split()[0])
            if before == 100:  # no invented 100 -> 101 transition
                continue
            materials = {}
            for cell in r[3:6]:
                if cell == "-":
                    continue
                for part in cell.split(" + "):
                    name, material_quantity = part.rsplit(" ", 1)
                    materials[name] = number(material_quantity)
            rows.append({"from": before, "to": before + 1,
                         "experience": number(r[1]), "seed_cost": number(r[2]),
                         "materials": materials})
        if "summary_table_index" in source:
            # An independent aggregate table catches rowspan/column mistakes.
            summary = tables(text)[source["summary_table_index"]]
            for aggregate in summary[1:]:
                match = re.fullmatch(r"(\d+)→(\d+)", aggregate[0])
                if not match or int(match[2]) > 100:
                    continue
                start, end = map(int, match.groups())
                selected = [r for r in rows if start <= r["from"] < end]
                counts = Counter()
                for row in selected:
                    counts.update(row["materials"])
                if sum(r["experience"] for r in selected) != number(aggregate[1]) \
                        or sum(r["seed_cost"] for r in selected) != number(aggregate[2]) \
                        or any(counts[name] != quantity(aggregate[column], allow_blank=True)
                               for column, name in enumerate(summary[0][3:10], 3)):
                    raise ValueError(f"calc parameters: eta aggregate mismatch {aggregate[0]}")
        return {"type": kind, "max_level": 100, "rows": rows,
                "currency": "SEED", "failure_behavior": "not_applicable"}
    if kind == "equipment_stats":
        data = json.loads(text)
        attrs = data["entity"]["attributes"]
        stats = {}
        for name, span in attrs["stats"].items():
            minimum, maximum = map(int, span.split("-"))
            stats[name] = {"min": minimum, "max": maximum}
        return {"type": kind, "required_level": attrs["requiredLevel"],
                "stats": stats, "failure_behavior": "not_applicable"}
    if kind == "skill_stats":
        matches = [r for r in perf_rows(text) or [] if r[0] == source["skill_name"]]
        if len(matches) != 1:
            raise ValueError("calc parameters: ambiguous/missing skill source row")
        r = matches[0]
        attack = re.fullmatch(r"([0-9.]+)%x(\d+)", r[8])
        critical = re.fullmatch(r"([0-9.]+)x", r[9])
        if not attack or not critical:
            raise ValueError("calc parameters: unrecognized skill values")
        return {"type": kind, "name": r[0], "dependency": r[2],
                "skill_level": number(r[7]), "power_percent": attack[1],
                "hit_count": int(attack[2]), "critical_multiplier": critical[1],
                "failure_behavior": "not_applicable"}
    if kind == "equipment_materials":
        document = json.loads(text)
        return {"type": kind, "recipes": document["recipes"],
                "coverage": document["coverage"],
                "failure_behavior": "not_applicable"}
    if kind == "equipment_master":
        # Canonical equipment master shared by the equipment planner, the
        # encrypt calculator, the simulator presets, and chat name filling.
        # Unknown caps/fees stay null; they are never inferred here.
        document = json.loads(text)
        return {"type": kind, "coverage": document["coverage"],
                "equipment": document["equipment"],
                "failure_behavior": "not_applicable"}
    if kind == "skill_stats_table":
        # Attack-skill performance table values at the listed skill level,
        # extracted from the saved character skill pages (2026-11-04 crawl).
        # Level-by-level detail tables carry older values and are not mixed.
        document = json.loads(text)
        return {"type": kind, "coverage": document["coverage"],
                "skills": document["skills"],
                "failure_behavior": "not_applicable"}
    if kind == "monster_agi":
        # Monster AGI from the saved hunting-ground list and monster pages
        # (2026-11-04 crawl). Rows without a fixed AGI keep agi_total null;
        # the total is never inferred from the base value alone.
        document = json.loads(text)
        return {"type": kind, "coverage": document["coverage"],
                "formula": document["formula"],
                "monsters": document["monsters"],
                "failure_behavior": "not_applicable"}
    if kind == "combat_buffs":
        # Combat buff categories: official buff-category limits with
        # Tale Wiki status-page buff values (observed 2026-12-25).
        document = json.loads(text)
        section = document["combat"]
        return {"type": kind, "kind": "combat",
                "composition": section["composition"],
                "categories": section["categories"],
                "failure_behavior": "not_applicable"}
    if kind == "buff_composition":
        # Canonical JP buff table transcribed from Tale Wiki 計算式まとめ
        # (observed 2026-12-25). Blocks are that table's classification
        # reading, not an official category publication; unknown-value and
        # off-table buffs are deliberately absent.
        document = json.loads(text)
        section = document[spec["values"]["kind"]]
        return {"type": kind, "kind": spec["values"]["kind"], **section,
                "failure_behavior": "not_applicable"}
    if kind in ("siena_reference", "core_reference"):
        # Preserve the four aggregate groups from the existing Korean table.
        embedded = json.loads(text)["apply_talesdb_simulators"]["SECTIONS"]
        if kind == "core_reference":
            grid = tables(embedded["system-1a700ab9f0"])[0]
            groups = []
            for label, probabilities, failure in grid[1:]:
                ps = [parse_probability(v) for v in probabilities.split("／")]
                direction = {"—": "not_applicable", "下落": "down", "維持": "unchanged"}[failure]
                interval = re.fullmatch(r"進化(\d+)段階(\d+)強化〜進化(\d+)段階(\d+)強化", label)
                boundary = re.fullmatch(r"進化(\d+)段階(\d+)強化→進化(\d+)段階(\d+)強化", label)
                if interval or boundary:
                    e1, h1, e2, h2 = map(int, (interval or boundary).groups())
                    groups.append({"kind": "range" if interval else "transition",
                                   "from": {"evolution": e1, "enhancement": h1},
                                   "to": {"evolution": e2, "enhancement": h2},
                                   "probability": ps[0], "failure_direction": direction})
                else:
                    stage = re.fullmatch(r"進化(\d+)段階 (.+)強化", label)
                    pairs = [tuple(map(int, pair)) for pair in re.findall(r"(\d+)→(\d+)", stage[2])]
                    if len(pairs) != len(ps):
                        raise ValueError("calc parameters: mismatched Korean core rows")
                    groups.append({"kind": "transitions", "transitions": [
                        {"from": {"evolution": int(stage[1]), "enhancement": before},
                         "to": {"evolution": int(stage[1]), "enhancement": after},
                         "probability": probability, "failure_direction": direction}
                        for (before, after), probability in zip(pairs, ps)]})
            return {"type": kind, "groups": groups, "failure_behavior": "unknown"}
        # This is a source record, not a new rule or an inferred material count.
        paragraph = re.sub(r"<[^>]*>", "", embedded["system-5c8da8026e"])
        values = re.findall(r"(\d+)→(\d+)段階(?:まで)?(\d+)%", paragraph)
        return {"type": kind,
                "reported_ranges": [{"from": int(a), "to": int(b),
                                     "probability": parse_probability(p + "%")} for a, b, p in values],
                "failure_behavior": "unknown"}
    raise ValueError(f"calc parameters: unsupported values type {kind}")


def default_eligible(spec):
    return (spec["region"] == "jp" and spec["status"] == "ready"
            and spec["confidence"] in ("confirmed", "observed")
            and all(c in ("confirmed", "observed") for c in spec["field_confidence"].values())
            and spec["values"]["failure_behavior"] != "unknown")


def validate_values(spec):
    values = spec["values"]
    if values.get("failure_behavior") not in FAILURE:
        raise ValueError("calc parameters: failure_behavior is required")
    if values["failure_behavior"] == "unknown" and spec["status"] != "blocked":
        raise ValueError("calc parameters: unknown failure behavior must block defaults")
    def check_probabilities(value):
        if isinstance(value, dict):
            for key, child in value.items():
                if key.startswith("probabilit"):
                    for candidate in child if isinstance(child, list) else [child]:
                        try:
                            probability = Decimal(candidate)
                        except (InvalidOperation, TypeError, ValueError):
                            raise ValueError("calc parameters: invalid probability") from None
                        if not probability.is_finite() or not 0 <= probability <= 1:
                            raise ValueError("calc parameters: probability outside [0, 1]")
                else:
                    check_probabilities(child)
        elif isinstance(value, list):
            for child in value:
                check_probabilities(child)
    check_probabilities(values)
    for row in values.get("rows", []):
        if "min" in row and Decimal(row["min"]) > Decimal(row["max"]):
            raise ValueError("calc parameters: reversed range")
    if values["type"] == "siena_options":
        if sum((Decimal(r["probability"]) for r in values["rows"]), Decimal(0)) != 1:
            raise ValueError("calc parameters: exclusive probabilities must sum to one")
        by_name = {}
        for row in values["rows"]:
            if row["name"] in by_name and Decimal(row["min"]) <= by_name[row["name"]]:
                raise ValueError("calc parameters: overlapping/nonmonotonic ranges")
            by_name[row["name"]] = Decimal(row["max"])
    if values["type"] == "buff_composition":
        # Category-A composition is exact integer arithmetic in both engines:
        # multiplier = (100 + sum(add_percent)) / 100 as a rational. A
        # fractional or negative add_percent would silently reintroduce
        # binary floating point into that conversion, so reject it here.
        if values.get("category") != "A" or values.get("kind") not in ("experience", "rare") \
                or not isinstance(values.get("blocks"), list) or not values["blocks"]:
            raise ValueError("calc parameters: invalid buff composition")
        block_names, buff_names = set(), set()
        for block in values["blocks"]:
            if not isinstance(block, dict) or set(block) != {"block", "buffs"} \
                    or not isinstance(block["block"], str) or not block["block"] \
                    or block["block"] in block_names \
                    or not isinstance(block["buffs"], list) or not block["buffs"]:
                raise ValueError("calc parameters: invalid buff block")
            block_names.add(block["block"])
            for buff in block["buffs"]:
                if not isinstance(buff, dict) or set(buff) != {"name", "add_percent"} \
                        or not isinstance(buff["name"], str) or not buff["name"] \
                        or buff["name"] in buff_names \
                        or type(buff["add_percent"]) is not int or buff["add_percent"] < 0:
                    raise ValueError("calc parameters: buff add_percent must be a unique non-negative integer")
                buff_names.add(buff["name"])
    if values["type"] == "combat_buffs":
        categories = values.get("categories")
        if not isinstance(categories, list) or not categories:
            raise ValueError("calc parameters: invalid combat buffs")
        category_names, buff_names = set(), set()
        for category in categories:
            if not isinstance(category, dict) \
                    or set(category) != {"category", "label", "cap_percent", "buffs"} \
                    or category["category"] in category_names \
                    or not category["buffs"] \
                    or not (category["cap_percent"] is None
                            or type(category["cap_percent"]) is int
                            and category["cap_percent"] > 0):
                raise ValueError("calc parameters: invalid combat buff category")
            category_names.add(category["category"])
            for buff in category["buffs"]:
                if not isinstance(buff, dict) \
                        or not {"name", "add_percent"} <= set(buff) <= {"name", "add_percent", "exclusive_group", "note"} \
                        or buff["name"] in buff_names \
                        or type(buff["add_percent"]) is not int or buff["add_percent"] < 0:
                    raise ValueError("calc parameters: invalid combat buff")
                buff_names.add(buff["name"])
    if values["type"] == "equipment_materials":
        recipes = values.get("recipes")
        if not isinstance(recipes, list) or not recipes or not values.get("coverage"):
            raise ValueError("calc parameters: invalid equipment materials")
        names = set()
        for recipe in recipes:
            if not isinstance(recipe, dict) or set(recipe) != {"name", "part", "route_type", "materials"} \
                    or not recipe["name"] or recipe["name"] in names or not recipe["materials"]:
                raise ValueError("calc parameters: invalid equipment recipe")
            names.add(recipe["name"])
            for material in recipe["materials"]:
                if not isinstance(material, dict) or set(material) != {"name", "quantity"} \
                        or not material["name"] or type(material["quantity"]) is not int \
                        or material["quantity"] <= 0:
                    raise ValueError("calc parameters: invalid equipment material")
    if values["type"] == "equipment_master":
        equipment = values.get("equipment")
        if not isinstance(equipment, list) or not equipment or not values.get("coverage"):
            raise ValueError("calc parameters: invalid equipment master")
        ids = set()
        for row in equipment:
            # weapon_type (from the Item/武器/<武器種> source pages) is
            # present on weapon rows only; every weapon row carries it.
            if not isinstance(row, dict) or set(row) != {
                    "id", "name", "slot", "level", "characters", "base", "caps",
                    "mix", "bianuFee", "etaFee", "eta", "upgradable", "source"} | (
                    {"weapon_type"} if isinstance(row, dict)
                    and row.get("slot") == "weapon" else set()) | (
                    {"image"} if isinstance(row, dict) and "image" in row else set()) \
                    or isinstance(row, dict) and row.get("slot") == "weapon" and (
                        not isinstance(row.get("weapon_type"), str)
                        or not row["weapon_type"].strip()) \
                    or not row["id"] or row["id"] in ids or not row["name"] \
                    or row["slot"] not in ("weapon", "armor", "head", "face", "body",
                                           "sub", "hand", "feet", "effect", "artifact") \
                    or type(row["level"]) is not int or row["level"] <= 0 \
                    or type(row["mix"]) is not int or not 1 <= row["mix"] <= 4 \
                    or not isinstance(row["characters"], list) \
                    or not isinstance(row["eta"], bool) \
                    or not isinstance(row["upgradable"], bool):
                raise ValueError("calc parameters: invalid equipment master row")
            ids.add(row["id"])
            for field in ("base", "caps"):
                stats = row[field]
                if not isinstance(stats, dict) or set(stats) != {"S", "H", "I", "M"} \
                        or any(v is not None and (type(v) is not int or v < 0)
                               for v in stats.values()):
                    raise ValueError("calc parameters: invalid equipment master stats")
            for field in ("bianuFee", "etaFee"):
                if row[field] is not None and (type(row[field]) is not int or row[field] < 0):
                    raise ValueError("calc parameters: invalid equipment master fee")
    if values["type"] == "skill_stats_table":
        skills = values.get("skills")
        if not isinstance(skills, list) or not skills or not values.get("coverage"):
            raise ValueError("calc parameters: invalid skill stats table")
        for row in skills:
            if not isinstance(row, dict) \
                    or not {"character", "category", "name", "dependency",
                            "skill_level", "power_percent", "hit_count",
                            "critical_multiplier", "parse_status",
                            "total_check", "source"} <= set(row) \
                    or not row["character"] or not row["name"] \
                    or type(row["skill_level"]) is not int or row["skill_level"] <= 0 \
                    or type(row["hit_count"]) is not int or row["hit_count"] <= 0 \
                    or row["parse_status"] not in ("ok", "variant") \
                    or row["total_check"] not in ("ok", "mismatch", "uncheckable"):
                raise ValueError("calc parameters: invalid skill stats row")
            for field in ("power_percent", "critical_multiplier"):
                try:
                    if Decimal(row[field]) <= 0:
                        raise ValueError("calc parameters: invalid skill stats value")
                except (InvalidOperation, TypeError):
                    raise ValueError("calc parameters: invalid skill stats value") from None
    if values["type"] == "monster_agi":
        monsters = values.get("monsters")
        if not isinstance(monsters, list) or not monsters or not values.get("coverage") \
                or not isinstance(values.get("formula"), dict):
            raise ValueError("calc parameters: invalid monster AGI")
        for row in monsters:
            if not isinstance(row, dict) \
                    or set(row) != {"name", "context", "section", "level",
                                    "agi_base", "agi_fixed", "agi_total",
                                    "agi_approx", "hp", "source_url", "source_page"} | (
                                    {"image"} if isinstance(row, dict) and "image" in row else set()) \
                    or not row["name"] or not isinstance(row["agi_approx"], bool):
                raise ValueError("calc parameters: invalid monster AGI row")
            for field in ("agi_base", "agi_fixed", "agi_total", "hp", "level"):
                if row[field] is not None and (type(row[field]) is not int or row[field] < 0):
                    raise ValueError("calc parameters: invalid monster AGI value")
            if row["agi_base"] is not None and row["agi_fixed"] is not None \
                    and row["agi_total"] is not None \
                    and row["agi_base"] + row["agi_fixed"] != row["agi_total"]:
                raise ValueError("calc parameters: monster AGI total mismatch")
    if values["type"] in ("siena_amplification", "equipment_enhancement", "eta_growth"):
        steps = [(r["from"], r["to"]) for r in values["rows"]]
        if not steps or any(b != a + 1 for a, b in steps) \
                or any(steps[i][1] != steps[i+1][0] for i in range(len(steps)-1)):
            raise ValueError("calc parameters: discontinuous/nonmonotonic transitions")
        if values["type"] == "eta_growth" and steps != [(n, n+1) for n in range(1, 100)]:
            raise ValueError("calc parameters: eta must cover 1 -> 100 only")


def read_parameters(data_dir, root_dir):
    path = Path(data_dir) / "calc/parameters/sets.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    specs = data.get("parameter_sets")
    if not isinstance(specs, list) or not specs:
        raise ValueError("calc parameters: zero parameter sets")
    registry_keys = {r["stable_key"] for r in read_registry(data_dir)}
    seen = set()
    for spec in specs:
        if not isinstance(spec, dict) or set(spec) != set(PARAMETER_FIELDS):
            raise ValueError("calc parameters: unexpected/missing fields")
        for field, kind in PARAMETER_FIELDS.items():
            # entity_refs may be empty for sets with no attachment target
            # (equipment master, skill stats, monster AGI, materials).
            if not isinstance(spec[field], kind) or not spec[field] \
                    and field not in ("blocked_reasons", "entity_refs"):
                raise ValueError(f"calc parameters: invalid {field}")
        if spec["id"] in seen or spec["rule_id"] not in registry_keys:
            raise ValueError("calc parameters: duplicate ID/unregistered rule target")
        seen.add(spec["id"])
        if spec["region"] not in REGIONS or not spec["id"].startswith(spec["region"] + ":"):
            raise ValueError("calc parameters: invalid/mismatched region")
        if spec["confidence"] not in CONFIDENCE \
                or any(c not in (*CONFIDENCE, None) for c in spec["field_confidence"].values()):
            raise ValueError("calc parameters: invalid confidence")
        if spec["status"] not in ("ready", "blocked") \
                or bool(spec["blocked_reasons"]) != (spec["status"] == "blocked"):
            raise ValueError("calc parameters: invalid blocked status/reasons")
        if date.fromisoformat(spec["observed_at"]).isoformat() != spec["observed_at"]:
            raise ValueError("calc parameters: invalid observed_at")
        if any(not isinstance(key, str) or not key for key in spec["entity_refs"]):
            raise ValueError("calc parameters: invalid entity_refs")
        if spec["observed_at"] != spec["source"][0].get("snapshot"):
            raise ValueError("calc parameters: observed_at must preserve source snapshot date")
        for index, source in enumerate(spec["source"]):
            if not isinstance(source, dict) or source.get("original_region") not in ("jp", "kr") \
                    or source.get("type") not in ("talewiki", "existing", "external"):
                raise ValueError("calc parameters: invalid source provenance")
            # Only the primary source (source[0]) is extracted into values,
            # so JP equivalence is required there. Later sources are
            # corroborating references and must still declare provenance.
            if index == 0 and spec["region"] == "jp" and source["original_region"] == "kr":
                eq = source.get("jp_equivalence")
                if not isinstance(eq, dict) or eq.get("basis") != "user_confirmed" \
                        or not eq.get("confirmed_at") or not eq.get("scope"):
                    raise ValueError("calc parameters: Korean source needs confirmed JP equivalence")
        if spec["status"] == "ready" and spec["region"] == "jp" and not default_eligible(spec):
            raise ValueError("calc parameters: unverified ready JP defaults")
        validate_values(spec)
        expected = extract_values(spec, data_dir, root_dir)
        if canonical_json(spec["values"]) != canonical_json(expected):
            raise ValueError(f"calc parameters: source values mismatch {spec['id']}")
    counts = Counter(s["region"] for s in specs)
    if any(not counts[region] for region in REGIONS):
        raise ValueError("calc parameters: zero JP or Korean reference sets")
    present = {s["values"]["type"] for s in specs if s["region"] == "jp"}
    if set(PRIORITY_TYPES) - present:
        raise ValueError("calc parameters: missing priority JP target")
    binding_types = Counter(key.split(":")[0] for spec in specs if spec["region"] == "jp"
                            for key in spec["entity_refs"])
    if any(not binding_types[kind] for kind in STARTED_ENTITY_TYPES):
        raise ValueError("calc parameters: zero bindings for a started entity type")
    return specs


def documents(knowledge_dir):
    from snapshot_from_entities import assign_stable_keys, load_input
    docs, *_ = load_input(Path(knowledge_dir) / "views")
    assign_stable_keys(docs, {"slug_collisions": []})
    return {d.stable_key: d for d in docs}


def payload(spec):
    return {**spec, "eligible_for_default": default_eligible(spec)}


def failure_confirmation(spec):
    """The user-confirmed failure statement, or None for source-only data."""
    confirmation = spec["source"][0].get("confirmations", {}).get("failure_behavior")
    if confirmation is None:
        return None
    confirmed_failure(spec)  # validate shape/basis/date before trusting it
    return confirmation


def simulator_guidance(data_dir, specs):
    """Guidance lives in entity attributes, not in view document blocks.

    failureBasis keeps the evidence kinds apart: a user confirmation
    (シエナ増幅・テシスコア) is not a statement read from the source table,
    and a source-observed retain_level (装備強化・インクリ) is not upgraded
    to a user confirmation.
    """
    registry = {r["stable_key"]: r for r in read_registry(data_dir)}
    # Ready calculator rules have no simulator_id; guidance is keyed by
    # ruleId alone. Blocked rules get no entity guidance here: their
    # specification is decided separately and must not be implied ready.
    rules_path = Path(data_dir) / "calc" / "rules" / "entries.json"
    ready = {}
    if rules_path.exists():
        for rule in json.loads(rules_path.read_text(encoding="utf-8")).get("rules", []):
            if rule.get("status") == "ready" and rule.get("guidance") == "simulator":
                ready[rule["id"]] = rule
    guidance = {}
    for spec in specs:
        if spec["region"] != "jp" or spec["rule_id"] not in ready:
            continue
        entry = registry.get(spec["rule_id"], {})
        simulator_id = entry.get("simulator_id")
        for key in spec["entity_refs"]:
            # ruleName distinguishes several guidances on one entity in
            # search/view; inputs carries handoff initial values (none are
            # defaulted here, so it stays empty until a caller supplies them).
            item = {"ruleId": spec["rule_id"],
                    "ruleName": ready[spec["rule_id"]].get("name") or spec["rule_id"],
                    "inputs": {}}
            if simulator_id:
                item["simulatorId"] = simulator_id
            if spec["values"].get("failure_behavior") == "retain_level":
                confirmation = failure_confirmation(spec)
                item["failureBehavior"] = "retain_level"
                if confirmation is not None:
                    item["failureBasis"] = "user_confirmed"
                    item["failureStatement"] = confirmation["statement"]
                else:
                    item["failureBasis"] = "source_observed"
                    item["failureStatement"] = "失敗しても段階は維持されます。"
            items = guidance.setdefault(key, [])
            if item not in items:
                items.append(item)
    # Ready rules without a parameter set (hit, cumulative probability)
    # still guide from their rule entity_refs.
    for rule_id, rule in ready.items():
        for key in rule.get("entity_refs", []):
            item = {"ruleId": rule_id,
                    "ruleName": rule.get("name") or rule_id,
                    "inputs": {}}
            if rule.get("simulator_id"):
                item["simulatorId"] = rule["simulator_id"]
            items = guidance.setdefault(key, [])
            if not any(existing["ruleId"] == rule_id for existing in items):
                items.append(item)
    return guidance


FAILURE_SECTION = "失敗時の扱い"
FAILURE_SUBHEADING = "失敗時の段階維持（ユーザー確認）"


def failure_section_blocks(specs):
    """Knowledge-body blocks for user-confirmed failure behaviour.

    Attributes alone do not reach the rendered body, search chunks, or RAG
    context, so the confirmed statement is also written into the entity
    document sections (the chunk source). Only user-confirmed sets are
    written this way; source-observed failure behaviour stays in the
    parameter data and guidance attributes, without a body claim that
    would blur which evidence it rests on.
    """
    wanted = {}
    for spec in specs:
        if spec["region"] != "jp":
            continue
        confirmation = failure_confirmation(spec)
        if confirmation is None:
            continue
        text = (f"{confirmation['statement']}"
                f"原文の表に失敗時挙動の明示はなく、{confirmation['confirmed_at']}に"
                "ユーザー確認済みの前提である。期待値の計算もこの前提で出す。")
        block = {"sub": FAILURE_SUBHEADING, "text": text}
        for key in spec["entity_refs"]:
            wanted.setdefault(key, []).append(block)
    return wanted


def is_failure_section_block(block):
    # Recognise both the readable subheading and the older marker form so
    # seed documents carrying either are replaced, not duplicated.
    return isinstance(block, dict) and (
        block.get("sub") == FAILURE_SUBHEADING
        or str(block.get("sub", "")).startswith("calc:failure-behavior:"))


def apply_failure_sections(doc, blocks):
    """Replace only our marked blocks; leave authored sections untouched."""
    sections = doc.doc.get("sections")
    if not isinstance(sections, dict):
        return False
    existing = sections.get(FAILURE_SECTION)
    kept = [b for b in existing if not is_failure_section_block(b)] \
        if isinstance(existing, list) else []
    merged = kept + blocks
    if merged:
        sections[FAILURE_SECTION] = merged
    else:
        sections.pop(FAILURE_SECTION, None)
    return True


def failure_section_blocks_of(doc):
    sections = doc.doc.get("sections")
    if not isinstance(sections, dict):
        return None
    existing = sections.get(FAILURE_SECTION)
    if not isinstance(existing, list):
        return []
    return [b for b in existing if is_failure_section_block(b)]


def entity_images(data_dir):
    """Name -> distributed image path from the image registry, if present.

    Mapped equipment/skill/monster rows win; every other entity falls back
    to an exact attachment filename-stem match so item entities beyond the
    masters still get an icon. Unmatched entities get no icon.
    """
    path = Path(data_dir) / "images" / "registry.json"
    if not path.exists():
        return {}
    registry = json.loads(path.read_text(encoding="utf-8"))
    images = {}
    for ref in registry.get("references", []):
        stem = Path(ref.get("src", "")).stem
        if stem and ref.get("path"):
            images.setdefault(stem, ref["path"])
    for rows in registry.get("mapped", {}).values():
        for row in rows:
            if row.get("name") and row.get("image"):
                images[row["name"]] = row["image"]
    return images


def apply_parameters(data_dir, knowledge_dir, root_dir):
    specs = read_parameters(data_dir, root_dir)
    docs = documents(knowledge_dir)
    wanted = {}
    guidance = simulator_guidance(data_dir, specs)
    failure_blocks = failure_section_blocks(specs)
    images = entity_images(data_dir)
    for spec in specs:
        for key in spec["entity_refs"]:
            if key not in docs:
                raise ValueError(f"calc parameters: unresolved entity {key}")
            if spec["region"] == "jp":
                wanted.setdefault(key, []).append(payload(spec))
    # Replace, including removed bindings; never let a previous generation linger.
    for key, doc in docs.items():
        attrs = doc.entity.get("attributes", {})
        image = images.get(doc.name)
        if key not in wanted and key not in guidance and "calc_parameters" not in attrs and "simulator_guidance" not in attrs \
                and not failure_section_blocks_of(doc) and attrs.get("image") == image:
            continue
        apply_failure_sections(doc, failure_blocks.get(key, []))
        if key in wanted:
            doc.entity.setdefault("attributes", {})["calc_parameters"] = wanted[key]
        else:
            attrs.pop("calc_parameters", None)
        # Guidance may exist without parameters (ready calculator rules).
        if guidance.get(key):
            doc.entity.setdefault("attributes", {})["simulator_guidance"] = guidance[key]
        else:
            doc.entity.get("attributes", {}).pop("simulator_guidance", None)
        if image:
            doc.entity.setdefault("attributes", {})["image"] = image
        else:
            doc.entity.get("attributes", {}).pop("image", None)
        doc.path.write_text(json.dumps(doc.doc, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"calc_parameters_matched": sum(len(v) for v in wanted.values()),
            "parameter_sets": len(specs), "entities_matched": len(wanted)}


def verify_parameters(data_dir, knowledge_dir, root_dir):
    specs = read_parameters(data_dir, root_dir)
    docs = documents(knowledge_dir)
    wanted = {}
    for spec in specs:
        for key in spec["entity_refs"]:
            if key not in docs:
                raise ValueError(f"calc parameters: unresolved entity {key}")
            if spec["region"] == "jp":
                wanted.setdefault(key, []).append(payload(spec))
    guidance = simulator_guidance(data_dir, specs)
    failure_blocks = failure_section_blocks(specs)
    images = entity_images(data_dir)
    for key, doc in docs.items():
        actual = doc.entity.get("attributes", {}).get("calc_parameters", [])
        if canonical_json(actual) != canonical_json(wanted.get(key, [])):
            raise ValueError(f"calc parameters: missing/changed/Korean entity values {key}")
        actual_guidance = doc.entity.get("attributes", {}).get("simulator_guidance", [])
        if canonical_json(actual_guidance) != canonical_json(guidance.get(key, [])):
            raise ValueError(f"calc parameters: missing/changed simulator guidance {key}")
        actual_blocks = failure_section_blocks_of(doc)
        # Documents without sections (fixtures) carry attributes only; a
        # document with sections must carry the confirmed statement in its
        # body so search chunks and RAG context see it, not just guidance.
        if actual_blocks is not None and canonical_json(actual_blocks) != canonical_json(failure_blocks.get(key, [])):
            raise ValueError(f"calc parameters: missing/changed failure-behavior body {key}")
    return {"ok": True, "parameter_sets": len(specs),
            "by_region": dict(Counter(s["region"] for s in specs)),
            "blocked": [s["id"] for s in specs if s["status"] == "blocked"],
            "eligible_for_default": [s["id"] for s in specs if default_eligible(s)],
            "entities_matched": len(wanted),
            "bindings_by_type": dict(Counter(k.split(":")[0] for k in wanted))}
