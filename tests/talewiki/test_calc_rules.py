"""Catalog coverage, declarative operands, and fail-closed calculation readiness."""
import copy
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools/talewiki/scripts'))
import calc_rules as rules
import pipeline
from verify import verify

DATA = ROOT / 'tools/talewiki/data'


class CalcRulesTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.data = self.root / 'data'
        for name in ('calc', 'supplements/formulas', 'context'):
            shutil.copytree(DATA / name, self.data / name)
        self.path = self.data / 'calc/rules/entries.json'
        self.original = json.loads(self.path.read_text())
        self.parameter_sets = json.loads((DATA / 'calc/parameters/sets.json').read_text())['parameter_sets']
        # Rule integrity is independent of raw-cell parsing, covered in parameter
        # tests and the complete generation. Do not require external inputs here.
        patch = mock.patch.object(rules, 'read_parameters', side_effect=lambda *_: copy.deepcopy(self.parameter_sets))
        patch.start()
        self.addCleanup(patch.stop)

    def write(self, catalog):
        self.path.write_text(json.dumps(catalog, ensure_ascii=False))

    def check(self):
        return rules.read_rules(self.data, self.root)

    def mutate_rule(self, key, mutate):
        value = copy.deepcopy(self.original)
        mutate(next(r for r in value['rules'] if r['id'] == key))
        self.write(value)

    def test_catalog_coverage_and_explicit_unavailable_modes(self):
        result = rules.verify_rules(self.data, self.root)
        self.assertEqual(result['by_kind'], {'calculator': 10, 'simulator': 9, 'term': 1})
        self.assertEqual(result['ready_definitions'], [
            'calculator:equipment', 'calculator:inherit', 'calculator:encrypt',
            'simulator:encrypt', 'calculator:weapon', 'calculator:eta',
            'calculator:damage', 'calculator:hit', 'calculator:onekill',
            'calculator:exp', 'calculator:rare', 'simulator:redistribution',
            'simulator:core', 'simulator:relic', 'simulator:enhance',
            'simulator:siena', 'simulator:sienaaura', 'simulator:hammer',
            'term:cumulative-probability'])
        # Only the deferred kit simulator remains blocked.
        self.assertEqual(set(result['blocked']), {'simulator:kit'})
        for rule_id, reasons in result['blocked'].items():
            self.assertTrue(all(reason.strip() for reason in reasons), rule_id)
        self.assertTrue(result['engines_implemented'])
        by_key = {r['id']: r for r in self.check()}
        self.assertNotIn('simulator:avatar', by_key)
        self.assertNotIn('simulator:simstats', by_key)
        # Relic now uses the Korean official table, not an assumption.
        self.assertFalse(by_key['simulator:relic']['assumption'])
        self.assertEqual(by_key['simulator:relic']['guidance'], 'simulator')
        self.assertEqual(by_key['simulator:kit']['guidance'], 'korean_reference_notice')
        for rule in by_key.values():
            self.assertNotEqual(rule['chat'], 'available')
            for port in rule['inputs']:
                self.assertIsNone(port['default'])
            if rule['random_trials']['supported'] and rule['status'] == 'ready':
                self.assertEqual(rule['random_trials']['status'], 'available')
                self.assertEqual(rule['random_trials']['limit_ref'],
                                 'chat_random_trial_limit')
            elif rule['random_trials']['supported']:
                self.assertEqual(rule['random_trials']['status'], 'pending_engine')
                self.assertIsNone(rule['random_trials']['limit_ref'])

    def test_zero_missing_and_duplicate_catalog_fail(self):
        for edit in (lambda d: d.update(rules=[]), lambda d: d['rules'].pop(),
                     lambda d: d['rules'].append(copy.deepcopy(d['rules'][0]))):
            value = copy.deepcopy(self.original)
            edit(value)
            self.write(value)
            with self.assertRaises(ValueError):
                self.check()

    def test_registry_backlinks_and_excluded_targets(self):
        path = self.data / 'calc/registry/entries.json'
        original = json.loads(path.read_text())
        for key in ('calculator:eta', 'simulator:avatar', 'simulator:simstats'):
            value = copy.deepcopy(original)
            entry = next(r for r in value['entries'] if r['stable_key'] == key)
            entry['calc_rule_ids'] = [] if key == 'calculator:eta' else ['calculator:eta']
            path.write_text(json.dumps(value))
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.check()

    def test_names_references_and_expression_duplication_fail(self):
        mutations = [lambda r: r.update(name='에타'),
                     lambda r: r.update(entity_refs=['system:missing']),
                     lambda r: r.update(expression='copied formula'),
                     lambda r: r['methods'][0].update(parameter_refs=['jp:missing']),
                     lambda r: r['methods'][0].update(formula_refs=['missing']),
                     lambda r: r['methods'][0]['bindings'].update(rows='jp:eta-growth#/values/missing'),
                     lambda r: r['methods'][0]['bindings'].update(rows='jp:weekly-seed#/values/base'),
                     lambda r: r['methods'][0]['bindings'].update(to='input:missing')]
        for mutate in mutations:
            self.mutate_rule('calculator:eta', mutate)
            with self.subTest(mutate=mutate), self.assertRaises(ValueError):
                self.check()

    def test_korean_defaults_and_blocked_parameters_cannot_be_ready(self):
        self.mutate_rule('simulator:enhance', lambda r: r['methods'][0].update(parameter_refs=['kr_reference:equipment-enhancement']))
        with self.assertRaisesRegex(ValueError, 'Korean'):
            self.check()
        self.write(self.original)
        for spec in self.parameter_sets:
            if spec['id'] == 'jp:equipment-enhancement':
                spec['status'] = 'blocked'
                spec['values']['failure_behavior'] = 'unknown'
        with self.assertRaisesRegex(ValueError, 'blocked parameter'):
            self.check()

    def test_unknown_prerequisites_or_assumptions_cannot_be_ready(self):
        mutations = [lambda r: r.update(assumption=True),
                     lambda r: r['prerequisites'][0].update(status='unknown'),
                     lambda r: r.update(prerequisites=[]),
                     lambda r: r.update(blocked_reasons=['unknown']),
                     lambda r: r.update(confidence='confirmed'),
                     lambda r: r['methods'][0].update(type=None),
                     lambda r: r['random_trials'].update(status='available', limit_ref='invented')]
        for mutate in mutations:
            self.mutate_rule('simulator:enhance', mutate)
            with self.subTest(mutate=mutate), self.assertRaises(ValueError):
                self.check()

    def test_transition_scope_consumption_and_cost_binding_checks(self):
        mutations = [lambda r: r['inputs'][0]['range'].update(min=-1),
                     lambda r: r['methods'][0]['bindings'].update(consume_on_failure=False),
                     lambda r: r['methods'][0]['bindings'].update(discount='korean_preset'),
                     lambda r: r['methods'][0]['bindings']['cost_fields'].update(expected_seed_cost='missing'),
                     lambda r: r['methods'][0]['bindings'].update(attempts_output='missing'),
                     lambda r: r['inputs'][0].update(unit='SEED'),
                     lambda r: r['outputs'][1].update(unit='probability'),
                     lambda r: r['methods'][0]['bindings'].update(cost_fields=[]),
                     lambda r: r['methods'][0]['bindings'].update(to=15)]
        for mutate in mutations:
            self.mutate_rule('simulator:enhance', mutate)
            with self.subTest(mutate=mutate), self.assertRaises(ValueError):
                self.check()

    def test_core_selector_and_auxiliary_transform_cannot_be_swapped(self):
        mutations = [
            # Dungeon-category probability columns swapped.
            lambda r: r['methods'][0]['bindings']['probability_field_by_input'].update(
                fields=['probability_other', 'probability_mercurial_abyss']),
            lambda r: r['methods'][0]['bindings']['probability_field_by_input'].update(
                fields=['probability_mercurial_abyss']),
            lambda r: r['methods'][0]['bindings']['probability_field_by_input'].update(
                input='input:core_class'),
            # Auxiliary floor-half dropped or applied to the base class.
            lambda r: r['methods'][0]['bindings']['cost_transform_by_input'].update(
                transforms=['none', 'none']),
            # Auxiliary class removed entirely: floor-half must not vanish
            # while the parameter data still declares it.
            lambda r: (r['methods'][0]['bindings']['cost_transform_by_input'].update(
                transforms=['none']), r['inputs'][3]['range'].update(max=0)),
            lambda r: r['methods'][0]['bindings']['cost_transform_by_input'].update(
                transforms=['floor_half', 'none']),
            lambda r: r['methods'][0]['bindings'].pop('cost_transform_by_input'),
        ]
        for mutate in mutations:
            self.mutate_rule('simulator:core', mutate)
            with self.subTest(mutate=mutate), self.assertRaises(ValueError):
                self.check()
        # Dropping the transform binding is only rejected because the
        # auxiliary class input would otherwise be silently ignored; the
        # unmutated catalog must still pass.
        self.write(self.original)
        self.check()

    def test_buff_encrypt_and_option_contracts_fail_closed(self):
        cases = [
            ('calculator:exp', lambda r: r['methods'][0]['bindings'].update(
                blocks='jp:rare-buffs#/values/blocks')),
            ('calculator:exp', lambda r: r['inputs'][0].update(repeated=False)),
            ('calculator:rare', lambda r: r['outputs'][0].update(unit='probability')),
            ('simulator:encrypt', lambda r: r['methods'][0]['bindings'].update(
                outputs=['success_probability', 'cumulative_probability'])),
            ('simulator:sienaaura', lambda r: next(
                p for p in r['inputs'] if p['name'] == 'target_band')['range'].update(max=3)),
            ('simulator:sienaaura', lambda r: next(
                p for p in r['inputs'] if p['name'] == 'existing_options').update(repeated=False)),
            # Hit is a declared calculation now, not a linear expression.
            ('calculator:hit', lambda r: r['methods'][0]['bindings'].update(formula='invented')),
            ('calculator:hit', lambda r: r['methods'][0]['bindings']['inputs'].update(
                final_dex='input:missing')),
        ]
        for key, mutate in cases:
            self.mutate_rule(key, mutate)
            with self.subTest(key=key, mutate=mutate), self.assertRaises(ValueError):
                self.check()

    def test_probability_boundaries_and_infinite_expectation_are_declared(self):
        rule = next(r for r in self.check() if r['id'] == 'term:cumulative-probability')
        self.assertEqual(rule['inputs'][0]['range'], {'min': 0, 'max': 1})
        self.assertEqual(rule['inputs'][1]['range'], {'min': 0, 'max': None})
        self.assertEqual(rule['methods'][1]['bindings']['zero_probability'], 'infinity')
        self.assertEqual(rule['outputs'][1]['type'], 'decimal_or_infinity')
        mutations = [lambda r: r['inputs'][0]['range'].update(max=100),
                     lambda r: r['inputs'][1].update(default=10000),
                     lambda r: r['methods'][1]['bindings'].update(zero_probability='zero'),
                     lambda r: r['outputs'][1].update(type='integer'),
                     lambda r: r['outputs'][0]['rounding'].update(digits=None),
                     lambda r: r['methods'][0]['bindings'].update(output='expected_trials'),
                     lambda r: r['inputs'][1].update(unit='SEED'),
                     lambda r: r['inputs'][0].update(repeated=True)]
        for mutate in mutations:
            self.mutate_rule('term:cumulative-probability', mutate)
            with self.subTest(mutate=mutate), self.assertRaises(ValueError):
                self.check()

    def test_schema_types_and_unresolved_output_formats_fail_closed(self):
        mutations = [lambda r: r.pop('scope'), lambda r: r.update(unknown='field'),
                     lambda r: r['inputs'][0].update(required='yes'),
                     lambda r: r['inputs'][0]['range'].update(min=True),
                     lambda r: r['outputs'][0]['rounding'].update(mode='floor'),
                     lambda r: r['outputs'][0]['rounding'].update(digits=True),
                     lambda r: r['methods'][0].update(bindings={'expression':None})]
        for mutate in mutations:
            self.mutate_rule('calculator:eta', mutate)
            with self.subTest(mutate=mutate), self.assertRaises(ValueError):
                self.check()

    def test_pipeline_and_final_verifier_require_rules(self):
        self.assertLess(pipeline.APPLY_ORDER.index('validate_calc_parameters'), pipeline.APPLY_ORDER.index('validate_calc_rules'))
        self.assertLess(pipeline.APPLY_ORDER.index('validate_calc_rules'), pipeline.APPLY_ORDER.index('apply_kanjo_wave'))
        self.write({'rules': []})
        knowledge = self.root / 'knowledge'
        knowledge.mkdir()
        with mock.patch('calc_registry.verify_registry', return_value={'ok': True}), \
                mock.patch('calc_parameters.verify_parameters', return_value={'ok': True}):
            result = verify(knowledge, {}, self.data, self.root)
        self.assertFalse(result['ok'])
        self.assertFalse(result['calc_rules']['ok'])
        with mock.patch.object(pipeline, 'DATA', self.data), mock.patch.object(pipeline, 'BUILD', self.root), \
                mock.patch('calc_parameters.read_parameters', return_value=self.parameter_sets):
            with self.assertRaisesRegex(ValueError, 'zero rules|unresolved calc_rule_ids'):
                pipeline.ingestion_counts_from_data()

    def test_forbidden_text_in_rule_source_is_rejected(self):
        from calc_registry import verify_registry
        # The rules can later be distributed, unlike the ban definitions in the
        # registry. Check their product wording before that distribution exists.
        self.mutate_rule('calculator:eta', lambda r: r.update(scope='シエナ気運'))
        with mock.patch('calc_registry.validate_registry', return_value={}):
            result = verify_registry(self.data, self.root / 'knowledge', self.root)
        self.assertFalse(result['ok'])
        self.assertEqual(result['forbidden_occurrences'][0]['path'], str(self.path))


if __name__ == '__main__':
    unittest.main()
