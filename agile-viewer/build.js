#!/usr/bin/env node
'use strict';
// Builds dist/index.html (self-contained viewer) and data/links.suggested.json from ./data/*.
// Usage: node build.js              No dependencies. Merges data/github-project.json when it exists.
//        node build.js --fixture    Offline proof of the GitHub merge: uses data/fixtures/github-project.sample.json and writes
//                                   dist/index.fixture.html (not data/links.suggested.json). Do not commit that output.

const fs = require('fs');
const path = require('path');
const { normalize, LINK_MIN_SHARED, LINK_MIN_JACCARD } = require('./lib/normalize');

const ROOT = __dirname;
const DATA_DIR = path.join(ROOT, 'data');
const DIST = path.join(ROOT, 'dist');

const FIXTURE = process.argv.includes('--fixture');
const FIXTURE_FILE = path.join(DATA_DIR, 'fixtures', 'github-project.sample.json');
// In fixture mode "today" is the fixture's fetch day (simulated time), so its Sprint 3 events show in the burndown.
const fixtureToday = () => new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Belgrade', year: 'numeric', month: '2-digit', day: '2-digit' })
  .format(new Date(JSON.parse(fs.readFileSync(FIXTURE_FILE, 'utf8')).fetchedAt));
const model = normalize(DATA_DIR, FIXTURE ? { projectFile: FIXTURE_FILE, today: fixtureToday() } : {});

// ---------- self-checks ----------
const failures = [];
function check(cond, msg) { if (!cond) failures.push(msg); }
// Per-board expectations of the raw Trello exports. A board missing here gets only the generic checks.
const BOARD_CHECKS = {
  '1.Sprint': { cards: 27, archived: 1, capacity: 1, descoped: 0 },
  '2.Sprint': { cards: 30, archived: 5, capacity: 1, descoped: 4 },
  '3.Sprint': { cards: 26, archived: 2, capacity: 1, descoped: 1, backlog: 1, planned: 55 },
};
for (const b of model.boards) {
  const e = BOARD_CHECKS[b.name];
  const sp = model.sprints.find(s => s.id === b.sprint);
  check(b.capacityCards === 1, `Board ${b.name} must have exactly 1 capacity summary card (got ${b.capacityCards})`);
  if (!e) continue;
  check(b.rawCards === e.cards && b.archived === e.archived && b.capacityCards === e.capacity && b.descoped === e.descoped,
    `Board ${b.name} must have ${e.cards} cards incl. ${e.archived} archived (${e.capacity} capacity, ${e.descoped} descoped); got ${b.rawCards} incl. ${b.archived} archived (${b.capacityCards} capacity, ${b.descoped} descoped)`);
  if (e.backlog != null) check(b.backlogCards === e.backlog, `Board ${b.name} must have ${e.backlog} card(s) in an unowned backlog list (got ${b.backlogCards})`);
  if (e.planned != null) check(sp.plannedHours === e.planned, `Board ${b.name}: capacity card must plan ${e.planned} h (got ${sp.plannedHours})`);
  // Trello-side descoped count (GitHub may legitimately move cards to Backlog later, so only checked without a merge)
  if (!model.github) check(model.cards.filter(c => c.board === b.name && c.status === 'descoped').length === e.descoped, `Board ${b.name} must have ${e.descoped} descoped card(s)`);
}
check(model.sprints.every(s => s.capacityCard), 'Every sprint must have a capacity summary card');
check(model.cards.filter(c => c.kind === 'bug' && c.origin === 'Trello' && !c.issue).every(c => c.owner === model.teamOwner), 'Cards of an unowned backlog list must belong to the team');
for (const c of model.cards) if (c.status === 'DONE') check(!!c.doneAt, `DONE card ${c.shortLink} "${c.name}" has no doneAt`);
for (const s of model.sprints) {
  const sum = Object.values(s.perPerson).reduce((t, p) => t + p.doneHours, 0);
  check(Math.abs(sum - s.doneHours) < 1e-9, `${s.name}: per-person done hours ${sum} != sprint done hours ${s.doneHours}`);
}
// The original export has 30 merged PRs; sync-github.js may add newer ones, so this is a floor.
check(model.prs.length >= 30, `Expected at least 30 PRs, got ${model.prs.length}`);
check(model.cards.every(c => c.owner), 'Every task card must resolve to an owner');

