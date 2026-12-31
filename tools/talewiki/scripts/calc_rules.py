"""Declarative calculation catalog validation; no formula evaluation or engine.

Rules consume registry keys and existing parameter/formula sources. Publication
and Go/TypeScript interpretation belong to the next stage.
"""
from collections import Counter
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path

from calc_parameters import CONFIDENCE, default_eligible, read_parameters, safe_path
from calc_registry import read_registry

RULE_FIELDS = {
    'id': str, 'name': str, 'registry_key': str, 'entity_refs': list,
    'inputs': list, 'outputs': list, 'methods': list, 'prerequisites': list,
    'status': str, 'blocked_reasons': list, 'confidence': (str, type(None)),
    'assumption': bool, 'scope': str, 'source': list, 'chat': str,
    'simulator_id': (str, type(None)), 'random_trials': dict, 'guidance': str,
    'description': str,
}
INPUT_FIELDS = {'name': str, 'label': str, 'type': str, 'unit': str, 'range': dict,
                'required': bool, 'default': type(None), 'repeated': bool}
OUTPUT_FIELDS = {'name': str, 'label': str, 'type': str, 'unit': str, 'rounding': dict}
METHOD_FIELDS = {'type': (str, type(None)), 'parameter_refs': list,
                 'formula_refs': list, 'bindings': dict}
METHODS = ('expectation', 'cumulative_probability', 'exclusive_draw',
           'uniform_range', 'discount', 'level_transition', 'table_lookup',
           'linear_expression', 'buff_composition', 'encrypt_probability', 'inherit_count', 'declared_calculation')
TYPES = ('integer', 'decimal', 'decimal_or_infinity', 'string', 'record', 'entity_key')


def fields(value, schema, label):
    if not isinstance(value, dict) or set(value) != set(schema):
        raise ValueError(f'calc rules: unexpected/missing {label} fields')
    for name, kind in schema.items():
        if not isinstance(value[name], kind) or isinstance(value[name], str) and not value[name].strip():
            raise ValueError(f'calc rules: invalid {label}.{name}')


def strings(value, label):
    if not isinstance(value, list) or any(not isinstance(v, str) or not v.strip() for v in value) \
            or len(set(value)) != len(value):
        raise ValueError(f'calc rules: invalid {label}')


def pointer(reference, parameters):
    """Resolve a local parameter JSON pointer without evaluating expressions."""
    key, separator, path = reference.partition('#/')
    if not separator or key not in parameters:
        raise ValueError('calc rules: unresolved parameter pointer')
    value = parameters[key]
    try:
        for part in path.split('/'):
            part = part.replace('~1', '/').replace('~0', '~')
            value = value[int(part)] if isinstance(value, list) else value[part]
    except (ValueError, IndexError, KeyError, TypeError):
        raise ValueError('calc rules: unresolved parameter pointer') from None
    return value


def walk_bindings(value):
    if isinstance(value, dict):
        for child in value.values():
            yield from walk_bindings(child)
    elif isinstance(value, list):
        for child in value:
            yield from walk_bindings(child)
    elif isinstance(value, str):
        yield value
    elif not isinstance(value, (bool, int)):
        raise ValueError('calc rules: unsupported binding value')


