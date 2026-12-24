import test from 'node:test';
import assert from 'node:assert/strict';
import { RELEASE_TYPES, bumpVersion, parseVersion, validateBump } from './release-version.ts';
import { prepareRelease, validateReleasePR, publishRelease, validateDeployment, dispatchDeployment, prepareSelectedReleases, SERVICES, attachPackedManifest, validatePackedManifest, githubApi, PACKED_MANIFEST_FILE } from './release.ts';

const REPO = 'firstTimeFreeNow/UDM';
const file = version => ({ content: Buffer.from(`${version}\n`).toString('base64'), sha: 'blob' });
const SNAPSHOT_SHA = 'a'.repeat(40);
const PACKED = { bucket: 'udm-talewiki-snapshots', key: 'snapshots/0.3.0/packed.tar.gz', version: SNAPSHOT_SHA,
  bytes: 1234, sha256: 'b'.repeat(64), calculations: { version: '2026-12-23', sha256: 'c'.repeat(64) } };
const LEGACY_PACKED = { bucket: PACKED.bucket, key: 'packed/' + 'd'.repeat(40) + '/packed.tar.gz', version: 'd'.repeat(40), bytes: 100, sha256: 'e'.repeat(64) };
const jsonFile = value => ({ content: Buffer.from(JSON.stringify(value)).toString('base64'), sha: 'packed-blob' });
function frontPackedRoutes(...refs): Record<string, any> {
  const routes = {
    'GET /git/ref/tags/snapshot%2Fv0.3.0': { object: { type: 'commit', sha: SNAPSHOT_SHA } },
    [`GET /contents/tools/talewiki/RELEASE?ref=${SNAPSHOT_SHA}`]: file('0.3.0'),
    'GET /releases/tags/snapshot%2Fv0.3.0': { id: 12, tag_name: 'snapshot/v0.3.0', draft: false, prerelease: false },
    'GET /releases/12/assets?per_page=100&page=1': [{ id: 34, name: 'packed-manifest.json', state: 'uploaded', size: 500 }],
    'GET /releases/assets/34': PACKED,
  };
  for (const ref of refs) {
    routes[`GET /contents/tools/talewiki/RELEASE?ref=${ref}`] = file('0.3.0');
    routes[`GET /contents/${PACKED_MANIFEST_FILE}?ref=${ref}`] = jsonFile(PACKED);
  }
  return routes;
}
function frontCommitRoutes() {
  return {
    'GET /git/commits/base': { tree: { sha: 'base-tree' } },
    'POST /git/trees': { sha: 'new-tree' },
    'POST /git/commits': { sha: 'head' },
    'PATCH /git/refs/heads/release/front/v1.2.4': {},
  };
}

function mock(routes) {
  const calls = [];
  const api = async (path, method = 'GET', body) => {
    calls.push({ path, method, body });
    const key = `${method} ${path}`;
    if (!(key in routes)) { const error = Object.assign(new Error(`Not found: ${key}`), { status: 404 }); throw error; }
    const value = routes[key];
    if (typeof value === 'function') return value(body);
    return value;
  };
  return { api, calls, writes: () => calls.filter(call => call.method !== 'GET') };
}
function prepareRoutes() {
  return {
    ...frontPackedRoutes('base', 'head'),
    ...frontCommitRoutes(),
    [`GET /contents/${PACKED_MANIFEST_FILE}?ref=base`]: jsonFile(LEGACY_PACKED),
    'GET /git/ref/heads/main': { object: { sha: 'base' } },
    'GET /contents/apps/web/RELEASE?ref=base': file('1.2.3'),
    'GET /pulls?state=open&base=main&per_page=100&page=1': [],
    'POST /git/refs': {},
    'PUT /contents/apps/web/RELEASE': {},
    'POST /pulls': { html_url: 'https://github.com/firstTimeFreeNow/UDM/pull/1' },
  };
}
function mergedRoutes() {
  return {
    ...frontPackedRoutes('merged'),
    'GET /pulls/1': { merged: true, base: { ref: 'main' }, head: { ref: 'release/front/v1.2.4', repo: { full_name: REPO } }, merge_commit_sha: 'merged' },
    'GET /pulls/1/files?per_page=100&page=1': [{ filename: 'apps/web/RELEASE', status: 'modified' }, { filename: PACKED_MANIFEST_FILE, status: 'modified' }],
    'GET /git/commits/merged': { parents: [{ sha: 'previous' }] },
    'GET /contents/apps/web/RELEASE?ref=previous': file('1.2.3'),
    'GET /contents/apps/web/RELEASE?ref=merged': file('1.2.4'),
  };
}

