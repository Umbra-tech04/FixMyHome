'use strict';
// Shared normalization for the FixMyHome agile viewer (build.js) and the GitHub migration (migrate-to-github.js).
// Pure Node, no dependencies. Reads ./data/* and returns one normalized model.

const fs = require('fs');
const path = require('path');
const { mergeProject, mergePRs } = require('./github-merge');

const TEAM = ['Filip', 'Sasa', 'Kriszti', 'Norbi', 'Adrian'];
// Owner of cards in an unowned backlog list (e.g. "TO FIX FROM S2") and of unassigned GitHub issues. EN: "Team".
const TEAM_OWNER = 'Csapat';
const TZ = 'Europe/Belgrade';

// Trello member display name -> team name
const TRELLO_MEMBERS = {
  'Adri': 'Adrian', 'adri22': 'Adrian',
  'Filip Kovac': 'Filip',
  'Krisztián Fazekas': 'Kriszti',
  'Norbert Fehér': 'Norbi',
  'Saša Hadžikadić': 'Sasa',
};
// GitHub account -> team name (lead correction: filipkovac24 = Filip)
const GITHUB_ACCOUNTS = {
  'Umbra-tech04': 'Kriszti',
  'kolityadrian': 'Adrian',
  'Sasa6767': 'Sasa',
  'nobex-hub': 'Norbi',
  'filipkovac24': 'Filip',
};
// Team name -> GitHub account (issue assignee)
const TEAM_GITHUB = { Kriszti: 'Umbra-tech04', Adrian: 'kolityadrian', Sasa: 'Sasa6767', Norbi: 'nobex-hub', Filip: 'filipkovac24' };
// Git author name -> team name. 'Codex' is an AI assistant: credited to nobody.
const GIT_AUTHORS = Object.assign({}, GITHUB_ACCOUNTS, { 'Fehér Norbert': 'Norbi', 'sasa': 'Sasa' });
const AI_AUTHORS = new Set(['Codex']);

// Card <-> PR keyword heuristic: a PR links to a card when they share at least
// LINK_MIN_SHARED significant title tokens, or the Jaccard index of their token sets is >= LINK_MIN_JACCARD.
const LINK_MIN_SHARED = 2;
const LINK_MIN_JACCARD = 0.25;
// Tokens are compared by their first LINK_STEM_LEN characters (crude stemming for Hungarian suffixes,
// e.g. "adatlapjan" ~ "adatlapon"). Tokens shorter than LINK_MIN_TOKEN_LEN are ignored.
// Two extra guards on the keyword rule only (rule a, same user story + owner, has neither):
//  - the PR must be merged inside the card's sprint window, and
//  - if any keyword-matched PR is credited to the card's owner, only those PRs are kept.
const LINK_STEM_LEN = 7;
const LINK_MIN_TOKEN_LEN = 3;

const STOPWORDS = new Set((
  // Hungarian (accent-stripped)
  'a az es is vagy de hogy nem meg egy el ki be fel le mi ez azt ami amit csak minden utan elott mint mar meg van lesz ' +
  'nak nek ra re ban ben bol rol tol hoz sal sel val vel mielott amikor ha akkor itt ott sajat ' +
  'oldal oldalon oldala sprint sprintes kartya kartyai kartyak resz kor uj helyett ' +
  // English
  'the and or of to for in on at by with from into feat fix chore docs refactor test wip merge main ' +
  // team names never count as content
  'filip sasa kriszti norbi adrian ' +
  // estimate suffix
  'ora'
).split(/\s+/).filter(Boolean));

// ---------- small helpers ----------
function readJson(file) {
  return JSON.parse(fs.readFileSync(file, 'utf8').replace(/^\uFEFF/, ''));
}
function stripAccents(s) {
  return String(s || '').normalize('NFD').replace(/\p{M}/gu, '');
}
function fold(s) { return stripAccents(s).toLowerCase(); }

