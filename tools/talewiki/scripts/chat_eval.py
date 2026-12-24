#!/usr/bin/env python3
"""Three-question, human-reviewed evaluation. Never grants IAM or prints secrets."""
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import random
import re
import secrets
import shlex
import subprocess
import sys
import uuid

ROOT = Path(__file__).resolve().parents[3]
PROJECT = 'udm-2319d'
ACCOUNT = 'watchpixel64@gmail.com'
SECRETS = {'udm-talewiki-gemini-api-key': 'UDM_TALEWIKI_GEMINI_API_KEY',
           'udm-talewiki-database-url': 'UDM_TALEWIKI_DATABASE_URL'}
ROLE = 'roles/secretmanager.secretAccessor'
BANK = ROOT/'tools/talewiki/eval/chat-questions.json'
LEGACY = ROOT/'tools/talewiki/eval/questions.json'
BUILD = ROOT/'tools/talewiki/build/evaluations'


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def write_json(path, value):
    # Replace atomically; reports contain synthetic questions, never credentials.
    path = Path(path)
    temporary = path.with_suffix('.tmp')
    with temporary.open('w', encoding='utf-8') as f:
        json.dump(value, f, ensure_ascii=False, indent=2)
        f.write('\n')
    temporary.replace(path)


def question_bank():
    legacy = {q['id']: q for q in read_json(LEGACY)['questions']}
    bank = read_json(BANK)
    rules = {r['id'] for r in read_json(ROOT/'tools/talewiki/data/calc/rules/entries.json')['rules']}
    result = []
    for item in bank['questions']:
        if 'reference_id' in item:
            old = legacy[item['reference_id']]
            q = {'id': item['id'], 'category': old['category'], 'question': old['question'],
                 'reference_titles': old.get('fact_titles') or old['expected_titles'],
                 'review_points': ['参照記事と回答を照合する。キーワードの有無だけで正答としない。'],
                 'reference_facts': old['expected_facts'], 'reference_forbidden': old['forbidden'],
                 'expect_not_found': old.get('expect_not_found', False)}
        else:
            q = dict(item)
        if not q.get('id') or not q.get('question') or not q.get('category') or not q.get('review_points'):
            raise ValueError('invalid question')
        if any(r not in rules for r in q.get('rule_refs', [])):
            raise ValueError('unknown calculation rule')
        result.append(q)
    if len(result) != 60 or len({q['id'] for q in result}) != 60 \
            or len({q['question'] for q in result}) != 60:
        raise ValueError('bank must contain exactly 60 distinct questions')
    return sorted(result, key=lambda q: q['id'])


def bank_hash():
    return hashlib.sha256(BANK.read_bytes()+LEGACY.read_bytes()).hexdigest()


def select_questions(seed):
    return random.Random(seed).sample(question_bank(), 3)


def gcloud_args(secret, plan, action):
    if secret not in SECRETS or action not in ('add', 'remove'):
        raise ValueError('invalid access operation')
    return ['gcloud', 'secrets', action+'-iam-policy-binding', secret,
            '--project='+PROJECT, '--account='+ACCOUNT, '--member=user:'+ACCOUNT,
            '--role='+ROLE, '--condition=title='+plan['condition_title']+',expression='+plan['condition_expression'],
            '--format=none', '--quiet']


def command(args, **kwargs):
    # Never include subprocess output or exception representations in failures.
    if Path(args[0]).name == 'gcloud':
        env = dict(kwargs.pop('env', os.environ))
        # An existing SDK debug configuration must not persist secret access
        # responses. These overrides affect this subprocess only.
        env.update({'CLOUDSDK_CORE_LOG_HTTP': 'false',
                    'CLOUDSDK_CORE_DISABLE_FILE_LOGGING': 'true',
                    'CLOUDSDK_CORE_VERBOSITY': 'error'})
        kwargs['env'] = env
    r = subprocess.run(args, capture_output=True, timeout=kwargs.pop('timeout', 45), **kwargs)
    if r.returncode:
        raise RuntimeError('command failed: '+Path(args[0]).name+' (output suppressed)')
    return r.stdout