for (const [type, expected] of [['major', '2.0.0'], ['minor', '1.3.0'], ['patch', '1.2.4'], ['hotfix', '1.2.3-hotfix.3']]) {
  test(`bump ${type} resets lower components`, () => assert.equal(bumpVersion('1.2.3-hotfix.2', type), expected));
}
test('first hotfix uses suffix .1', () => assert.equal(bumpVersion('0.1.0', 'hotfix'), '0.1.0-hotfix.1'));
test('invalid versions, inputs and overflow fail', () => {
  for (const value of ['v1.2.3', '1.2', '01.2.3', '1.2.3.4', '1.2.3-hotfix.0', '1.2.3-beta.1', '1.2.3\nmalicious', '9007199254740992.0.0']) assert.throws(() => parseVersion(value));
  assert.throws(() => bumpVersion('1.2.3', 'miner'));
  assert.throws(() => bumpVersion('9007199254740991.0.0', 'major'));
});
test('validate only a single increment, including consecutive hotfixes', () => {
  for (const type of RELEASE_TYPES) assert.equal(validateBump('1.2.3', bumpVersion('1.2.3', type)), type);
  assert.equal(validateBump('1.2.3-hotfix.1', '1.2.3-hotfix.2'), 'hotfix');
  for (const value of ['1.2.3', '1.2.5', '1.1.0', '2.0.1']) assert.throws(() => validateBump('1.2.3', value));
});
test('front prepare creates one atomic commit for RELEASE and the packed pin without publishing', async () => {
  const m = mock(prepareRoutes());
  const result = await prepareRelease(m.api, REPO, 'patch', 'front');
  assert.equal(result.version, '1.2.4');
  assert.deepEqual(m.writes().map(call => call.path), ['/git/trees', '/git/commits', '/git/refs', '/pulls']);
  const tree = m.writes()[0].body;
  assert.equal(tree.base_tree, 'base-tree');
  assert.deepEqual(tree.tree.map(blob => blob.path), ['apps/web/RELEASE', PACKED_MANIFEST_FILE]);
  assert.equal(tree.tree[0].content, '1.2.4\n');
  assert.deepEqual(JSON.parse(tree.tree[1].content), PACKED);
  assert.equal(m.writes()[1].body.author.name, 'firstTimeFreeNow');
  assert.deepEqual(m.writes()[1].body.parents, ['base']);
  assert.equal(m.writes()[2].body.sha, 'head');
});
test('invalid type cannot make writes', async () => {
  const m = mock({}); await assert.rejects(prepareRelease(m.api, REPO, 'invalid', 'front')); assert.equal(m.calls.length, 0);
});
test('rerun returns existing unchanged release PR', async () => {
  const routes = prepareRoutes();
  routes['GET /pulls?state=open&base=main&per_page=100&page=1'] = [{ number: 1, head: { repo: { full_name: REPO }, ref: 'release/front/v1.2.4', sha: 'head' }, html_url: 'existing' }];
  routes['GET /pulls/1/files?per_page=100&page=1'] = [{ filename: 'apps/web/RELEASE' }, { filename: PACKED_MANIFEST_FILE }];
  routes['GET /contents/apps/web/RELEASE?ref=head'] = file('1.2.4');
  const m = mock(routes); assert.equal((await prepareRelease(m.api, REPO, 'patch', 'front')).url, 'existing'); assert.equal(m.writes().length, 0);
});
test('different open release PR blocks a second release', async () => {
  const routes = prepareRoutes(); routes['GET /pulls?state=open&base=main&per_page=100&page=1'] = [{ head: { repo: { full_name: REPO }, ref: 'release/front/v2.0.0' }, html_url: 'existing' }];
  const m = mock(routes); await assert.rejects(prepareRelease(m.api, REPO, 'patch', 'front'), /already exists/); assert.equal(m.writes().length, 0);
});
test('recover a run interrupted immediately after branch creation', async () => {
  const routes = prepareRoutes(); routes['GET /git/ref/heads/release/front/v1.2.4'] = { object: { sha: 'base' } }; routes['GET /compare/base...base'] = { status: 'identical', files: [] };
  const m = mock(routes); await prepareRelease(m.api, REPO, 'patch', 'front'); assert.deepEqual(m.writes().map(call => call.path), ['/git/trees', '/git/commits', '/git/refs/heads/release/front/v1.2.4', '/pulls']);
});
test('recover a branch committed before PR creation failed', async () => {
  const routes = prepareRoutes(); routes['GET /git/ref/heads/release/front/v1.2.4'] = { object: { sha: 'head' } }; routes['GET /compare/base...head'] = { status: 'ahead', ahead_by: 1, files: [{ filename: 'apps/web/RELEASE' }, { filename: PACKED_MANIFEST_FILE }] }; routes['GET /contents/apps/web/RELEASE?ref=head'] = file('1.2.4');
  const m = mock(routes); await prepareRelease(m.api, REPO, 'patch', 'front'); assert.deepEqual(m.writes().map(call => call.path), ['/pulls']);
});
test('validate uses the actual merge commit and its first parent', async () => {
  const m = mock(mergedRoutes()); assert.deepEqual(await validateReleasePR(m.api, REPO, 1), { service: 'front', version: '1.2.4', sha: 'merged', type: 'patch' }); assert.equal(m.writes().length, 0);
});
test('unmerged, foreign, or non-release PR cannot publish', async () => {
  for (const modify of [pr => pr.merged = false, pr => pr.head.repo.full_name = 'other/repo', pr => pr.head.ref = 'feature', pr => pr.base.ref = 'other']) {
    const routes = mergedRoutes(); modify(routes['GET /pulls/1']); const m = mock(routes); await assert.rejects(validateReleasePR(m.api, REPO, 1)); assert.equal(m.writes().length, 0);
  }
});
test('extra changes, stale or mismatched versions cannot release', async () => {
  for (const modify of [r => r['GET /pulls/1/files?per_page=100&page=1'].push({ filename: 'app/page.tsx' }), r => r['GET /contents/apps/web/RELEASE?ref=previous'] = file('1.2.4'), r => r['GET /pulls/1'].head.ref = 'release/front/v1.3.0']) {
    const routes = mergedRoutes(); modify(routes); await assert.rejects(validateReleasePR(mock(routes).api, REPO, 1));
  }
});
test('publish targets the verified SHA and reruns are idempotent', async () => {
  const routes = { ...frontPackedRoutes('merged'), 'GET /contents/apps/web/RELEASE?ref=merged': file('1.2.4'), 'POST /releases': body => ({ html_url: body.tag_name }) };
  const first = mock(routes); assert.equal(await publishRelease(first.api, '1.2.4', 'merged', 'front'), 'front/v1.2.4'); assert.equal(first.writes()[0].body.target_commitish, 'merged');
  routes['GET /git/ref/tags/front%2Fv1.2.4'] = { object: { type: 'commit', sha: 'merged' } }; routes['GET /releases/tags/front%2Fv1.2.4'] = { draft: false, prerelease: false, html_url: 'existing' };
  const rerun = mock(routes); assert.equal(await publishRelease(rerun.api, '1.2.4', 'merged', 'front'), 'existing'); assert.equal(rerun.writes().length, 0);
});
test('a tag pointing to another commit or a mismatched RELEASE prevents publishing', async () => {
  const routes = { ...frontPackedRoutes('merged'), 'GET /contents/apps/web/RELEASE?ref=merged': file('1.2.4'), 'GET /git/ref/tags/front%2Fv1.2.4': { object: { type: 'commit', sha: 'other' } } };
  const m = mock(routes); await assert.rejects(publishRelease(m.api, '1.2.4', 'merged', 'front'), /different commit/); assert.equal(m.writes().length, 0);
  await assert.rejects(publishRelease(m.api, '1.2.5', 'merged', 'front'), /does not match/);
});

