"""Encrypt facts must reach direct snapshots, not only rendered HTML."""
import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('encrypt_probability', ROOT/'tools/talewiki/scripts/stages/apply_encrypt_probability.py')
stage = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stage)
PARAMETERS = json.loads((ROOT/'tools/talewiki/data/calc/parameters/sets.json').read_text())['parameter_sets']


class EncryptProbabilityTest(unittest.TestCase):
    def test_bianu_floor_eta_separate_and_success_count_in_generated_json(self):
        source = next(s for s in PARAMETERS if s['id'] == 'jp:encrypt-probability')
        modes = source['values']['modes']
        self.assertEqual(modes['ビアヌのインクリ']['rows'][-1], {'stage':12, 'probability':'0.0001'})
        self.assertEqual(modes['エタインクリ']['rows'], [{'stage':0, 'probability':'0.01'}])
        items = stage.probability_items(source)
        rows = next(i['table'] for i in items if 'table' in i)
        self.assertIn(['ビアヌのインクリ','12以降','0.01%'], rows)
        self.assertIn(['エタインクリ','0以降','1%'], rows)
        self.assertTrue(any('20回成功' in i.get('text','') for i in items))
        self.assertTrue(any('エタレベル' in i.get('text','') for i in items))
        # Header + bianu 13 + eta 1 + the four legacy modes.
        self.assertIn(['ロードのインクリ','0以降','21%'], rows)
        self.assertIn(['王室のインクリ','0以降','36%'], rows)
        self.assertEqual(len(rows),19)

    def test_stage_updates_both_consumers_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            directory=root/'views/system';directory.mkdir(parents=True)
            for slug in ('system-e6e28b7552','system-9663016c02'):
                (directory/(slug+'.json')).write_text(json.dumps({'entity':{'sources':[]},'sections':{}}))
                (directory/(slug+'-view.html')).write_text('<body><div>'+stage.START+'old shared formula'+stage.END+'</div></body>')
            with patch.object(stage,'KNOWLEDGE',root),patch.object(stage,'read_parameters',return_value=copy.deepcopy(PARAMETERS)),patch('builtins.print'):
                stage.main()
                first={p.name:p.read_bytes() for p in directory.iterdir()}
                stage.main()
            self.assertEqual(first,{p.name:p.read_bytes() for p in directory.iterdir()})
            for slug in ('system-e6e28b7552','system-9663016c02'):
                doc=json.loads((directory/(slug+'.json')).read_text())
                self.assertIn(stage.SECTION,doc['sections'])
                self.assertEqual(len(doc['entity']['sources']),1)
                text=(directory/(slug+'-view.html')).read_text()
                self.assertEqual(text.count(stage.START),1)
                self.assertNotIn('old shared formula',text)

    def test_old_shared_formula_is_not_a_second_source(self):
        embedded=json.loads((ROOT/'tools/talewiki/data/context/talesdb-embedded.json').read_text())
        self.assertNotIn('apply_encrypt_probability',embedded)
