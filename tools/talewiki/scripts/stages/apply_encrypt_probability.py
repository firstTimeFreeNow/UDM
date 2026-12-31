#!/usr/bin/env python3
"""Render pinned JP encrypt probability data to both view JSON and HTML.

The JSON sections feed direct snapshots/RAG; HTML alone is not an ingest path.
Probability literals live only in calc/parameters and are verified against the
saved Wiki source by calc_parameters. Never fetch linked sources here.
"""
from decimal import Decimal
import html
import json
import os
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from calc_parameters import read_parameters

DATA = Path(os.environ.get('TALWIKI_DATA_DIR') or HERE.parent/'data')
ROOT = Path(os.environ.get('TALWIKI_ROOT_DIR') or HERE.parent/'build')
KNOWLEDGE = Path(os.environ.get('TALWIKI_KNOWLEDGE_DIR') or ROOT/'knowledge')
START = '<!-- encrypt-probability:start -->'
END = '<!-- encrypt-probability:end -->'
SECTION = 'インクリの成功確率'


def probability_items(spec):
    modes = spec['values']['modes']
    rows = [['種類', '現在までの成功回数', '1回の成功確率']]
    for name, mode in modes.items():
        schedule = mode['rows']
        for index, row in enumerate(schedule):
            stage = str(row['stage'])
            if index == len(schedule)-1:
                stage += '以降'
            percent = format((Decimal(row['probability'])*100).normalize(), 'f')
            rows.append([name, stage, percent+'%'])
    return [
        {'sub': '', 'text': '通常のインクリの相談では、装備を破壊しないビアヌのインクリとエタインクリを区別します。ロード・加護・祝福・王室などの破壊リスクがある方式とは別です。'},
        {'sub': '', 'text': '表の回数は試した回数ではなく、現在までに成功したインクリ回数です。ビアヌの確率は表の最終行以降も同じです。エタインクリは装備条件にエタレベルが設定されている装備にのみ利用できます。'},
        {'sub': '', 'table': rows},
        {'sub': '', 'text': '「20回通す」は20回成功させる目標であり、20回試すこととは異なります。必要な試行回数や費用は現在の成功回数・目標・種類・対象装備・日本版の1回あたり費用から計算します。'},
    ]


def render(items):
    parts = [START, '<h2>'+SECTION+'</h2>', '<div class="card">']
    for item in items:
        if 'text' in item:
            parts.append('<p>'+html.escape(item['text'])+'</p>')
        else:
            parts.append('<table>')
            for index, row in enumerate(item['table']):
                tag = 'th' if index == 0 else 'td'
                parts.append('<tr>'+''.join('<'+tag+'>'+html.escape(c)+'</'+tag+'>' for c in row)+'</tr>')
            parts.append('</table>')
    return '\n'.join(parts+['</div>', END])


def main():
    specs = read_parameters(DATA, ROOT)
    spec = next(s for s in specs if s['id'] == 'jp:encrypt-probability')
    items = probability_items(spec)
    for slug in ('system-e6e28b7552', 'system-9663016c02'):
        path = KNOWLEDGE/'views/system'/(slug+'.json')
        doc = json.loads(path.read_text())
        doc.setdefault('sections', {})[SECTION] = items
        # Remove the source attached solely by the replaced HTML-only stage.
        sources = doc['entity'].setdefault('sources', [])
        sources[:] = [s for s in sources if s.get('name') != 'インクリプト最適化計算機（테일즈DB）']
        source = spec['source'][0]
        if not any(s.get('url') == source['url'] for s in sources):
            sources.append({'name': '装備システム/インクリ', 'type': 'talewiki',
                            'url': source['url'], 'snapshot': source['snapshot']})
        path.write_text(json.dumps(doc, ensure_ascii=False, indent=1)+'\n')
        path = path.with_name(slug+'-view.html')
        text = re.sub(re.escape(START)+'.*?'+re.escape(END), '', path.read_text(), flags=re.S)
        section = render(items)
        for anchor in ('<!-- cross-links:start -->', '<p class="src">出典', '</div></body>'):
            if anchor in text:
                text = text.replace(anchor, section+anchor, 1)
                break
        else:
            raise ValueError('encrypt probability: missing view insertion point')
        path.write_text(text)
    print('encrypt probability applied to JSON and HTML')


if __name__ == '__main__':
    main()