function deploymentRoutes() {
  return {
    ...frontPackedRoutes('merged'),
    'GET /git/ref/tags/front%2Fv1.2.4': { object: { type: 'commit', sha: 'merged' } },
    'GET /contents/apps/web/RELEASE?ref=merged': file('1.2.4'),
    'GET /releases/tags/front%2Fv1.2.4': { tag_name: 'front/v1.2.4', draft: false, prerelease: false, html_url: 'published' },
    'POST /actions/workflows/deploy.yml/dispatches': null,
  };
}
test('deployment validates the exact tag, commit and published release without writes', async () => {
  const m = mock(deploymentRoutes());
  assert.deepEqual(await validateDeployment(m.api, 'refs/tags/front/v1.2.4', 'merged', 'front'), { service: 'front', version: '1.2.4', sha: 'merged', tag: 'front/v1.2.4' });
  assert.equal(m.writes().length, 0);
});
test('deployment accepts annotated release tags resolving to the checked out commit', async () => {
  const routes = deploymentRoutes();
  routes['GET /git/ref/tags/front%2Fv1.2.4'] = { object: { type: 'tag', sha: 'annotated' } };
  routes['GET /git/tags/annotated'] = { object: { type: 'commit', sha: 'merged' } };
  await validateDeployment(mock(routes).api, 'refs/tags/front/v1.2.4', 'merged', 'front');
});
test('branch and PR refs cannot deploy even when RELEASE matches', async () => {
  for (const ref of ['refs/heads/main', 'refs/pull/7/merge', 'refs/heads/v1.2.4', 'refs/tags/front/vinvalid']) {
    const m = mock(deploymentRoutes());
    await assert.rejects(validateDeployment(m.api, ref, 'merged', 'front'));
    assert.equal(m.calls.length, 0);
  }
});
test('missing, moved, unpublished or inconsistent releases cannot dispatch deployment', async () => {
  const changes = [
    r => delete r['GET /git/ref/tags/front%2Fv1.2.4'],
    r => r['GET /git/ref/tags/front%2Fv1.2.4'].object.sha = 'other',
    r => r['GET /contents/apps/web/RELEASE?ref=merged'] = file('1.2.5'),
    r => delete r['GET /releases/tags/front%2Fv1.2.4'],
    r => r['GET /releases/tags/front%2Fv1.2.4'].draft = true,
    r => r['GET /releases/tags/front%2Fv1.2.4'].prerelease = true,
    r => r['GET /releases/tags/front%2Fv1.2.4'].tag_name = 'front/v1.2.5',
  ];
  for (const change of changes) {
    const routes = deploymentRoutes(); change(routes); const m = mock(routes);
    await assert.rejects(dispatchDeployment(m.api, '1.2.4', 'merged', 'front'));
    assert.equal(m.writes().length, 0);
  }
});
test('dispatch runs on the published tag and can retry after publication without republishing', async () => {
  const m = mock(deploymentRoutes());
  assert.equal(await publishRelease(m.api, '1.2.4', 'merged', 'front'), 'published');
  await dispatchDeployment(m.api, '1.2.4', 'merged', 'front');
  assert.deepEqual(m.writes(), [{ path: '/actions/workflows/deploy.yml/dispatches', method: 'POST', body: { ref: 'front/v1.2.4' } }]);
});
test('dispatch failures are surfaced so a failed handoff does not appear successful', async () => {
  const routes = deploymentRoutes();
  routes['POST /actions/workflows/deploy.yml/dispatches'] = () => { throw new Error('Dispatch denied'); };
  await assert.rejects(dispatchDeployment(mock(routes).api, '1.2.4', 'merged', 'front'), /Dispatch denied/);
});

