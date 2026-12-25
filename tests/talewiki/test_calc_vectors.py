"""Stage-five validation gates and independent expected-value generation."""
import copy
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'tools/talewiki/scripts'))
import calc_vectors as vectors
import pipeline
from verify import verify

DATA = ROOT/'tools/talewiki/data'


class CalcVectorsTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.data = self.root/'data'
        shutil.copytree(DATA/'calc', self.data/'calc')
        self.path = self.data/'calc/vectors/engine.json'
        self.original = json.loads(self.path.read_text())

    def write(self, document):
        self.path.write_text(json.dumps(document, ensure_ascii=False))

    def test_numeric_oracle_and_shared_case_coverage(self):
        cases = vectors.read_vectors(self.data)
        self.assertEqual(len(cases), 157)
        self.assertEqual(len(vectors.boundary_cases()), 60)
        outputs = vectors.probability_outputs(0.06376098137281204, 2)
        self.assertEqual(outputs['cumulative_probability'], '0.123456')
        self.assertEqual(vectors.probability_outputs(2.500000312500078e-7, 2)['cumulative_probability'], '0.000000')
        self.assertEqual(vectors.probability_outputs(0.5, 7)['cumulative_probability'], '0.992188')

    def test_empty_duplicate_missing_rule_and_boundary_cases_fail(self):
        variants = [{'cases': []}, {'cases': self.original['cases']*2},
                    {'cases': [c for c in self.original['cases'] if c['rule_id'] != 'calculator:eta']},
                    {'cases': [c for c in self.original['cases'] if not c['id'].startswith('rounding-boundary-')]}]
        for document in variants:
            self.write(document)
            with self.subTest(count=len(document['cases'])), self.assertRaises(ValueError):
                vectors.read_vectors(self.data)

    def test_coordinated_engine_errors_cannot_become_the_numeric_oracle(self):
        document = copy.deepcopy(self.original)
        case = next(c for c in document['cases'] if c['id'].startswith('rounding-boundary-0.1234565-2-'))
        case['outputs']['cumulative_probability'] = '0.123457'
        self.write(document)
        with self.assertRaisesRegex(ValueError, 'numeric mismatch'):
            vectors.read_vectors(self.data)

    def test_failed_cases_cannot_contain_fabricated_numbers(self):
        document = copy.deepcopy(self.original)
        next(c for c in document['cases'] if c['status'] == 'blocked')['outputs'] = {'cost': '1'}
        self.write(document)
        with self.assertRaisesRegex(ValueError, 'contains numbers'):
            vectors.read_vectors(self.data)

    def test_source_oracle_uses_original_summary_and_percent_cells_not_parameters(self):
        spans = [(1,20),(20,21),(21,40),(40,41),(41,60),(60,61),(61,80),(80,81),(81,90),(90,91),(91,100)]
        summary = [['レベル','経験値','Seed','素材A','素材B','素材C','素材D','素材E','素材F','素材G','備考']]
        summary += [[f'{a}→{b}','2億','3万','4個','-','','','','','',''] for a,b in spans]
        summary += [['100→101?','999億','999億','999個','-','','','','','','']]
        enhancement = [['段階','係数','費用','石','確率']]
        enhancement += [[f'+{stage}','unused','9,300,000','2','0.010%'] for stage in (13,14,15)]
        # Neither the numbers nor even material names exist in parameter.values.
        with mock.patch.object(vectors, 'source_text', return_value='local source'), \
             mock.patch.object(vectors, 'tables', side_effect=[['','',summary], ['']*14+[enhancement]]):
            cases = {c['id']: c for c in vectors.source_cases(self.data, self.root)}
        self.assertEqual(len(cases), 157)
        self.assertEqual(cases['source-eta-total']['outputs'],
                         {'experience':'2200000000','seed_cost':'330000','materials':{'素材A':'44'}})
        self.assertEqual(cases['source-enhance-12-13']['outputs'],
                         {'expected_trials':'10000.00','expected_seed_cost':'93000000000.00','expected_stones':'20000.00'})

    def test_source_hash_and_stored_expectation_changes_fail(self):
        raw = b'<table></table>'
        path = self.root/'crawl/archive/source.html'
        path.parent.mkdir(parents=True)
        path.write_bytes(raw)
        source = {'input':'crawl','path':'archive/source.html','sha256':hashlib.sha256(raw).hexdigest()}
        self.assertEqual(vectors.source_text(source, self.data, self.root), raw.decode())
        path.write_bytes(raw+b'changed')
        with self.assertRaisesRegex(ValueError, 'hash mismatch'):
            vectors.source_text(source, self.data, self.root)
        golden = [c for c in self.original['cases'] if c['id'].startswith('source-')]
        with mock.patch.object(vectors, 'source_cases', return_value=golden):
            self.assertTrue(vectors.verify_vectors(self.data, self.root)['ok'])
            changed = copy.deepcopy(self.original)
            next(c for c in changed['cases'] if c['id']=='source-eta-total')['outputs']['seed_cost']='1'
            self.write(changed)
            with self.assertRaisesRegex(ValueError, 'source table mismatch'):
                vectors.verify_vectors(self.data, self.root)

    def test_pipeline_counts_order_and_final_verifier_fail_closed(self):
        self.assertLess(pipeline.APPLY_ORDER.index('validate_calc_rules'), pipeline.APPLY_ORDER.index('validate_calc_vectors'))
        self.assertLess(pipeline.APPLY_ORDER.index('validate_calc_vectors'), pipeline.APPLY_ORDER.index('apply_kanjo_wave'))
        self.write({'cases': []})
        with mock.patch.object(pipeline, 'DATA', self.data), \
             mock.patch('calc_parameters.read_parameters', return_value=[]), \
             mock.patch('calc_rules.read_rules', return_value=[]), self.assertRaisesRegex(ValueError, 'empty'):
            pipeline.ingestion_counts_from_data()
        with mock.patch('calc_registry.verify_registry', return_value={'ok':True}), \
             mock.patch('calc_parameters.verify_parameters', return_value={'ok':True}), \
             mock.patch('calc_rules.verify_rules', return_value={'ok':True}):
            result = verify(self.root/'knowledge', {}, self.data, self.root)
        self.assertFalse(result['ok'])
        self.assertFalse(result['calc_vectors']['ok'])


if __name__ == '__main__':
    unittest.main()
