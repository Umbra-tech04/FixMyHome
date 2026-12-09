#!/usr/bin/env node
'use strict';
/*
 * migrate-to-github.js — Trello history -> GitHub issues + a GitHub Project (v2).
 *
 * Default: DRY RUN. Prints every gh command, the issue it belongs to and its field values, then a summary.
 *          No network calls are made in a dry run (lookups are printed, not executed).
 * --apply: runs the plan with child_process.execFileSync('gh', args) (never a shell string) and stops on the first error.
 *
 * Flags:
 *   --owner <login>        Project v2 owner (default filipkovac24, the logged-in user; he cannot create projects under another user)
 *   --repo <owner/name>    Issue repository (default Umbra-tech04/FixMyHome). The script tries `gh project link` best-effort:
 *                          GitHub may refuse to link a user project to a repo of another owner; items are added with item-add anyway.
 *   --title <text>         Project title (default "FixMyHome Agile")
 *   --only-sprint <n>      Import / converge only the cards of sprint n, e.g. --only-sprint 3
 *   --limit <n>            Create at most n NEW issues (existing ones are still converged), for a careful first live run
 *   --pace-ms <ms>         Pause between mutating gh calls (default 1000). After an issue create the pause is 3x, and a
 *                          rate-limit retry waits 60x (60 s by default). --pace-ms 0 for tests.
 *   --resync-existing      No-op alias kept for compatibility: existing issues are always converged now (see Idempotency).
 *   --apply                Execute instead of printing
 *
 * Rate limits: on a gh error whose stderr mentions "secondary rate limit", "abuse" or "API rate limit exceeded" the call
 *   is retried up to 2 times after the 60 s wait; then the script stops.
 * Test hook: MIGRATE_GH_STUB=<file.js> replaces the gh binary with module.exports = (args, stdin) => stdout (throw an Error
 *   with .stderr to simulate a failure). Used for offline tests only.
 *
 * Sprints come from data/sprints.json (one Trello export per sprint). Sprint 3 is the live board: its cards become OPEN
 *   issues with Status Todo (In progress / Done+closed when the Trello list says so). Cards of an unowned backlog list
 *   (e.g. "TO FIX FROM S2") are team bugs: label "bug", Owner "Csapat", no assignee.
 *
 * Views: neither gh nor the GraphQL API can create or configure Project v2 views, so the script prints the manual steps
 *   for the board view (grouped by Status) and for the built-in workflows (auto-add, closed -> Done, merged -> Done ...).
 *
 * Idempotency / resume: once, before the issues, the script reads every issue labelled trello-import
 *   (gh issue list --label trello-import --state all --limit 1000 --json number,body,url,state; no search API) and maps the
 *   marker lines `trello:<shortLink>` locally. A card whose issue exists is not created again but converged: closed
 *   (--reason completed) if the card is Done and the issue is open, added to the project (item-add is idempotent and
 *   returns the item id) and its fields set. Newly created issues are added to the map.
 *   Labels, the project (open or closed) and the fields are looked up first and only created when missing.
 *
 * No mentions or cross-references: issue bodies write logins as `login` and PRs as "PR 12"; in the Trello description,
 *   stray @handles, #<digits> and github.com issue/PR links outside code are wrapped in backticks.
 *
 * Visibility: a newly created (or private) project is made PUBLIC with `gh project edit --visibility PUBLIC`
 *   (best-effort; the repo is public).
 *
 * Sprint field: the script first tries an Iteration field "Sprint" with iterations
 *   "Sprint 1" (2026-11-25, 7 days), "Sprint 2" (2026-12-02, 8 days) and "Sprint 3" (2026-12-10, 7 days, provisional), built from
 *   data/sprints.json, through the GraphQL createProjectV2Field mutation.
 *   gh has no command for iteration fields and GitHub may refuse or move iterations with fixed past dates, so when that
 *   call fails, or the created iterations do not start on the expected dates, the script falls back to a single-select
 *   field "Sprint" with one option per sprint. If the field already exists but lacks a sprint (e.g. created before
 *   Sprint 3 was added), --apply stops and prints how to add it in the UI.
 *
 * Status field: every Project v2 has a built-in "Status" field (Todo / In Progress / Done). The script replaces its
 *   options with Backlog / Todo / In progress / Done through updateProjectV2Field, before any item is added.
 */

const path = require('path');
const { execFileSync } = require('child_process');
const { normalize, TEAM, TEAM_OWNER, TEAM_GITHUB, TZ } = require('./lib/normalize');
const OWNERS = TEAM.concat([TEAM_OWNER]);