for (const service of Object.keys(SERVICES)) {
  test(`${service}: creates an isolated release PR and ignores other service PRs`, async () => {
    const config = SERVICES[service];
    const routes = {
      ...(service === 'front' ? { ...frontPackedRoutes('base'), ...frontCommitRoutes(), [`GET /contents/${PACKED_MANIFEST_FILE}?ref=base`]: jsonFile(LEGACY_PACKED) } : {}),
      'GET /git/ref/heads/main': { object: { sha: 'base' } },
      [`GET /contents/${config.file}?ref=base`]: file('2.3.4'),
      'GET /pulls?state=open&base=main&per_page=100&page=1': [
        { head: { repo: { full_name: REPO }, ref: `release/${service === 'front' ? 'backend' : 'front'}/v99.0.0` } },
      ],
      'POST /git/refs': {},
      [`PUT /contents/${config.file}`]: {},
      'POST /pulls': { html_url: `pr-${service}` },
    };
    const m = mock(routes);
    assert.equal((await prepareRelease(m.api, REPO, 'minor', service)).url, `pr-${service}`);
    assert.equal(m.writes().find(call => call.path === '/git/refs').body.ref, `refs/heads/release/${service}/v2.4.0`);
    if (service === 'front') assert.equal(m.writes()[0].body.tree[0].path, config.file);
    else assert.equal(m.writes()[1].path, `/contents/${config.file}`);
    assert.equal(m.writes().at(-1).body.head, `release/${service}/v2.4.0`);
  });
  test(`${service}: publishes and dispatches only its own deployment with the exact SHA`, async () => {
    const config = SERVICES[service], tag = `${service}/v2.3.4`;
    const routes = {
      ...(service === 'front' ? frontPackedRoutes('merged') : {}),
      [`GET /contents/${config.file}?ref=merged`]: file('2.3.4'),
      [`GET /git/ref/tags/${encodeURIComponent(tag)}`]: { object: { type: 'commit', sha: 'merged' } },
      [`GET /releases/tags/${encodeURIComponent(tag)}`]: { tag_name: tag, draft: false, prerelease: false, html_url: 'published' },
      [`POST /actions/workflows/${config.workflow}/dispatches`]: null,
    };
    const m = mock(routes);
    await dispatchDeployment(m.api, '2.3.4', 'merged', service);
    assert.deepEqual(m.writes(), [{ path: `/actions/workflows/${config.workflow}/dispatches`, method: 'POST',
      body: service === 'front' ? { ref: tag } : { ref: 'main', inputs: { release_tag: tag, release_sha: 'merged' } } }]);
    const other = service === 'front' ? 'backend' : 'front';
    await assert.rejects(validateDeployment(m.api, `refs/tags/${other}/v2.3.4`, 'merged', service), /different service/);
    const fresh = mock({ ...(service === 'front' ? frontPackedRoutes('merged') : {}), [`GET /contents/${config.file}?ref=merged`]: file('2.3.4'), 'POST /releases': { html_url: 'new' } });
    await publishRelease(fresh.api, '2.3.4', 'merged', service);
    assert.equal(fresh.writes()[0].body.tag_name, tag);
    assert.equal(fresh.writes()[0].body.target_commitish, 'merged');
  });
  test(`${service}: merged PR validates only the service RELEASE file`, async () => {
    const routes = {
      ...(service === 'front' ? frontPackedRoutes('merged') : {}),
      'GET /pulls/1': { merged: true, base: { ref: 'main' }, head: { ref: `release/${service}/v1.2.4`, repo: { full_name: REPO } }, merge_commit_sha: 'merged' },
      'GET /pulls/1/files?per_page=100&page=1': [{ filename: SERVICES[service].file, status: 'modified' }],
      'GET /git/commits/merged': { parents: [{ sha: 'previous' }] },
      [`GET /contents/${SERVICES[service].file}?ref=previous`]: file('1.2.3'),
      [`GET /contents/${SERVICES[service].file}?ref=merged`]: file('1.2.4'),
    };
    assert.equal((await validateReleasePR(mock(routes).api, REPO, 1)).service, service);
    routes['GET /pulls/1/files?per_page=100&page=1'][0].filename = SERVICES[service === 'front' ? 'backend' : 'front'].file;
    await assert.rejects(validateReleasePR(mock(routes).api, REPO, 1), /only/);
  });
}