def validate_ports(rule):
    for name, schema in (('inputs', INPUT_FIELDS), ('outputs', OUTPUT_FIELDS)):
        if not rule[name]:
            raise ValueError(f'calc rules: zero {name}')
        seen = set()
        for port in rule[name]:
            # Inputs may carry one optional conditional-requirement
            # declaration; every other field stays exact.
            port_schema = dict(schema)
            if name == 'inputs' and 'required_when' in port:
                port_schema['required_when'] = dict
            fields(port, port_schema, name)
            if port['type'] not in TYPES or port['name'] in seen:
                raise ValueError('calc rules: invalid/duplicate port')
            seen.add(port['name'])
            if name == 'inputs':
                fields(port['range'], {'min': (int, type(None)), 'max': (int, type(None))}, 'range')
                lo, hi = port['range']['min'], port['range']['max']
                if isinstance(lo, bool) or isinstance(hi, bool) or lo is not None and hi is not None and lo > hi:
                    raise ValueError('calc rules: invalid input range')
                if 'required_when' in port:
                    # Conditionally required inputs are not unconditionally
                    # required; the selector decides applicability, so an
                    # unrelated input is neither demanded nor displayed.
                    condition = port['required_when']
                    fields(condition, {'input': str, 'equals': int}, 'required_when')
                    if port['required'] or isinstance(condition['equals'], bool) \
                            or condition['input'] == port['name']:
                        raise ValueError('calc rules: invalid required_when')
                    selectors = {q['name']: q for q in rule['inputs']}
                    selector = selectors.get(condition['input'], {})
                    # The selector may itself be optional: an absent selector
                    # never equals the condition value, so the conditional
                    # inputs stay inapplicable (opt-in flag, e.g. encrypt's
                    # second_enabled, which both engines treat as 0 when
                    # omitted). It must still be a bounded integer and must
                    # not itself be conditional, so applicability is always
                    # decidable from the submitted inputs alone.
                    if selector.get('type') != 'integer' \
                            or 'required_when' in selector \
                            or selector.get('range', {}).get('min') is None \
                            or selector.get('range', {}).get('max') is None \
                            or not selector['range']['min'] <= condition['equals'] <= selector['range']['max']:
                        raise ValueError('calc rules: required_when selector must be a bounded integer input')
            else:
                rounding = port['rounding']
                fields(rounding, {'mode': str, 'digits': (int, type(None))}, 'rounding')
                digits = rounding['digits']
                if rounding['mode'] not in ('half_up', 'unresolved') \
                        or isinstance(digits, bool) or digits is not None and not 0 <= digits <= 12 \
                        or (rounding['mode'] == 'unresolved') != (digits is None) \
                        or rule['status'] == 'ready' and digits is None:
                    raise ValueError('calc rules: unresolved/invalid output rounding')


