"""Build the shared engine test document from Git inputs, with no source fetch.

Generation's pinned-source verification belongs to build_document and parameter
integration tests. This fixture only projects those inputs for both interpreters.
"""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools/talewiki'))
from calc_definitions import project_document


def fixture():
    data = ROOT / 'tools/talewiki/data'
    def read(name):
        return json.loads((data / name).read_text(encoding='utf-8'))
    rules = read('calc/rules/entries.json')
    return project_document(read('calc/registry/entries.json')['entries'], rules['rules'],
                            read('calc/parameters/sets.json')['parameter_sets'],
                            read('supplements/formulas/formulas.json')['formulas'], rules['generatedAt'])


if __name__ == '__main__':
    print(json.dumps(fixture(), ensure_ascii=False))
