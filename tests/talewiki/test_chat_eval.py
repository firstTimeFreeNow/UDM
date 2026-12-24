"""Evaluation sampling, human review and secret handling without cloud access."""
import copy
from datetime import datetime, timedelta, timezone
import importlib.util
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('chat_eval', ROOT/'tools/talewiki/scripts/chat_eval.py')
evaluation = importlib.util.module_from_spec(spec)
spec.loader.exec_module(evaluation)


class ChatEvaluationTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.build = Path(temp.name)
        patcher = patch.object(evaluation, 'BUILD', self.build)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.directory = self.build/'fixture'
        self.directory.mkdir()
        self.path = self.directory/'plan.json'
        expiry = (datetime.now(timezone.utc)+timedelta(minutes=14)).isoformat().replace('+00:00','Z')
        self.plan = {'run_id':'fixture','seed':13,'bank_sha256':evaluation.bank_hash(),
                     'source_commit':'fixed','state':'prepared','expires_at':expiry,
                     'condition_title':'talewiki-eval-fixture',
                     'condition_expression':'request.time < timestamp("'+expiry+'")',
                     'questions':evaluation.select_questions(13)}
        evaluation.write_json(self.path, self.plan)

    def test_sixty_diverse_questions_and_reproducible_three_without_replacement(self):
        bank = evaluation.question_bank()
        self.assertEqual(len(bank),60)
        self.assertEqual(sum(q['category']=='計算・条件判断' for q in bank),12)
        self.assertGreaterEqual(len({q['category'] for q in bank}),15)
        self.assertEqual(evaluation.select_questions(13),evaluation.select_questions(13))
        seen=set()
        for seed in range(500):
            sample=evaluation.select_questions(seed)
            self.assertEqual(len({q['id'] for q in sample}),3)
            seen.update(q['id'] for q in sample)
        self.assertEqual(len(seen),60)

    def test_access_commands_are_specific_expiring_and_exactly_reversible(self):
        for secret in evaluation.SECRETS:
            add=evaluation.gcloud_args(secret,self.plan,'add')
            remove=evaluation.gcloud_args(secret,self.plan,'remove')
            self.assertEqual(add[3:],remove[3:])
            self.assertIn('--role=roles/secretmanager.secretAccessor',add)
            self.assertIn('--condition=title=talewiki-eval-fixture,expression='+self.plan['condition_expression'],add)
            self.assertNotIn('--all',remove)
        with self.assertRaises(ValueError):
            evaluation.gcloud_args('unrelated',self.plan,'add')

    def test_sdk_debug_and_file_logging_are_disabled_only_in_child(self):
        with patch.dict(evaluation.os.environ, {'CLOUDSDK_CORE_LOG_HTTP':'true'}), \
             patch.object(evaluation.subprocess,'run',return_value=SimpleNamespace(returncode=0,stdout=b'captured')) as run:
            self.assertEqual(evaluation.command(['gcloud','fixture'] ),b'captured')
            env=run.call_args.kwargs['env']
            self.assertEqual(env['CLOUDSDK_CORE_LOG_HTTP'],'false')
            self.assertEqual(env['CLOUDSDK_CORE_DISABLE_FILE_LOGGING'],'true')
            self.assertEqual(evaluation.os.environ['CLOUDSDK_CORE_LOG_HTTP'],'true')

    def test_prepare_never_grants_or_reads_secrets(self):
        with patch.object(evaluation,'command',return_value=b'fixed') as command, patch('builtins.print'):
            evaluation.prepare(13)
        self.assertEqual(command.call_count,1)
        self.assertEqual(command.call_args.args[0][0],'git')
        plans=[p for p in self.build.glob('*/plan.json') if p!=self.path]
        self.assertEqual(len(plans),1)
        plan=evaluation.read_json(plans[0])
        self.assertEqual(plan['questions'],evaluation.select_questions(13))
        self.assertEqual(plan['state'],'prepared')

    def test_verify_requires_both_exact_grants_before_retrieval(self):
        good={'bindings':[{'role':evaluation.ROLE,'members':['user:'+evaluation.ACCOUNT],
                           'condition':{'title':self.plan['condition_title'],'expression':self.plan['condition_expression']}}]}
        with patch.object(evaluation,'command',side_effect=[evaluation.ACCOUNT.encode(),json.dumps(good).encode(),b'{"bindings":[]}']):
            with self.assertRaises(ValueError):evaluation.verify_grants(self.plan)
        with patch.object(evaluation,'command',side_effect=[b'other@example.com']):
            with self.assertRaises(ValueError):evaluation.verify_grants(self.plan)

    def test_used_changed_expired_and_injected_plans_stop_before_subprocesses(self):
        for change in [{'state':'completed'},{'bank_sha256':'wrong'},
                       {'questions':evaluation.select_questions(14)},
                       {'expires_at':'2000-01-01T00:00:00Z','condition_expression':'request.time < timestamp("2000-01-01T00:00:00Z")'},
                       {'condition_expression':'true'}]:
            plan=copy.deepcopy(self.plan);plan.update(change)
            evaluation.write_json(self.path,plan)
            with self.subTest(change=change), patch.object(evaluation,'command') as command:
                with self.assertRaises(ValueError):evaluation.run(self.path)
                command.assert_not_called()

    def test_failure_after_secret_access_cleans_up_both_exact_grants_without_retry(self):
        calls=[]
        def command(args,**kwargs):
            calls.append(args)
            if args[0]=='git':return b'fixed\n' if 'rev-parse' in args else b''
            if 'versions' in args:return b'fixture-secret-value'
            if args[0]=='go':return b''
            if 'remove-iam-policy-binding' in args:return b''
            raise RuntimeError('fixture failure')
        with patch.object(evaluation,'command',side_effect=command), patch.object(evaluation,'verify_grants'):
            with self.assertRaises(RuntimeError):evaluation.run(self.path)
        self.assertEqual(sum('remove-iam-policy-binding' in c for c in calls),2)
        self.assertEqual(sum(c[0].endswith('talewiki-eval') for c in calls),1)
        self.assertIn('failed_or_partial',evaluation.read_json(self.path)['state'])
        for p in self.directory.iterdir():self.assertNotIn('fixture-secret-value',p.read_text())

    def test_another_process_cannot_repeat_a_claimed_paid_run(self):
        (self.directory/'execution.claim').write_text('already claimed')
        def command(args,**kwargs):
            if args[0]=='git':return b'fixed' if 'rev-parse' in args else b''
            if args[0]=='go':return b''
            self.fail('credential retrieval or paid process must not run')
        with patch.object(evaluation,'command',side_effect=command),patch.object(evaluation,'verify_grants'):
            with self.assertRaises(FileExistsError):evaluation.run(self.path)

    def test_success_records_raw_answers_and_metadata_without_secrets(self):
        def command(args,**kwargs):
            if args[0]=='git':return b'fixed' if 'rev-parse' in args else b''
            if 'versions' in args:return b'fixture-secret-value'
            if args[0].endswith('talewiki-eval'):
                self.assertNotIn('fixture-secret-value',' '.join(args))
                self.assertEqual(kwargs['env']['UDM_TALEWIKI_GEMINI_API_KEY'],'fixture-secret-value')
                return b'{"results":[{"answer":"unchanged"}]}'
            return b''
        with patch.object(evaluation,'command',side_effect=command),patch.object(evaluation,'verify_grants'),patch('builtins.print'):
            evaluation.run(self.path)
        report=evaluation.read_json(self.directory/'result.json')
        self.assertEqual(report['results'][0]['answer'],'unchanged')
        self.assertEqual(report['human_review'],'pending')
        self.assertEqual(report['selection'],self.plan['questions'])
        self.assertEqual(evaluation.read_json(self.path)['state'],'completed')
        self.assertEqual(set(evaluation.read_json(self.directory/'cleanup.json').values()),{'removed'})

    def test_returned_secrets_are_discarded_and_never_saved(self):
        def command(args,**kwargs):
            if args[0]=='git':return b'fixed' if 'rev-parse' in args else b''
            if 'versions' in args:return b'fixture-secret-value'
            if args[0].endswith('talewiki-eval'):return b'{"answer":"fixture-secret-value"}'
            return b''
        with patch.object(evaluation,'command',side_effect=command),patch.object(evaluation,'verify_grants'):
            with self.assertRaises(ValueError):evaluation.run(self.path)
        self.assertFalse((self.directory/'result.json').exists())

    def test_review_is_explicit_human_input_and_preserves_raw_answer(self):
        result={'results':[{'answer':'unchanged raw answer'}]}
        evaluation.write_json(self.directory/'result.json',result)
        evaluation.review(self.path,self.plan['questions'][0]['id'],'incorrect','User: wrong condition')
        self.assertEqual(evaluation.read_json(self.directory/'result.json'),result)
        self.assertEqual(evaluation.read_json(self.directory/'reviews.json')[0]['verdict'],'incorrect')
        with self.assertRaises(ValueError):evaluation.review(self.path,'other','accepted','not sampled')


if __name__=='__main__':unittest.main()
