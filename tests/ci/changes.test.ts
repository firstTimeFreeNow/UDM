import test from 'node:test';
import assert from 'node:assert/strict';
import { affectedTargets } from '../../tools/ci/changes.ts';
const none = { web: false, bff: false, apps_script: false, tooling: false };
test('component changes run their own checks without unrelated product builds', () => {
  assert.deepEqual(affectedTargets(['apps/web/components/afetiria/answer.tsx']), {...none, web:true});
  assert.deepEqual(affectedTargets(['apps/bff/internal/domain/schedule.go']), {...none, bff:true});
  assert.deepEqual(affectedTargets(['apps/apps-script/src/main.ts']), {...none, apps_script:true});
});
test('shared schemas, dependencies and build infrastructure run all checks', () => {
  for (const path of ['packages/contracts/openapi.json','pnpm-lock.yaml','tools/build.ts','.github/workflows/ci.yml'])
    assert.deepEqual(affectedTargets([path]), {web:true,bff:true,apps_script:true,tooling:true});
});
test('automation and cross-language test helpers are included', () => {
  assert.equal(affectedTargets(['.github/scripts/release.ts']).tooling,true);
  assert.equal(affectedTargets(['tools/apps-script/deploy.ts']).apps_script,true);
  assert.deepEqual(affectedTargets(['tests/helpers/signature.ts']), {...none,web:true,bff:true,apps_script:true});
  assert.deepEqual(affectedTargets(['README.md']),none);
});
test('combined and removed paths retain all affected targets', () => {
  assert.deepEqual(affectedTargets(['apps/web/old.ts','apps/bff/old.go','tests/apps-script/old.test.ts']), {...none,web:true,bff:true,apps_script:true});
});

test('new uncategorized source and root container configuration cannot bypass CI', () => {
  assert.deepEqual(affectedTargets(['tests/new-feature.test.ts']),{web:true,bff:true,apps_script:true,tooling:true});
  assert.equal(affectedTargets(['.dockerignore']).bff,true);
});

test('service versions run their component checks and release tooling checks', () => {
  assert.deepEqual(affectedTargets(['apps/web/RELEASE']), {...none, web:true, tooling:true});
  assert.deepEqual(affectedTargets(['apps/bff/RELEASE']), {...none, bff:true, tooling:true});
  assert.deepEqual(affectedTargets(['apps/apps-script/RELEASE']), {...none, apps_script:true, tooling:true});
});

test('snapshot versions, generation and ingestion tests run tooling checks', () => {
  for (const path of ['tools/talewiki/RELEASE', 'tools/talewiki/ingest.py', 'tests/talewiki/test_snapshot_release.py']) {
    assert.deepEqual(affectedTargets([path]), {...none, tooling:true});
  }
});

test('Terraform definitions, lock files and orchestration run tooling checks', () => {
  for (const path of ['infra/terraform/udm/main.tf', 'infra/terraform/bootstrap/.terraform.lock.hcl', 'tools/terraform/ci.py', 'tests/terraform/test_ci.py']) {
    assert.deepEqual(affectedTargets([path]), {...none, tooling:true});
  }
});


test('calculation source and shared fixtures validate both engines', () => {
  for (const path of ['tools/talewiki/data/calc/rules/entries.json', 'tools/talewiki/data/calc/parameters/sets.json', 'tools/talewiki/data/calc/vectors/engine.json', 'tools/talewiki/calc_definitions.py', 'tests/talewiki/calculation_fixture.py'])
    assert.deepEqual(affectedTargets([path]), {...none, web:true, bff:true, tooling:true});
});

test('representative chat calculation questions validate the BFF', () => {
  assert.deepEqual(affectedTargets(['tests/talewiki/calculation_questions.json']), {...none,bff:true,tooling:true});
});