def validate_ready_method(method, rule, parameters):
    """Check the declared operand/aggregation contracts of supported ready methods."""
    bindings = method['bindings']
    kind = method['type']
    schemas = {
        'cumulative_probability': {'probability': str, 'trials': str, 'output': str, 'extra_outputs': list, 'cost_per_trial': str, 'budget': str},
        'expectation': {'distribution': str, 'probability': str, 'output': str, 'zero_probability': str},
        'table_lookup': {'rows': str, 'from': str, 'to': str, 'interval': str, 'aggregate': list, 'outputs': list, 'extra_outputs': list, 'owned_seed': str, 'owned_materials': str},
        'level_transition': {'rows': str, 'from': str, 'to': str, 'interval': str, 'failure_behavior': str,
                             'probability_field': str, 'cost_fields': dict, 'aggregate': str,
                             'attempts_output': str, 'consume_on_failure': bool, 'discount': str},
        'encrypt_probability': {'modes': str, 'mode': str, 'current_successes': str, 'trials': str, 'outputs': list},
        'exclusive_draw': {'rows': str, 'target': str, 'existing': str, 'trials': str, 'outputs': list, 'target_band': str},
        'buff_composition': {'blocks': str, 'buffs': str, 'output': str, 'extra_outputs': list, 'other_category_multiplier_percent': str, 'base_amount': str},
        'linear_expression': {'terms': list, 'output': str},
        'inherit_count': {'kind': str, 'current_successes': str, 'enchant_total': str,
                          'target_level': str, 'enhancement_stage': str, 'output': str,
                          'extra_outputs': list, 'current_enchant_value': str, 'is_effect': str},
        'declared_calculation': {'formula': str, 'inputs': dict, 'outputs': list, 'table': dict},
    }
    # Distribution outputs (variance/stddev/quantiles) are computed by both
    # engines from the same probability spec as the theoretical outputs.
    if kind in schemas and 'distribution_outputs' in bindings:
        schemas[kind]['distribution_outputs'] = list
    # Optional level-transition selectors (core dungeon category / class).
    if kind == 'level_transition':
        for optional in ('probability_field_by_input', 'cost_transform_by_input', 'extra_outputs', 'discount_percent', 'owned_seed', 'slot_count'):
            if optional in bindings:
                schemas[kind][optional] = list if optional == 'extra_outputs' else dict if optional.endswith('_by_input') else str
    if kind not in schemas:
        raise ValueError('calc rules: ready method lacks a defined operand contract')
    fields(bindings, schemas[kind], 'bindings')
    if kind == 'table_lookup':
        strings(bindings['aggregate'], 'aggregate columns')
        strings(bindings['outputs'], 'table outputs')
    if kind == 'level_transition':
        fields(bindings['cost_fields'], {name: str for name in bindings['cost_fields']}, 'cost_fields')
    if kind in ('cumulative_probability', 'expectation'):
        expected = {'probability', 'trials', 'output', 'extra_outputs', 'cost_per_trial', 'budget'} if kind == 'cumulative_probability' else {
            'distribution', 'probability', 'output', 'zero_probability'}
        if method['parameter_refs'] or method['formula_refs'] or set(bindings) - {'distribution_outputs'} != expected \
                or bindings['probability'] != 'input:probability' \
                or kind == 'cumulative_probability' and bindings['trials'] != 'input:trial_count' \
                or kind == 'expectation' and (bindings['distribution'] != 'geometric' or bindings['zero_probability'] != 'infinity'):
            raise ValueError('calc rules: invalid general probability contract')
        inputs = {p['name']: p for p in rule['inputs']}
        p, n = inputs.get('probability', {}), inputs.get('trial_count', {})
        if p.get('type') != 'decimal' or p.get('unit') != 'probability' \
                or p.get('range') != {'min': 0, 'max': 1} \
                or n.get('type') != 'integer' or n.get('unit') != 'trials' \
                or n.get('range') != {'min': 0, 'max': None}:
            raise ValueError('calc rules: probability input bounds/types')
    elif kind in ('table_lookup', 'level_transition'):
        refs = method['parameter_refs']
        if len(refs) != 1 or method['formula_refs']:
            raise ValueError('calc rules: ready transition needs one parameter table')
        spec = parameters[refs[0]]
        values = spec['values']
        expected_kind = ('eta_growth',) if kind == 'table_lookup' else ('equipment_enhancement', 'siena_amplification', 'core_enhancement')
        if values['type'] not in expected_kind or bindings.get('rows') != refs[0] + '#/values/rows' \
                or bindings.get('interval') != 'from_inclusive_to_exclusive':
            raise ValueError('calc rules: invalid transition table contract')
        rows = pointer(bindings['rows'], parameters)
        inputs = {p['name']: p for p in rule['inputs']}
        for operand in ('from', 'to'):
            name = bindings.get(operand, '').removeprefix('input:')
            port = inputs.get(name, {})
            # Equipment enhancement inputs span +0..+15 while the JP
            # parameter table covers +12..+15; both engines cover
            # +0..+11 with the Korean-confirmed low-stage model. No
            # other transition may extend below its table.
            covered_min = 0 if values['type'] == 'equipment_enhancement' else rows[0]['from']
            if port.get('type') != 'integer' or port.get('unit') != ('level' if kind == 'table_lookup' else 'stage') \
                    or port.get('range') != {'min': covered_min, 'max': rows[-1]['to']}:
                raise ValueError('calc rules: transition input exceeds parameter coverage')
        if kind == 'table_lookup':
            expected = {'rows', 'from', 'to', 'interval', 'aggregate', 'outputs', 'extra_outputs', 'owned_seed', 'owned_materials'}
            if set(bindings) != expected or bindings['aggregate'] != bindings['outputs'] \
                    or not bindings['aggregate'] or any(field not in r for field in bindings['aggregate'] for r in rows):
                raise ValueError('calc rules: invalid table aggregation')
        else:
            expected = {'rows', 'from', 'to', 'interval', 'failure_behavior', 'probability_field',
                        'cost_fields', 'aggregate', 'attempts_output', 'consume_on_failure', 'discount'}
            if not expected <= set(bindings) <= expected | {'probability_field_by_input', 'cost_transform_by_input', 'extra_outputs', 'discount_percent', 'owned_seed', 'slot_count', 'distribution_outputs'} or bindings['failure_behavior'] != refs[0] + '#/values/failure_behavior' \
                    or pointer(bindings['failure_behavior'], parameters) != 'retain_level' \
                    or bindings['aggregate'] != 'sum_geometric_expectations' \
                    or bindings['consume_on_failure'] is not True or bindings['discount'] != 'none':
                raise ValueError('calc rules: unknown failure/consumption/discount contract')
            # Optional selectors switch probability column / cost transform by
            # an integer input. Their full shape is part of the contract:
            # swapping the core dungeon columns or dropping the auxiliary
            # floor-half transform must fail here, not calculate differently.
            probability_fields = [bindings['probability_field']]
            selector = bindings.get('probability_field_by_input')
            if selector is not None:
                fields(selector, {'input': str, 'fields': list}, 'probability_field_by_input')
                strings(selector['fields'], 'probability selector fields')
                port = inputs.get(selector['input'].removeprefix('input:'), {})
                if not selector['input'].startswith('input:') or port.get('type') != 'integer' \
                        or port.get('range') != {'min': 0, 'max': len(selector['fields']) - 1} \
                        or bindings['probability_field'] not in selector['fields'] \
                        or selector['fields'] != values.get('dungeon_category_probability_fields'):
                    raise ValueError('calc rules: invalid probability selector')
                probability_fields = selector['fields']
            transform = bindings.get('cost_transform_by_input')
            if transform is not None:
                fields(transform, {'input': str, 'transforms': list}, 'cost_transform_by_input')
                strings(transform['transforms'], 'cost transforms')
                port = inputs.get(transform['input'].removeprefix('input:'), {})
                if not transform['input'].startswith('input:') or port.get('type') != 'integer' \
                        or port.get('range') != {'min': 0, 'max': len(transform['transforms']) - 1} \
                        or transform['transforms'][0] != 'none' \
                        or any(t not in ('none', 'floor_half') for t in transform['transforms']) \
                        or 'floor_half' in transform['transforms'] \
                        and values.get('auxiliary_cost_transform') != 'floor(base/2)' \
                        or values.get('auxiliary_cost_transform') == 'floor(base/2)' \
                        and transform['transforms'] != ['none', 'floor_half']:
                    raise ValueError('calc rules: invalid cost transform selector')
            for row in rows:
                try:
                    for field in probability_fields:
                        p = Decimal(row[field])
                        if not p.is_finite() or not 0 < p <= 1:
                            raise ValueError('invalid probability')
                    for field in bindings['cost_fields'].values():
                        if type(row[field]) is not int or row[field] < 0:
                            raise ValueError('invalid cost')
                except (KeyError, TypeError, InvalidOperation, ValueError):
                    raise ValueError('calc rules: invalid per-attempt probability/cost') from None
    elif kind not in ('encrypt_probability', 'exclusive_draw', 'buff_composition', 'linear_expression', 'inherit_count', 'declared_calculation'):
        raise ValueError('calc rules: ready method lacks a defined operand contract')
    outputs_by_name = {p['name']: p for p in rule['outputs']}
    if kind in ('cumulative_probability', 'expectation'):
        port = outputs_by_name.get(bindings['output'], {})
        expected_type = 'decimal' if kind == 'cumulative_probability' else 'decimal_or_infinity'
        expected_unit = 'probability' if kind == 'cumulative_probability' else 'trials'
        if port.get('type') != expected_type or port.get('unit') != expected_unit:
            raise ValueError('calc rules: probability/expectation output type or unit')
    if kind == 'table_lookup':
        columns = {'experience': ('integer', 'experience'), 'seed_cost': ('integer', 'SEED'),
                   'materials': ('record', 'items')}
        for name in bindings['outputs']:
            port = outputs_by_name.get(name, {})
            if name not in columns or (port.get('type'), port.get('unit')) != columns[name]:
                raise ValueError('calc rules: table output type or unit')
    if kind == 'level_transition':
        ports = {bindings['attempts_output']: 'trials',
                 **{name: 'SEED' if field == 'seed_cost' else 'items' for name, field in bindings['cost_fields'].items()}}
        if len(ports) != len(bindings['cost_fields']) + 1:
            raise ValueError('calc rules: duplicate transition output')
        for name, unit in ports.items():
            port = outputs_by_name.get(name, {})
            if port.get('type') != 'decimal' or port.get('unit') != unit:
                raise ValueError('calc rules: expectation output type or unit')
    if kind in ('table_lookup', 'level_transition'):
        order = {'type': 'less_than_or_equal', 'left': bindings['from'], 'right': bindings['to']}
        if not any(p['condition'] == order for p in rule['prerequisites']):
            raise ValueError('calc rules: missing ordered transition prerequisite')
    if kind in ('cumulative_probability', 'expectation', 'level_transition'):
        if not any(p['condition'] == {'type': 'independent_constant_probability'} for p in rule['prerequisites']):
            raise ValueError('calc rules: missing independence prerequisite')
    if kind in ('encrypt_probability', 'exclusive_draw', 'buff_composition', 'linear_expression', 'inherit_count', 'declared_calculation'):
        refs = method['parameter_refs']
        inputs = {p['name']: p for p in rule['inputs']}
        if kind == 'declared_calculation':
            # Declared formulas interpret only the named formula with the
            # bound inputs and the table carried in the rule itself. Tables
            # rooted in Korean-version material stay in the rule scope as a
            # display condition; they are not JP parameter sets.
            if method['formula_refs'] or (refs and bindings['formula'] not in ('equipment_materials', 'damage_estimate', 'one_kill')) or (bindings['formula'] in ('equipment_materials', 'damage_estimate', 'one_kill') and len(refs) != 1) or bindings['formula'] not in (
                    'weapon_damage', 'damage_coefficient', 'damage_estimate', 'one_kill', 'redistribution',
                    'hammer_reroll', 'relic_success', 'material_shortage', 'encrypt_optimization', 'equipment_materials', 'hit_value'):
                raise ValueError('calc rules: invalid declared calculation contract')
            fields(bindings['inputs'], {name: str for name in bindings['inputs']}, 'declared inputs')
            strings(bindings['outputs'], 'declared outputs')
            if any(not v.startswith('input:') or v[6:] not in inputs for v in bindings['inputs'].values()):
                raise ValueError('calc rules: unresolved declared input')
        elif kind == 'inherit_count':
            if refs or method['formula_refs']:
                raise ValueError('calc rules: invalid inherit contract')
            kind_port = inputs.get(bindings['kind'].removeprefix('input:'), {})
            if kind_port.get('type') != 'integer' or kind_port.get('required') is not True \
                    or 'required_when' in kind_port:
                raise ValueError('calc rules: inherit kind must be an unconditional integer input')
            for key in ('current_successes', 'enchant_total', 'target_level', 'enhancement_stage'):
                port = inputs.get(bindings[key].removeprefix('input:'), {})
                if port.get('type') != 'integer' \
                        or port.get('required_when', {}).get('input') != bindings['kind'].removeprefix('input:'):
                    raise ValueError('calc rules: inherit inputs must be conditionally required by kind')
            port = outputs_by_name.get(bindings['output'], {})
            if (port.get('type'), port.get('unit')) != ('integer', 'items'):
                raise ValueError('calc rules: invalid inherit output')
        elif kind == 'linear_expression':
            if refs or method['formula_refs'] or not bindings['terms']:
                raise ValueError('calc rules: invalid linear contract')
            for term in bindings['terms']:
                fields(term, {'input': str, 'coefficient': int}, 'term')
                if isinstance(term['coefficient'], bool) or not term['coefficient'] \
                        or inputs.get(term['input'].removeprefix('input:'), {}).get('type') != 'integer':
                    raise ValueError('calc rules: invalid linear term')
            port = outputs_by_name.get(bindings['output'], {})
            if port.get('type') not in ('integer', 'decimal'):
                raise ValueError('calc rules: invalid linear output')
        else:
            if len(refs) != 1 or method['formula_refs']:
                raise ValueError('calc rules: ready method needs one parameter set')
            spec = parameters[refs[0]]
            values = spec['values']
            expected_type = {'encrypt_probability': 'encrypt_probability',
                             'exclusive_draw': 'siena_options',
                             'buff_composition': 'buff_composition'}[kind]
            pointer_key = {'encrypt_probability': 'modes', 'exclusive_draw': 'rows',
                           'buff_composition': 'blocks'}[kind]
            if values['type'] != expected_type \
                    or bindings[pointer_key] != refs[0] + '#/values/' + pointer_key:
                raise ValueError('calc rules: ready method parameter contract mismatch')
            pointer(bindings[pointer_key], parameters)
            if kind == 'buff_composition':
                # Engines sum integer add_percent and divide by 100 as a
                # rational; anything else must not reach them as ready.
                if values.get('category') != 'A' or not values.get('blocks') or any(
                        type(buff.get('add_percent')) is not int or buff['add_percent'] < 0
                        for block in values['blocks'] for buff in block.get('buffs', [])):
                    raise ValueError('calc rules: buff add_percent must be non-negative integers')
                if inputs.get(bindings['buffs'].removeprefix('input:'), {}).get('repeated') is not True:
                    raise ValueError('calc rules: buff input must be repeated')
                port = outputs_by_name.get(bindings['output'], {})
                if (port.get('type'), port.get('unit')) != ('decimal', 'multiplier'):
                    raise ValueError('calc rules: invalid buff multiplier output')
            if kind in ('encrypt_probability', 'exclusive_draw'):
                strings(bindings['outputs'], 'probability outputs')
                # Base three, plus 50/90/99% quantiles, plus the
                # kind-specific tail: destruction probability and
                # protection cap (encrypt), or reroll book counts/cost
                # (exclusive draw).
                tails = {'encrypt_probability': ['probability', 'count'],
                         'exclusive_draw': ['items', 'points', 'SEED']}[kind]
                base = ['probability', 'probability', 'trials']
                quantiles = base + ['trials'] * 3
                if len(bindings['outputs']) not in (3, 6, 6 + len(tails)):
                    raise ValueError('calc rules: probability method needs three, six, or full outputs')
                units = [outputs_by_name.get(name, {}).get('unit') for name in bindings['outputs']]
                if units != (base, quantiles, quantiles + tails)[(3, 6, 6 + len(tails)).index(len(units))]:
                    raise ValueError('calc rules: invalid probability output units')
            if kind == 'encrypt_probability':
                mode = inputs.get(bindings['mode'].removeprefix('input:'), {})
                if mode.get('type') != 'integer' or not mode.get('required') \
                        or mode.get('range') != {'min': 0, 'max': len(values['modes']) - 1}:
                    raise ValueError('calc rules: encrypt mode must cover every declared mode')
            if kind == 'exclusive_draw':
                # Existing options are renormalised by the confirmed
                # reset-probability formula; same-type duplication stays off.
                if values.get('duplicate_same_type') is not False or values.get('max_slots') != 3:
                    raise ValueError('calc rules: exclusive draw slot contract mismatch')
                band = inputs.get(bindings['target_band'].removeprefix('input:'), {})
                existing = inputs.get(bindings['existing'].removeprefix('input:'), {})
                if band.get('type') != 'integer' or band.get('range') != {'min': 0, 'max': 2} \
                        or existing.get('type') != 'string' or existing.get('repeated') is not True:
                    raise ValueError('calc rules: invalid exclusive draw band/existing contract')
    outputs = set(outputs_by_name)
    bound = set(bindings.get('outputs', [])) | set(bindings.get('extra_outputs', [])) | set(bindings.get('cost_fields', {})) | set(bindings.get('distribution_outputs', []))
    bound.update(bindings[k] for k in ('output', 'attempts_output') if k in bindings)
    if kind == 'declared_calculation':
        bound.update(bindings['outputs'])
    if not bound or bound - outputs:
        raise ValueError('calc rules: unresolved output binding')
    return bound


