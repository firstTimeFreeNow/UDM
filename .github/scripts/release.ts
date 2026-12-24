import { appendFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { bumpVersion, parseVersion, validateBump } from './release-version.ts';

const AUTHOR = { name: 'firstTimeFreeNow', email: '350835172+firstTimeFreeNow@users.noreply.github.com' };

export const SERVICES = {
  front: { file: 'apps/web/RELEASE', workflow: 'deploy.yml', destination: 'GitHub Pages' },
  snapshot: { file: 'tools/talewiki/RELEASE', workflow: 'talewiki-snapshot.yml', destination: 'Cloud Storage / Neon' },
  backend: { file: 'apps/bff/RELEASE', workflow: 'bff.yml', destination: 'Cloud Run' },
  'apps-script': { file: 'apps/apps-script/RELEASE', workflow: 'apps-script.yml', destination: 'Apps Script' },
};

function serviceConfig(service) {
  if (!Object.hasOwn(SERVICES, service)) throw new Error(`Unknown release service: ${service}`);
  return SERVICES[service];
}

function releaseTag(service, version) {
  serviceConfig(service);
  parseVersion(version);
  return `${service}/v${version}`;
}

function parseReleaseTag(tag) {
  const match = /^(front|backend|apps-script|snapshot)\/v(.+)$/.exec(tag);
  if (!match) throw new Error('Expected a service release tag.');
  parseVersion(match[2]);
  return { service: match[1], version: match[2] };
}

export function githubApi(token, repository) {
  if (!token || !repository) throw new Error('GH_TOKEN and GITHUB_REPOSITORY are required.');
  return async function api(path, method = 'GET', body, options: { upload?: boolean; accept?: string } = {}) {
    if (options.upload && (method !== 'POST' || !/^\/releases\/[1-9][0-9]*\/assets\?name=packed-manifest\.json$/.test(path))) throw new Error('Invalid release asset upload path.');
    const host = options.upload ? 'https://uploads.github.com' : 'https://api.github.com';
    const response = await fetch(`${host}/repos/${repository}${path}`, {
      method,
      headers: { Authorization: `Bearer ${token}`, Accept: options.accept ?? 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28', 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    let data;
    if (response.status === 204) data = null;
    else if (options.accept === 'application/octet-stream') {
      const raw = await response.text();
      if (Buffer.byteLength(raw) > MAX_METADATA_BYTES) throw new Error('Packed attachment is too large.');
      data = JSON.parse(raw);
    } else data = await response.json();
    if (!response.ok) {
      const error = Object.assign(new Error(`GitHub API ${method} ${path}: ${response.status} ${data?.message ?? ''}`), { status: response.status });
      throw error;
    }
    return data;
  };
}

async function optional(api, path) {
  try { return await api(path); } catch (error) { if (error.status === 404) return null; throw error; }
}

async function pages(api, path) {
  const results = [];
  for (let page = 1; ; page++) {
    const batch = await api(`${path}${path.includes('?') ? '&' : '?'}per_page=100&page=${page}`);
    results.push(...batch);
    if (batch.length < 100) return results;
  }
}

async function releaseFile(api, ref, service) {
  const file = await api(`/contents/${serviceConfig(service).file}?ref=${encodeURIComponent(ref)}`);
  const version = Buffer.from(file.content, 'base64').toString('utf8').trim();
  parseVersion(version);
  return { version, sha: file.sha };
}

async function tagCommit(api, tag) {
  const ref = await optional(api, `/git/ref/tags/${encodeURIComponent(tag)}`);
  if (!ref) return null;
  let object = ref.object;
  for (let i = 0; object.type === 'tag' && i < 10; i++) object = (await api(`/git/tags/${object.sha}`)).object;
  if (object.type !== 'commit') throw new Error(`Tag ${tag} does not resolve to a commit.`);
  return object.sha;
}

export const PACKED_MANIFEST_FILE = 'tools/talewiki/data/packed-manifest.json';
const PACKED_ASSET = 'packed-manifest.json';
const MAX_METADATA_BYTES = 16 * 1024;

function packedIdentity(value) {
  return JSON.stringify([value.bucket, value.key, value.version, value.bytes, value.sha256,
    value.calculations?.version ?? null, value.calculations?.sha256 ?? null]);
}

export function validatePackedManifest(manifest, version, sha) {
  if (!manifest || typeof manifest !== 'object' || Array.isArray(manifest) ||
      Object.keys(manifest).some(key => !['bucket', 'key', 'version', 'bytes', 'sha256', 'calculations'].includes(key)) ||
      manifest.bucket !== 'udm-talewiki-snapshots' || manifest.key !== `snapshots/${version}/packed.tar.gz` ||
      typeof sha !== 'string' || sha.length !== 40 || !/^[a-f0-9]{40}$/.test(sha) || manifest.version !== sha ||
      !Number.isSafeInteger(manifest.bytes) || manifest.bytes <= 0 || manifest.bytes > 64 * 1024 * 1024 ||
      typeof manifest.sha256 !== 'string' || manifest.sha256.length !== 64 || !/^[a-f0-9]{64}$/.test(manifest.sha256) ||
      Buffer.byteLength(JSON.stringify(manifest)) > MAX_METADATA_BYTES) throw new Error('Invalid packed release identity, size or hash.');
  parseVersion(version);
  const calculations = manifest.calculations;
  if (calculations !== undefined && (!calculations || typeof calculations !== 'object' || Array.isArray(calculations) ||
      Object.keys(calculations).length !== 2 || typeof calculations.version !== 'string' || !calculations.version ||
      typeof calculations.sha256 !== 'string' || calculations.sha256.length !== 64 || !/^[a-f0-9]{64}$/.test(calculations.sha256))) throw new Error('Invalid packed calculation identity.');
  return manifest;
}

async function assetManifest(api, release) {
  if (!Number.isSafeInteger(release.id) || release.id <= 0) throw new Error('Invalid snapshot release ID.');
  const assets = await pages(api, `/releases/${release.id}/assets`);
  const matches = assets.filter(asset => asset.name === PACKED_ASSET);
  if (matches.length !== 1) throw new Error('Snapshot has no unique packed manifest attachment. Complete its release workflow first.');
  const asset = matches[0];
  if (asset.state !== 'uploaded' || !Number.isSafeInteger(asset.id) || asset.id <= 0 ||
      !Number.isSafeInteger(asset.size) || asset.size <= 0 || asset.size > MAX_METADATA_BYTES) throw new Error('Invalid packed manifest attachment.');
  return api(`/releases/assets/${asset.id}`, 'GET', undefined, { accept: 'application/octet-stream' });
}

export async function attachPackedManifest(api, tag, sha, manifest) {
  const { service, version } = parseReleaseTag(tag);
  if (service !== 'snapshot') throw new Error('Packed metadata belongs to a snapshot release.');
  validatePackedManifest(manifest, version, sha);
  await validateDeployment(api, `refs/tags/${tag}`, sha, 'snapshot');
  const release = await api(`/releases/tags/${encodeURIComponent(tag)}`);
  if (!Number.isSafeInteger(release.id) || release.id <= 0) throw new Error('Invalid snapshot release ID.');
  const assets = await pages(api, `/releases/${release.id}/assets`);
  const existing = assets.filter(asset => asset.name === PACKED_ASSET);
  if (existing.length) {
    const previous = validatePackedManifest(await assetManifest(api, release), version, sha);
    if (packedIdentity(previous) !== packedIdentity(manifest)) throw new Error('Existing packed attachment differs; refusing to overwrite.');
    return { tag, sha, reused: true };
  }
  await api(`/releases/${release.id}/assets?name=${PACKED_ASSET}`, 'POST', manifest, { upload: true });
  // Verify the uploaded bytes as well as successful HTTP completion. A lost
  // acknowledgement is recovered by the same equality check on the next run.
  const uploaded = validatePackedManifest(await assetManifest(api, release), version, sha);
  if (packedIdentity(uploaded) !== packedIdentity(manifest)) throw new Error('Uploaded packed attachment differs.');
  return { tag, sha, reused: false };
}

async function packedForFront(api, ref) {
  const snapshot = await releaseFile(api, ref, 'snapshot');
  const tag = releaseTag('snapshot', snapshot.version);
  const sha = await tagCommit(api, tag);
  if (!sha) throw new Error('Publish and complete the snapshot release before preparing a front release.');
  await validateDeployment(api, `refs/tags/${tag}`, sha, 'snapshot');
  const release = await api(`/releases/tags/${encodeURIComponent(tag)}`);
  return validatePackedManifest(await assetManifest(api, release), snapshot.version, sha);
}

async function packedAt(api, ref) {
  const file = await api(`/contents/${PACKED_MANIFEST_FILE}?ref=${encodeURIComponent(ref)}`);
  return JSON.parse(Buffer.from(file.content, 'base64').toString('utf8'));
}

async function verifyFrontPacked(api, ref, expected = undefined) {
  const manifest = expected ?? await packedForFront(api, ref);
  const pinned = validatePackedManifest(await packedAt(api, ref), manifest.key.split('/')[1], manifest.version);
  if (packedIdentity(pinned) !== packedIdentity(manifest)) throw new Error('Front packed pin does not match the completed snapshot release.');
  return manifest;
}

function sameFiles(files, paths) {
  return files.length === paths.length && new Set(files.map(file => file.filename)).size === paths.length &&
    files.every(file => paths.includes(file.filename));
}

async function prepareFrontRelease(api, repository, type, base, current, version, tag, branch, open) {
  const config = SERVICES.front;
  const existing = open.find(pr => pr.head.repo?.full_name === repository && pr.head.ref.startsWith('release/front/v'));
  if (existing && existing.head.ref !== branch) throw new Error(`An open release PR already exists: ${existing.html_url}. Merge or close it first.`);
  const packed = await packedForFront(api, base);
  const updatePacked = packedIdentity(await packedAt(api, base)) !== packedIdentity(packed);
  const paths = [config.file, ...(updatePacked ? [PACKED_MANIFEST_FILE] : [])];
  const checkHead = async ref => {
    if ((await releaseFile(api, ref, 'front')).version !== version) throw new Error('Existing front RELEASE differs.');
    await verifyFrontPacked(api, ref, packed);
  };
  if (existing) {
    if (!sameFiles(await pages(api, `/pulls/${existing.number}/files`), paths)) throw new Error('Existing release PR has unexpected changes. Review it manually.');
    await checkHead(existing.head.sha);
    return { version, url: existing.html_url, reused: true };
  }
  if (await tagCommit(api, tag)) throw new Error(`Tag ${tag} already exists.`);
  const oldBranch = await optional(api, `/git/ref/heads/${branch}`);
  let commitNeeded = true;
  if (oldBranch && oldBranch.object.sha !== base) {
    const compare = await api(`/compare/${base}...${oldBranch.object.sha}`);
    if (compare.status !== 'ahead' || compare.ahead_by !== 1 || !sameFiles(compare.files ?? [], paths)) throw new Error(`Branch ${branch} already exists with unexpected changes.`);
    await checkHead(oldBranch.object.sha);
    commitNeeded = false;
  }
  if (commitNeeded) {
    const parent = await api(`/git/commits/${base}`);
    const tree = await api('/git/trees', 'POST', { base_tree: parent.tree.sha, tree: [
      { path: config.file, mode: '100644', type: 'blob', content: `${version}\n` },
      ...(updatePacked ? [{ path: PACKED_MANIFEST_FILE, mode: '100644', type: 'blob', content: JSON.stringify(packed, null, 2) + '\n' }] : []),
    ] });
    const commit = await api('/git/commits', 'POST', { message: `chore(release): ${tag}`, tree: tree.sha, parents: [base], author: AUTHOR, committer: AUTHOR });
    if (oldBranch) await api(`/git/refs/heads/${branch}`, 'PATCH', { sha: commit.sha, force: false });
    else await api('/git/refs', 'POST', { ref: `refs/heads/${branch}`, sha: commit.sha });
  }
  const pr = await api('/pulls', 'POST', {
    title: `chore(release): ${tag}`, head: branch, base: 'main',
    body: `## ${tag} のリリース\n\n- 対象サービス: front\n- 更新種別: ${type}\n- ${config.file}: ${current.version} → ${version}\n- packed: ${packed.key}\n- 生成元コミット: ${packed.version}\n- SHA-256: ${packed.sha256}\n\n変更は ${paths.join(' と ')} のみです。packedは投入に成功したsnapshot Releaseの添付から自動で固定します。マージすると ${tag} を公開し、照合済みのpackedでGitHub Pagesへデプロイします。他サービスはリリースしません。\n\n自動作成PRのCI実行に承認が必要な場合は、マージ前に **Approve workflows to run** を実行してください。`,
  });
  return { version, url: pr.html_url, reused: false };
}

export async function prepareRelease(api, repository, type, service) {
  // Reject invalid inputs before making any writes.
  const config = serviceConfig(service);
  bumpVersion('0.0.0', type);
  const base = (await api('/git/ref/heads/main')).object.sha;
  const current = await releaseFile(api, base, service);
  const version = bumpVersion(current.version, type);
  const tag = releaseTag(service, version);
  const branch = `release/${tag}`;
  const open = await pages(api, '/pulls?state=open&base=main');
  if (service === 'front') return prepareFrontRelease(api, repository, type, base, current, version, tag, branch, open);
  const existing = open.find(pr => pr.head.repo?.full_name === repository && pr.head.ref.startsWith(`release/${service}/v`));
  if (existing) {
    if (existing.head.ref !== branch) throw new Error(`An open release PR already exists: ${existing.html_url}. Merge or close it first.`);
    const files = await pages(api, `/pulls/${existing.number}/files`);
    if (files.length !== 1 || files[0].filename !== config.file || (await releaseFile(api, existing.head.sha, service)).version !== version) throw new Error('Existing release PR has unexpected changes. Review it manually.');
    return { version, url: existing.html_url, reused: true };
  }
  if (await tagCommit(api, tag)) throw new Error(`Tag ${tag} already exists.`);
  const oldBranch = await optional(api, `/git/ref/heads/${branch}`);
  let updateFile = !oldBranch;
  if (oldBranch) {
    // Recover a run that created the branch but failed before opening the PR.
    const compare = await api(`/compare/${base}...${oldBranch.object.sha}`);
    if (oldBranch.object.sha === base) updateFile = true;
    else if (compare.status !== 'ahead' || compare.ahead_by !== 1 || compare.files?.length !== 1 || compare.files[0].filename !== config.file || (await releaseFile(api, oldBranch.object.sha, service)).version !== version) throw new Error(`Branch ${branch} already exists with unexpected changes.`);
  } else {
    await api('/git/refs', 'POST', { ref: `refs/heads/${branch}`, sha: base });
  }
  if (updateFile) {
    await api(`/contents/${config.file}`, 'PUT', {
      branch, sha: current.sha, content: Buffer.from(`${version}\n`).toString('base64'),
      message: `chore(release): ${tag}`, author: AUTHOR, committer: AUTHOR,
    });
  }
  const pr = await api('/pulls', 'POST', {
    title: `chore(release): ${tag}`, head: branch, base: 'main',
    body: `## ${tag} のリリース\n\n- 対象サービス: ${service}\n- 更新種別: ${type}\n- ${config.file}: ${current.version} → ${version}\n\n変更は ${config.file} のみです。マージすると ${tag} を公開し、そのコミットを ${config.destination} へデプロイします。他サービスはリリースしません。マージせずに閉じた場合はリリースされません。\n\n自動作成PRのCI実行に承認が必要な場合は、マージ前に **Approve workflows to run** を実行してください。`,
  });
  return { version, url: pr.html_url, reused: false };
}

export async function validateReleasePR(api, repository, number) {
  const pr = await api(`/pulls/${number}`);
  if (!pr.merged || pr.base.ref !== 'main' || pr.head.repo?.full_name !== repository || !/^release\/(front|backend|apps-script|snapshot)\/v/.test(pr.head.ref)) throw new Error('This is not a merged release PR targeting main.');
  const { service } = parseReleaseTag(pr.head.ref.slice('release/'.length));
  const config = serviceConfig(service);
  const files = await pages(api, `/pulls/${number}/files`);
  const allowed = service === 'front' ? [config.file, PACKED_MANIFEST_FILE] : [config.file];
  if (!files.some(file => file.filename === config.file) || files.length > allowed.length ||
      new Set(files.map(file => file.filename)).size !== files.length ||
      files.some(file => !allowed.includes(file.filename) || file.status !== 'modified')) throw new Error('A release PR must modify only its RELEASE file and the front packed pin.');
  const sha = pr.merge_commit_sha;
  const commit = await api(`/git/commits/${sha}`);
  if (!commit.parents?.length) throw new Error('Merge commit has no parent.');
  const previous = (await releaseFile(api, commit.parents[0].sha, service)).version;
  const version = (await releaseFile(api, sha, service)).version;
  const type = validateBump(previous, version);
  if (service === 'front') await verifyFrontPacked(api, sha);
  if (pr.head.ref !== `release/${releaseTag(service, version)}`) throw new Error('Release branch and RELEASE version do not match.');
  const existing = await tagCommit(api, releaseTag(service, version));
  if (existing && existing !== sha) throw new Error('Release tag points to a different commit.');
  return { service, version, sha, type };
}

export async function publishRelease(api, version, sha, service) {
  parseVersion(version);
  if ((await releaseFile(api, sha, service)).version !== version) throw new Error('RELEASE does not match the version being published.');
  if (service === 'front') await verifyFrontPacked(api, sha);
  const tag = releaseTag(service, version);
  const existingTag = await tagCommit(api, tag);
  if (existingTag && existingTag !== sha) throw new Error(`Tag ${tag} points to a different commit.`);
  const existing = await optional(api, `/releases/tags/${encodeURIComponent(tag)}`);
  if (existing) {
    if (existing.draft || existing.prerelease || existingTag !== sha) throw new Error('Existing release does not match the expected published release.');
    return existing.html_url;
  }
  const release = await api('/releases', 'POST', {
    tag_name: tag, target_commitish: sha, name: tag,
    draft: false, prerelease: false, make_latest: service === 'front' ? 'true' : 'false', generate_release_notes: true,
  });
  return release.html_url;
}

export async function validateDeployment(api, ref, sha, expectedService) {
  serviceConfig(expectedService);
  if (!ref?.startsWith('refs/tags/')) throw new Error('Deployment must run on a release tag.');
  const tag = ref.slice('refs/tags/'.length);
  const { service, version } = parseReleaseTag(tag);
  if (service !== expectedService) throw new Error('Release belongs to a different service.');
  if (await tagCommit(api, tag) !== sha) throw new Error('Release tag does not match the deployment commit.');
  if ((await releaseFile(api, sha, service)).version !== version) throw new Error('RELEASE does not match the deployment tag.');
  const release = await api(`/releases/tags/${encodeURIComponent(tag)}`);
  if (release.draft || release.prerelease || release.tag_name !== tag) throw new Error('Deployment requires a published stable release for this tag.');
  if (service === 'front') await verifyFrontPacked(api, sha);
  return { service, version, sha, tag };
}

export async function dispatchDeployment(api, version, sha, service) {
  const config = serviceConfig(service);
  const deployment = await validateDeployment(api, `refs/tags/${releaseTag(service, version)}`, sha, service);
  // GITHUB_TOKEN publication needs an explicit dispatch. Backend runs on main
  // to retain the existing main-only Workload Identity Federation condition.
  const body = service === 'front' ? { ref: deployment.tag } : {
    ref: 'main', inputs: { release_tag: deployment.tag, release_sha: deployment.sha },
  };
  await api(`/actions/workflows/${config.workflow}/dispatches`, 'POST', body);
  return deployment;
}

export async function prepareSelectedReleases(api, repository, type, services) {
  bumpVersion('0.0.0', type);
  if (!services.length || new Set(services).size !== services.length) throw new Error('Select at least one service without duplicates.');
  for (const service of services) serviceConfig(service);
  if (services.includes('front') && services.includes('snapshot')) throw new Error('Complete the snapshot release first, then select front to pin its verified packed data.');
  const results = {};
  const errors = [];
  for (const service of services) {
    try { results[service] = (await prepareRelease(api, repository, type, service)).url; }
    catch (error) { errors.push(`${service}: ${error.message}`); }
  }
  if (process.env.GITHUB_STEP_SUMMARY) appendFileSync(process.env.GITHUB_STEP_SUMMARY,
    Object.entries(results).map(([service, url]) => `- ${service}: ${url}\n`).join('') +
    errors.map(error => `- Failed: ${error}\n`).join(''));
  if (errors.length) throw new Error(errors.join('; '));
  return results;
}

function output(values) {
  for (const [key, value] of Object.entries(values)) {
    if (String(value).includes('\n')) throw new Error('Multiline output is not allowed.');
    if (process.env.GITHUB_OUTPUT) appendFileSync(process.env.GITHUB_OUTPUT, `${key}=${value}\n`);
  }
  console.log(JSON.stringify(values));
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  try {
    const api = githubApi(process.env.GH_TOKEN, process.env.GITHUB_REPOSITORY);
    const [command, arg, sha, service] = process.argv.slice(2);
    if (command === 'prepare') output(await prepareSelectedReleases(api, process.env.GITHUB_REPOSITORY, arg, process.argv.slice(4)));
    else if (command === 'validate') output(await validateReleasePR(api, process.env.GITHUB_REPOSITORY, Number(arg)));
    else if (command === 'publish') output({ url: await publishRelease(api, arg, sha, service) });
    else if (command === 'dispatch') output(await dispatchDeployment(api, arg, sha, service));
    else if (command === 'attach-packed') output(await attachPackedManifest(api, arg, sha, JSON.parse(process.env.PACKED_MANIFEST ?? 'null')));
    else if (command === 'validate-deployment') output(await validateDeployment(api, arg, sha, service));
    else throw new Error(`Unknown release command: ${command}`);
  } catch (error) { console.error(error.message); process.exitCode = 1; }
}