// ---------- options ----------
const argv = process.argv.slice(2);
function flag(name, def) { const i = argv.indexOf('--' + name); return i >= 0 && argv[i + 1] && !argv[i + 1].startsWith('--') ? argv[i + 1] : def; }
const OPT = {
  owner: flag('owner', 'filipkovac24'),
  repo: flag('repo', 'Umbra-tech04/FixMyHome'),
  title: flag('title', 'FixMyHome Agile'),
  apply: argv.includes('--apply'),
  resync: argv.includes('--resync-existing'),
  onlySprint: flag('only-sprint', null),
  limit: flag('limit', null),
  paceMs: flag('pace-ms', '1000'),
};
if (OPT.onlySprint != null && !/^\d+$/.test(OPT.onlySprint)) { console.error('--only-sprint needs a sprint id, e.g. --only-sprint 3'); process.exit(2); }
if (OPT.limit != null && !/^\d+$/.test(OPT.limit)) { console.error('--limit needs a number of new issues, e.g. --limit 1'); process.exit(2); }
if (!/^\d+$/.test(OPT.paceMs)) { console.error('--pace-ms needs a number of milliseconds, e.g. --pace-ms 0'); process.exit(2); }
OPT.limit = OPT.limit == null ? null : Number(OPT.limit);
const PACE = Number(OPT.paceMs);
const CREATE_PAUSE = 3 * PACE;
const RATE_WAIT = 60 * PACE;
const RATE_RE = /secondary rate limit|abuse|API rate limit exceeded/i;
const RATE_RETRIES = 2;
const STATUS_OPTIONS = [
  { name: 'Backlog', color: 'GRAY', description: 'Not in a sprint (descoped)' },
  { name: 'Todo', color: 'BLUE', description: 'Planned in a sprint' },
  { name: 'In progress', color: 'YELLOW', description: 'Being worked on' },
  { name: 'Done', color: 'GREEN', description: 'Finished' },
];
const STATUS_OF = { TODO: 'Todo', 'IN PROGRESS': 'In progress', DONE: 'Done', descoped: 'Backlog' };
const LABEL_COLOURS = { 'trello-import': 'c5def5', 'sprint-1': '0e8a16', 'sprint-2': '1d76db', 'sprint-3': '5319e7', bug: 'd73a4a', us: 'fbca04' };

// Migration works from the Trello exports only (never from a synced github-project.json).
const model = normalize(path.join(__dirname, 'data'), { projectFile: false });
if (OPT.onlySprint != null && !model.sprints.some(s => String(s.id) === OPT.onlySprint)) { console.error(`--only-sprint ${OPT.onlySprint}: no such sprint in data/sprints.json`); process.exit(2); }
const sprintById = {}; model.sprints.forEach(s => { sprintById[s.id] = s; });