def prepare(seed):
    now = datetime.now(timezone.utc)
    expiry = (now+timedelta(minutes=15)).replace(microsecond=0).isoformat().replace('+00:00', 'Z')
    run_id = now.strftime('%Y%m%dT%H%M%SZ')+'-'+uuid.uuid4().hex[:8]
    plan = {'run_id': run_id, 'seed': seed, 'bank_sha256': bank_hash(),
            'source_commit': command(['git', '-C', str(ROOT), 'rev-parse', 'HEAD']).decode().strip(),
            'expires_at': expiry, 'condition_title': 'talewiki-eval-'+run_id,
            'condition_expression': 'request.time < timestamp("'+expiry+'")',
            'questions': select_questions(seed), 'state': 'prepared'}
    directory = BUILD/run_id
    directory.mkdir(parents=True, mode=0o700)
    write_json(directory/'plan.json', plan)
    print('Plan:', directory/'plan.json')
    print('User runs these two commands locally; no key is displayed:')
    for secret in SECRETS:
        print(shlex.join(gcloud_args(secret, plan, 'add')))
    print('Cleanup commands (same conditions, even after expiration):')
    for secret in SECRETS:
        print(shlex.join(gcloud_args(secret, plan, 'remove')))
    print('Selected question IDs:', ', '.join(q['id'] for q in plan['questions']))


def load_plan(path):
    path = Path(path).resolve()
    if path.parent.parent != BUILD.resolve() or path.name != 'plan.json':
        raise ValueError('plan must be under tools/talewiki/build/evaluations/<run>/plan.json')
    if not re.fullmatch(r'[A-Za-z0-9_-]+', path.parent.name):
        raise ValueError('invalid run ID')
    plan = read_json(path)
    expiry = datetime.fromisoformat(plan['expires_at'].replace('Z', '+00:00'))
    if plan['condition_expression'] != 'request.time < timestamp("'+plan['expires_at']+'")' \
            or plan['condition_title'] != 'talewiki-eval-'+path.parent.name \
            or plan['run_id'] != path.parent.name:
        raise ValueError('invalid access condition')
    if expiry.utcoffset() != timedelta(0):
        raise ValueError('expiry must be UTC')
    return path, plan, expiry


def cleanup(path):
    path, plan, _ = load_plan(path)
    results = {}
    for secret in SECRETS:
        try:
            command(gcloud_args(secret, plan, 'remove'))
            results[secret] = 'removed'
        except (OSError, RuntimeError, subprocess.TimeoutExpired):
            results[secret] = 'unconfirmed; use the exact cleanup command from prepare'
    write_json(path.parent/'cleanup.json', results)
    return results


def verify_grants(plan):
    active = command(['gcloud', 'auth', 'list', '--filter=status:ACTIVE', '--format=value(account)']).decode().strip()
    if active != ACCOUNT:
        raise ValueError('active gcloud account must be '+ACCOUNT)
    for secret in SECRETS:
        raw = command(['gcloud', 'secrets', 'get-iam-policy', secret,
                       '--project='+PROJECT, '--account='+ACCOUNT, '--format=json'])
        bindings = json.loads(raw).get('bindings', [])
        if not any(b.get('role') == ROLE and 'user:'+ACCOUNT in b.get('members', [])
                   and b.get('condition', {}).get('title') == plan['condition_title']
                   and b.get('condition', {}).get('expression') == plan['condition_expression']
                   for b in bindings):
            raise ValueError('matching temporary grant missing for '+secret)


