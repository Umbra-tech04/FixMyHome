#!/usr/bin/env node
'use strict';
/*
 * sync-github.js — reads the live GitHub Project back into the viewer's data folder.
 *
 * After the migration the team moves cards on the GitHub Project board. This script fetches, with `gh api graphql`:
 *   - every item of the project (owner filipkovac24, found by its title "FixMyHome Agile"): issue number, title, state,
 *     closedAt, assignees, labels, field values (Status, Sprint iteration/single select, Estimate, Owner, User story ...),
 *     body (for the trello:<shortLink> marker), url, createdAt;
 *   - per issue, its timeline: ProjectV2ItemStatusChangedEvent (previousStatus -> status), ClosedEvent, ReopenedEvent,
 *     ConnectedEvent and CrossReferencedEvent (PR links);
 *   - every merged PR of the repo (same fields as data/github-prs.json, plus closingIssuesReferences).
 * All connections are paginated (first: 100 + endCursor).
 *
 * Writes data/github-project.json (read by build.js) and data/github-prs.json (replaces the original export; same shape).
 *
 * Usage:
 *   node sync-github.js              fetch (needs `gh auth login`; network)
 *   node sync-github.js --dry-run    print the GraphQL queries it would run; no network, writes nothing
 * Flags: --owner <login> (default filipkovac24) · --title <project title> (default "FixMyHome Agile")
 *        --repo <owner/name> (default Umbra-tech04/FixMyHome, for the PR list) · --batch <n> issues per timeline query (default 20)
 *        --out-dir <dir> where to write the two JSON files (default ./data)
 *        --repo-only  skip the project: read the repo's issues instead (works with the workflow's built-in GITHUB_TOKEN,
 *                     which cannot read a user's project). Status = open/closed, Sprint from the `sprint-N` label.
 *                     Without --repo-only the script falls back to this mode by itself if the project cannot be read.
 *
 * Every gh call uses child_process.execFileSync('gh', [...]) with the request body on stdin; never a shell string.
 * If the API does not know ProjectV2ItemStatusChangedEvent, the timeline query is retried without it and build.js
 * falls back to closedAt for done times.
 */

const fs = require('fs');
const path = require('path');
const { execFileSync } = require('child_process');

const argv = process.argv.slice(2);
function flag(name, def) { const i = argv.indexOf('--' + name); return i >= 0 && argv[i + 1] && !argv[i + 1].startsWith('--') ? argv[i + 1] : def; }
const OPT = {
  owner: flag('owner', 'filipkovac24'),
  title: flag('title', 'FixMyHome Agile'),
  repo: flag('repo', 'Umbra-tech04/FixMyHome'),
  batch: Math.max(1, Math.min(50, parseInt(flag('batch', '20'), 10) || 20)),
  dry: argv.includes('--dry-run'),
  repoOnly: argv.includes('--repo-only'),
  projectUrl: flag('project-url', 'https://github.com/users/filipkovac24/projects/1'),
  outDir: path.resolve(flag('out-dir', path.join(__dirname, 'data'))),
};
const DATA = OPT.outDir;
const OUT_PROJECT = path.join(DATA, 'github-project.json');
const OUT_PRS = path.join(DATA, 'github-prs.json');
const rel = f => path.relative(__dirname, f).split(path.sep).join('/');

// ---------- queries ----------
const Q_PROJECTS = `query($login: String!, $after: String) {
  user(login: $login) { projectsV2(first: 100, after: $after) {
    pageInfo { hasNextPage endCursor }
    nodes { id number title url closed } } } }`;