// ---------- runner ----------
const vars = {};            // runtime values (project number, ids, issue urls ...)
let stepNo = 0;
const log = [];
// Placeholders are substituted only where an argument IS a placeholder (`<KEY>` or `name=<KEY>`), and in stdin JSON
// only where a string value is exactly "<KEY>". Issue bodies and titles are never touched.
const PLACEHOLDER_ARG = /^([A-Za-z_]+=)?<([A-Z_]+(?::[^>]+)?)>$/;
function subArg(a) { a = String(a); const m = PLACEHOLDER_ARG.exec(a); return m && m[2] in vars ? (m[1] || '') + vars[m[2]] : a; }
function subInput(s) { return String(s).replace(/"<([A-Z_]+(?::[^>"]+)?)>"/g, (m, k) => (k in vars ? JSON.stringify(vars[k]) : m)); }
function show(args) { return 'gh ' + args.map(a => { a = subArg(a); return /[\s"'<>|&()]/.test(a) || a === '' ? JSON.stringify(a.length > 160 ? a.slice(0, 157) + '...' : a) : a; }).join(' '); }
const firstLine = e => String((e && (e.stderr || e.message)) || e || '').trim().split('\n')[0];

let runGhBinary = (args, input) => execFileSync('gh', args, { encoding: 'utf8', input, stdio: [input == null ? 'ignore' : 'pipe', 'pipe', 'pipe'], maxBuffer: 64 * 1024 * 1024 });
if (process.env.MIGRATE_GH_STUB) runGhBinary = require(path.resolve(process.env.MIGRATE_GH_STUB));
const SLEEP_CELL = new Int32Array(new SharedArrayBuffer(4));
function sleep(ms) { if (ms > 0) Atomics.wait(SLEEP_CELL, 0, 0, ms); }
let nextMutationAt = 0;
/**
 * Runs gh (execFileSync, never a shell string). Mutating calls are paced (opts.pause after the call, default PACE).
 * A rate-limit error ("secondary rate limit" / "abuse" / "API rate limit exceeded") waits RATE_WAIT and retries up to 2 times.
 */
function gh(args, input, opts) {
  opts = opts || {};
  const a = args.map(subArg);
  const inp = input == null ? undefined : subInput(input);
  for (let attempt = 0; ; attempt++) {
    if (opts.mutating) sleep(nextMutationAt - Date.now());
    try {
      return String(runGhBinary(a, inp));
    } catch (e) {
      if (RATE_RE.test(String(e.stderr || e.message || '')) && attempt < RATE_RETRIES) {
        console.log(`       rate limited (${firstLine(e)}); waiting ${RATE_WAIT / 1000} s, retry ${attempt + 1}/${RATE_RETRIES}`);
        sleep(RATE_WAIT);
        continue;
      }
      throw e;
    } finally {
      if (opts.mutating) nextMutationAt = Date.now() + (opts.pause != null ? opts.pause : PACE);
    }
  }
}
/** A lookup: executed only with --apply (stops with a STOPPED message on failure). In a dry run it prints the command and returns `dry`. */
function lookup(desc, args, parse, dry) {
  if (!OPT.apply) { console.log(`    [lookup] ${show(args)}   # ${desc}`); return dry; }
  try { return parse(gh(args)); } catch (e) {
    console.error(`\nSTOPPED at lookup: ${desc}\n  ${show(args)}\n${String(e.stderr || e.message || e).trim()}`);
    process.exit(1);
  }
}
/**
 * A change. In a dry run it prints the command; with --apply it runs it and stops on error,
 * unless opts.bestEffort (a hint string) is given: then it prints a WARNING with the hint and continues.
 */
function change(desc, args, onOut, input, opts) {
  opts = opts || {};
  stepNo++;
  console.log(`  ${String(stepNo).padStart(3)}. ${show(args)}${desc ? '   # ' + desc : ''}${opts.bestEffort ? ' (best-effort)' : ''}`);
  if (input != null) console.log(`       stdin: ${subInput(input)}`);
  if (!OPT.apply) return null;
  let out;
  try { out = gh(args, input, { mutating: true, pause: opts.pause }); } catch (e) {
    if (opts.bestEffort) {
      console.log(`       WARNING: ${desc} failed: ${firstLine(e)}\n       ${opts.bestEffort}`);
      warnings.push(`${desc}: ${firstLine(e)}`);
      return null;
    }
    console.error(`\nSTOPPED at step ${stepNo}: ${desc}\n${(e.stderr || e.message || '').toString().trim()}`);
    process.exit(1);
  }
  if (onOut) onOut(out);
  return out;
}
const warnings = [];
/** GraphQL call with the request body (query + typed variables) sent as JSON on stdin: gh api graphql --input - */
function gqlBody(query, variables) { return JSON.stringify({ query: query.replace(/\s+/g, ' ').trim(), variables: variables || {} }); }
function graphql(desc, query, variables, onOut) {
  return change(desc, ['api', 'graphql', '--input', '-'], onOut, gqlBody(query, variables));
}

// ---------- helpers ----------
const fmt = new Intl.DateTimeFormat('sv-SE', { timeZone: TZ, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' });
const d = iso => (iso ? fmt.format(new Date(iso)) : '—');
const day = iso => (iso ? d(iso).slice(0, 10) : null);
function issueTitle(c) { return c.name; }
function labelsFor(c) {
  const l = ['trello-import'];
  if (c.status !== 'descoped') l.push('sprint-' + c.sprint);
  if (c.kind === 'bug') l.push('bug');
  if (c.userStory) l.push(c.userStory);
  return l;
}
/**
 * Makes Trello text safe for an issue body: outside code (``` fences and `spans`), stray @handles, #<digits> and
 * github.com issue/PR links are wrapped in backticks, so they mention nobody and create no cross-references.
 */
const NO_REF_RE = /https?:\/\/github\.com\/[\w.-]+\/[\w.-]+\/(?:issues|pull)\/\d+[^\s`)\]]*|(?<![\w`/])@[A-Za-z0-9][A-Za-z0-9-]*|(?<![\w`&#])#\d+\b/g;
function sanitizeText(text) {
  return String(text).split(/(```[\s\S]*?```|`[^`\n]*`)/).map((part, i) => (i % 2 ? part : part.replace(NO_REF_RE, m => '`' + m + '`'))).join('');
}
function bodyFor(c) {
  const sp = sprintById[c.sprint];
  const gh = TEAM_GITHUB[c.owner];
  const lines = [];
  lines.push(c.desc ? sanitizeText(c.desc.trim()) : '_No description in Trello._');
  lines.push('', '---', '**Imported from Trello** (FixMyHome agile history)', '');
  lines.push(`- Sprint: ${c.status === 'descoped' ? `none — kikerült a sprintből / removed from ${sp.name} scope` : `${sp.name} (${sp.start} – ${sp.end})`}`);
  lines.push(`- Owner: ${c.owner === TEAM_OWNER ? `${TEAM_OWNER} (team backlog: no assignee yet)` : c.owner + (gh ? ` (\`${gh}\`)` : '')}`);
  if (c.kind === 'bug') lines.push('- Kind: bug (from the Trello list for fixes)');
  lines.push(`- Estimate: ${c.estimated ? c.hours + ' h' : 'none'}`);
  lines.push(`- User story: ${c.userStory || '—'}`);
  lines.push(`- Trello card: ${c.url}`);
  lines.push(`- Original dates (${TZ}): created ${d(c.createdAt)} · started ${d(c.startedAt)} · done ${d(c.doneAt)}`);
  if (c.movedBy.length) lines.push(`- Moved on the board by: ${sanitizeText(c.movedBy.join(', '))}`);
  lines.push(`- Linked PRs: ${c.linkedPRs.length ? c.linkedPRs.map(n => 'PR ' + n).join(', ') : '—'}`);
  lines.push('', `trello:${c.shortLink}`);
  return lines.join('\n');
}
function fieldValues(c) {
  return {
    Status: STATUS_OF[c.status],
    Sprint: c.status === 'descoped' ? null : sprintById[c.sprint].name,
    Estimate: c.estimated ? c.hours : null,
    Owner: c.owner,
    'User story': c.userStory,
    'Completed on': c.status === 'DONE' ? day(c.doneAt) : null,
  };
}

// ---------- plan ----------
// capacity summary cards are already excluded by the normalizer
const cards = model.cards.filter(c => OPT.onlySprint == null || String(c.sprint) === OPT.onlySprint);
const dur = s => Math.round((Date.parse(s.end) - Date.parse(s.start)) / 864e5) + 1;
const ITERATION_CONFIG = {
  startDate: model.sprints[0].start, duration: dur(model.sprints[0]),
  iterations: model.sprints.map(s => ({ title: s.name, startDate: s.start, duration: dur(s) })),
};
console.log(`${OPT.apply ? 'APPLY' : 'DRY RUN (no network; pass --apply to execute)'} — repo ${OPT.repo}, project "${OPT.title}" owned by ${OPT.owner}${OPT.onlySprint ? ` — only sprint ${OPT.onlySprint}` : ''}${OPT.limit != null ? ` — at most ${OPT.limit} new issue(s)` : ''}${process.env.MIGRATE_GH_STUB ? ' — gh STUB ' + path.basename(process.env.MIGRATE_GH_STUB) : ''}`);
if (OPT.resync) console.log('Note: --resync-existing is a no-op alias now; existing issues are always converged (state, project item, fields).');
console.log(`Pacing: ${PACE} ms between mutating gh calls, ${CREATE_PAUSE} ms after an issue create, ${RATE_WAIT / 1000} s wait + up to ${RATE_RETRIES} retries on a rate-limit error (--pace-ms)`);
console.log(`Source: ${model.boards.map(b => b.file).join(', ')} · ${cards.length} task cards${OPT.onlySprint ? ` (of ${model.cards.length})` : ''} · capacity cards skipped: ${model.sprints.filter(s => s.capacityCard).length}`);
console.log(`Iteration config: ${ITERATION_CONFIG.iterations.map(i => `${i.title} ${i.startDate} (${i.duration} days)`).join(', ')}`);
console.log('Note: Sprint is attempted as an Iteration field; if GitHub refuses fixed past dates it falls back to a single-select field "Sprint".\n');

// 1. labels
console.log('1. Labels (created only if missing)');
const wantLabels = [...new Set(cards.flatMap(labelsFor))].sort();
const existingLabels = lookup('existing labels', ['label', 'list', '--repo', OPT.repo, '--limit', '500', '--json', 'name'], out => JSON.parse(out).map(x => x.name), []);
for (const l of wantLabels) {
  if (existingLabels.includes(l)) { console.log(`       label ${l} exists`); continue; }
  const colour = LABEL_COLOURS[l] || (/^US-/.test(l) ? LABEL_COLOURS.us : 'ededed');
  change(`label ${l}`, ['label', 'create', l, '--repo', OPT.repo, '--color', colour, '--description', /^US-/.test(l) ? `User story ${l}` : l === 'trello-import' ? 'Imported from Trello' : `Task of ${l.replace('sprint-', 'Sprint ')}`]);
}

// 2. project
console.log('\n2. Project v2');
const existingProject = lookup('find project by title (open or closed)', ['project', 'list', '--owner', OPT.owner, '--closed', '--format', 'json', '--limit', '100'],
  out => (JSON.parse(out).projects || []).filter(p => p.title === OPT.title).sort((a, b) => !!a.closed - !!b.closed || a.number - b.number)[0] || null, null);
let visibility = 'unchanged';
const VISIBILITY_HINT = 'Make it public by hand: Project → ⋯ → Settings → Danger zone → Visibility: Public.';
if (existingProject) {
  vars.PROJECT_NUMBER = existingProject.number; vars.PROJECT_ID = existingProject.id;
  console.log(`       project #${existingProject.number} exists${existingProject.closed ? ' (CLOSED)' : ''}${existingProject.public === false ? ' (private)' : ''}`);
  if (existingProject.closed) {
    change(`reopen closed project #${existingProject.number}`, ['project', 'close', '<PROJECT_NUMBER>', '--owner', OPT.owner, '--undo'], null, null,
      { bestEffort: 'Reopen it by hand: Project → ⋯ → Settings → Danger zone → Re-open project. Items are still added to it.' });
  }
  if (existingProject.public === false) {
    visibility = change('make project PUBLIC', ['project', 'edit', '<PROJECT_NUMBER>', '--owner', OPT.owner, '--visibility', 'PUBLIC'], null, null,
      { bestEffort: VISIBILITY_HINT }) === null && OPT.apply ? 'still private (warning)' : 'made public';
  }
} else {
  change(`create project "${OPT.title}"`, ['project', 'create', '--owner', OPT.owner, '--title', OPT.title, '--format', 'json'],
    out => { const p = JSON.parse(out); vars.PROJECT_NUMBER = p.number; vars.PROJECT_ID = p.id; });
  visibility = change('make project PUBLIC (the repo is public)', ['project', 'edit', '<PROJECT_NUMBER>', '--owner', OPT.owner, '--visibility', 'PUBLIC'], null, null,
    { bestEffort: VISIBILITY_HINT }) === null && OPT.apply ? 'still private (warning)' : 'made public';
}
const linkOut = change(`link project to ${OPT.repo}`, ['project', 'link', '<PROJECT_NUMBER>', '--owner', OPT.owner, '--repo', OPT.repo], null, null,
  { bestEffort: `Continuing: a project owned by ${OPT.owner} may not be linkable to a repo owned by ${OPT.repo.split('/')[0]}. Issues are still added with item-add.` });
const linked = !OPT.apply ? 'attempted with --apply (best-effort)' : linkOut === null ? 'NOT linked (warning; issues added with item-add)' : 'linked';

// 3. fields
console.log('\n3. Project fields');
const FIELDS_QUERY = `query($id: ID!) { node(id: $id) { ... on ProjectV2 { fields(first: 50) { nodes {
  ... on ProjectV2Field { id name dataType }
  ... on ProjectV2SingleSelectField { id name dataType options { id name } }
  ... on ProjectV2IterationField { id name dataType configuration {
    iterations { id title startDate duration } completedIterations { id title startDate duration } } } } } } } }`;
/** Active and completed iterations of an iteration field (GitHub moves past iterations to completedIterations). */
const allIterations = f => { const c = (f && f.configuration) || {}; return (c.iterations || []).concat(c.completedIterations || []); };
function loadFields() {
  return lookup('read field ids and option ids', ['api', 'graphql', '-f', 'query=' + FIELDS_QUERY.replace(/\s+/g, ' '), '-f', 'id=<PROJECT_ID>'],
    out => JSON.parse(out).data.node.fields.nodes.filter(f => f && f.name), []);
}
let fields = loadFields();
const byName = n => fields.find(f => f.name === n);
// Status
const status = byName('Status');
const statusOk = status && STATUS_OPTIONS.every(o => (status.options || []).some(x => x.name === o.name));
if (!statusOk) {
  graphql('Status options: Backlog / Todo / In progress / Done',
    'mutation($field: ID!, $opts: [ProjectV2SingleSelectFieldOptionInput!]) { updateProjectV2Field(input: {fieldId: $field, singleSelectOptions: $opts}) { projectV2Field { ... on ProjectV2SingleSelectField { id } } } }',
    { field: status ? status.id : '<FIELD_ID:Status>', opts: STATUS_OPTIONS });
}
// Sprint
let sprintMode = 'iteration';
const sprintField = byName('Sprint');
if (sprintField) {
  sprintMode = sprintField.dataType === 'ITERATION' ? 'iteration' : 'single';
  console.log(`       field Sprint exists (${sprintMode})`);
  const have = sprintMode === 'iteration' ? allIterations(sprintField).map(i => i.title) : (sprintField.options || []).map(o => o.name);
  const needed = [...new Set(cards.filter(c => c.status !== 'descoped').map(c => sprintById[c.sprint].name))];
  const missing = needed.filter(n => !have.includes(n));
  if (missing.length) {
    console.log(`       field Sprint lacks: ${missing.join(', ')}. Add it in the UI before running again:`);
    model.sprints.filter(s => missing.includes(s.name)).forEach(s => console.log(sprintMode === 'iteration'
      ? `         Project → ⋯ → Settings → Sprint → "Add iteration": ${s.name}, starts ${s.start}, ${dur(s)} days`
      : `         Project → ⋯ → Settings → Sprint → add option "${s.name}"`));
    if (OPT.apply) process.exit(1);
  }
} else {
  const iterationConfig = ITERATION_CONFIG;
  const q = 'mutation($project: ID!, $cfg: ProjectV2IterationFieldConfigurationInput!) { createProjectV2Field(input: {projectId: $project, dataType: ITERATION, name: "Sprint", iterationConfiguration: $cfg}) { projectV2Field { ... on ProjectV2IterationField { id configuration { iterations { id title startDate duration } completedIterations { id title startDate duration } } } } } }';
  const args = ['api', 'graphql', '--input', '-'];
  const body = gqlBody(q, { project: '<PROJECT_ID>', cfg: iterationConfig });
  stepNo++;
  console.log(`  ${String(stepNo).padStart(3)}. ${show(args)}   # try Iteration field Sprint: ${model.sprints.map(s => `${s.name} ${s.start} (${dur(s)} days)`).join(', ')}`);
  console.log(`       stdin: ${body}`);
  console.log('       fallback if refused or dates differ: gh project field-create <PROJECT_NUMBER> --owner ' + OPT.owner + ' --name Sprint --data-type SINGLE_SELECT --single-select-options "' + model.sprints.map(s => s.name).join(',') + '"');
  if (OPT.apply) {
    let ok = false;
    try {
      const out = JSON.parse(gh(args, body, { mutating: true }));
      if (out.errors && out.errors.length) throw new Error(out.errors[0].message);
      const created = ((out.data || {}).createProjectV2Field || {}).projectV2Field;
      const its = created && created.configuration ? allIterations(created) : null;
      ok = !!its && model.sprints.every(s => its.some(i => i.title === s.name && i.startDate === s.start));
      if (!ok) console.log('       iteration field created but iterations do not match the sprint dates; deleting it and falling back');
      if (!ok && out.data && out.data.createProjectV2Field) {
        gh(['api', 'graphql', '--input', '-'], gqlBody('mutation($f: ID!) { deleteProjectV2Field(input: {fieldId: $f}) { clientMutationId } }', { f: out.data.createProjectV2Field.projectV2Field.id }), { mutating: true });
      }
    } catch (e) { console.log('       iteration field refused: ' + String(e.stderr || e.message).trim().split('\n')[0]); }
    if (!ok) sprintMode = 'single';
  }
  if (!OPT.apply || sprintMode === 'single') {
    if (OPT.apply) change('Sprint (single select fallback)', ['project', 'field-create', '<PROJECT_NUMBER>', '--owner', OPT.owner, '--name', 'Sprint', '--data-type', 'SINGLE_SELECT', '--single-select-options', model.sprints.map(s => s.name).join(',')]);
  }
}
const simpleFields = [
  ['Estimate', 'NUMBER'], ['Owner', 'SINGLE_SELECT', OWNERS.join(',')], ['User story', 'TEXT'], ['Completed on', 'DATE'],
];
for (const [name, type, opts] of simpleFields) {
  if (byName(name)) { console.log(`       field ${name} exists`); continue; }
  const args = ['project', 'field-create', '<PROJECT_NUMBER>', '--owner', OPT.owner, '--name', name, '--data-type', type];
  if (opts) args.push('--single-select-options', opts);
  change(`field ${name} (${type.toLowerCase().replace('_', ' ')})`, args);
}
if (OPT.apply) fields = loadFields();
function fieldId(name) {
  const f = byName(name); if (f) return f.id;
  return `<FIELD_ID:${name}>`;
}
function optionId(name, opt) {
  const f = byName(name);
  if (f && f.options) { const o = f.options.find(x => x.name === opt); if (o) return o.id; }
  if (f && f.configuration) { const i = allIterations(f).find(x => x.title === opt); if (i) return i.id; }
  if (OPT.apply) { console.error(`STOPPED: option "${opt}" of field "${name}" not found`); process.exit(1); }
  return `<OPTION_ID:${name}/${opt}>`;
}

// 4. issues + items
console.log('\n4. Issues and project items');
const summary = { create: 0, update: 0, skip: 0, open: 0, closed: 0, perOwner: {}, perSprint: {}, unassigned: 0 };
// Resume map: trello:<shortLink> marker -> { number, url, state }, read once (no search API), extended with each new issue.
const MARKER_RE = /^trello:([A-Za-z0-9]+)\s*$/gm;
function markerMap(issues) {
  const map = new Map();
  for (const i of issues) {
    for (const m of String(i.body || '').matchAll(MARKER_RE)) {
      const prev = map.get(m[1]);
      if (prev && prev.number !== i.number) console.log(`       WARNING: trello:${m[1]} is in issue #${prev.number} and #${i.number}; using the lower number`);
      if (!prev || i.number < prev.number) map.set(m[1], { number: i.number, url: i.url, state: String(i.state || '').toUpperCase() });
    }
  }
  return map;
}
const imported = lookup('issues already imported: trello:<shortLink> markers, read once and matched locally',
  ['issue', 'list', '--repo', OPT.repo, '--label', 'trello-import', '--state', 'all', '--limit', '1000', '--json', 'number,body,url,state'],
  out => markerMap(JSON.parse(out)), new Map());
if (OPT.apply) console.log(`       ${imported.size} card(s) already have an issue`);
for (const c of cards) {
  const fv = fieldValues(c);
  const labels = labelsFor(c);
  const assignee = TEAM_GITHUB[c.owner] || null;
  console.log(`\n  ── [${c.shortLink}] ${issueTitle(c)}`);
  console.log(`     ${c.status === 'DONE' ? 'closed (completed)' : 'open'} · labels ${labels.join(', ')} · assignee ${assignee || 'none'}`);
  console.log(`     fields: ${Object.entries(fv).map(([k, v]) => `${k}=${v == null ? '—' : v}`).join(' · ')}`);
  const existing = imported.get(c.shortLink) || null;
  const key = 'ISSUE_URL:' + c.shortLink;
  if (existing) {
    summary.update++;
    vars[key] = existing.url;
    console.log(`     exists: issue #${existing.number} (${existing.state.toLowerCase()}) has trello:${c.shortLink}; converging state, project item and fields`);
    if (c.status === 'DONE' && existing.state === 'OPEN') {
      change('close as completed (card is Done)', ['issue', 'close', `<${key}>`, '--repo', OPT.repo, '--reason', 'completed'], () => { existing.state = 'CLOSED'; });
    } else if (c.status !== 'DONE' && existing.state === 'CLOSED') {
      console.log('     note: the issue is closed but the card is not Done; left closed (reopen it by hand if that is wrong)');
    }
    if (!assignee) summary.unassigned++;
  } else {
    if (OPT.limit != null && summary.create >= OPT.limit) { summary.skip++; console.log(`     skip: --limit ${OPT.limit} reached (not created)`); continue; }
    summary.create++;
    const args = ['issue', 'create', '--repo', OPT.repo, '--title', issueTitle(c), '--body', bodyFor(c), '--label', labels.join(',')];
    if (assignee) args.push('--assignee', assignee); else summary.unassigned++;
    change('create issue', args, out => {
      const url = out.trim().split('\n').pop();
      vars[key] = url;
      imported.set(c.shortLink, { number: Number((/\/(\d+)$/.exec(url) || [])[1]), url, state: 'OPEN' });
    }, null, { pause: CREATE_PAUSE });
    if (c.status === 'DONE') change('close as completed', ['issue', 'close', `<${key}>`, '--repo', OPT.repo, '--reason', 'completed'], () => { if (imported.has(c.shortLink)) imported.get(c.shortLink).state = 'CLOSED'; });
  }
  c.status === 'DONE' ? summary.closed++ : summary.open++;
  summary.perOwner[c.owner] = (summary.perOwner[c.owner] || 0) + 1;
  const sk = fv.Sprint || 'Backlog';
  const ps = summary.perSprint[sk] = summary.perSprint[sk] || { total: 0, open: 0, closed: 0, status: {}, labels: new Set() };
  ps.total++; c.status === 'DONE' ? ps.closed++ : ps.open++;
  ps.status[fv.Status] = (ps.status[fv.Status] || 0) + 1;
  labels.forEach(l => ps.labels.add(l));
  const itemKey = 'ITEM_ID:' + c.shortLink;
  change('add to project (idempotent: returns the existing item)', ['project', 'item-add', '<PROJECT_NUMBER>', '--owner', OPT.owner, '--url', `<${key}>`, '--format', 'json'], out => { vars[itemKey] = JSON.parse(out).id; });
  const base = ['project', 'item-edit', '--id', `<${itemKey}>`, '--project-id', '<PROJECT_ID>'];
  change(`Status=${fv.Status}`, base.concat(['--field-id', fieldId('Status'), '--single-select-option-id', optionId('Status', fv.Status)]));
  if (fv.Sprint) change(`Sprint=${fv.Sprint}`, base.concat(['--field-id', fieldId('Sprint'), sprintMode === 'iteration' && OPT.apply ? '--iteration-id' : (OPT.apply ? '--single-select-option-id' : '--iteration-id|--single-select-option-id'), optionId('Sprint', fv.Sprint)]));
  if (fv.Estimate != null) change(`Estimate=${fv.Estimate}`, base.concat(['--field-id', fieldId('Estimate'), '--number', String(fv.Estimate)]));
  change(`Owner=${fv.Owner}`, base.concat(['--field-id', fieldId('Owner'), '--single-select-option-id', optionId('Owner', fv.Owner)]));
  if (fv['User story']) change(`User story=${fv['User story']}`, base.concat(['--field-id', fieldId('User story'), '--text', fv['User story']]));
  if (fv['Completed on']) change(`Completed on=${fv['Completed on']}`, base.concat(['--field-id', fieldId('Completed on'), '--date', fv['Completed on']]));
}

// 5. summary
console.log('\nSummary');
console.log(OPT.apply
  ? `  Issues: ${summary.create} created · ${summary.update} updated (already imported: state, project item, fields) · ${summary.skip} skipped (--limit)`
  : `  Issues: ${summary.create} to create · ${summary.skip} skipped (--limit) · already imported: unknown in a dry run (read with --apply, then updated instead of created)`);
console.log(`  State: ${summary.closed} closed as completed · ${summary.open} open (Todo / In progress; descoped cards -> Status Backlog, no sprint)`);
console.log('  Per sprint:');
for (const [k, v] of Object.entries(summary.perSprint).sort((x, y) => (x[0] === 'Backlog') - (y[0] === 'Backlog') || x[0].localeCompare(y[0]))) {
  const sp = model.sprints.find(s => s.name === k);
  console.log(`    ${k.padEnd(8)} ${String(v.total).padStart(3)} issues · ${v.open} open · ${v.closed} closed · Status ${Object.entries(v.status).map(([s, n]) => `${s} ${n}`).join(', ')}${sp && sp.id === model.sprints[model.sprints.length - 1].id ? ` · live board (${sp.state === 'active' ? 'in progress' : sp.state === 'future' ? 'starts ' + sp.start : 'finished'})` : ''}`);
  console.log(`             labels: ${[...v.labels].sort().join(', ')}`);
}
console.log(`  Per owner: ${Object.entries(summary.perOwner).map(([k, v]) => `${k} ${v}${TEAM_GITHUB[k] ? ` (@${TEAM_GITHUB[k]})` : ' (no assignee)'}`).join(' · ')}; unassigned: ${summary.unassigned}`);
console.log(`  Labels: ${wantLabels.join(', ')}`);
console.log(`  Project: "${OPT.title}" owned by ${OPT.owner} · link to ${OPT.repo}: ${linked} · visibility: ${OPT.apply ? visibility : visibility === 'unchanged' ? 'unchanged (already public)' : 'set to PUBLIC with --apply (best-effort)'}`);
if (warnings.length) console.log(`  Warnings (${warnings.length}): ${warnings.join(' | ')}`);
console.log(`  Fields: Status (single select: ${STATUS_OPTIONS.map(o => o.name).join(' / ')}),`);
console.log(`          Sprint (iteration: ${ITERATION_CONFIG.iterations.map(i => `${i.title} ${i.startDate} ${i.duration}d`).join(', ')}; fallback single select: ${model.sprints.map(s => s.name).join(' / ')}),`);
console.log('          Estimate (number, hours), Owner (single select: ' + OWNERS.join(' / ') + '), User story (text), Completed on (date)');
console.log(`  Commands ${OPT.apply ? 'run' : 'planned'}: ${stepNo}${OPT.apply ? '' : ' (plus the [lookup] reads, which run only with --apply)'}`);

// 6. manual steps (no CLI/API for views or workflows)
const projectUrl = `https://github.com/users/${OPT.owner}/projects/${vars.PROJECT_NUMBER || '<number>'}`;
console.log(`
Manual steps in the browser (${projectUrl})
  Board view — neither gh nor the GraphQL API can create or configure Project v2 views:
    1. Open the project → "+ New view" (or the default view's ▾ menu) → Layout: Board.
    2. View menu → "Column by" (Group by): Status. Columns: Backlog, Todo, In progress, Done.
    3. Optional: "Slice by" Owner, filter "sprint:@current" (iteration field) or "sprint:\\"Sprint 3\\"" (single select). Save the view.
    4. Optional: a Table view grouped by Sprint, and a Roadmap view on the Sprint field.
  Built-in workflows — Project → ⋯ (top right) → Workflows. Turn on and save each:
    - Auto-add to project: repository ${OPT.repo}, filter "is:issue,pr" (new issues and PRs land on the board).
      Note: auto-add may only offer repositories of the project owner (${OPT.owner}). If ${OPT.repo} is not offered, add new
      issues by hand: issue sidebar → "Projects" → "${OPT.title}", or: gh project item-add <number> --owner ${OPT.owner} --url <issue URL>
    - Item added to project: Status = Todo.
    - Item closed → Status: Done.
    - Pull request merged → Status: Done.
    - Item reopened → Status: In progress.
    - Auto-archive items (optional), e.g. "is:closed updated:<@today-14d".
  Closing cards from a pull request:
    Write "Closes #N" (or "Fixes #N" / "Resolves #N") in the PR description, where #N is the card's issue number.
    When the PR is merged into the default branch, GitHub closes issue #N, and the "Item closed" workflow moves the card to Done.
    One line per issue: "Closes #58" and "Closes #61". The issue number is in the card's URL and in the viewer's card drawer.
`);