// ---------- links.suggested.json ----------
const sortedSuggested = {};
Object.keys(model.links.suggested).sort().forEach(k => { sortedSuggested[k] = model.links.suggested[k]; });
if (!FIXTURE) fs.writeFileSync(path.join(DATA_DIR, 'links.suggested.json'), JSON.stringify(sortedSuggested, null, 2) + '\n');

// ---------- lean embedded data ----------
const idx = {}; model.activity.forEach((a, i) => { idx[a.id] = i; });
const L = l => l ? (l.person ? { person: l.person, column: l.column } : { name: l.name }) : undefined;
const lean = {
  project: model.project, team: model.team, owners: model.owners, teamOwner: model.teamOwner, timezone: model.timezone,
  snapshotTime: model.snapshotTime, buildDay: model.today,
  github: model.github ? { url: model.github.url, title: model.github.title, fetchedAt: model.github.fetchedAt, matched: model.github.matched.length, created: model.github.created.length, fixture: FIXTURE } : null,
  sprints: model.sprints.map(s => ({
    id: s.id, name: s.name, start: s.start, end: s.end, startTs: s.startTs, endTs: s.endTs, provisional: s.provisional, state: s.state,
    plannedHours: s.plannedHours, committedHours: s.committedHours, doneHours: s.doneHours,
    cards: s.cards, committedCards: s.committedCards, doneCards: s.doneCards, counts: s.counts,
    burndown: s.burndown, perPerson: s.perPerson, prsMerged: s.prsMerged,
    capacityCard: s.capacityCard && { title: s.capacityCard.title, total: s.capacityCard.total, perPerson: s.capacityCard.perPerson, url: s.capacityCard.url },
  })),
  cards: model.cards.map(c => ({
    shortLink: c.shortLink, url: c.url, sprint: c.sprint, title: c.title, name: c.name, desc: c.desc,
    owner: c.owner, status: c.status, kind: c.kind, source: c.source, origin: c.origin,
    issue: c.issue ? { number: c.issue.number, url: c.issue.url, state: c.issue.state } : null, hours: c.hours, estimated: c.estimated, userStory: c.userStory, labelColour: c.labelColour,
    createdAt: c.createdAt, startedAt: c.startedAt, doneAt: c.doneAt, doneAtSource: c.doneAtSource,
    cycleTime: c.cycleTime, leadTime: c.leadTime, moves: c.moves, reassignments: c.reassignments, movedBy: c.movedBy,
    flags: c.flags, history: c.history.map(id => idx[id]), linkedPRs: c.linkedPRs, linkSource: c.linkSource,
  })),
  prs: model.prs.map(p => ({
    number: p.number, title: p.title, url: p.url, openedBy: p.openedBy, mergedBy: p.mergedBy,
    creditedTo: p.creditedTo, creditedAll: p.creditedAll, creditSource: p.creditSource,
    createdAt: p.createdAt, mergedAt: p.mergedAt, branch: p.branch,
    additions: p.additions, deletions: p.deletions, changedFiles: p.changedFiles, userStories: p.userStories, linkedCards: p.linkedCards,
  })),
  commits: model.commits,
  activity: model.activity.map(a => {
    const o = { ts: a.ts, sprint: a.sprint, board: a.board, actor: a.actor, kind: a.kind, source: a.source };
    if (a.source === 'GitHub') {
      if (a.fromStatus != null) o.fromStatus = a.fromStatus;
      if (a.toStatus != null) o.toStatus = a.toStatus;
      if (a.pr) o.pr = a.pr;
      if (a.issue) o.issue = a.issue;
    }
    if (a.kind === 'other') o.type = a.type;
    if (a.shortLink) { o.shortLink = a.shortLink; o.cardName = a.cardName; }
    if (a.from) o.from = L(a.from);
    if (a.to) o.to = L(a.to);
    if (a.list && a.kind === 'reorder') o.list = L(a.list);
    if (a.oldName != null) o.oldName = a.oldName;
    if (a.newName != null) o.newName = a.newName;
    if (a.listName != null) o.listName = a.listName;
    if (a.otherBoard) o.otherBoard = a.otherBoard;
    return o;
  }),
};
const BS = String.fromCharCode(92); // backslash
const json = JSON.stringify(lean).replace(/</g, BS + "u003c"); // JSON cannot close the <script> tag