test('selection creates independent PRs only for the selected services', async () => {
  const routes = {
    ...frontPackedRoutes('base'), ...frontCommitRoutes(),
    'GET /git/ref/heads/main': { object: { sha: 'base' } },
    'GET /pulls?state=open&base=main&per_page=100&page=1': [],
    'POST /git/refs': {},
    'POST /pulls': body => ({ html_url: body.head }),
  };
  for (const service of ['front', 'backend']) {
    routes[`GET /contents/${SERVICES[service].file}?ref=base`] = file(service === 'front' ? '1.2.3' : '3.0.0');
    routes[`PUT /contents/${SERVICES[service].file}`] = {};
  }
  const m = mock(routes);
  assert.deepEqual(await prepareSelectedReleases(m.api, REPO, 'patch', ['front', 'backend']),
    { front: 'release/front/v1.2.4', backend: 'release/backend/v3.0.1' });
  assert.equal(m.writes().filter(c => c.path === '/pulls').length, 2);
  assert.ok(m.calls.every(c => !c.path.includes('apps-script')));
});
test('empty, duplicate and unknown service selections fail before any API call', async () => {
  for (const services of [[], ['front', 'front'], ['front', 'invalid']]) {
    const m = mock({});
    await assert.rejects(prepareSelectedReleases(m.api, REPO, 'patch', services));
    assert.equal(m.calls.length, 0);
  }
});