const Q_ITEMS = `query($id: ID!, $after: String) {
  node(id: $id) { ... on ProjectV2 { items(first: 100, after: $after) {
    pageInfo { hasNextPage endCursor }
    nodes {
      id type isArchived
      content {
        __typename
        ... on Issue { number title state stateReason closedAt createdAt url body
          author { login } repository { nameWithOwner }
          assignees(first: 20) { nodes { login } }
          labels(first: 50) { nodes { name } } }
        ... on PullRequest { number title state url createdAt repository { nameWithOwner } }
        ... on DraftIssue { title body createdAt }
      }
      fieldValues(first: 50) { nodes {
        __typename
        ... on ProjectV2ItemFieldSingleSelectValue { name field { ... on ProjectV2FieldCommon { name } } }
        ... on ProjectV2ItemFieldNumberValue { number field { ... on ProjectV2FieldCommon { name } } }
        ... on ProjectV2ItemFieldTextValue { text field { ... on ProjectV2FieldCommon { name } } }
        ... on ProjectV2ItemFieldDateValue { date field { ... on ProjectV2FieldCommon { name } } }
        ... on ProjectV2ItemFieldIterationValue { title startDate duration field { ... on ProjectV2FieldCommon { name } } }
      } }
    } } } } }`;

// Repo-only mode: the repo's issues with the same fields as a project item's Issue content.
const Q_ISSUES = `query($owner: String!, $name: String!, $after: String) {
  repository(owner: $owner, name: $name) { issues(first: 100, after: $after, orderBy: { field: CREATED_AT, direction: ASC }) {
    pageInfo { hasNextPage endCursor }
    nodes { number title state stateReason closedAt createdAt url body
      author { login } repository { nameWithOwner }
      assignees(first: 20) { nodes { login } }
      labels(first: 50) { nodes { name } } } } } }`;

const TL_TYPES_FULL = ['PROJECT_V2_ITEM_STATUS_CHANGED_EVENT', 'CLOSED_EVENT', 'REOPENED_EVENT', 'CONNECTED_EVENT', 'CROSS_REFERENCED_EVENT'];
let withStatusEvents = true;
function tlSelection(after) {
  const types = withStatusEvents ? TL_TYPES_FULL : TL_TYPES_FULL.slice(1);
  return `timelineItems(first: 100${after ? `, after: ${JSON.stringify(after)}` : ''}, itemTypes: [${types.join(', ')}]) {
      pageInfo { hasNextPage endCursor }
      nodes {
        __typename
        ${withStatusEvents ? '... on ProjectV2ItemStatusChangedEvent { createdAt actor { login } previousStatus status project { id } }' : ''}
        ... on ClosedEvent { createdAt actor { login } stateReason closer { __typename ... on PullRequest { number } } }
        ... on ReopenedEvent { createdAt actor { login } }
        ... on ConnectedEvent { createdAt actor { login } subject { __typename ... on PullRequest { number } } }
        ... on CrossReferencedEvent { createdAt actor { login } willCloseTarget source { __typename ... on PullRequest { number } } }
      } }`;
}
/** One query for a batch of issues of one repo, with aliases i<number>. */
function qTimelines(repo, numbers, afterByNumber) {
  const [owner, name] = repo.split('/');
  const parts = numbers.map(n => `i${n}: issue(number: ${n}) { number ${tlSelection(afterByNumber && afterByNumber[n])} }`);
  return `query { repository(owner: ${JSON.stringify(owner)}, name: ${JSON.stringify(name)}) {\n    ${parts.join('\n    ')}\n  } }`;
}

const Q_PRS = `query($owner: String!, $name: String!, $after: String) {
  repository(owner: $owner, name: $name) { pullRequests(states: MERGED, first: 100, after: $after, orderBy: { field: CREATED_AT, direction: ASC }) {
    pageInfo { hasNextPage endCursor }
    nodes {
      number title url body state createdAt mergedAt closedAt headRefName baseRefName additions deletions changedFiles
      author { login } mergedBy { login }
      labels(first: 20) { nodes { name } }
      reviews(first: 50) { nodes { author { login } state submittedAt } }
      closingIssuesReferences(first: 25) { nodes { number repository { nameWithOwner } } }
    } } } }`;