const template = fs.readFileSync(path.join(ROOT, 'src', 'page.html'), 'utf8');
const app = fs.readFileSync(path.join(ROOT, 'src', 'app.js'), 'utf8');
if (/<\/script/i.test(app)) throw new Error('src/app.js must not contain a closing script tag');
const html = template.split('__DATA__').join(json).replace('__APP__', () => app);
fs.mkdirSync(DIST, { recursive: true });
const OUT_NAME = FIXTURE ? 'index.fixture.html' : 'index.html';
fs.writeFileSync(path.join(DIST, OUT_NAME), html);

// ---------- report ----------
const out = [];
out.push(`FixMyHome agile viewer build${FIXTURE ? ' — FIXTURE MODE (data/fixtures/github-project.sample.json)' : ''} · ${model.sprints.length} sprints · today ${model.today}`);
for (const s of model.sprints) {
  const actual = s.burndown.filter(d => d.remaining != null);
  out.push(`  ${s.name} (${s.start} .. ${s.end}${s.provisional ? ', provisional dates' : ''}; ${s.state === 'active' ? 'in progress' : s.state}): ${s.cards} task cards  TODO ${s.counts.TODO} · IN PROGRESS ${s.counts['IN PROGRESS']} · DONE ${s.counts.DONE} · descoped ${s.counts.descoped}`);
  out.push(`    hours planned ${s.plannedHours} · committed ${s.committedHours} · done ${s.doneHours}; PRs merged in window: ${s.prsMerged.length}`);
  out.push(`    burndown: actual ${actual.length}/${s.burndown.length} days (${actual.map(d => d.day.slice(5) + '=' + d.remaining).join(' ')}); ideal to ${s.end}`);
  const team = model.cards.filter(c => c.sprint === s.id && c.owner === model.teamOwner);
  if (team.length) out.push(`    team-owned (${model.teamOwner}): ${team.map(c => c.shortLink + ' [' + c.kind + ', ' + c.status + '] ' + c.name).join('; ')}`);
}
const backlogNoSprint = model.cards.filter(c => c.sprint == null);
if (backlogNoSprint.length) out.push(`  Backlog (no sprint, from GitHub): ${backlogNoSprint.length} card(s)`);
const moves = model.activity.filter(a => a.kind === 'move').length;
const ghEvents = model.activity.filter(a => a.source === 'GitHub');
out.push(`  Actions: ${model.activity.length} total (${model.boards.map(b => b.name + ' ' + b.actions).join(', ')}${ghEvents.length ? ', GitHub ' + ghEvents.length : ''}), card list moves: ${moves}`);
if (model.github) {
  const g = model.github;
  out.push(`  GitHub Project: "${g.title}" ${g.url || ''} (fetched ${g.fetchedAt}, file data/${g.file})`);
  out.push(`    ${g.matched.length} issues matched to Trello cards · ${g.created.length} new cards from issues · ${g.skipped.length} non-issue item(s) skipped · ${g.events} GitHub events`);
  out.push('    Merged statuses (Trello -> GitHub):');
  for (const m of g.matched) {
    const c = model.cards.find(x => x.shortLink === m.shortLink);
    out.push(`      ${c.shortLink}  #${c.issue.number}  S${c.sprint} ${String(m.from).padEnd(11)} -> ${c.status.padEnd(11)} owner ${c.owner.padEnd(7)} ${c.hours} h  doneAt ${c.doneAt || '-'}${c.doneAtSource ? ' (' + c.doneAtSource + ')' : ''}  PRs ${c.linkedPRs.map(n => '#' + n).join(',') || '-'}  ${c.name}`);
  }
  out.push('    New cards from GitHub issues:');
  for (const sl of g.created) {
    const c = model.cards.find(x => x.shortLink === sl);
    out.push(`      ${sl}  ${c.sprint ? 'S' + c.sprint : 'backlog'} ${c.status.padEnd(11)} owner ${c.owner.padEnd(7)} ${c.hours} h [${c.kind}${c.userStory ? ', ' + c.userStory : ''}]  PRs ${c.linkedPRs.map(n => '#' + n).join(',') || '-'}  ${c.name}`);
  }
  out.push('    GitHub-sourced events (also in the activity log and card histories):');
  for (const a of ghEvents) {
    const what = a.kind === 'status' ? `Status ${a.fromStatus || '(none)'} -> ${a.toStatus}` : a.kind === 'prLink' ? `linked PR #${a.pr}` : a.kind === 'closed' ? `closed${a.pr ? ' by PR #' + a.pr : ''}` : a.kind;
    out.push(`      ${a.ts}  [GitHub] ${String(a.actor).padEnd(13)} #${a.issue} ${what}  (${a.cardName})`);
  }
}
out.push(`  PRs: ${model.prs.length} merged; commits: ${model.commits.length} (${model.commits.filter(c => c.ai).length} by AI assistant, ${model.commits.filter(c => c.source === 'pr').length} credited via PR)`);
const linked = model.cards.filter(c => c.linkedPRs.length);
out.push(`  Links (min shared tokens ${LINK_MIN_SHARED} or Jaccard >= ${LINK_MIN_JACCARD}${model.links.overrides ? ', links.json overrides applied' : ''}): ${linked.length} cards matched, ${model.links.unmatchedCards.length} unmatched; ${model.prs.length - model.links.unmatchedPRs.length} PRs matched, ${model.links.unmatchedPRs.length} unmatched`);
out.push('    Unmatched cards:');
for (const sl of model.links.unmatchedCards) { const c = model.cards.find(x => x.shortLink === sl); out.push(`      ${sl}  ${c.sprint ? 'S' + c.sprint : 'BL'} ${c.owner.padEnd(7)} ${c.status.padEnd(8)} ${c.name}`); }
out.push('    Unmatched PRs:');
for (const n of model.links.unmatchedPRs) { const p = model.prs.find(x => x.number === n); out.push(`      #${String(n).padEnd(3)} ${String(p.creditedTo).padEnd(7)} ${p.title}`); }
const dwm = model.cards.filter(c => c.flags.includes('doneWithoutMove'));
out.push(`  Done without recorded move: ${dwm.length ? '' : 'none'}`);
for (const c of dwm) out.push(`      ${c.shortLink}  ${c.name}  (doneAt from ${c.doneAtSource || 'nothing'})`);
const noEst = model.cards.filter(c => c.flags.includes('noEstimate'));
if (noEst.length) out.push(`  Cards without estimate (counted as 0 h): ${noEst.map(c => c.shortLink + ' "' + c.name + '"').join(', ')}`);
out.push(`  Snapshot time: ${model.snapshotTime}`);
out.push(`  Wrote dist/${OUT_NAME} (${(Buffer.byteLength(html) / 1024).toFixed(1)} KiB)${FIXTURE ? '; data/links.suggested.json left unchanged' : ' and data/links.suggested.json'}`);
console.log(out.join('\n'));

if (failures.length) {
  console.error('\nSELF-CHECK FAILED:\n  - ' + failures.join('\n  - '));
  process.exit(1);
}
console.log(`  Self-checks: all passed (boards ${model.boards.map(b => b.name + (BOARD_CHECKS[b.name] ? '' : ' (generic only)')).join(', ')})`);