test('a failed selected service is reported while remaining selected PRs can be created', async () => {
  const routes = prepareRoutes();
  delete routes['GET /contents/apps/web/RELEASE?ref=base'];
  routes['GET /contents/apps/bff/RELEASE?ref=base'] = file('1.2.3');
  routes['PUT /contents/apps/bff/RELEASE'] = {};
  const m = mock(routes);
  await assert.rejects(prepareSelectedReleases(m.api, REPO, 'patch', ['front', 'backend']), /front: Not found/);
  assert.equal(m.writes().filter(c => c.path === '/pulls').length, 1);
  assert.equal(m.writes().find(c => c.path === '/pulls').body.head, 'release/backend/v1.2.4');
});

test('snapshot release starts at 0.0.0 and dispatches the versioned commit on main', async () => {
  const routes = {
    'GET /git/ref/heads/main': { object: { sha: 'base' } },
    'GET /contents/tools/talewiki/RELEASE?ref=base': file('0.0.0'),
    'GET /pulls?state=open&base=main&per_page=100&page=1': [],
    'POST /git/refs': {}, 'PUT /contents/tools/talewiki/RELEASE': {},
    'POST /pulls': { html_url: 'snapshot-pr' },
  };
  const m = mock(routes);
  assert.deepEqual(await prepareSelectedReleases(m.api, REPO, 'patch', ['snapshot']), { snapshot: 'snapshot-pr' });
  assert.equal(m.writes()[0].body.ref, 'refs/heads/release/snapshot/v0.0.1');
  assert.equal(Buffer.from(m.writes()[1].body.content, 'base64').toString(), '0.0.1\n');
});

test('snapshot and front selection must preserve the completed-data prerequisite', async () => {
  const m = mock({});
  await assert.rejects(prepareSelectedReleases(m.api, REPO, 'minor', ['snapshot', 'front']), /snapshot release first/);
  assert.equal(m.calls.length, 0);
});

