"""Seeded random-trial vectors and cross-engine limit parity.

Expected values are recomputed here from first principles (splitmix64 plus
exact fractions), never transcribed from either engine's output.
"""
import json
from decimal import Decimal, ROUND_HALF_UP, getcontext
from fractions import Fraction
from pathlib import Path
import re
import unittest

getcontext().prec = 80
ROOT = Path(__file__).resolve().parents[2]
MASK = (1 << 64) - 1


def draws(seed):
    state = seed
    while True:
        state = (state + 0x9E3779B97F4A7C15) & MASK
        z = state
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & MASK
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & MASK
        yield z ^ (z >> 31)


def formatted(value, digits):
    quantum = Decimal(1).scaleb(-digits)
    decimal = Decimal(value.numerator) / Decimal(value.denominator)
    return str(decimal.quantize(quantum, rounding=ROUND_HALF_UP))


class CalcRandomTrialsTest(unittest.TestCase):
    def setUp(self):
        path = ROOT / 'tools/talewiki/data/calc/vectors/random-trials.json'
        self.document = json.loads(path.read_text())

    def test_splitmix64_known_first_draw(self):
        self.assertEqual(next(draws(0)), 0xE220A8397B1DCDAF)

    def test_vectors_match_independent_recomputation(self):
        self.assertEqual(self.document['prng'], 'splitmix64')
        self.assertTrue(self.document['cases'])
        for case in self.document['cases']:
            with self.subTest(case=case['id']):
                generator = draws(int(case['seed']))
                if case['kind'] == 'bernoulli':
                    probability = Fraction(case['probability'])
                    successes = sum(
                        1 for _ in range(case['trials'])
                        if Fraction(next(generator), 1 << 64) < probability)
                    self.assertEqual(case['successes'], successes)
                    self.assertEqual(case['executed_trials'], case['trials'])
                    self.assertTrue(case['completed'])
                    theoretical = case['theoretical']
                    self.assertEqual(theoretical['probability'], formatted(probability, 6))
                    self.assertEqual(theoretical['expected_successes'],
                                     formatted(probability * case['trials'], 6))
                    cumulative = 1 - (1 - probability) ** case['trials']
                    self.assertEqual(theoretical['cumulative_probability'],
                                     formatted(cumulative, 6))
                    if probability == 0:
                        self.assertEqual(theoretical['expected_trials'], {'kind': 'infinity'})
                    else:
                        self.assertEqual(theoretical['expected_trials'],
                                         formatted(1 / probability, 2))
                else:
                    probabilities = [Fraction(p) for p in case['stage_probabilities']]
                    successes = executed = 0
                    while executed < case['trials'] and successes < len(probabilities):
                        executed += 1
                        if Fraction(next(generator), 1 << 64) < probabilities[successes]:
                            successes += 1
                    self.assertEqual(case['successes'], successes)
                    self.assertEqual(case['executed_trials'], executed)
                    self.assertEqual(case['completed'], successes == len(probabilities))
                    theoretical = case['theoretical']
                    self.assertEqual(theoretical['expected_trials'],
                                     formatted(sum(1 / p for p in probabilities), 2))
                    self.assertEqual(theoretical['stage_probabilities'],
                                     [formatted(p, 6) for p in probabilities])

    def test_surface_limits_agree_across_engines(self):
        ts = (ROOT / 'apps/web/lib/talewiki/calc/engine.ts').read_text()
        go = (ROOT / 'apps/bff/internal/domain/talewiki/calculation.go').read_text()
        ts_limits = dict(re.findall(
            r'export const (CHAT|SIMULATOR)_RANDOM_TRIAL_LIMIT = (\d+);', ts))
        go_limits = dict(re.findall(
            r'(Chat|Simulator)RandomTrialLimit\s+= (\d+)', go))
        self.assertEqual(ts_limits, {'CHAT': '10000', 'SIMULATOR': '1000000'})
        self.assertEqual(go_limits, {'Chat': '10000', 'Simulator': '1000000'})

    def test_no_korean_reference_mode_or_forbidden_name_in_trial_surfaces(self):
        for relative in ('apps/web/lib/talewiki/calc/engine.ts',
                         'apps/web/lib/talewiki/calc/simulator-model.ts',
                         'apps/web/components/talewiki/calc/SimulatorWorkspace.tsx',
                         'apps/bff/internal/domain/talewiki/calculation.go'):
            text = (ROOT / relative).read_text()
            with self.subTest(path=relative):
                self.assertNotIn('シエナ気運', text)


if __name__ == '__main__':
    unittest.main()