// ---------- runner ----------
let calls = 0;
function compact(q) { return q.replace(/\s+/g, ' ').trim(); }
function gql(label, query, variables) {
  calls++;
  if (OPT.dry) {
    console.log(`\n[${calls}] ${label}\n    gh api graphql --input -   (request body on stdin)`);
    console.log('    query: ' + query.split('\n').join('\n           '));
    console.log('    variables: ' + JSON.stringify(variables || {}));
    return null;
  }
  let out;
  try {
    out = execFileSync('gh', ['api', 'graphql', '--input', '-'], {
      input: JSON.stringify({ query: compact(query), variables: variables || {} }),
      encoding: 'utf8', stdio: ['pipe', 'pipe', 'pipe'], maxBuffer: 256 * 1024 * 1024,
    });
  } catch (e) {
    const msg = String(e.stdout || '') + String(e.stderr || e.message || '');
    const err = new Error(`${label}: gh api graphql failed\n${msg.trim()}`); err.raw = msg; throw err;
  }
  const res = JSON.parse(out);
  if (res.errors && res.errors.length) { const err = new Error(`${label}: ${res.errors.map(x => x.message).join('; ')}`); err.raw = JSON.stringify(res.errors); throw err; }
  return res.data;
}
/** Follow a connection to the end. pick(data) returns the connection { pageInfo, nodes }. */
function paginate(label, query, variables, pick) {
  const all = []; let after = null, page = 0;
  do {
    page++;
    const data = gql(`${label} (page ${page})`, query, Object.assign({}, variables, { after }));
    if (!data) { console.log('    … repeated with "after": <pageInfo.endCursor> while pageInfo.hasNextPage is true'); return all; }
    const conn = pick(data);
    if (!conn) break;
    all.push(...conn.nodes.filter(Boolean));
    after = conn.pageInfo.hasNextPage ? conn.pageInfo.endCursor : null;
  } while (after);
  return all;
}

// ---------- normalizers ----------
function normItem(n) {
  const c = n.content || {};
  const contentType = c.__typename || ({ ISSUE: 'Issue', PULL_REQUEST: 'PullRequest', DRAFT_ISSUE: 'DraftIssue' })[n.type] || n.type;
  const fields = {}; let iteration = null;
  for (const fv of (n.fieldValues && n.fieldValues.nodes) || []) {
    const name = fv && fv.field && fv.field.name; if (!name) continue;
    if (fv.__typename === 'ProjectV2ItemFieldIterationValue') { fields[name] = fv.title; if (/sprint/i.test(name)) iteration = { title: fv.title, startDate: fv.startDate, duration: fv.duration }; }
    else if ('name' in fv) fields[name] = fv.name;
    else if ('number' in fv) fields[name] = fv.number;
    else if ('text' in fv) fields[name] = fv.text;
    else if ('date' in fv) fields[name] = fv.date;
  }
  return {
    itemId: n.id, contentType, archived: !!n.isArchived, number: c.number || null, repo: c.repository ? c.repository.nameWithOwner : null,
    title: c.title || '', state: c.state || null, stateReason: c.stateReason || null,
    createdAt: c.createdAt || null, closedAt: c.closedAt || null, author: c.author ? c.author.login : null,
    url: c.url || null, body: c.body || '',
    assignees: ((c.assignees && c.assignees.nodes) || []).map(a => a.login),
    labels: ((c.labels && c.labels.nodes) || []).map(l => l.name),
    fields, sprintIteration: iteration, events: [],
  };
}
function normEvent(e, projectId) {
  const base = { ts: e.createdAt, actor: e.actor ? e.actor.login : null };
  switch (e.__typename) {
    case 'ProjectV2ItemStatusChangedEvent':
      if (e.project && projectId && e.project.id !== projectId) return null; // status of another project
      return Object.assign({ type: 'status', from: e.previousStatus || null, to: e.status || null }, base);
    case 'ClosedEvent': return Object.assign({ type: 'closed', stateReason: e.stateReason || null, pr: e.closer && e.closer.__typename === 'PullRequest' ? e.closer.number : null }, base);
    case 'ReopenedEvent': return Object.assign({ type: 'reopened' }, base);
    case 'ConnectedEvent': return e.subject && e.subject.__typename === 'PullRequest' ? Object.assign({ type: 'connected', pr: e.subject.number }, base) : null;
    case 'CrossReferencedEvent': return e.source && e.source.__typename === 'PullRequest' ? Object.assign({ type: 'crossReferenced', pr: e.source.number, willClose: !!e.willCloseTarget }, base) : null;
    default: return null;
  }
}
function normPR(p) {
  return {
    additions: p.additions, author: { login: p.author ? p.author.login : null }, baseRefName: p.baseRefName, body: p.body || '',
    changedFiles: p.changedFiles, closedAt: p.closedAt, createdAt: p.createdAt, deletions: p.deletions, headRefName: p.headRefName,
    labels: ((p.labels && p.labels.nodes) || []).map(l => ({ name: l.name })), mergedAt: p.mergedAt,
    mergedBy: p.mergedBy ? { login: p.mergedBy.login } : null, number: p.number,
    reviews: ((p.reviews && p.reviews.nodes) || []).map(r => ({ author: { login: r.author ? r.author.login : null }, state: r.state, submittedAt: r.submittedAt })),
    state: p.state, title: p.title, url: p.url,
    closingIssuesReferences: ((p.closingIssuesReferences && p.closingIssuesReferences.nodes) || []).map(i => ({ number: i.number, repository: i.repository ? i.repository.nameWithOwner : null })),
  };
}