test('front preparation refuses missing, failed, stale or malformed metadata before any writes', async () => {
  const changes = [
    r => delete r['GET /git/ref/tags/snapshot%2Fv0.3.0'],
    r => r['GET /releases/12/assets?per_page=100&page=1'] = [],
    r => r['GET /releases/12/assets?per_page=100&page=1'] = [r['GET /releases/12/assets?per_page=100&page=1'][0], r['GET /releases/12/assets?per_page=100&page=1'][0]],
    r => r['GET /releases/12/assets?per_page=100&page=1'][0].state = 'starter',
    r => r['GET /releases/12/assets?per_page=100&page=1'][0].size = 17000,
    r => r['GET /releases/assets/34'] = { ...PACKED, version: 'f'.repeat(40) },
    r => r['GET /releases/assets/34'] = { ...PACKED, key: 'snapshots/0.2.2/packed.tar.gz' },
    r => r['GET /releases/assets/34'] = { ...PACKED, sha256: 'wrong' },
    r => r['GET /releases/assets/34'] = { ...PACKED, sha256: PACKED.sha256 + '\n' },
    r => r['GET /releases/assets/34'] = { ...PACKED, bytes: true },
    r => r['GET /releases/assets/34'] = { ...PACKED, calculations: { ...PACKED.calculations, sha256: 'wrong' } },
    r => r['GET /releases/assets/34'] = { ...PACKED, unexpected: true },
  ];
  for (const change of changes) {
    const routes = prepareRoutes(); change(routes); const m = mock(routes);
    await assert.rejects(prepareRelease(m.api, REPO, 'patch', 'front'));
    assert.equal(m.writes().length, 0);
  }
});

test('front reuses an unchanged packed pin without creating a spurious data change', async () => {
  const routes = prepareRoutes();
  routes[`GET /contents/${PACKED_MANIFEST_FILE}?ref=base`] = jsonFile(PACKED);
  const m = mock(routes);
  await prepareRelease(m.api, REPO, 'patch', 'front');
  assert.deepEqual(m.writes()[0].body.tree.map(blob => blob.path), ['apps/web/RELEASE']);
});

test('front release permits only its RELEASE and the verified packed pin', async () => {
  for (const change of [
    r => r[`GET /contents/${PACKED_MANIFEST_FILE}?ref=merged`] = jsonFile({ ...PACKED, sha256: 'd'.repeat(64) }),
    r => r[`GET /contents/${PACKED_MANIFEST_FILE}?ref=merged`] = jsonFile({ ...PACKED, calculations: { ...PACKED.calculations, sha256: 'd'.repeat(64) } }),
    r => r[`GET /contents/${PACKED_MANIFEST_FILE}?ref=merged`] = jsonFile({ ...PACKED, unexpected: true }),
    r => r['GET /pulls/1/files?per_page=100&page=1'].push({ filename: 'apps/web/app/page.tsx', status: 'modified' }),
    r => r['GET /pulls/1/files?per_page=100&page=1'][1].status = 'removed',
    r => r['GET /pulls/1/files?per_page=100&page=1'][1].filename = 'apps/web/RELEASE',
  ]) {
    const routes = mergedRoutes(); change(routes); const m = mock(routes);
    await assert.rejects(validateReleasePR(m.api, REPO, 1));
    assert.equal(m.writes().length, 0);
  }
});

test('a stale front deployment cannot bypass the packed pin check', async () => {
  const routes = deploymentRoutes();
  routes[`GET /contents/${PACKED_MANIFEST_FILE}?ref=merged`] = jsonFile(LEGACY_PACKED);
  const m = mock(routes);
  await assert.rejects(dispatchDeployment(m.api, '1.2.4', 'merged', 'front'), /packed/);
  assert.equal(m.writes().length, 0);
});

test('atomic front preparation leaves no release branch or PR when commit construction fails', async () => {
  for (const path of ['/git/trees', '/git/commits']) {
    const routes = prepareRoutes();
    routes[`POST ${path}`] = () => { throw new Error('fixture failure'); };
    const m = mock(routes);
    await assert.rejects(prepareRelease(m.api, REPO, 'patch', 'front'), /fixture failure/);
    assert.ok(m.writes().every(call => call.path !== '/git/refs' && call.path !== '/pulls'));
  }
});

