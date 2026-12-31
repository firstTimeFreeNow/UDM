import json, sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/talewiki/scripts"))
import image_registry as ir

class ImageRegistryTest(unittest.TestCase):
    def test_normalize_and_series(self):
        self.assertEqual(ir.normalize("†極・突き"), "極突き")
        self.assertEqual(ir.series_base("セイクリッド改アクィルス"), "アクィルス")
    def test_registry_coverage(self):
        reg = json.loads((ROOT / "tools/talewiki/data/images/registry.json").read_text())
        for kind in ("equipment", "skill", "monster"):
            c = reg["coverage"][kind]
            self.assertEqual(c["mapped"] + c["unmapped"], c["total"])
            self.assertGreater(c["mapped"], 0)
        for rows in reg["mapped"].values():
            for row in rows:
                self.assertTrue(row["image"].startswith("images/"))
    def test_masters_carry_image(self):
        master = json.loads((ROOT / "tools/talewiki/data/calc/parameters/equipment-master.json").read_text())
        self.assertTrue(any("image" in r for r in master["equipment"]))
if __name__ == "__main__":
    unittest.main()
