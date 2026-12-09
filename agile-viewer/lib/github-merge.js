'use strict';
// Merges data/github-project.json (written by sync-github.js) into the Trello-based model built by normalize.js.
// Pure functions, no I/O. See README.md for the rules; in short:
//  - An issue whose body has the marker line `trello:<shortLink>` updates that card: status, owner, hours, sprint and
//    doneAt come from GitHub; its GitHub events are appended to the card history and the activity log (source "GitHub").
//  - An issue without a known marker becomes a new card (sprint from the Sprint field / iteration, else backlog).
//  - Imported history is protected: a card that was already DONE in Trello keeps its Trello doneAt unless it was
//    reopened (or moved out of Done) in GitHub, because the import itself closes issues and sets Status on the import day.

const STATUS = { backlog: 'descoped', todo: 'TODO', 'in progress': 'IN PROGRESS', done: 'DONE' };
const MARKER_RE = /(?:^|\n)[ \t]*trello:([A-Za-z0-9]{6,})[ \t]*(?:\r?\n|$)/;

function statusOf(name) { return name ? STATUS[String(name).trim().toLowerCase()] || null : null; }
function byTs(a, b) { return a.ts < b.ts ? -1 : a.ts > b.ts ? 1 : (a.id < b.id ? -1 : a.id > b.id ? 1 : 0); }
function trelloMarker(body) { const m = MARKER_RE.exec(body || ''); return m ? m[1] : null; }

/** Union of the PRs in data/github-prs.json and the `prs` of github-project.json (the project file wins per number). */
function mergePRs(prsRaw, project) {
  const by = new Map();
  (prsRaw || []).forEach(p => by.set(p.number, p));
  if (project && Array.isArray(project.prs)) project.prs.forEach(p => { if (p && p.mergedAt) by.set(p.number, p); });
  return [...by.values()];
}

