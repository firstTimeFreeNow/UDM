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
  return async function api(path, method = 'GET', body) {
    const response = await fetch(`https://api.github.com/repos/${repository}${path}`, {
      method,
      headers: { Authorization: `Bearer ${token}`, Accept: 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28', 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    const data = response.status === 204 ? null : await response.json();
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
  if (files.length !== 1 || files[0].filename !== config.file || files[0].status !== 'modified') throw new Error('A release PR must modify only the RELEASE file.');
  const sha = pr.merge_commit_sha;
  const commit = await api(`/git/commits/${sha}`);
  if (!commit.parents?.length) throw new Error('Merge commit has no parent.');
  const previous = (await releaseFile(api, commit.parents[0].sha, service)).version;
  const version = (await releaseFile(api, sha, service)).version;
  const type = validateBump(previous, version);
  if (pr.head.ref !== `release/${releaseTag(service, version)}`) throw new Error('Release branch and RELEASE version do not match.');
  const existing = await tagCommit(api, releaseTag(service, version));
  if (existing && existing !== sha) throw new Error('Release tag points to a different commit.');
  return { service, version, sha, type };
}

export async function publishRelease(api, version, sha, service) {
  parseVersion(version);
  if ((await releaseFile(api, sha, service)).version !== version) throw new Error('RELEASE does not match the version being published.');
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
    else if (command === 'validate-deployment') output(await validateDeployment(api, arg, sha, service));
    else throw new Error(`Unknown release command: ${command}`);
  } catch (error) { console.error(error.message); process.exitCode = 1; }
}