const dayFmt = new Intl.DateTimeFormat('en-CA', { timeZone: TZ, year: 'numeric', month: '2-digit', day: '2-digit' });
/** YYYY-MM-DD of an ISO timestamp in Europe/Belgrade. */
function dayKey(iso) { return dayFmt.format(new Date(iso)); }
/** UTC offset (ms) of Europe/Belgrade at a given instant. */
function tzOffsetMs(ms) {
  const p = {};
  new Intl.DateTimeFormat('en-US', { timeZone: TZ, hourCycle: 'h23', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit' })
    .formatToParts(new Date(ms)).forEach(x => { p[x.type] = x.value; });
  const asUtc = Date.UTC(+p.year, +p.month - 1, +p.day, +p.hour, +p.minute, +p.second);
  return asUtc - Math.floor(ms / 1000) * 1000;
}
/** Epoch ms of local midnight (Europe/Belgrade) at the start of YYYY-MM-DD. */
function localMidnight(day) {
  const guess = Date.parse(day + 'T00:00:00Z');
  return guess - tzOffsetMs(guess - 3600e3);
}
function addDays(day, n) {
  const d = new Date(day + 'T12:00:00Z'); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10);
}
function hoursBetween(a, b) {
  if (!a || !b) return null;
  return Math.round((Date.parse(b) - Date.parse(a)) / 36e3) / 100;
}

const CAPACITY_RE = /^📊\s*Terhelés:/u;
const ESTIMATE_RE = /\s*\((\d+(?:[.,]\d+)?)\s*óra\)\s*$/i;
function parseHours(title) {
  const m = ESTIMATE_RE.exec(title || '');
  return m ? parseFloat(m[1].replace(',', '.')) : null;
}
function stripEstimate(title) { return String(title || '').replace(ESTIMATE_RE, '').trim(); }
function parseUserStory(text) {
  const m = /User story:\*\*\s*(US-\d+)/i.exec(text || '');
  return m ? m[1].toUpperCase() : null;
}
/** Find team names as whole words, ignoring case and accents. Returns names in order of first appearance. */
function findTeamNames(text) {
  const t = fold(text);
  const hits = [];
  for (const name of TEAM) {
    const re = new RegExp('(^|[^\\p{L}\\p{N}])' + name.toLowerCase() + '(?![\\p{L}\\p{N}])', 'u');
    const m = re.exec(t);
    if (m) hits.push({ name, at: m.index + m[1].length });
  }
  return hits.sort((a, b) => a.at - b.at).map(h => h.name);
}

/**
 * Resolve a list name to { person, column, backlog } (column: TODO | IN PROGRESS | DONE | null).
 *  - "<Name> TODO|IN PROGRESS|DONE" -> that person and column; a bare "<Name>" (old closed list) -> person, no column.
 *  - Separators (no letters at all, e.g. "━━━━") -> { person: null }.
 *  - Any other list (has letters but no team name, e.g. "TO FIX FROM S2") is an unowned backlog list:
 *    owner TEAM_OWNER ("Csapat"), column from a TODO / IN PROGRESS / DONE word in the name, else TODO.
 */
function parseListName(name) {
  const n = String(name || '');
  if (!/\p{L}/u.test(n)) return { person: null, column: null, backlog: false };
  const f = fold(n);
  const col = /\bin progress\b/.test(f) ? 'IN PROGRESS' : /\bdone\b/.test(f) ? 'DONE' : /\btodo\b/.test(f) ? 'TODO' : null;
  const hit = findTeamNames(n)[0];
  if (hit) return { person: hit, column: col, backlog: false };
  return { person: TEAM_OWNER, column: col || 'TODO', backlog: true };
}
function memberName(mc) {
  if (!mc) return null;
  return TRELLO_MEMBERS[mc.fullName] || TRELLO_MEMBERS[mc.username] || mc.fullName || mc.username || null;
}

function tokens(title) {
  const t = fold(stripEstimate(title)).replace(/us-\d+/g, ' ');
  const out = new Set();
  for (const w of t.split(/[^a-z0-9]+/)) {
    if (w.length < LINK_MIN_TOKEN_LEN || STOPWORDS.has(w) || /^\d+$/.test(w)) continue;
    out.add(w.slice(0, LINK_STEM_LEN));
  }
  return out;
}

// ---------- main ----------
/**
 * @param dataDir   ./data
 * @param opts.projectFile  path of a github-project.json to merge (default <dataDir>/github-project.json when it exists;
 *                          pass false to skip the merge)
 * @param opts.today        YYYY-MM-DD "today" in Europe/Belgrade (default: the real date; env FMH_TODAY overrides)
 */
function normalize(dataDir, opts) {
  opts = opts || {};
  const D = f => path.join(dataDir, f);
  const sprints = readJson(D('sprints.json'));
  const today = opts.today || process.env.FMH_TODAY || dayKey(new Date().toISOString());
  // One Trello export per sprint: data/trello-sprint<id>.json, whose board name must match sprints.json.
  const boards = sprints.map(s => {
    const file = `trello-sprint${s.id}.json`;
    if (!fs.existsSync(D(file))) throw new Error(`No Trello export for ${s.name}: expected data/${file} (board "${s.board}")`);
    const raw = readJson(D(file));
    if (s.board && raw.name !== s.board) throw new Error(`data/${file} is board "${raw.name}", but sprints.json says "${s.board}"`);
    return { sprint: s, raw, file };
  });

  // List id -> resolved info, across both boards (history can reference either board)
  const lists = {};
  for (const b of boards) for (const l of b.raw.lists) {
    lists[l.id] = Object.assign({ name: l.name, closed: !!l.closed, board: b.raw.name }, parseListName(l.name));
  }
  function resolveList(ref) {
    if (!ref) return null;
    const cur = lists[ref.id];
    let info = cur && cur.person ? cur : null;
    if (!info) { const p = parseListName(ref.name); info = Object.assign({ name: ref.name }, p); }
    return { name: info.name || ref.name, person: info.person || null, column: info.column || null, backlog: !!info.backlog };
  }
  const labelColour = {};
  for (const b of boards) for (const l of b.raw.labels) labelColour[l.id] = l.color;

  // ---- actions: normalized activity log ----
  const boardSprint = {};
  for (const b of boards) boardSprint[b.raw.id] = b.sprint.id;
  const activity = [];
  for (const b of boards) {
    for (const a of b.raw.actions) {
      const d = a.data || {};
      const ev = {
        id: a.id, ts: a.date, sprint: b.sprint.id, board: b.raw.name,
        actor: memberName(a.memberCreator), type: a.type, kind: 'other', source: 'Trello',
      };
      if (d.card) { ev.card = d.card.id; ev.cardName = d.card.name; ev.shortLink = d.card.shortLink; }
      const old = d.old || {};
      switch (a.type) {
        case 'createCard': ev.kind = 'create'; ev.to = resolveList(d.list); break;
        case 'updateCard':
          if (d.listAfter) { ev.kind = 'move'; ev.from = resolveList(d.listBefore); ev.to = resolveList(d.listAfter); }
          else if ('name' in old) { ev.kind = 'rename'; ev.oldName = old.name; ev.newName = d.card.name; }
          else if ('desc' in old) { ev.kind = 'desc'; }
          else if ('pos' in old) { ev.kind = 'reorder'; ev.list = resolveList(d.list); }
          else if ('idLabels' in old) { ev.kind = 'labels'; ev.labels = (d.card.idLabels || []).map(id => labelColour[id] || '?'); }
          else if ('dueComplete' in old) { ev.kind = d.card.dueComplete ? 'complete' : 'uncomplete'; }
          else if ('closed' in old) { ev.kind = d.card.closed ? 'archive' : 'unarchive'; }
          if (d.list && !ev.list) ev.list = resolveList(d.list);
          break;
        case 'moveCardToBoard': ev.kind = 'boardIn'; ev.to = resolveList(d.list); ev.otherBoard = boardOf(d.boardSource && d.boardSource.id); break;
        case 'moveCardFromBoard': ev.kind = 'boardOut'; ev.from = resolveList(d.list); ev.otherBoard = boardOf(d.boardTarget && d.boardTarget.id); break;
        case 'createList': ev.kind = 'listCreate'; ev.listName = d.list && d.list.name; break;
        case 'updateList': ev.kind = 'listUpdate'; ev.listName = d.list && d.list.name;
          if ('name' in old) ev.oldName = old.name; if ('closed' in old) ev.closed = !!d.list.closed; break;
        case 'createBoard': ev.kind = 'boardCreate'; break;
        case 'updateBoard': ev.kind = 'boardUpdate'; break;
        case 'addMemberToBoard': case 'makeAdminOfBoard': ev.kind = 'member'; break;
      }
      activity.push(ev);
    }
  }
  function boardOf(id) { const b = boards.find(x => x.raw.id === id); return b ? b.raw.name : null; }
  activity.sort((x, y) => x.ts < y.ts ? -1 : x.ts > y.ts ? 1 : (x.id < y.id ? -1 : 1));

  // ---- cards ----
  const byCard = {};
  for (const ev of activity) if (ev.card) (byCard[ev.card] = byCard[ev.card] || []).push(ev);

  const cards = [];
  const capacity = {};
  for (const b of boards) {
    for (const c of b.raw.cards) {
      const listInfo = resolveList({ id: c.idList, name: (lists[c.idList] || {}).name });
      if (CAPACITY_RE.test(c.name)) {
        const per = {};
        const re = /(Filip|Sasa|Kriszti|Norbi|Adrian)\s+(\d+(?:[.,]\d+)?)\s*ó(?!\p{L})/gu;
        let m; while ((m = re.exec(c.name))) per[m[1]] = parseFloat(m[2].replace(',', '.'));
        const tot = /össz\.\s*(\d+(?:[.,]\d+)?)\s*ó/u.exec(c.name);
        capacity[b.sprint.id] = {
          title: c.name, desc: c.desc, shortLink: c.shortLink, url: c.shortUrl || c.url,
          total: tot ? parseFloat(tot[1].replace(',', '.')) : Object.values(per).reduce((s, x) => s + x, 0),
          perPerson: per,
        };
        continue;
      }
      const hist = byCard[c.id] || [];
      const created = hist.find(e => e.kind === 'create');
      const createdAt = created ? created.ts : new Date(parseInt(c.id.slice(0, 8), 16) * 1000).toISOString();
      const entries = hist.filter(e => (e.kind === 'move' || e.kind === 'create' || e.kind === 'boardIn') && e.to);
      const startedEv = entries.find(e => e.to.column === 'IN PROGRESS');
      const doneEntries = entries.filter(e => e.to.column === 'DONE');
      const moves = hist.filter(e => e.kind === 'move');
      const reassignments = moves.filter(e => e.from && e.to && e.from.person && e.to.person && e.from.person !== e.to.person).length;
      const firstComplete = hist.find(e => e.kind === 'complete');

      let status;
      if (c.closed) status = 'descoped';
      else status = listInfo.column || 'TODO';

      const flags = [];
      let doneAt = null, doneAtSource = null;
      if (status === 'DONE') {
        if (doneEntries.length) { doneAt = doneEntries[doneEntries.length - 1].ts; doneAtSource = doneEntries[doneEntries.length - 1].kind; }
        else {
          flags.push('doneWithoutMove');
          if (firstComplete) { doneAt = firstComplete.ts; doneAtSource = 'dueComplete'; }
        }
      }
      const startedAt = startedEv ? startedEv.ts : null;
      const hours = parseHours(c.name);
      if (hours == null) flags.push('noEstimate');
      cards.push({
        id: c.id, shortLink: c.shortLink, url: c.shortUrl || ('https://trello.com/c/' + c.shortLink),
        sprint: b.sprint.id, board: b.raw.name,
        title: c.name, name: stripEstimate(c.name), desc: c.desc,
        owner: listInfo.person, column: listInfo.column, status,
        kind: listInfo.backlog ? 'bug' : 'task', source: 'Trello', origin: 'Trello', issue: null,
        hours: hours == null ? 0 : hours, estimated: hours != null,
        userStory: parseUserStory(c.desc),
        labelColour: (c.idLabels || []).map(id => labelColour[id]).filter(Boolean)[0] || null,
        createdAt, startedAt, doneAt, doneAtSource,
        cycleTime: status === 'DONE' && startedAt && doneAt && doneAt >= startedAt ? hoursBetween(startedAt, doneAt) : null,
        leadTime: status === 'DONE' && doneAt ? hoursBetween(createdAt, doneAt) : null,
        moves: moves.length, reassignments,
        movedBy: [...new Set(moves.map(e => e.actor).filter(Boolean))],
        flags,
        history: hist.map(e => e.id),
        linkedPRs: [],
      });
    }
  }

  // ---- live GitHub Project (optional) ----
  const projectFile = opts.projectFile === false ? null : (opts.projectFile || D('github-project.json'));
  const project = projectFile && fs.existsSync(projectFile) ? readJson(projectFile) : null;
  let github = null;
  if (project) {
    github = mergeProject(project, {
      cards, activity, sprints,
      person: login => GITHUB_ACCOUNTS[login] || null,
      parseHours, parseUserStory, stripEstimate, hoursBetween, TEAM, TEAM_OWNER,
    });
    github.file = path.relative(dataDir, projectFile).replace(/\\/g, '/');
  }

  // ---- PRs ----
  const prsRaw = mergePRs(readJson(D('github-prs.json')), project);
  // Optional hand-edited data/credits.json: { "<prNumber>": "Name" | ["Name", ...] } overrides the name heuristic.
  const creditOverrides = fs.existsSync(D('credits.json')) ? readJson(D('credits.json')) : null;
  const prs = prsRaw.map(p => {
    const titleNames = findTeamNames(p.title);
    const bodyNames = findTeamNames(p.body);
    const login = p.author && p.author.login;
    let creditedTo, creditSource, creditedAll;
    if (titleNames.length) { creditedTo = titleNames[0]; creditedAll = titleNames; creditSource = 'title'; }
    else if (bodyNames.length) { creditedTo = bodyNames[0]; creditedAll = [bodyNames[0]]; creditSource = 'body'; }
    else { creditedTo = GITHUB_ACCOUNTS[login] || null; creditedAll = creditedTo ? [creditedTo] : []; creditSource = 'account'; }
    const ov = creditOverrides && creditOverrides[String(p.number)];
    if (ov) { creditedAll = Array.isArray(ov) ? ov : [ov]; creditedTo = creditedAll[0]; creditSource = 'manual'; }
    const us = [...new Set(((p.title + ' ' + (p.body || '')).match(/US-\d+/gi) || []).map(x => x.toUpperCase()))];
    return {
      number: p.number, title: p.title, url: p.url, body: p.body || '',
      openedBy: login, mergedBy: p.mergedBy && p.mergedBy.login,
      creditedTo, creditedAll, creditSource,
      createdAt: p.createdAt, mergedAt: p.mergedAt, branch: p.headRefName,
      additions: p.additions, deletions: p.deletions, changedFiles: p.changedFiles,
      reviews: (p.reviews || []).length, userStories: us, linkedCards: [],
      closes: ((p.closingIssuesReferences && (p.closingIssuesReferences.nodes || p.closingIssuesReferences)) || []).map(x => x.number).filter(Boolean),
    };
  }).sort((a, b) => a.number - b.number);
  const prByNum = {}; prs.forEach(p => { prByNum[p.number] = p; });

  // ---- linking ----
  const suggested = {};
  const linkReason = {};
  const prTok = {}; prs.forEach(p => { prTok[p.number] = tokens(p.title); });
  for (const c of cards) {
    let hits = prs.filter(p => c.userStory && p.userStories.includes(c.userStory) && p.creditedAll.includes(c.owner)).map(p => p.number);
    let reason = 'us+owner';
    if (!hits.length) {
      reason = 'keywords';
      const ct = tokens(c.title);
      const sp = sprints.find(x => x.id === c.sprint);
      if (!sp) continue; // backlog card from GitHub: no sprint window, no keyword rule
      const w0 = localMidnight(sp.start), w1 = localMidnight(addDays(sp.end, 1));
      hits = prs.filter(p => {
        const mt = Date.parse(p.mergedAt);
        if (!(mt >= w0 && mt < w1)) return false;
        const pt = prTok[p.number];
        let shared = 0; ct.forEach(t => { if (pt.has(t)) shared++; });
        const union = ct.size + pt.size - shared;
        return shared >= LINK_MIN_SHARED || (shared > 0 && union > 0 && shared / union >= LINK_MIN_JACCARD);
      }).map(p => p.number);
      const own = hits.filter(n => prByNum[n].creditedAll.includes(c.owner));
      if (own.length) hits = own;
    }
    if (hits.length) { suggested[c.shortLink] = hits.sort((a, b) => a - b); linkReason[c.shortLink] = reason; }
  }
  let overrides = null;
  if (fs.existsSync(D('links.json'))) overrides = readJson(D('links.json'));
  for (const c of cards) {
    let nums = suggested[c.shortLink] || [];
    c.linkSource = nums.length ? linkReason[c.shortLink] : null;
    if (overrides && Object.prototype.hasOwnProperty.call(overrides, c.shortLink)) { nums = (overrides[c.shortLink] || []).filter(n => prByNum[n]); c.linkSource = 'manual'; }
    // GitHub: a merged PR that closes (or is connected to) the card's issue links to it automatically.
    if (c.issue) {
      const gh = prs.filter(p => p.closes.includes(c.issue.number)).map(p => p.number)
        .concat((c.issue.prRefs || []).filter(n => prByNum[n]));
      const add = [...new Set(gh)].filter(n => !nums.includes(n));
      if (add.length) { nums = nums.concat(add).sort((a, b) => a - b); c.linkSource = c.linkSource ? c.linkSource + '+github' : 'github'; }
    }
    // An issue closed by hand after its PR was merged: the work was done at the merge, not on the day of the clean-up.
    if (c.linkSource && c.linkSource.startsWith('manual') && nums.length && c.doneAt && /^github-/.test(c.doneAtSource || '')) {
      const merged = nums.map(n => prByNum[n].mergedAt).sort().pop();
      if (merged < c.doneAt) {
        c.doneAt = merged; c.doneAtSource = 'pr-merged';
        c.cycleTime = c.startedAt && merged >= c.startedAt ? hoursBetween(c.startedAt, merged) : null;
        c.leadTime = hoursBetween(c.createdAt, merged);
      }
    }
    c.linkedPRs = nums;
    nums.forEach(n => prByNum[n].linkedCards.push(c.shortLink));
  }

  // ---- commits ----
  const tsv = fs.readFileSync(D('git-log.tsv'), 'utf8').replace(/^\uFEFF/, '');
  const commits = tsv.split(/\r?\n/).filter(Boolean).map(line => {
    const [hash, author, date, subject] = line.split('\x1f');
    const ai = AI_AUTHORS.has(author);
    let person = ai ? null : (GIT_AUTHORS[author] || null);
    let pr = null, source = ai ? 'ai' : 'author';
    const m = /\(#(\d+)\)(?:\s+#\d+)*\s*$/.exec(subject) || /^Merge pull request #(\d+)\b/.exec(subject);
    if (m && prByNum[+m[1]]) { pr = +m[1]; person = prByNum[pr].creditedTo; source = 'pr'; }
    return { hash: hash.slice(0, 9), author, ai, person, source, ts: new Date(date).toISOString(), subject, pr };
  });

  // ---- sprints ----
  const sprintOut = sprints.map(s => {
    const startMs = localMidnight(s.start);
    const endMs = localMidnight(addDays(s.end, 1));
    const sc = cards.filter(c => c.sprint === s.id);
    const committed = sc.filter(c => c.status !== 'descoped');
    const done = committed.filter(c => c.status === 'DONE');
    const sum = arr => Math.round(arr.reduce((t, c) => t + c.hours, 0) * 100) / 100;
    const committedHours = sum(committed);
    const days = [];
    for (let d = s.start; d <= s.end; d = addDays(d, 1)) days.push(d);
    // The actual line runs to today or the sprint end, whichever is earlier; the ideal line covers the full sprint.
    const state = today > s.end ? 'done' : today >= s.start ? 'active' : 'future';
    const lastActual = state === 'done' ? s.end : today;
    const burndown = days.map((d, i) => {
      const eod = localMidnight(addDays(d, 1));
      const doneBy = committed.filter(c => c.status === 'DONE' && c.doneAt && Date.parse(c.doneAt) < eod);
      return {
        day: d,
        remaining: d <= lastActual ? Math.round((committedHours - sum(doneBy)) * 100) / 100 : null,
        ideal: Math.round(committedHours * (1 - (i + 1) / days.length) * 100) / 100,
      };
    });
    const perPerson = {};
    const owners = TEAM.concat(committed.some(c => c.owner === TEAM_OWNER) ? [TEAM_OWNER] : []);
    for (const t of owners) {
      const mine = committed.filter(c => c.owner === t);
      const md = mine.filter(c => c.status === 'DONE');
      perPerson[t] = { committedHours: sum(mine), doneHours: sum(md), doneCards: md.length, cards: mine.length };
    }
    const counts = { TODO: 0, 'IN PROGRESS': 0, DONE: 0, descoped: 0 };
    sc.forEach(c => { counts[c.status]++; });
    const cap = capacity[s.id] || null;
    return {
      id: s.id, name: s.name, start: s.start, end: s.end, board: s.board, provisional: !!s.provisional, state,
      startTs: new Date(startMs).toISOString(), endTs: new Date(endMs).toISOString(),
      plannedHours: cap ? cap.total : null, plannedPerPerson: cap ? cap.perPerson : {},
      capacityCard: cap,
      committedHours, doneHours: sum(done),
      cards: sc.length, committedCards: committed.length, doneCards: done.length, counts,
      burndown, perPerson,
      prsMerged: prs.filter(p => { const t = Date.parse(p.mergedAt); return t >= startMs && t < endMs; }).map(p => p.number),
    };
  });

  const allTs = activity.map(a => a.ts).concat(prs.map(p => p.mergedAt), prs.map(p => p.createdAt), project && project.fetchedAt ? [project.fetchedAt] : []).filter(Boolean).sort();
  const snapshotTime = allTs[allTs.length - 1];

  const unmatchedCards = cards.filter(c => !c.linkedPRs.length).map(c => c.shortLink);
  const unmatchedPRs = prs.filter(p => !p.linkedCards.length).map(p => p.number);

  return {
    project: 'FixMyHome', team: TEAM, teamOwner: TEAM_OWNER, timezone: TZ, snapshotTime, today,
    owners: TEAM.concat(cards.some(c => c.owner === TEAM_OWNER) ? [TEAM_OWNER] : []),
    github,
    sprints: sprintOut, cards, prs, commits, activity,
    boards: boards.map(b => ({ name: b.raw.name, url: b.raw.shortUrl || b.raw.url, sprint: b.sprint.id, file: b.file, actions: b.raw.actions.length, rawCards: b.raw.cards.length, archived: b.raw.cards.filter(c => c.closed).length,
      capacityCards: b.raw.cards.filter(c => CAPACITY_RE.test(c.name)).length,
      descoped: b.raw.cards.filter(c => c.closed && !CAPACITY_RE.test(c.name)).length,
      backlogCards: b.raw.cards.filter(c => !c.closed && (lists[c.idList] || {}).backlog).length })),
    links: { suggested, overrides, unmatchedCards, unmatchedPRs },
    constants: { LINK_MIN_SHARED, LINK_MIN_JACCARD, LINK_STEM_LEN, LINK_MIN_TOKEN_LEN },
  };
}

module.exports = {
  normalize, TEAM, TEAM_OWNER, TEAM_GITHUB, parseListName, GITHUB_ACCOUNTS, GIT_AUTHORS, TRELLO_MEMBERS, TZ,
  stripEstimate, parseHours, dayKey, findTeamNames, tokens,
  LINK_MIN_SHARED, LINK_MIN_JACCARD,
};