function mergeProject(project, ctx) {
  const { cards, activity, sprints, person, parseHours, parseUserStory, stripEstimate, hoursBetween, TEAM, TEAM_OWNER } = ctx;
  const bySl = {}; cards.forEach(c => { bySl[c.shortLink] = c; });
  const owners = TEAM.concat([TEAM_OWNER]);
  const out = {
    url: project.project && project.project.url || null,
    title: project.project && project.project.title || null,
    number: project.project && project.project.number || null,
    fetchedAt: project.fetchedAt || null,
    matched: [], created: [], skipped: [], events: 0,
  };
  let seq = 0;
  const actorOf = login => (login ? person(login) || login : 'GitHub');

  function sprintFor(value) {
    if (!value) return null;
    const v = String(value).trim().toLowerCase();
    return sprints.find(s => s.name.toLowerCase() === v) || sprints.find(s => String(s.id) === v.replace(/^sprint\s*/, '')) || null;
  }
  function ownerFor(it) {
    for (const login of it.assignees || []) { const p = person(login); if (p) return p; }
    const f = (it.fields || {}).Owner;
    const hit = f && owners.find(o => o.toLowerCase() === String(f).trim().toLowerCase());
    if (hit) return hit;
    if (f && /^team$/i.test(String(f).trim())) return TEAM_OWNER;
    return null;
  }

  const touched = [];
  for (const it of project.items || []) {
    if (it.contentType && it.contentType !== 'Issue') { out.skipped.push({ type: it.contentType, number: it.number || null, title: it.title }); continue; }
    const f = it.fields || {};
    const marker = trelloMarker(it.body);
    let card = marker ? bySl[marker] : null;
    const sp = sprintFor(f.Sprint);
    const closedDone = it.state === 'CLOSED' && it.stateReason !== 'NOT_PLANNED';
    const ghStatus = closedDone ? 'DONE' : statusOf(f.Status) || (it.state === 'CLOSED' ? 'descoped' : null);
    const estimate = typeof f.Estimate === 'number' ? f.Estimate : (f.Estimate != null && f.Estimate !== '' && !isNaN(+f.Estimate) ? +f.Estimate : null);
    const owner = ownerFor(it);
    const labels = it.labels || [];
    const evIn = (it.events || []).slice().sort((a, b) => (a.ts < b.ts ? -1 : a.ts > b.ts ? 1 : 0));
    const prRefs = [...new Set(evIn.map(e => (e.type === 'connected' || (e.type === 'crossReferenced' && e.willClose) || e.type === 'closed') ? e.pr : null).filter(Boolean))];
    const issue = { number: it.number, url: it.url, state: it.state, repo: it.repo || null, prRefs };

    const isNew = !card;
    let trelloStatus = null, trelloDoneAt = null;
    if (isNew) {
      const hours = estimate != null ? estimate : parseHours(it.title);
      const sl = 'gh-' + it.number;
      card = {
        id: sl, shortLink: sl, url: it.url, sprint: sp ? sp.id : null, board: 'GitHub',
        title: it.title, name: stripEstimate(it.title), desc: String(it.body || '').replace(MARKER_RE, '\n').trim(),
        owner: owner || TEAM_OWNER, column: null, status: ghStatus || 'TODO',
        kind: labels.some(l => /^bug$/i.test(l)) ? 'bug' : 'task', source: 'GitHub', origin: 'GitHub', issue,
        hours: hours == null ? 0 : hours, estimated: hours != null,
        userStory: (f['User story'] && String(f['User story']).toUpperCase()) || (labels.find(l => /^US-\d+$/i.test(l)) || '').toUpperCase() || parseUserStory(it.body) || null,
        labelColour: null, createdAt: it.createdAt, startedAt: null, doneAt: null, doneAtSource: null,
        cycleTime: null, leadTime: null, moves: 0, reassignments: 0, movedBy: [], flags: hours == null ? ['noEstimate'] : [],
        history: [], linkedPRs: [],
      };
      if (marker) card.flags.push('unknownTrelloMarker');
      cards.push(card); bySl[sl] = card;
      out.created.push(sl);
    } else {
      trelloStatus = card.status; trelloDoneAt = card.doneAt;
      if (ghStatus) card.status = ghStatus;
      if (owner) card.owner = owner;
      if (estimate != null) { card.hours = estimate; card.estimated = true; card.flags = card.flags.filter(x => x !== 'noEstimate'); }
      if (sp) card.sprint = sp.id;
      if (f['User story'] && !card.userStory) card.userStory = String(f['User story']).toUpperCase();
      card.source = 'GitHub'; card.issue = issue;
      out.matched.push({ shortLink: card.shortLink, from: trelloStatus, to: card.status });
    }

    // events -> activity
    const evs = [];
    const mk = (e, extra) => Object.assign({
      id: 'gh-' + (++seq), ts: e.ts, sprint: card.sprint, board: 'GitHub', actor: actorOf(e.actor), type: e.type, source: 'GitHub',
      card: card.id, cardName: card.name, shortLink: card.shortLink, issue: it.number,
    }, extra);
    if (isNew && it.createdAt) evs.push(mk({ ts: it.createdAt, actor: it.author || null, type: 'issueCreate' }, { kind: 'issueCreate', toStatus: null }));
    for (const e of evIn) {
      if (!e.ts) continue;
      if (e.type === 'status') evs.push(mk(e, { kind: 'status', fromStatus: e.from || null, toStatus: e.to || null }));
      else if (e.type === 'closed') evs.push(mk(e, { kind: 'closed', reason: e.stateReason || null, pr: e.pr || null }));
      else if (e.type === 'reopened') evs.push(mk(e, { kind: 'reopened' }));
      else if (e.type === 'connected' || e.type === 'crossReferenced') { if (e.pr) evs.push(mk(e, { kind: 'prLink', pr: e.pr, willClose: e.type === 'connected' || !!e.willClose })); }
    }
    evs.forEach(e => activity.push(e));
    out.events += evs.length;
    card.history = card.history.concat(evs.map(e => e.id));

    // dates and measures
    const statusEvs = evs.filter(e => e.kind === 'status');
    const reopened = evs.some(e => e.kind === 'reopened') || statusEvs.some(e => statusOf(e.fromStatus) === 'DONE');
    if (card.status === 'DONE') {
      if (!isNew && trelloStatus === 'DONE' && trelloDoneAt && !reopened) { /* keep the Trello done time (the import closes issues later) */ }
      else {
        const lastDone = statusEvs.filter(e => statusOf(e.toStatus) === 'DONE').pop();
        if (lastDone) { card.doneAt = lastDone.ts; card.doneAtSource = 'github-status'; }
        else if (it.closedAt) { card.doneAt = it.closedAt; card.doneAtSource = 'github-closed'; }
        if (card.doneAt) card.flags = card.flags.filter(x => x !== 'doneWithoutMove');
      }
    } else { card.doneAt = null; card.doneAtSource = null; card.flags = card.flags.filter(x => x !== 'doneWithoutMove'); }
    if (!card.startedAt) { const st = statusEvs.find(e => statusOf(e.toStatus) === 'IN PROGRESS'); if (st) card.startedAt = st.ts; }
    card.moves += statusEvs.length;
    statusEvs.forEach(e => { if (e.actor && !card.movedBy.includes(e.actor)) card.movedBy.push(e.actor); });
    card.cycleTime = card.status === 'DONE' && card.startedAt && card.doneAt && card.doneAt >= card.startedAt ? hoursBetween(card.startedAt, card.doneAt) : null;
    card.leadTime = card.status === 'DONE' && card.doneAt ? hoursBetween(card.createdAt, card.doneAt) : null;
    touched.push(card);
  }

  activity.sort(byTs);
  const tsOf = {}; activity.forEach(a => { tsOf[a.id] = a.ts; });
  touched.forEach(c => { c.history.sort((a, b) => byTs({ id: a, ts: tsOf[a] }, { id: b, ts: tsOf[b] })); });
  return out;
}

module.exports = { mergeProject, mergePRs, trelloMarker, statusOf, MARKER_RE };