def read_rules(data_dir, root_dir):
    data_dir = Path(data_dir)
    entries = {r['stable_key']: r for r in read_registry(data_dir)}
    parameters = {p['id']: p for p in read_parameters(data_dir, root_dir)}
    formulas = {f['id'] for f in json.loads((data_dir / 'supplements/formulas/formulas.json').read_text())['formulas']}
    catalog = json.loads((data_dir / 'calc/rules/entries.json').read_text())
    rules = catalog.get('rules')
    if not isinstance(rules, list) or not rules:
        raise ValueError('calc rules: zero rules')
    if entries.get('simulator:avatar', {}).get('status') != 'deferred' \
            or entries.get('simulator:simstats', {}).get('status') != 'excluded':
        raise ValueError('calc rules: avatar and aggregate statistics must remain deferred/excluded')
    seen = set()
    for rule in rules:
        fields(rule, RULE_FIELDS, 'rule')
        key = rule['registry_key']
        entry = entries.get(key)
        if not entry or entry['status'] != 'pending' or rule['id'] != key or key in seen:
            raise ValueError('calc rules: invalid/duplicate/deferred/excluded registry target')
        seen.add(key)
        if rule['name'] != (entry['jp_name'] or key) or rule['simulator_id'] != entry['simulator_id']:
            raise ValueError('calc rules: unconfirmed primary name or simulator reference')
        strings(rule['entity_refs'], 'entity_refs')
        if rule['entity_refs'] != ([entry['entity_ref']] if entry['entity_ref'] else []):
            raise ValueError('calc rules: unresolved entity refs')
        strings(rule['blocked_reasons'], 'blocked reasons')
        if rule['status'] not in ('ready', 'blocked') or (rule['status'] == 'blocked') != bool(rule['blocked_reasons']) \
                or rule['chat'] != ('blocked' if rule['status'] == 'blocked' else 'eligible_after_engine'):
            raise ValueError('calc rules: invalid blocked/chat state')
        if rule['confidence'] not in (*CONFIDENCE, None) \
                or rule['status'] == 'blocked' and rule['confidence'] is not None \
                or rule['assumption'] and rule['guidance'] != 'assumption_notice':
            raise ValueError('calc rules: unsupported confidence/assumption')
        if rule['guidance'] not in ('simulator', 'assumption_notice', 'korean_reference_notice') \
                or rule['assumption'] and rule['guidance'] != 'assumption_notice':
            raise ValueError('calc rules: invalid guidance')
        fields(rule['random_trials'], {'supported': bool, 'limit_ref': (str, type(None)), 'status': str}, 'random_trials')
        trials = rule['random_trials']
        if trials['status'] == 'available':
            if not trials['supported'] or rule['status'] != 'ready' or trials['limit_ref'] != 'chat_random_trial_limit':
                raise ValueError('calc rules: available random trials require a ready rule and the chat limit reference')
        elif trials['status'] != ('pending_engine' if trials['supported'] else 'not_applicable') or trials['limit_ref'] is not None:
            raise ValueError('calc rules: random trials cannot run before engine/limit wiring')
        for prerequisite in rule['prerequisites']:
            fields(prerequisite, {'id': str, 'status': str, 'description': str, 'condition': dict}, 'prerequisite')
            if prerequisite['status'] not in ('required', 'unknown') or prerequisite['status'] == 'unknown' and rule['status'] == 'ready':
                raise ValueError('calc rules: unknown ready prerequisite')
            condition = prerequisite['condition']
            if condition.get('type') in ('less_than_or_equal', 'equal_or_absent', 'absent_together'):
                expected = {'type': str, 'left': str, 'right': str}
                if condition['type'] != 'less_than_or_equal':
                    expected['absent'] = int
                fields(condition, expected, 'condition')
                if condition['type'] != 'less_than_or_equal' and isinstance(condition['absent'], bool):
                    raise ValueError('calc rules: invalid prerequisite absent value')
                ports = {p['name'] for p in rule['inputs']}
                if any(not condition[k].startswith('input:') or condition[k][6:] not in ports for k in ('left', 'right')):
                    raise ValueError('calc rules: unresolved prerequisite operand')
            elif condition.get('type') not in ('independent_constant_probability', 'mode_applicability', 'same_block_exclusive', 'definition') and not (condition.get('type') == 'empty_repeated' and set(condition) == {'type', 'input'}):
                raise ValueError('calc rules: unsupported prerequisite condition')
        # The rule source is the displayed evidence list and may carry
        # Japanese official/Wiki evidence beyond the registry's
        # registration origin (e.g. calculator:encrypt cites JP official
        # notices while the registry records the TalesDB page). It must
        # still be well-formed evidence: registry refs, JP official/Wiki
        # URLs, or a pinned Tale Wiki page; arbitrary sources are rejected.
        registry_refs = {s['ref'] for s in entry['source']}
        if not rule['source']:
            raise ValueError('calc rules: source must reference registry evidence')
        for source in rule['source']:
            if not isinstance(source, dict) or not {'type', 'ref'} <= set(source) \
                    or set(source) - {'type', 'ref', 'path', 'snapshot'} \
                    or source['type'] not in ('external', 'talewiki', 'existing') \
                    or not isinstance(source['ref'], str) or not source['ref'].strip():
                raise ValueError('calc rules: invalid source evidence')
            if source['ref'] not in registry_refs and source['type'] != 'talewiki' \
                    and not source['ref'].startswith((
                        'https://talesweaver.nexon.co.jp/',
                        'http://talesweaver.nexon.co.jp/',
                        'https://talewiki.com/', 'https://wikiwiki.jp/')):
                raise ValueError('calc rules: source must reference registry evidence')
            if source['type'] == 'existing' and not safe_path(data_dir, source['ref']).is_file():
                raise ValueError('calc rules: missing local source')
        validate_ports(rule)
        if not rule['methods']:
            raise ValueError('calc rules: zero methods')
        bound_outputs = set()
        used_parameters = []
        for method in rule['methods']:
            fields(method, METHOD_FIELDS, 'method')
            if method['type'] not in (*METHODS, None) or method['type'] is None and rule['status'] == 'ready':
                raise ValueError('calc rules: unknown ready method')
            if rule['status'] == 'blocked' and method['bindings']:
                raise ValueError('calc rules: blocked operands must remain unresolved')
            strings(method['parameter_refs'], 'parameter refs')
            strings(method['formula_refs'], 'formula refs')
            if set(method['formula_refs']) - formulas or set(method['parameter_refs']) - parameters.keys():
                raise ValueError('calc rules: unresolved formula/parameter refs')
            for reference in method['parameter_refs']:
                spec = parameters[reference]
                used_parameters.append(spec)
                if spec['region'] != 'jp':
                    raise ValueError('calc rules: Korean references cannot be JP calculation defaults')
                if spec['rule_id'] != key:
                    raise ValueError('calc rules: parameter belongs to another registry target')
                if rule['status'] == 'ready' and not default_eligible(spec):
                    raise ValueError('calc rules: blocked parameter used by ready rule')
            for binding in walk_bindings(method['bindings']):
                if binding.startswith('input:') and binding[6:] not in {p['name'] for p in rule['inputs']}:
                    raise ValueError('calc rules: unresolved input binding')
                if '#/' in binding:
                    if binding.split('#/')[0] not in method['parameter_refs']:
                        raise ValueError('calc rules: undeclared parameter pointer')
                    pointer(binding, parameters)
            if rule['status'] == 'ready':
                bound_outputs.update(validate_ready_method(method, rule, parameters))
        if rule['status'] == 'ready':
            if not rule['prerequisites'] or any(p['repeated'] and p['type'] != 'string' for p in rule['inputs']) \
                    or bound_outputs != {p['name'] for p in rule['outputs']}:
                raise ValueError('calc rules: incomplete ready input/output contract')
            # Every declared input must be consumed by a binding or a
            # prerequisite; an orphaned selector input (e.g. core class
            # without its cost transform) would be silently ignored.
            referenced = {binding[6:] for method in rule['methods']
                          for binding in walk_bindings(method['bindings'])
                          if binding.startswith('input:')}
            # Both engines also read these optional inputs by fixed name
            # for their method type (absent means 0). They count as
            # consumed only with the exact optional bounded shape.
            optional_engine_inputs = {
                'encrypt_probability': {'protection_scrolls': 60},
                'level_transition': {'luck_stones': 5, 'protection_tags': 5},
                'exclusive_draw': {'reset_kind': 1},
            }
            ports = {p['name']: p for p in rule['inputs']}
            for method in rule['methods']:
                for name, maximum in optional_engine_inputs.get(method['type'], {}).items():
                    port = ports.get(name)
                    if port is not None:
                        if port['required'] or port['type'] != 'integer' \
                                or port['range'] != {'min': 0, 'max': maximum}:
                            raise ValueError('calc rules: invalid optional engine input')
                        referenced.add(name)
            for prerequisite in rule['prerequisites']:
                condition = prerequisite['condition']
                for operand in (condition.get('left'), condition.get('right'), condition.get('input')):
                    if isinstance(operand, str) and operand.startswith('input:'):
                        referenced.add(operand[6:])
            if referenced != {p['name'] for p in rule['inputs']}:
                raise ValueError('calc rules: ready input is not consumed by any binding')
            # CONFIDENCE is strongest first. A ready rule must declare a
            # confidence and may be weaker than its parameter data (e.g.
            # an inferred formula over observed values), but never
            # stronger than the weakest parameter it consumes. Declared
            # calculations without parameter sets carry their own
            # observed/inferred confidence for their embedded tables.
            if rule['confidence'] is None or used_parameters and \
                    CONFIDENCE.index(rule['confidence']) < max(
                        CONFIDENCE.index(p['confidence']) for p in used_parameters):
                raise ValueError('calc rules: confidence must inherit parameter data')
    required = {k for k, e in entries.items() if e['kind'] in ('calculator', 'simulator') and e['status'] == 'pending'}
    required.add('term:cumulative-probability')
    if seen != required or sum(k.startswith('calculator:') for k in seen) != 10 \
            or sum(k.startswith('simulator:') for k in seen) != 9:
        raise ValueError('calc rules: missing catalog coverage (10 calculators, 9 simulators, general probability)')
    for key, entry in entries.items():
        if entry['calc_rule_ids'] != ([key] if key in seen else []):
            raise ValueError('calc rules: registry rule backlinks mismatch')
    return rules


def verify_rules(data_dir, root_dir):
    rules = read_rules(data_dir, root_dir)
    return {'ok': True, 'rules': len(rules), 'by_kind': dict(Counter(r['registry_key'].split(':')[0] for r in rules)),
            'ready_definitions': [r['id'] for r in rules if r['status'] == 'ready'],
            'blocked': {r['id']: r['blocked_reasons'] for r in rules if r['status'] == 'blocked'},
            'engines_implemented': True}