test('modified or incomplete front branches are not repaired by overwriting them', async () => {
  const routes = prepareRoutes();
  routes['GET /git/ref/heads/release/front/v1.2.4'] = { object: { sha: 'head' } };
  routes['GET /compare/base...head'] = { status: 'ahead', ahead_by: 1, files: [{ filename: 'apps/web/RELEASE' }] };
  const m = mock(routes);
  await assert.rejects(prepareRelease(m.api, REPO, 'patch', 'front'), /unexpected/);
  assert.equal(m.writes().length, 0);
});

function attachmentRoutes() {
  return frontPackedRoutes();
}
test('packed attachment is published only for the exact published snapshot commit and verified after upload', async () => {
  const routes = attachmentRoutes();
  let uploaded = false;
  routes['GET /releases/12/assets?per_page=100&page=1'] = () => uploaded ? [{ id: 34, name: 'packed-manifest.json', size: 500, state: 'uploaded' }] : [];
  routes['POST /releases/12/assets?name=packed-manifest.json'] = body => { uploaded = true; assert.deepEqual(body, PACKED); return {}; };
  const m = mock(routes);
  const result = await attachPackedManifest(m.api, 'snapshot/v0.3.0', SNAPSHOT_SHA, PACKED);
  assert.equal(result.reused, false);
  assert.deepEqual(m.writes().map(call => call.path), ['/releases/12/assets?name=packed-manifest.json']);
  assert.ok(m.calls.find(call => call.path === '/releases/assets/34'));
});
test('identical attachment retries do not write; a different existing pin is never replaced', async () => {
  const same = mock(attachmentRoutes());
  assert.equal((await attachPackedManifest(same.api, 'snapshot/v0.3.0', SNAPSHOT_SHA, PACKED)).reused, true);
  assert.equal(same.writes().length, 0);
  const routes = attachmentRoutes();
  routes['GET /releases/assets/34'] = { ...PACKED, sha256: 'd'.repeat(64) };
  const different = mock(routes);
  await assert.rejects(attachPackedManifest(different.api, 'snapshot/v0.3.0', SNAPSHOT_SHA, PACKED), /refusing to overwrite/);
  assert.equal(different.writes().length, 0);
});
test('unpublished, moved or non-snapshot releases cannot receive metadata', async () => {
  for (const modify of [
    r => r['GET /releases/tags/snapshot%2Fv0.3.0'].draft = true,
    r => r['GET /git/ref/tags/snapshot%2Fv0.3.0'].object.sha = 'd'.repeat(40),
    r => delete r['GET /releases/tags/snapshot%2Fv0.3.0'],
  ]) {
    const routes = attachmentRoutes(); modify(routes); const m = mock(routes);
    await assert.rejects(attachPackedManifest(m.api, 'snapshot/v0.3.0', SNAPSHOT_SHA, PACKED));
    assert.equal(m.writes().length, 0);
  }
  const m = mock({});
  await assert.rejects(attachPackedManifest(m.api, 'front/v0.3.0', SNAPSHOT_SHA, PACKED));
  assert.equal(m.calls.length, 0);
});
test('GitHub asset transport uses the upload host and downloads JSON bytes instead of asset metadata', async t => {
  const calls = [];
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    calls.push({ url, options });
    return Response.json(url.startsWith('https://uploads.') ? { id: 34 } : PACKED);
  });
  const api = githubApi('fixture-token', REPO);
  await api('/releases/12/assets?name=packed-manifest.json', 'POST', PACKED, { upload: true });
  assert.equal(calls[0].url, 'https://uploads.github.com/repos/firstTimeFreeNow/UDM/releases/12/assets?name=packed-manifest.json');
  assert.deepEqual(JSON.parse(calls[0].options.body), PACKED);
  assert.deepEqual(await api('/releases/assets/34', 'GET', undefined, { accept: 'application/octet-stream' }), PACKED);
  assert.equal(calls[1].options.headers.Accept, 'application/octet-stream');
  await assert.rejects(api('/git/refs', 'POST', {}, { upload: true }));
  assert.equal(calls.length, 2);
});