def run(path):
    path, plan, expiry = load_plan(path)
    now = datetime.now(timezone.utc)
    if plan['state'] != 'prepared' or plan['bank_sha256'] != bank_hash() \
            or plan['questions'] != select_questions(plan['seed']):
        raise ValueError('plan used or question bank changed; do not retry a paid run')
    if not timedelta(minutes=2) <= expiry-now <= timedelta(minutes=15):
        raise ValueError('grant needs between 2 and 15 minutes remaining')
    current = command(['git', '-C', str(ROOT), 'rev-parse', 'HEAD']).decode().strip()
    if current != plan['source_commit'] or command(['git', '-C', str(ROOT), 'status', '--porcelain']):
        raise ValueError('commit sources and create a fresh plan on a clean tree before evaluation')
    binary = path.parent/'talewiki-eval'
    # Two chats/processes may load the same prepared plan concurrently. Only
    # one may retrieve credentials or make paid requests, even after a crash.
    with (path.parent/'execution.claim').open('x', encoding='utf-8') as claim:
        claim.write(datetime.now(timezone.utc).isoformat()+'\n')
    plan['state'] = 'started'
    write_json(path, plan)  # A failed/partial paid run is never silently repeated.
    env = dict(os.environ)
    credentials = []
    def stage(name):
        plan['stage'] = name
        write_json(path, plan)
    try:
        stage('build')
        command(['go', 'build', '-o', str(binary), './cmd/talewiki-eval'], cwd=ROOT/'apps/bff', timeout=180)
        stage('verify_grants')
        verify_grants(plan)
        for secret, key in SECRETS.items():
            stage('access:'+secret)
            value = command(['gcloud', 'secrets', 'versions', 'access', 'latest', '--secret='+secret,
                             '--project='+PROJECT, '--account='+ACCOUNT]).decode().strip()
            if not value:
                raise ValueError('empty credential')
            env[key] = value
            credentials.append(value)
        # Credentials go only to this process, never in argv or files.
        stage('evaluate')
        raw = command([str(binary), '-plan', str(path)], env=env, timeout=180)
        text = raw.decode()
        report = json.loads(text)
        def contains_secret(value):
            if isinstance(value, str):
                return any(secret in value for secret in credentials)
            if isinstance(value, dict):
                return any(contains_secret(k) or contains_secret(v) for k, v in value.items())
            if isinstance(value, list):
                return any(contains_secret(v) for v in value)
            return False
        if contains_secret(report):
            raise ValueError('credential detected in result; output discarded')
        report.update({'run_id':plan['run_id'], 'source_commit':current, 'seed':plan['seed'],
                       'bank_sha256':plan['bank_sha256'], 'selection':plan['questions'],
                       'human_review':'pending'})
        write_json(path.parent/'result.json', report)
        plan['state'] = 'completed'
        plan['stage'] = 'completed'
    except BaseException as error:
        plan['state'] = 'failed_or_partial; no automatic retry'
        plan['failure_type'] = type(error).__name__
        raise
    finally:
        for key in SECRETS.values():
            env.pop(key, None)
        credentials.clear()
        write_json(path, plan)
        cleanup(path)
    print('Result:', path.parent/'result.json')
    print('Human review pending; no pass/fail judgment or source changes were made.')


def review(path, question_id, verdict, comment):
    path, plan, _ = load_plan(path)
    read_json(path.parent/'result.json')
    if question_id not in {q['id'] for q in plan['questions']}:
        raise ValueError('question not in this run')
    out = path.parent/'reviews.json'
    records = read_json(out) if out.exists() else []
    records.append({'question_id':question_id, 'verdict':verdict, 'comment':comment,
                    'reviewed_at':datetime.now(timezone.utc).isoformat()})
    write_json(out, records)
    print('Human judgment recorded. No automatic remediation.')


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    p = commands.add_parser('prepare')
    p.add_argument('--seed', type=int, default=None)
    commands.add_parser('list')
    for name in ('run', 'cleanup', 'show', 'review'):
        p = commands.add_parser(name)
        p.add_argument('plan', type=Path)
        if name == 'review':
            p.add_argument('question_id')
            p.add_argument('verdict', choices=['accepted','incorrect','needs_detail','hold'])
            p.add_argument('--comment', required=True)
    args = parser.parse_args()
    if args.action == 'prepare': prepare(args.seed if args.seed is not None else secrets.randbits(53))
    elif args.action == 'list': print(json.dumps(question_bank(), ensure_ascii=False, indent=2))
    elif args.action == 'run': run(args.plan)
    elif args.action == 'cleanup': print(json.dumps(cleanup(args.plan), ensure_ascii=False))
    elif args.action == 'show':
        path, _, _ = load_plan(args.plan)
        print(json.dumps(read_json(path.parent/'result.json'), ensure_ascii=False, indent=2))
    else: review(args.plan, args.question_id, args.verdict, args.comment)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, KeyError, OSError, RuntimeError, subprocess.TimeoutExpired):
        print('Evaluation stopped. No secret or subprocess output is shown; inspect plan/state/cleanup metadata.', file=sys.stderr)
        sys.exit(1)
