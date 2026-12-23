"""One integrity-checked calculation document for packed and snapshot consumers."""
import hashlib
import json
from pathlib import Path
import sys

from talewiki_snapshot import canonical_json

KEY = 'default'
FILE = 'calc-definitions.json'
REGISTRY_FIELDS = ('stable_key', 'jp_name', 'status', 'entity_ref', 'vocabulary_refs', 'simulator_id')


def validate_document(document):
    """Verify the exact payload bytes, even after a JSONB round trip."""
    try:
        if set(document) != {'schema_version', 'version', 'sha256', 'payload'} \
                or type(document['schema_version']) is not int or document['schema_version'] != 1 \
                or not isinstance(document['version'], str) or not document['version'] \
                or not isinstance(document['payload'], str):
            raise ValueError('invalid envelope')
        if hashlib.sha256(document['payload'].encode('utf-8')).hexdigest() != document['sha256']:
            raise ValueError('payload hash mismatch')
        payload = json.loads(document['payload'])
        if set(payload) != {'registry', 'rules', 'parameter_sets', 'formulas'} \
                or any(not isinstance(v, list) for v in payload.values()) \
                or not payload['rules'] or not payload['parameter_sets']:
            raise ValueError('empty/invalid payload')
        registry = {r['stable_key']: r for r in payload['registry']}
        parameters = {p['id']: p for p in payload['parameter_sets']}
        if len(registry) != len(payload['registry']) or len(parameters) != len(payload['parameter_sets']) \
                or any(set(r) != set(REGISTRY_FIELDS) for r in registry.values()) \
                or any(p['region'] != 'jp' or not p['id'].startswith('jp:') for p in parameters.values()):
            raise ValueError('duplicate IDs, unapproved names or Korean defaults')
        sys.path.insert(0, str(Path(__file__).parent / 'scripts'))
        from calc_rules import fields, RULE_FIELDS, validate_ports, validate_ready_method
        from calc_parameters import default_eligible
        seen = set()
        for rule in payload['rules']:
            fields(rule, RULE_FIELDS, 'rule')
            entry = registry[rule['registry_key']]
            if rule['id'] in seen or rule['id'] != rule['registry_key'] or entry['status'] != 'pending' \
                    or rule['name'] != (entry['jp_name'] or entry['stable_key']) \
                    or rule['status'] not in ('ready', 'blocked') \
                    or bool(rule['blocked_reasons']) != (rule['status'] == 'blocked'):
                raise ValueError('invalid rule identity/readiness')
            seen.add(rule['id'])
            validate_ports(rule)
            for method in rule['methods']:
                for ref in method['parameter_refs']:
                    spec = parameters[ref]
                    if spec['rule_id'] != rule['id'] or rule['status'] == 'ready' and not default_eligible(spec):
                        raise ValueError('invalid calculation parameter binding')
                if rule['status'] == 'ready':
                    validate_ready_method(method, rule, parameters)
            if rule['status'] == 'ready' and (rule['assumption'] or not rule['methods'] \
                    or any(p['status'] != 'required' for p in rule['prerequisites'])):
                raise ValueError('unknown calculation premise')
        return payload
    except (KeyError, TypeError, AttributeError, IndexError, json.JSONDecodeError) as exc:
        raise ValueError('invalid calculation document') from exc


def build_document(data_dir, root_dir):
    sys.path.insert(0, str(Path(__file__).parent / 'scripts'))
    from calc_parameters import read_parameters
    from calc_registry import read_registry
    from calc_rules import read_rules
    data_dir = Path(data_dir)
    rules = read_rules(data_dir, root_dir)
    registry = read_registry(data_dir)
    parameters = read_parameters(data_dir, root_dir)
    formulas = json.loads((data_dir / 'supplements/formulas/formulas.json').read_text())['formulas']
    version = json.loads((data_dir / 'calc/rules/entries.json').read_text())['generatedAt']
    return project_document(registry, rules, parameters, formulas, version)


def project_document(registry, rules, parameters, formulas, version):
    """Pure projection, also used by shared engine fixtures without crawl input."""
    refs = {ref for rule in rules for method in rule['methods'] for ref in method['formula_refs']}
    payload = {
        'registry': [{k: r[k] for k in REGISTRY_FIELDS} for r in registry],
        'rules': sorted(rules, key=lambda r: r['id']),
        'parameter_sets': sorted((p for p in parameters if p['region'] == 'jp'), key=lambda p: p['id']),
        'formulas': [f for f in formulas if f['id'] in refs],
    }
    encoded = canonical_json(payload)
    document = {'schema_version': 1, 'version': version,
                'sha256': hashlib.sha256(encoded.encode('utf-8')).hexdigest(), 'payload': encoded}
    validate_document(document)
    return document


def write_document(path, document):
    validate_document(document)
    Path(path).write_text(canonical_json(document) + '\n', encoding='utf-8')
