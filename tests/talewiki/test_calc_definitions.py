"""Shared artifact integrity, snapshot transport, and old release compatibility."""
import copy
import hashlib
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools/talewiki'))
sys.path.insert(0, str(ROOT / 'tools/talewiki/scripts/stages'))
from calculation_fixture import fixture
from calc_definitions import FILE, validate_document, write_document
from talewiki_snapshot import canonical_json, content_hash, load_snapshot, validate_snapshot, write_snapshot
from snapshot_from_entities import build_snapshot
from ingest import build_copy_payloads, validate_staging, IngestError
import packed_artifact as packed


class CalculationDefinitionsTest(unittest.TestCase):
    def setUp(self):
        self.document = fixture()

    def test_projection_is_deterministic_and_excludes_ban_definitions_and_korean_defaults(self):
        self.assertEqual(fixture(), self.document)
        payload = validate_document(self.document)
        self.assertEqual(len(payload['rules']), 20)
        self.assertEqual(len(payload['parameter_sets']), 18)
        self.assertTrue(all(p['region'] == 'jp' for p in payload['parameter_sets']))
        self.assertNotIn('シエナ気運', canonical_json(self.document))
        self.assertNotIn('forbidden_names', self.document['payload'])
        self.assertEqual(sum(r['status'] == 'ready' for r in payload['rules']), 19)

    def test_shared_vectors_are_nonempty_unique_and_cover_every_rule(self):
        cases=json.loads((ROOT/'tools/talewiki/data/calc/vectors/engine.json').read_text())['cases']
        self.assertTrue(cases)
        self.assertEqual(len(cases),len({c['id'] for c in cases}))
        rules={r['id']:r for r in validate_document(self.document)['rules']}
        self.assertTrue(set(rules) <= {c['rule_id'] for c in cases})
        for key,rule in rules.items():
            expected='ok' if rule['status']=='ready' else 'blocked'
            self.assertTrue(any(c['rule_id']==key and c['status']==expected for c in cases),key)

    def test_corruption_and_invalid_payloads_are_rejected(self):
        for edit in (lambda d:d.update(payload=d['payload']+' '), lambda d:d.update(schema_version=2),
                     lambda d:d.update(version=''), lambda d:d.update(sha256='0'*64)):
            value=copy.deepcopy(self.document);edit(value)
            with self.assertRaises(ValueError):validate_document(value)
        for edit in (lambda p:p.update(rules=[]),
                     lambda p:p['parameter_sets'][0].update(region='kr_reference'),
                     lambda p:p['registry'][0].update(forbidden_names=['bad'])):
            value=copy.deepcopy(self.document);payload=json.loads(value['payload']);edit(payload)
            value['payload']=canonical_json(payload);value['sha256']=content_hash(value['payload'])
            with self.assertRaises(ValueError):validate_document(value)

    def test_snapshot_and_packed_transport_identical_payloads(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);views=root/'knowledge/views';views.mkdir(parents=True)
            payload=validate_document(self.document)
            refs={r['entity_ref'] for r in payload['registry'] if r['entity_ref']}
            refs.update(key for p in payload['parameter_sets'] for key in p['entity_refs'])
            for key in refs:
                kind,name=key.split(':',1);path=views/kind/(name+'.json');path.parent.mkdir(exist_ok=True)
                path.write_text(json.dumps({'entity':{'type':kind,'name':name,'stable_key':key}},ensure_ascii=False))
            packed_path=root/FILE;write_document(packed_path,self.document)
            report=build_snapshot(views,root/'snapshot','test',calculations_path=packed_path)
            self.assertTrue(report['valid'], report['validation_errors'])
            manifest,records=load_snapshot(root/'snapshot')
            sys.path.insert(0, str(ROOT / 'tools/talewiki/scripts'))
            from verify import verify_calculation_distribution
            self.assertTrue(verify_calculation_distribution(root,root/'snapshot',ROOT/'tools/talewiki/data')['ok'])
            changed=copy.deepcopy(self.document);changed['version']='different'
            write_document(packed_path,changed)
            with self.assertRaisesRegex(ValueError,'differ'):
                verify_calculation_distribution(root,root/'snapshot')
            write_document(packed_path,self.document)
            self.assertEqual(manifest['counts']['calc_definitions'],1)
            self.assertEqual(manifest['calculations'],{k:self.document[k] for k in ('version','sha256')})
            self.assertEqual(records['calc_definitions.jsonl'][0]['document'],json.loads(packed_path.read_text()))
            columns,body=build_copy_payloads(records,{},'')['calc_definitions']
            self.assertEqual(columns,'definition_key, document, content_hash')
            self.assertIn(self.document['sha256'],body)
            # The stored string is still exact after JSON encode/decode (JSONB's
            # reordering of the outer object cannot change the payload hash).
            self.assertEqual(validate_document(json.loads(json.dumps(self.document)))['rules'],payload['rules'])

    def test_manifest_identity_missing_file_and_empty_definitions_fail(self):
        from talewiki_snapshot import FILES
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);records={name:[] for name in FILES}
            records['calc_definitions.jsonl']=[{'definition_key':'default','document':self.document,'content_hash':content_hash(self.document)}]
            manifest=write_snapshot(root,records,{'dataset_version':'test'})
            manifest['calculations']['sha256']='0'*64
            (root/'manifest.json').write_text(json.dumps(manifest))
            self.assertFalse(validate_snapshot(root)['ok'])
            (root/'calc_definitions.jsonl').unlink()
            self.assertFalse(validate_snapshot(root)['ok'])
            records['calc_definitions.jsonl']=[]
            write_snapshot(root,records,{'dataset_version':'test','calculations':{'version':'test','sha256':'0'*64}})
            self.assertFalse(validate_snapshot(root)['ok'])

    def test_legacy_snapshot_is_valid_without_calculation_file(self):
        source=ROOT/'tools/talewiki/fixtures/mini-snapshot'
        self.assertTrue(validate_snapshot(source)['ok'])
        self.assertEqual(load_snapshot(source)[1]['calc_definitions.jsonl'],[])

    def archive(self, root, document):
        path=root/'archive.tgz'
        with tarfile.open(path,'w:gz') as archive:
            for name in sorted(packed.FILES):
                body=(json.dumps(document).encode() if name==FILE else name.encode())
                member=tarfile.TarInfo(name);member.size=len(body);archive.addfile(member,io.BytesIO(body))
        return path

    def test_seven_file_archive_is_verified_before_replacing_public_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);archive=self.archive(root,self.document);destination=root/'public'
            identity={k:self.document[k] for k in ('version','sha256')}
            packed.install_archive(archive,destination,identity)
            with self.assertRaises(packed.InputError):
                packed.install_archive(archive,destination,{**identity,'version':'different'})
            self.assertEqual(validate_document(json.loads((destination/FILE).read_text())),validate_document(self.document))
            bad={**self.document,'sha256':'0'*64};archive=self.archive(root,bad)
            with self.assertRaises(packed.InputError):packed.install_archive(archive,destination)
            self.assertEqual(json.loads((destination/FILE).read_text()),self.document)

    def test_staging_checks_definition_count_and_identity_before_activation(self):
        identity={k:self.document[k] for k in ('version','sha256')}
        counts={'entities':0,'relations':0,'facts':0,'chunks':0,'views':0,'vocabulary':0,'calc_definitions':1}
        stats={**counts,'calculations':identity,'embeddings':0,'public_old':0,'schema_bytes':1}
        manifest={'counts':counts,'calculations':identity}
        with mock.patch('ingest.run_psql',return_value=json.dumps(stats)):
            validate_staging(manifest,0,800)
        for edit in (lambda s:s.update(calc_definitions=0),lambda s:s.update(calculations=None),
                     lambda s:s.update(calculations={'version':'other','sha256':identity['sha256']})):
            bad=copy.deepcopy(stats);edit(bad)
            with mock.patch('ingest.run_psql',return_value=json.dumps(bad)),self.assertRaises(IngestError):
                validate_staging(manifest,0,800)


class EquipmentMasterSyncTest(unittest.TestCase):
    def test_planner_equipment_matches_canonical_master(self):
        # The planner, the encrypt calculator, the simulator presets, and
        # chat name filling must all read the same equipment values.
        master=json.loads((ROOT/'tools/talewiki/data/calc/parameters/equipment-master.json').read_text())
        planner=json.loads((ROOT/'apps/web/lib/talewiki/planner/equipment.json').read_text())
        # weapon_type is canonical-master-only (the planner does not use
        # it); every planner-relevant value must still match exactly.
        stripped=[{k:v for k,v in row.items() if k!='weapon_type'}
                  for row in master['equipment']]
        self.assertEqual(stripped,planner)
        self.assertTrue(all('weapon_type' in row for row in master['equipment']
                            if row['slot']=='weapon'))
        self.assertGreater(len(planner),0)
        sets=json.loads((ROOT/'tools/talewiki/data/calc/parameters/sets.json').read_text())
        entry=next(s for s in sets['parameter_sets'] if s['id']=='jp:equipment-master')
        self.assertEqual(entry['values']['equipment'],master['equipment'])


if __name__=='__main__':unittest.main()
