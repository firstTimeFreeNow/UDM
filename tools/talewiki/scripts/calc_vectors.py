"""Independent numeric/source oracles for shared calculation validation data.

These are validation helpers, never runtime calculation definitions. Expected
values are not read from the normalized parameter values or either engine.
Only the existing pinned local sources are opened; nothing is fetched.
"""
from collections import Counter
from decimal import Decimal, localcontext, ROUND_HALF_UP
from fractions import Fraction
import json
import math
from pathlib import Path
import re

from calc_parameters import source_text, tables


def rounded(value, digits):
    value = Fraction(value)
    scale = 10 ** digits
    integer, remainder = divmod(value.numerator * scale, value.denominator)
    integer += 2 * remainder >= value.denominator
    text = str(integer).zfill(digits + 1)
    return text[:-digits] + '.' + text[-digits:] if digits else text


def cumulative(probability, trials):
    p = Fraction(str(probability))
    if trials <= 1000:
        return rounded(1 - (1-p) ** trials, 6)
    # Independent high-precision decimal power, at two precisions. Unlike
    # the engines, this oracle does not use integer interval exponentiation.
    results = []
    for precision in (80, 160):
        with localcontext() as context:
            context.prec = precision
            value = 1 - (1 - Decimal(str(probability))) ** trials
            results.append(str(value.quantize(Decimal('0.000001'), rounding=ROUND_HALF_UP)))
    if results[0] != results[1]:
        raise ValueError('calc vectors: oracle precision is insufficient')
    return results[0]