// ---------- main ----------
function main() {
  console.log(`${OPT.dry ? 'DRY RUN (no network, writes nothing)' : 'SYNC'} — project "${OPT.title}" of ${OPT.owner}; merged PRs of ${OPT.repo}`);

  const [owner, name] = OPT.repo.split('/');
  let project = null, items = null, mode = 'project';

  // 1. project by title, 2. its items
  if (!OPT.repoOnly) {
    try {
      const projects = paginate('Find the project number by title', Q_PROJECTS, { login: OPT.owner }, d => d.user && d.user.projectsV2);
      project = projects.find(p => p.title === OPT.title);
      if (!OPT.dry && !project) throw new Error(`No project titled "${OPT.title}" for ${OPT.owner} (found: ${projects.map(p => p.title).join(', ') || 'none'})`);
      if (OPT.dry) project = { id: '<PROJECT_ID>', number: '<PROJECT_NUMBER>', title: OPT.title, url: `https://github.com/users/${OPT.owner}/projects/<PROJECT_NUMBER>` };
      else console.log(`  project #${project.number} ${project.url}`);
      items = paginate('All project items with content and field values', Q_ITEMS, { id: project.id }, d => d.node && d.node.items).map(normItem);
    } catch (e) {
      if (OPT.dry) throw e;
      console.log(`  ! the project could not be read (${e.message.split('\n')[0]}); falling back to the repo's issues (--repo-only)`);
      project = null; items = null;
    }
  }
  if (!items) {
    // Repo-only: no project fields and no status events (they belong to the project). Sprint comes from the sprint-N label.
    mode = 'repo'; withStatusEvents = false;
    project = { id: null, number: null, title: OPT.title, url: OPT.projectUrl };
    items = paginate(`All issues of ${OPT.repo} (repo-only mode)`, Q_ISSUES, { owner, name }, d => d.repository && d.repository.issues)
      .map(c => normItem({ id: null, type: 'ISSUE', isArchived: false, content: Object.assign({ __typename: 'Issue' }, c), fieldValues: { nodes: [] } }))
      .map(it => { const sp = it.labels.map(l => /^sprint-(\d+)$/i.exec(l)).filter(Boolean)[0]; if (sp) it.fields.Sprint = 'Sprint ' + sp[1]; return it; });
  }
  if (!OPT.dry) console.log(`  ${items.length} items (${items.filter(i => i.contentType === 'Issue').length} issues)`);

  // 3. issue timelines, in batches per repo
  const issues = items.filter(i => i.contentType === 'Issue' && i.number && i.repo);
  const byRepo = {};
  issues.forEach(i => { (byRepo[i.repo] = byRepo[i.repo] || []).push(i); });
  if (OPT.dry) {
    byRepo[OPT.repo] = [{ number: '<N1>' }, { number: '<N2>' }];
    console.log(`\n  (timeline queries: one per ${OPT.batch} issues, aliases i<number>; an issue with more than 100 events gets follow-up queries with its endCursor)`);
  }
  for (const repo of Object.keys(byRepo)) {
    const list = byRepo[repo];
    for (let k = 0; k < list.length; k += OPT.batch) {
      const batch = list.slice(k, k + OPT.batch);
      let pending = batch.map(i => i.number), after = {};
      while (pending.length) {
        let data;
        const label = `Timeline events of ${repo} issues ${pending.length > 4 ? pending.slice(0, 4).map(n => '#' + n).join(', ') + ' …' : pending.map(n => '#' + n).join(', ')}`;
        try { data = gql(label, qTimelines(repo, pending, after)); }
        catch (e) {
          if (withStatusEvents && /ProjectV2ItemStatusChangedEvent|PROJECT_V2_ITEM_STATUS_CHANGED_EVENT/.test(e.raw || e.message)) {
            console.log('  ! the API rejected ProjectV2ItemStatusChangedEvent; retrying without status events (done times fall back to closedAt)');
            withStatusEvents = false; continue;
          }
          throw e;
        }
        if (!data) break; // dry run
        const next = [];
        for (const n of pending) {
          const node = data.repository && data.repository['i' + n];
          if (!node) continue;
          const it = batch.find(i => i.number === n);
          node.timelineItems.nodes.map(e => normEvent(e, project.id)).filter(Boolean).forEach(e => it.events.push(e));
          if (node.timelineItems.pageInfo.hasNextPage) { after[n] = node.timelineItems.pageInfo.endCursor; next.push(n); }
        }
        pending = next;
      }
    }
  }

  // 4. merged PRs
  const prs = paginate(`Merged pull requests of ${OPT.repo}`, Q_PRS, { owner, name }, d => d.repository && d.repository.pullRequests).map(normPR)
    .sort((a, b) => b.number - a.number);

  if (OPT.dry) {
    console.log(`\nDry run: ${calls} GraphQL request(s) shown (pages after the first are repeated with the endCursor). Nothing written.`);
    console.log(`Would write ${rel(OUT_PROJECT)} (project, items with fields and events, PRs) and ${rel(OUT_PRS)} (merged PRs, same shape as before).`);
    return;
  }

  items.forEach(i => i.events.sort((a, b) => (a.ts < b.ts ? -1 : a.ts > b.ts ? 1 : 0)));
  const out = {
    schema: 1, fetchedAt: new Date().toISOString(), owner: OPT.owner, repo: OPT.repo, mode, statusEvents: withStatusEvents,
    project: { id: project.id, number: project.number, title: project.title, url: project.url },
    items, prs,
  };
  fs.writeFileSync(OUT_PROJECT, JSON.stringify(out, null, 2) + '\n');
  fs.writeFileSync(OUT_PRS, JSON.stringify(prs, null, 2) + '\n');
  const ev = items.reduce((t, i) => t + i.events.length, 0);
  const marked = issues.filter(i => /(^|\n)[ \t]*trello:[A-Za-z0-9]{6,}[ \t]*(\r?\n|$)/.test(i.body)).length;
  console.log(`  mode: ${mode === 'repo' ? 'repo-only (issues of ' + OPT.repo + '; no project fields or status moves)' : 'project'}`);
  console.log(`  ${issues.length} issues (${marked} with a trello: marker), ${ev} timeline events, ${prs.length} merged PRs, ${calls} GraphQL requests`);
  console.log(`Wrote ${rel(OUT_PROJECT)} and ${rel(OUT_PRS)}. Next: node build.js`);
}

try { main(); } catch (e) { console.error('\nSYNC FAILED: ' + e.message); process.exit(1); }