def trials_for(probability, quantile):
    """Ceil(log(1-q)/log(1-p)) under the shared cross-engine definition.

    Both engines define the quantile by the rational form
    ceil(C / (p * (1 + p/2 + ... + p^6/7))) with C = -log(1-q) truncated
    to 18 decimal places, so tiny probabilities stay identical between
    engines. The oracle recomputes C from Decimal ln and the series from
    the definition, rather than copying either engine's constants.
    """
    p = Fraction(str(probability))
    if not p:
        return {'kind': 'infinity'}
    if p >= 1:
        return '1'
    if p >= Fraction(1, 2):
        with localcontext() as context:
            context.prec = 60
            ratio = (-(1 - Decimal(str(quantile))).ln()
                     / -(1 - Decimal(str(probability))).ln())
            return str(max(1, int(ratio.to_integral_value(rounding='ROUND_CEILING'))))
    with localcontext() as context:
        context.prec = 60
        constant = (-(1 - Decimal(str(quantile))).ln()).quantize(
            Decimal('0.000000000000000001'), rounding='ROUND_DOWN')
    factor = sum(p ** k / (k + 1) for k in range(7))
    ratio = Fraction(constant) / (p * factor)
    return str(max(1, -(-ratio.numerator // ratio.denominator)))


def float_rounded(value, digits=2):
    # Both engines format distribution values from float64 with
    # scaled = floor(v * 10^digits + 0.5); the oracle mirrors that
    # definition independently rather than using exact fractions.
    scaled = math.floor(value * 10 ** digits + 0.5)
    text = str(int(scaled)).zfill(digits + 1)
    return text[:-digits] + '.' + text[-digits:] if digits else text


def probability_outputs(probability, trials, cost_per_trial=None, budget=None):
    p = Fraction(str(probability))
    affordable = budget // cost_per_trial if cost_per_trial and budget is not None else 0
    cost = cost_per_trial or 0
    # Engines compute distribution values in float64; a probability that
    # underflows float64 or a variance that overflows it is infinity there.
    float_p = float(probability)
    variance = (1 - p) / p ** 2 if p else None
    infinite = (not p or float_p == 0 or float_p ** 2 == 0
                or math.isinf((1 - float_p) / float_p ** 2))
    successes_variance = trials * p * (1 - p)
    outputs = {'cumulative_probability': cumulative(probability, trials),
            'expected_trials': rounded(1/p, 2) if p else {'kind': 'infinity'},
            'expected_successes': rounded(p * trials, 2),
            'trials_for_50': trials_for(probability, 0.5),
            'trials_for_90': trials_for(probability, 0.9),
            'trials_for_99': trials_for(probability, 0.99),
            'affordable_trials': str(affordable),
            'budget_cumulative_probability': cumulative(probability, affordable),
            'trials_variance': {'kind': 'infinity'} if infinite else float_rounded((1 - float_p) / float_p ** 2),
            'trials_stddev': {'kind': 'infinity'} if infinite else float_rounded(math.sqrt((1 - float_p) / float_p ** 2)),
            'successes_variance': float_rounded(trials * float_p * (1 - float_p)),
            'successes_stddev': float_rounded(math.sqrt(trials * float_p * (1 - float_p))),
            'cost_variance': {'kind': 'infinity'} if infinite else float_rounded(cost ** 2 * ((1 - float_p) / float_p ** 2)),
            'cost_stddev': {'kind': 'infinity'} if infinite else float_rounded(math.sqrt(cost ** 2 * ((1 - float_p) / float_p ** 2)))}
    for quantile in (50, 90, 99):
        needed = trials_for(probability, quantile / 100)
        outputs[f'cost_for_{quantile}'] = (
            '0' if not cost else
            {'kind': 'infinity'} if isinstance(needed, dict) else str(cost * int(needed)))
    return outputs


def boundary_cases():
    cases = []
    with localcontext() as context:
        context.prec = 100
        for target in ('0.0000005', '0.1234565', '0.4999995', '0.9999985'):
            for trials in (2, 7, 100, 10000, 9007199254740991):
                center = float(1 - (1-Decimal(target)) ** (Decimal(1)/trials))
                for side, probability in enumerate((math.nextafter(center, 0), center, math.nextafter(center, 1))):
                    cases.append({'id': f'rounding-boundary-{target}-{trials}-{side}',
                                  'rule_id': 'term:cumulative-probability',
                                  'inputs': {'probability': probability, 'trial_count': trials},
                                  'status': 'ok', 'outputs': probability_outputs(probability, trials)})
    return cases


def source_quantity(cell):
    """Separate source-literal parser, not the parameter extraction parser."""
    if cell in ('', '-'):
        return 0
    match = re.fullmatch(r'([0-9,]+)(億|万|個)?', cell)
    if not match:
        raise ValueError(f'calc vectors: unexpected source quantity {cell!r}')
    return int(match[1].replace(',', '')) * {'億': 100000000, '万': 10000}.get(match[2], 1)


def source_cases(data_dir, root_dir):
    parameters = json.loads((Path(data_dir)/'calc/parameters/sets.json').read_text())['parameter_sets']
    by_id = {p['id']: p for p in parameters}
    source = by_id['jp:eta-growth']['source'][0]
    summary = tables(source_text(source, data_dir, root_dir))[source['summary_table_index']]
    cases, totals, materials = [], Counter(), Counter()
    for row in summary[1:]:
        match = re.fullmatch(r'(\d+)→(\d+)', row[0])
        if not match or int(match[2]) > 100:
            continue  # The uncertain 100 -> 101 row is outside the ready rule.
        start, end = map(int, match.groups())
        counts = {name: source_quantity(cell) for name, cell in zip(summary[0][3:10], row[3:10])
                  if source_quantity(cell)}
        outputs = {'experience': str(source_quantity(row[1])), 'seed_cost': str(source_quantity(row[2])),
                   'materials': {name: str(count) for name, count in counts.items()}}
        cases.append({'id': f'source-eta-{start}-{end}', 'rule_id': 'calculator:eta',
                      'inputs': {'current_level': start, 'target_level': end}, 'status': 'ok', 'outputs': outputs})
        totals.update({key: int(outputs[key]) for key in ('experience', 'seed_cost')})
        materials.update(counts)
    cases.append({'id': 'source-eta-total', 'rule_id': 'calculator:eta',
                  'inputs': {'current_level': 1, 'target_level': 100}, 'status': 'ok',
                  'outputs': {**{key: str(value) for key, value in totals.items()},
                              'materials': {key: str(value) for key, value in materials.items()}}})
    source = by_id['jp:equipment-enhancement']['source'][0]
    grid = tables(source_text(source, data_dir, root_dir))[source['table_index']]
    totals = Counter()
    for row in grid[1:]:
        stage = int(row[0].lstrip('+'))
        if not re.fullmatch(r'\d+\.\d+%', row[4]):
            raise ValueError('calc vectors: unexpected source probability')
        attempts = 1 / (Fraction(row[4][:-1])/100)
        outputs = {'expected_trials': attempts, 'expected_seed_cost': source_quantity(row[2])*attempts,
                   'expected_stones': source_quantity(row[3])*attempts}
        totals.update(outputs)
        cases.append({'id': f'source-enhance-{stage-1}-{stage}', 'rule_id': 'simulator:enhance',
                      'inputs': {'current_stage': stage-1, 'target_stage': stage}, 'status': 'ok',
                      'outputs': {key: rounded(value, 2) for key, value in outputs.items()}})
    cases.append({'id': 'source-enhance-total', 'rule_id': 'simulator:enhance',
                  'inputs': {'current_stage': 12, 'target_stage': 15}, 'status': 'ok',
                  'outputs': {key: rounded(value, 2) for key, value in totals.items()}})
    if len(cases) != 16:
        raise ValueError('calc vectors: source table coverage changed')
    return cases


def read_vectors(data_dir):
    document = json.loads((Path(data_dir)/'calc/vectors/engine.json').read_text())
    cases = document.get('cases')
    if set(document) != {'cases'} or not isinstance(cases, list) or not cases:
        raise ValueError('calc vectors: empty or invalid cases')
    ids = set()
    rules = {r['id']: r for r in json.loads((Path(data_dir)/'calc/rules/entries.json').read_text())['rules']}
    coverage = set()
    for c in cases:
        if not isinstance(c, dict) or set(c) != {'id', 'rule_id', 'inputs', 'status', 'outputs'} or not isinstance(c['id'], str) or not c['id'] or c['id'] in ids:
            raise ValueError('calc vectors: invalid or duplicate case')
        ids.add(c['id'])
        if not isinstance(c['inputs'], dict) or not isinstance(c['outputs'], dict) or c['status'] not in ('ok', 'blocked', 'invalid_input', 'unavailable'):
            raise ValueError('calc vectors: invalid result contract')
        if c['status'] != 'ok' and c['outputs']:
            raise ValueError('calc vectors: failed calculation contains numbers')
        rule = rules.get(c['rule_id'])
        if c['status'] == 'ok' and (not rule or rule['status'] != 'ready'):
            raise ValueError('calc vectors: unverified rule has a numeric result')
        if rule and c['status'] == ('ok' if rule['status'] == 'ready' else 'blocked'):
            coverage.add(rule['id'])
        if c['status'] == 'ok' and c['rule_id'] == 'term:cumulative-probability':
            p, n = c['inputs'].get('probability'), c['inputs'].get('trial_count')
            if type(p) not in (int, float) or not math.isfinite(p) or not 0 <= p <= 1 or type(n) is not int or not 0 <= n <= 9007199254740991:
                raise ValueError('calc vectors: invalid successful probability input')
            if c['outputs'] != probability_outputs(
                    c['inputs']['probability'], c['inputs']['trial_count'],
                    c['inputs'].get('cost_per_trial'), c['inputs'].get('budget')):
                raise ValueError(f"calc vectors: independent numeric mismatch {c['id']}")
    if coverage != set(rules):
        raise ValueError('calc vectors: missing ready/blocked rule coverage')
    by_id = {c['id']: c for c in cases}
    if any(by_id.get(c['id']) != c for c in boundary_cases()):
        raise ValueError('calc vectors: missing or changed rounding boundary case')
    return cases


def verify_vectors(data_dir, root_dir):
    cases = read_vectors(data_dir)
    by_id = {c['id']: c for c in cases}
    expected = source_cases(data_dir, root_dir)
    # Source cases pin the table-derived outputs; distribution outputs are
    # pinned by the shared engine vectors, not by the source table.
    if any(not by_id.get(c['id']) or by_id[c['id']]['rule_id'] != c['rule_id']
           or by_id[c['id']]['inputs'] != c['inputs']
           or any(by_id[c['id']]['outputs'].get(k) != v for k, v in c['outputs'].items())
           for c in expected):
        raise ValueError('calc vectors: independent source table mismatch')
    return {'ok': True, 'cases': len(cases), 'rounding_boundary_cases': len(boundary_cases()),
            'source_table_cases': len(expected)}
