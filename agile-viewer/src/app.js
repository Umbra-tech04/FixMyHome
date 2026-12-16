(function () {
'use strict';
var DATA = JSON.parse(document.getElementById('data').textContent);
var TZ = DATA.timezone;
var TEAM = DATA.team;
var SVGNS = 'http://www.w3.org/2000/svg';
var VIEWS = ['board', 'table', 'timeline', 'insights', 'activity', 'prs'];
var STORE_KEY = 'fmh-agile-viewer-v2';

// ---------- strings ----------
var STR = {
  hu: {
    subtitle: 'Django webalkalmazás · 5 fős csapat · Trello, git és GitHub előzmények',
    snapshot: 'Adatok állapota: {0}', planned: 'Tervezett', committed: 'Vállalt', done: 'Kész',
    cardsDone: 'Kész kártya', hoursDone: 'Kész óra', of: '{0} / {1}',
    v_board: 'Tábla', v_table: 'Táblázat', v_timeline: 'Idővonal', v_insights: 'Elemzés', v_activity: 'Tevékenység', v_prs: 'Pull requestek',
    all: 'Mind', allPeople: 'Minden ember', allUS: 'Minden user story', noUS: 'User story nélkül', search: 'Keresés a kártyák között',
    groupPerson: 'Csoportosítás ember szerint', shown: '{0} kártya látszik',
    TODO: 'Teendő', 'IN PROGRESS': 'Folyamatban', DONE: 'Kész', descoped: 'Kihagyva',
    capacity: 'Tervezett kapacitás ({0}): {1} óra', capacityNote: 'összesítő kártya, nem feladat',
    doneOn: 'Kész: {0}', cycleBadge: 'Átfutás: {0}', estBadge: 'Becslés: {0}', prBadge: 'Kapcsolt PR-ek: {0}',
    sumDone: '{0} lezárva', sumDoneSub: 'Lezárult {0}', sumActive: '{0} folyamatban', sumActiveSub: 'Még {0} nap, vége {1}', sumFuture: '{0} még nem kezdődött',
    sumCards: 'kártya kész', sumHours: 'óra kész', sumPRs: 'PR beolvasztva', sumCycle: 'medián átfutás', sumLast: 'utolsó kész kártya',
    sumLeft: 'Nem készült el: {0}', sumPerson: 'Kész órák emberenként',
    colFootDone: 'Medián átfutás {0} · utolsó {1}', colFootOpen: '{0} kártya, {1}',
    hoursShort: '{0} ó', noCards: 'Nincs kártya', linkedPRs: '{0} PR',
    sprint: 'Sprint', title: 'Cím', owner: 'Felelős', us: 'US', hours: 'Óra', status: 'Állapot', created: 'Létrehozva', started: 'Elkezdve', doneAt: 'Kész', cycle: 'Átfutás', moves: 'Mozgatás', prsCol: 'PR-ek',
    tlTitle: 'Idővonal', tlSub: 'Egy sáv kártyánként: elkezdéstől (ha nincs, létrehozástól) a készig, ember szerint csoportosítva.',
    tlStarted: 'Elkezdve → kész', tlNotStarted: 'Sosem volt folyamatban: létrehozástól', tlOpen: 'Nyitott: az adatok állapotáig', tlBand: 'Sprint időszaka', tlDescoped: 'Kihagyva: létrehozástól archiválásig',
    burnTitle: 'Burndown', velTitle: 'Sebesség', personTitle: 'Kész órák emberenként', cycleTitle: 'Átfutási idők eloszlása',
    burnFinding: '{0}: a vállalt {1} órából {2} maradt a végére; a legtöbb ({3} óra) {4} fogyott.',
    burnFindingNone: '{0}: a vállalt {1} órából {2} maradt a végére.',
    burnSub: 'Hátralévő vállalt órák minden nap végén, az ideális egyenes vonallal.',
    velFinding: '{0}: a {1} tervezett órából {2} kész; a vállalás {3} óra volt.',
    velSub: 'Tervezett (kapacitáskártya), vállalt (nem kihagyott kártyák) és kész órák sprintenként.',
    personFinding: 'A legtöbb kész óra: {0}, {1} óra a kiválasztott sprintekben.',
    personSub: 'Kész kártyák órái a Trello-lista tulajdonosa szerint, nem aki mozgatta.',
    cycleFinding: 'Medián átfutás: {0}, {1} elkezdett és kész kártyán; {2} kész kártya sosem került Folyamatban listába.',
    cycleSub: 'Elkezdéstől a készig eltelt idő, kártyaszám sávonként.',
    ideal: 'Ideális', actual: 'Tényleges', start: 'Kezdés', remaining: 'Hátra: {0} óra', idealTip: 'Ideális: {0} óra',
    cards: '{0} kártya',
    actTitle: 'Tevékenységnapló', actSub: 'Mindhárom Trello-tábla és a GitHub Project minden művelete időrendben; a címke mutatja a forrást.', allKinds: 'Minden művelet', newestFirst: 'Legújabb elöl', oldestFirst: 'Legrégebbi elöl', showMore: 'Továbbiak ({0})', events: '{0} esemény',
    k_move: 'Mozgatás', k_create: 'Létrehozás', k_rename: 'Átnevezés', k_desc: 'Leírás módosítása', k_reorder: 'Sorrend', k_labels: 'Címkék', k_complete: 'Késznek jelölés', k_uncomplete: 'Kész jelölés törlése', k_archive: 'Archiválás', k_unarchive: 'Visszaállítás', k_board: 'Áthelyezés táblák között', k_list: 'Listák', k_boardmeta: 'Tábla és tagok',
    a_move: '{actor} áthelyezte: {card}, {from} → {to}',
    a_create: '{actor} létrehozta: {card} ({to})',
    a_rename: '{actor} átnevezte: „{old}” → {card}',
    a_desc: '{actor} módosította a leírást: {card}',
    a_reorder: '{actor} átrendezte: {card} ({list})',
    a_labels: '{actor} módosította a címkéket: {card}',
    a_complete: '{actor} késznek jelölte: {card}',
    a_uncomplete: '{actor} levette a kész jelölést: {card}',
    a_archive: '{actor} archiválta: {card}',
    a_unarchive: '{actor} visszaállította: {card}',
    a_boardIn: '{actor} áthozta ide: {card}, innen: {other} ({to})',
    a_boardOut: '{actor} átvitte: {card}, ide: {other}',
    a_listCreate: '{actor} létrehozta a listát: {list}',
    a_listUpdate: '{actor} módosította a listát: {list}',
    a_boardCreate: '{actor} létrehozta a táblát: {board}',
    a_boardUpdate: '{actor} módosította a táblát: {board}',
    a_member: '{actor} tagot adott hozzá vagy adminná tett: {board}',
    a_other: '{actor}: {type}',
    prTitle: 'Pull requestek', prSub: 'Beolvasztott PR-ek. A „jóváírva” a címben vagy leírásban szereplő név; ha nincs, a fiók gazdája.',
    merged: 'beolvasztva {0}', creditedTo: 'jóváírva: {0}', openedBy: 'nyitotta: {0}', mergedBy: 'beolvasztotta: {0}', files: '{0} fájl', noLinked: 'Nincs kapcsolt kártya',
    commitsTitle: 'Commitok ({0})', hash: 'Hash', date: 'Dátum', author: 'Szerző', credited: 'Jóváírva', subject: 'Üzenet', ai: 'AI asszisztens (senkinek sincs jóváírva)',
    close: 'Bezárás', description: 'Leírás', history: 'Előzmények', openTrello: 'Megnyitás a Trellóban', noDesc: 'Nincs leírás.', movedBy: 'Mozgatta', leadTime: 'Teljes idő', reassign: 'Átadás más emberhez',
    doneWithoutMove: 'Nincs rögzített mozgatás a Kész listába; a kész időpont a „kész” jelölésből származik.', doneNoDate: 'Nincs rögzített kész időpont.',
    noEstimate: 'Nincs becslés a címben.', linkSrc_manual: 'kézi (links.json)', linkSrc_keywords: 'kulcsszavak alapján', 'linkSrc_us+owner': 'azonos user story és felelős',
    themeAuto: 'Téma: auto', themeLight: 'Téma: világos', themeDark: 'Téma: sötét', langBtn: 'English', hoursUnit: 'óra', daysUnit: 'nap', minutesUnit: 'perc',
    sprintsLabel: 'Sprint', personLabel: 'Ember', usLabel: 'User story', kindLabel: 'Művelet típusa', none: '–',
    teamOwner: 'Csapat', backlog: 'Backlog (nincs sprint)', provisional: 'Ideiglenes dátumok, még változhatnak.',
    st_active: 'folyamatban', st_future: 'még nem kezdődött', inProgressSuffix: '{0} (folyamatban)', futureSuffix: '{0} (még nem kezdődött)',
    src_Trello: 'Trello', src_GitHub: 'GitHub', srcTip_Trello: 'Forrás: Trello-tábla', srcTip_GitHub: 'Forrás: GitHub Project (élő állapot)', srcTipImported: 'Trellóból importálva, az állapot a GitHub Projectből jön',
    bug: 'hibajegy', openIssue: 'Issue megnyitása a GitHubon (#{0})', source: 'Forrás',
    howToTitle: 'Kártyák mozgatása:', howToLink: 'a GitHub Project boardon', howToNoLink: 'a kártyák a GitHub Projects boardon élnek (FixMyHome Agile).',
    howToText: 'húzd a kártyát a Status oszlopok között (Todo → In progress → Done), vagy írd a PR leírásába: „Closes #N”. A Trello már csak előzmény.',
    burnFuture: '{0}: még nem kezdődött el ({1} vállalt óra).', burnActive: '{0}: {2} óra van hátra a vállalt {1}-ból, {3}-i állapot.',
    a_status: '{actor} áthelyezte: {card}, {from} → {to}', a_closed: '{actor} lezárta: {card}', a_closedPr: '{actor} lezárta: {card}, a #{pr} PR-rel',
    a_reopened: '{actor} újranyitotta: {card}', a_prLink: '{actor} összekapcsolta a #{pr} PR-t: {card}', a_issueCreate: '{actor} létrehozta az issue-t: {card}',
    k_github: 'GitHub státusz és PR', linkSrc_github: 'GitHub: a PR lezárja az issue-t'
  },
  en: {
    subtitle: 'Django web app · team of 5 · Trello, git and GitHub history',
    snapshot: 'Data snapshot: {0}', planned: 'Planned', committed: 'Committed', done: 'Done',
    cardsDone: 'Cards done', hoursDone: 'Hours done', of: '{0} / {1}',
    v_board: 'Board', v_table: 'Table', v_timeline: 'Timeline', v_insights: 'Insights', v_activity: 'Activity', v_prs: 'Pull requests',
    all: 'All', allPeople: 'Everyone', allUS: 'All user stories', noUS: 'No user story', search: 'Search cards',
    groupPerson: 'Group by person', shown: '{0} cards shown',
    TODO: 'Todo', 'IN PROGRESS': 'In progress', DONE: 'Done', descoped: 'Descoped',
    capacity: 'Planned capacity ({0}): {1} h', capacityNote: 'summary card, not a task',
    doneOn: 'Done {0}', cycleBadge: 'Cycle time: {0}', estBadge: 'Estimate: {0}', prBadge: 'Linked PRs: {0}',
    sumDone: '{0} finished', sumDoneSub: 'Closed {0}', sumActive: '{0} in progress', sumActiveSub: '{0} days left, ends {1}', sumFuture: '{0} has not started',
    sumCards: 'cards done', sumHours: 'hours done', sumPRs: 'PRs merged', sumCycle: 'median cycle time', sumLast: 'last card done',
    sumLeft: 'Not finished: {0}', sumPerson: 'Hours done per person',
    colFootDone: 'Median cycle {0} · last {1}', colFootOpen: '{0} cards, {1}',
    hoursShort: '{0} h', noCards: 'No cards', linkedPRs: '{0} PR',
    sprint: 'Sprint', title: 'Title', owner: 'Owner', us: 'US', hours: 'Hours', status: 'Status', created: 'Created', started: 'Started', doneAt: 'Done', cycle: 'Cycle time', moves: 'Moves', prsCol: 'PRs',
    tlTitle: 'Timeline', tlSub: 'One bar per card, from start (or creation if never started) to done, grouped by person.',
    tlStarted: 'Started → done', tlNotStarted: 'Never in progress: from creation', tlOpen: 'Open: runs to the snapshot', tlBand: 'Sprint window', tlDescoped: 'Descoped: creation to archive',
    burnTitle: 'Burndown', velTitle: 'Velocity', personTitle: 'Hours done per person', cycleTitle: 'Cycle-time distribution',
    burnFinding: '{0}: {2} of {1} committed hours left at the end; the biggest drop ({3} h) was on {4}.',
    burnFindingNone: '{0}: {2} of {1} committed hours left at the end.',
    burnSub: 'Remaining committed hours at the end of each day, with the ideal straight line.',
    velFinding: '{0}: {2} of {1} planned hours done; {3} hours were committed.',
    velSub: 'Planned (capacity card), committed (cards not descoped) and done hours per sprint.',
    personFinding: 'Most hours done: {0}, {1} h in the selected sprints.',
    personSub: 'Hours of done cards by the owner of the Trello list, not by who moved the card.',
    cycleFinding: 'Median cycle time: {0} across {1} started and done cards; {2} done cards never went through In progress.',
    cycleSub: 'Time from start to done, card count per bucket.',
    ideal: 'Ideal', actual: 'Actual', start: 'Start', remaining: 'Remaining: {0} h', idealTip: 'Ideal: {0} h',
    cards: '{0} cards',
    actTitle: 'Activity log', actSub: 'Every action on the Trello boards and the GitHub Project in chronological order; the chip shows the source.', allKinds: 'All actions', newestFirst: 'Newest first', oldestFirst: 'Oldest first', showMore: 'Show more ({0})', events: '{0} events',
    k_move: 'Move', k_create: 'Create', k_rename: 'Rename', k_desc: 'Description edit', k_reorder: 'Reorder', k_labels: 'Labels', k_complete: 'Mark complete', k_uncomplete: 'Unmark complete', k_archive: 'Archive', k_unarchive: 'Restore', k_board: 'Move between boards', k_list: 'Lists', k_boardmeta: 'Board and members',
    a_move: '{actor} moved {card} from {from} to {to}',
    a_create: '{actor} created {card} in {to}',
    a_rename: '{actor} renamed “{old}” to {card}',
    a_desc: '{actor} edited the description of {card}',
    a_reorder: '{actor} reordered {card} in {list}',
    a_labels: '{actor} changed the labels of {card}',
    a_complete: '{actor} marked {card} complete',
    a_uncomplete: '{actor} unmarked {card} as complete',
    a_archive: '{actor} archived {card}',
    a_unarchive: '{actor} restored {card}',
    a_boardIn: '{actor} moved {card} here from {other} ({to})',
    a_boardOut: '{actor} moved {card} to {other}',
    a_listCreate: '{actor} created the list {list}',
    a_listUpdate: '{actor} changed the list {list}',
    a_boardCreate: '{actor} created the board {board}',
    a_boardUpdate: '{actor} changed the board {board}',
    a_member: '{actor} added a member or admin on {board}',
    a_other: '{actor}: {type}',
    prTitle: 'Pull requests', prSub: 'Merged PRs. “Credited to” is the name in the title or body; otherwise the account owner.',
    merged: 'merged {0}', creditedTo: 'credited to {0}', openedBy: 'opened by {0}', mergedBy: 'merged by {0}', files: '{0} files', noLinked: 'No linked cards',
    commitsTitle: 'Commits ({0})', hash: 'Hash', date: 'Date', author: 'Author', credited: 'Credited to', subject: 'Subject', ai: 'AI assistant (credited to nobody)',
    close: 'Close', description: 'Description', history: 'History', openTrello: 'Open in Trello', noDesc: 'No description.', movedBy: 'Moved by', leadTime: 'Lead time', reassign: 'Moves to another person',
    doneWithoutMove: 'No recorded move into a Done list; the done time comes from the “complete” mark.', doneNoDate: 'No recorded done time.',
    noEstimate: 'No estimate in the title.', linkSrc_manual: 'manual (links.json)', linkSrc_keywords: 'by title keywords', 'linkSrc_us+owner': 'same user story and owner',
    themeAuto: 'Theme: auto', themeLight: 'Theme: light', themeDark: 'Theme: dark', langBtn: 'Magyar', hoursUnit: 'h', daysUnit: 'd', minutesUnit: 'min',
    sprintsLabel: 'Sprint', personLabel: 'Person', usLabel: 'User story', kindLabel: 'Action type', none: '–',
    teamOwner: 'Team', backlog: 'Backlog (no sprint)', provisional: 'Provisional dates, may still change.',
    st_active: 'in progress', st_future: 'not started', inProgressSuffix: '{0} (in progress)', futureSuffix: '{0} (not started)',
    src_Trello: 'Trello', src_GitHub: 'GitHub', srcTip_Trello: 'Source: Trello board', srcTip_GitHub: 'Source: GitHub Project (live state)', srcTipImported: 'Imported from Trello; the state comes from the GitHub Project',
    bug: 'bug', openIssue: 'Open the GitHub issue (#{0})', source: 'Source',
    howToTitle: 'Moving cards:', howToLink: 'on the GitHub Project board', howToNoLink: 'cards live on the GitHub Projects board (FixMyHome Agile).',
    howToText: 'drag a card between the Status columns (Todo → In progress → Done), or write “Closes #N” in the PR description. Trello is history only.',
    burnFuture: '{0}: not started yet ({1} committed hours).', burnActive: '{0}: {2} of {1} committed hours left as of {3}.',
    a_status: '{actor} moved {card} from {from} to {to}', a_closed: '{actor} closed {card}', a_closedPr: '{actor} closed {card} with PR #{pr}',
    a_reopened: '{actor} reopened {card}', a_prLink: '{actor} linked PR #{pr} to {card}', a_issueCreate: '{actor} created the issue {card}',
    k_github: 'GitHub status and PRs', linkSrc_github: 'GitHub: the PR closes the issue'
  }
};
var KIND_GROUPS = {
  move: ['move'], create: ['create'], rename: ['rename'], desc: ['desc'], reorder: ['reorder'], labels: ['labels'],
  complete: ['complete'], uncomplete: ['uncomplete'], archive: ['archive'], unarchive: ['unarchive'],
  board: ['boardIn', 'boardOut'], list: ['listCreate', 'listUpdate'], boardmeta: ['boardCreate', 'boardUpdate', 'member', 'other'],
  github: ['status', 'closed', 'reopened', 'prLink', 'issueCreate']
};
var OWNERS = DATA.owners || TEAM;
var TEAM_OWNER = DATA.teamOwner || 'Csapat';

// ---------- state ----------
// Default sprint: the one containing today (Europe/Belgrade, viewer's clock), else the latest sprint.
function defaultSprint() {
  var today = new Intl.DateTimeFormat('en-CA', { timeZone: DATA.timezone, year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date());
  var cur = DATA.sprints.filter(function (sp) { return sp.start <= today && today <= sp.end; })[0];
  if (!cur) cur = DATA.sprints[DATA.sprints.length - 1];
  return cur ? String(cur.id) : 'all';
}
var state = { view: 'board', sprint: defaultSprint(), person: '', us: '', q: '', group: false, lang: 'hu', theme: 'auto', kind: '', newest: false, descOpen: false, sort: { key: 'created', dir: 1 } };
try {
  var saved = JSON.parse(localStorage.getItem(STORE_KEY) || 'null');
  if (saved && typeof saved === 'object') for (var k in state) if (Object.prototype.hasOwnProperty.call(saved, k)) state[k] = saved[k];
} catch (e) { /* storage unavailable */ }
function save() { try { localStorage.setItem(STORE_KEY, JSON.stringify(state)); } catch (e) { /* ignore */ } }

function t(key) {
  var s = (STR[state.lang] && STR[state.lang][key]);
  if (s == null) s = STR.hu[key] != null ? STR.hu[key] : key;
  var args = arguments;
  return String(s).replace(/\{(\d)\}/g, function (_, i) { var v = args[+i + 1]; return v == null ? '' : v; });
}

// ---------- indexes ----------
var cardBy = {}; DATA.cards.forEach(function (c) { cardBy[c.shortLink] = c; });
var prBy = {}; DATA.prs.forEach(function (p) { prBy[p.number] = p; });
var sprintBy = {}; DATA.sprints.forEach(function (s) { sprintBy[s.id] = s; });

// ---------- DOM helpers ----------
function h(tag, attrs) {
  var el = document.createElement(tag);
  if (attrs) for (var k in attrs) {
    var v = attrs[k];
    if (v == null || v === false) continue;
    if (k === 'class') el.className = v;
    else if (k === 'text') el.textContent = v;
    else if (k === 'style') el.style.cssText = v;
    else if (k.slice(0, 2) === 'on') el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? '' : v);
  }
  for (var i = 2; i < arguments.length; i++) append(el, arguments[i]);
  return el;
}
function append(el, c) {
  if (c == null || c === false) return;
  if (Array.isArray(c)) { c.forEach(function (x) { append(el, x); }); return; }
  el.appendChild(typeof c === 'object' ? c : document.createTextNode(String(c)));
}
function s(tag, attrs) {
  var el = document.createElementNS(SVGNS, tag);
  if (attrs) for (var k in attrs) { var v = attrs[k]; if (v == null) continue; if (k === 'text') el.textContent = v; else el.setAttribute(k, v); }
  for (var i = 2; i < arguments.length; i++) { var c = arguments[i]; if (c) (Array.isArray(c) ? c : [c]).forEach(function (x) { if (x) el.appendChild(x); }); }
  return el;
}
function clear(el) { while (el.firstChild) el.removeChild(el.firstChild); return el; }
function parts(template, map) {
  var out = [], re = /\{(\w+)\}/g, last = 0, m;
  while ((m = re.exec(template))) { out.push(template.slice(last, m.index)); var v = map[m[1]]; out.push(v == null ? '' : v); last = re.lastIndex; }
  out.push(template.slice(last));
  return out;
}
function esc(str) { return String(str).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }

// ---------- formatting ----------
function loc() { return state.lang === 'hu' ? 'hu-HU' : 'en-GB'; }
function fmtDT(iso) { if (!iso) return t('none'); return new Intl.DateTimeFormat(loc(), { timeZone: TZ, month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }).format(new Date(iso)); }
function fmtDay(iso) { if (!iso) return t('none'); return new Intl.DateTimeFormat(loc(), { timeZone: TZ, month: 'short', day: 'numeric' }).format(new Date(iso)); }
function fmtDayKey(day) { return new Intl.DateTimeFormat(loc(), { timeZone: 'UTC', month: 'short', day: 'numeric', weekday: 'short' }).format(new Date(day + 'T12:00:00Z')); }
function fmtTime(iso) { return new Intl.DateTimeFormat(loc(), { timeZone: TZ, hour: '2-digit', minute: '2-digit' }).format(new Date(iso)); }
function dayKey(iso) { return new Intl.DateTimeFormat('en-CA', { timeZone: TZ, year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date(iso)); }
function num(n, d) { return new Intl.NumberFormat(loc(), { maximumFractionDigits: d == null ? 1 : d }).format(n); }
function fmtDur(hrs) {
  if (hrs == null) return t('none');
  if (hrs < 1) return num(Math.round(hrs * 60), 0) + ' ' + t('minutesUnit');
  if (hrs < 48) return num(hrs) + ' ' + t('hoursUnit');
  return num(hrs / 24) + ' ' + t('daysUnit');
}
function fmtH(n) { return t('hoursShort', num(n)); }
function pVar(p) { return p ? 'var(--p-' + p.toLowerCase() + ')' : 'var(--chart-mid)'; }
function stClass(st) { return st === 'IN PROGRESS' ? 'PROG' : st; }
function sprintShort(id) { return 'S' + id; }

function personName(p) { return p === TEAM_OWNER ? t('teamOwner') : (p || t('none')); }
function sprintName(id) { return sprintBy[id] ? sprintBy[id].name : t('backlog'); }
function sprintLabel(sp) { return sp.state === 'active' ? t('inProgressSuffix', sp.name) : sp.state === 'future' ? t('futureSuffix', sp.name) : sp.name; }
function sourceChip(src, c) {
  var tip = src === 'GitHub' && c && c.origin === 'Trello' ? t('srcTipImported') : t('srcTip_' + src);
  return h('span', { class: 'chip src' + (src === 'GitHub' ? ' gh' : ''), title: tip }, t('src_' + src));
}
function who(p) { return h('span', { class: 'who' }, h('span', { class: 'av', style: '--pc:' + pVar(p), 'aria-hidden': 'true' }), personName(p)); }
function statusDot(st) { return h('span', { class: 'dot ' + stClass(st), 'aria-hidden': 'true' }); }
function usChip(c) {
  if (!c.userStory) return null;
  return h('span', { class: 'chip' }, c.labelColour ? h('span', { class: 'sw', style: 'background:' + trelloColour(c.labelColour), 'aria-hidden': 'true' }) : null, c.userStory);
}
function trelloColour(name) {
  return ({ green: '#4bce97', yellow: '#e2b203', orange: '#faa53d', red: '#f87462', purple: '#9f8fef', blue: '#579dff', sky: '#6cc3e0', lime: '#94c748', pink: '#e774bb', black: '#8c9bab' })[name] || '#8c9bab';
}
var ICON = {
  check: 'M13.78 4.22a.75.75 0 0 1 0 1.06l-7.25 7.25a.75.75 0 0 1-1.06 0L2.22 9.28a.751.751 0 0 1 .018-1.042.751.751 0 0 1 1.042-.018L6 10.94l6.72-6.72a.75.75 0 0 1 1.06 0Z',
  clock: 'M8 0a8 8 0 1 1 0 16A8 8 0 0 1 8 0ZM1.5 8a6.5 6.5 0 1 0 13 0 6.5 6.5 0 0 0-13 0Zm7-3.25v2.992l2.028.812a.75.75 0 0 1-.557 1.392l-2.5-1A.751.751 0 0 1 7 8.25v-3.5a.75.75 0 0 1 1.5 0Z',
  cycle: 'M1.705 8.005a.75.75 0 0 1 .834.656 5.5 5.5 0 0 0 9.592 2.97l-1.204-1.204a.25.25 0 0 1 .177-.427h3.646a.25.25 0 0 1 .25.25v3.646a.25.25 0 0 1-.427.177l-1.38-1.38A7.002 7.002 0 0 1 1.05 8.84a.75.75 0 0 1 .656-.834ZM8 2.5a5.487 5.487 0 0 0-4.131 1.869l1.204 1.204A.25.25 0 0 1 4.896 6H1.25A.25.25 0 0 1 1 5.75V2.104a.25.25 0 0 1 .427-.177l1.38 1.38A7.002 7.002 0 0 1 14.95 7.16a.75.75 0 0 1-1.49.178A5.5 5.5 0 0 0 8 2.5Z',
  board: 'M1.75 1h12.5c.966 0 1.75.784 1.75 1.75v10.5A1.75 1.75 0 0 1 14.25 15H1.75A1.75 1.75 0 0 1 0 13.25V2.75C0 1.784.784 1 1.75 1ZM1.5 2.75v10.5c0 .138.112.25.25.25H4v-11H1.75a.25.25 0 0 0-.25.25ZM5.5 13.5h5v-11h-5Zm6.5 0h2.25a.25.25 0 0 0 .25-.25V2.75a.25.25 0 0 0-.25-.25H12Z',
  table: 'M0 1.75C0 .784.784 0 1.75 0h12.5C15.216 0 16 .784 16 1.75v12.5A1.75 1.75 0 0 1 14.25 16H1.75A1.75 1.75 0 0 1 0 14.25ZM6.5 6.5v8h7.75a.25.25 0 0 0 .25-.25V6.5Zm8-1.5V1.75a.25.25 0 0 0-.25-.25H6.5V5Zm-13 1.5v7.75c0 .138.112.25.25.25H5v-8ZM5 5V1.5H1.75a.25.25 0 0 0-.25.25V5Z',
  timeline: 'M2 2.5h7a.75.75 0 0 1 0 1.5H2a.75.75 0 0 1 0-1.5Zm3 5h9a.75.75 0 0 1 0 1.5H5a.75.75 0 0 1 0-1.5Zm-2 5h6a.75.75 0 0 1 0 1.5H3a.75.75 0 0 1 0-1.5Z',
  insights: 'M1.5 1.75V13.5h13.75a.75.75 0 0 1 0 1.5H.75a.75.75 0 0 1-.75-.75V1.75a.75.75 0 0 1 1.5 0Zm14.28 2.53-5.25 5.25a.75.75 0 0 1-1.06 0L7 7.06 4.28 9.78a.751.751 0 0 1-1.042-.018.751.751 0 0 1-.018-1.042l3.25-3.25a.75.75 0 0 1 1.06 0L10 7.94l4.72-4.72a.751.751 0 0 1 1.042.018.751.751 0 0 1 .018 1.042Z',
  activity: 'M8 0a8 8 0 1 1 0 16A8 8 0 0 1 8 0ZM1.5 8a6.5 6.5 0 1 0 13 0 6.5 6.5 0 0 0-13 0Zm7-3.25v2.992l2.028.812a.75.75 0 0 1-.557 1.392l-2.5-1A.751.751 0 0 1 7 8.25v-3.5a.75.75 0 0 1 1.5 0Z',
  prs: 'M5.45 5.154A4.25 4.25 0 0 0 9.25 7.5h1.378a2.251 2.251 0 1 1 0 1.5H9.25A5.734 5.734 0 0 1 5 7.123v3.505a2.25 2.25 0 1 1-1.5 0V5.372a2.25 2.25 0 1 1 1.95-.218ZM4.25 13.5a.75.75 0 1 0 0-1.5.75.75 0 0 0 0 1.5Zm8.5-4.5a.75.75 0 1 0 0-1.5.75.75 0 0 0 0 1.5ZM5 3.25a.75.75 0 1 0 0 .005V3.25Z',
  close: 'M3.72 3.72a.75.75 0 0 1 1.06 0L8 6.94l3.22-3.22a.749.749 0 0 1 1.275.326.749.749 0 0 1-.215.734L9.06 8l3.22 3.22a.749.749 0 0 1-.326 1.275.749.749 0 0 1-.734-.215L8 9.06l-3.22 3.22a.751.751 0 0 1-1.042-.018.751.751 0 0 1-.018-1.042L6.94 8 3.72 4.78a.75.75 0 0 1 0-1.06Z',
  ext: 'M3.75 2h3.5a.75.75 0 0 1 0 1.5h-3.5a.25.25 0 0 0-.25.25v8.5c0 .138.112.25.25.25h8.5a.25.25 0 0 0 .25-.25v-3.5a.75.75 0 0 1 1.5 0v3.5A1.75 1.75 0 0 1 12.25 14h-8.5A1.75 1.75 0 0 1 2 12.25v-8.5C2 2.784 2.784 2 3.75 2Zm6.854-1h4.146a.25.25 0 0 1 .25.25v4.146a.25.25 0 0 1-.427.177L13.03 4.03 9.28 7.78a.751.751 0 0 1-1.042-.018.751.751 0 0 1-.018-1.042l3.75-3.75-1.543-1.543A.25.25 0 0 1 10.604 1Z'
};
function icon(name, size) { var z = size || 16; return s('svg', { width: z, height: z, viewBox: '0 0 16 16', fill: 'currentColor', 'aria-hidden': 'true' }, s('path', { d: ICON[name] })); }

// ---------- filtering ----------
function inSprint(id) { return state.sprint === 'all' || String(id) === String(state.sprint); }
function selectedSprints() { return DATA.sprints.filter(function (sp) { return inSprint(sp.id); }); }
function fold(str) { return String(str || '').normalize('NFD').replace(/\p{M}/gu, '').toLowerCase(); }
function cardMatches(c) {
  if (!inSprint(c.sprint)) return false;
  if (state.person && c.owner !== state.person) return false;
  if (state.us === '__none' ? !!c.userStory : (state.us && c.userStory !== state.us)) return false;
  if (state.q) { var q = fold(state.q); if (fold(c.title + ' ' + c.shortLink + ' ' + (c.userStory || '') + ' ' + c.desc).indexOf(q) < 0) return false; }
  return true;
}
function filteredCards() { return DATA.cards.filter(cardMatches); }

// ---------- header ----------
function renderHeader() {
  document.documentElement.lang = state.lang;
  document.getElementById('subtitle').textContent = t('subtitle');
  document.getElementById('langBtn').textContent = t('langBtn');
  document.getElementById('langBtn').setAttribute('lang', state.lang === 'hu' ? 'en' : 'hu');
  document.getElementById('themeBtn').textContent = t(state.theme === 'light' ? 'themeLight' : state.theme === 'dark' ? 'themeDark' : 'themeAuto');
  var st = clear(document.getElementById('stats'));
  DATA.sprints.forEach(function (sp) {
    var pct = sp.committedHours ? Math.round(100 * sp.doneHours / sp.committedHours) : 0;
    st.appendChild(h('div', { class: 'stat' },
      h('div', { class: 'stat-h' },
        h('span', null, h('b', { text: sp.name }), sp.state === 'active' || sp.state === 'future' ? [' ', h('span', { class: 'tag' + (sp.state === 'active' ? ' live' : ''), text: t('st_' + sp.state) })] : null),
        h('span', { class: 'muted', text: fmtDayKey(sp.start) + ' – ' + fmtDayKey(sp.end) })),
      sp.provisional ? h('div', { class: 'stat-note', text: t('provisional') }) : null,
      h('div', { class: 'stat-nums' },
        h('div', null, h('strong', { text: t('of', sp.doneCards, sp.committedCards) }), t('cardsDone')),
        h('div', null, h('strong', { text: t('of', num(sp.doneHours), num(sp.committedHours)) }), t('hoursDone')),
        sp.plannedHours != null ? h('div', null, h('strong', { text: num(sp.plannedHours) }), t('planned')) : null),
      h('div', { class: 'meter', role: 'img', 'aria-label': pct + '%' }, h('i', { style: 'width:' + pct + '%' }))));
  });
  document.getElementById('snapshot').textContent = t('snapshot', fmtDT(DATA.snapshotTime));
  var tabs = clear(document.getElementById('tabs'));
  VIEWS.forEach(function (v) {
    tabs.appendChild(h('a', { href: '#' + v, 'aria-current': state.view === v ? 'page' : null }, icon(v), t('v_' + v)));
  });
}

// ---------- filters ----------
function renderFilters() {
  var f = clear(document.getElementById('filters'));
  var seg = h('div', { class: 'seg', role: 'group', 'aria-label': t('sprintsLabel') });
  DATA.sprints.map(function (sp) { return [String(sp.id), sp.name]; }).concat([['all', t('all')]]).forEach(function (o) {
    seg.appendChild(h('button', { type: 'button', 'aria-pressed': String(state.sprint) === o[0] ? 'true' : 'false', onclick: function () { state.sprint = o[0]; update(); } }, o[1]));
  });
  f.appendChild(seg);
  var ps = h('select', { class: 'field', 'aria-label': t('personLabel'), onchange: function (e) { state.person = e.target.value; update(); } }, h('option', { value: '' }, t('allPeople')));
  OWNERS.forEach(function (p) { ps.appendChild(h('option', { value: p, selected: state.person === p })); ps.lastChild.textContent = personName(p); });
  f.appendChild(ps);
  var usList = []; DATA.cards.forEach(function (c) { if (c.userStory && usList.indexOf(c.userStory) < 0) usList.push(c.userStory); });
  usList.sort(function (a, b) { return parseInt(a.slice(3), 10) - parseInt(b.slice(3), 10); });
  var us = h('select', { class: 'field', 'aria-label': t('usLabel'), onchange: function (e) { state.us = e.target.value; update(); } }, h('option', { value: '' }, t('allUS')));
  usList.forEach(function (u) { us.appendChild(h('option', { value: u, selected: state.us === u }, u)); });
  us.appendChild(h('option', { value: '__none', selected: state.us === '__none' }, t('noUS')));
  f.appendChild(us);
  if (state.view === 'activity') {
    var ks = h('select', { class: 'field', 'aria-label': t('kindLabel'), onchange: function (e) { state.kind = e.target.value; update(); } }, h('option', { value: '' }, t('allKinds')));
    Object.keys(KIND_GROUPS).forEach(function (k) { ks.appendChild(h('option', { value: k, selected: state.kind === k }, t('k_' + k))); });
    f.appendChild(ks);
  }
  var q = h('input', { class: 'field', type: 'search', placeholder: t('search'), 'aria-label': t('search'), value: state.q });
  q.addEventListener('input', function () { state.q = q.value; save(); renderView(); });
  f.appendChild(q);
  if (state.view === 'board') {
    var cb = h('input', { type: 'checkbox', onchange: function (e) { state.group = e.target.checked; update(); } }); cb.checked = !!state.group;
    f.appendChild(h('label', { class: 'chk' }, cb, t('groupPerson')));
  }
}

// ---------- board ----------
// Trello-style board: coloured board background, grey lists, white cards with label bars, badges and member initials.
function usColour(c) {
  if (c.labelColour) return trelloColour(c.labelColour);
  var pal = ['green', 'yellow', 'orange', 'red', 'purple', 'blue', 'sky', 'lime', 'pink'];
  return trelloColour(pal[(parseInt((c.userStory || '').slice(3), 10) || 0) % pal.length]);
}
function initials(p) { var n = personName(p); return n === TEAM_OWNER ? n.slice(0, 2) : n.charAt(0); }
function median(arr) { if (!arr.length) return null; var a = arr.slice().sort(function (x, y) { return x - y; }), m = a.length >> 1; return a.length % 2 ? a[m] : (a[m - 1] + a[m]) / 2; }
function badge(cls, title, iconName, text) {
  return h('span', { class: 'bdg' + (cls ? ' ' + cls : ''), title: title }, iconName ? icon(iconName, 12) : null, h('span', { text: text }));
}
function cardEl(c) {
  var labels = [];
  if (c.userStory) labels.push(h('span', { class: 'lbl', style: '--lc:' + usColour(c), text: c.userStory }));
  if (c.kind === 'bug') labels.push(h('span', { class: 'lbl', style: '--lc:' + trelloColour('red'), text: t('bug') }));
  var done = c.status === 'DONE';
  return h('button', { type: 'button', class: 'card' + (done ? ' is-done' : '') + (c.status === 'descoped' ? ' is-desc' : ''), 'data-card': c.shortLink },
    labels.length ? h('div', { class: 'lbls' }, labels) : null,
    h('div', { class: 'card-t' }, h('span', { class: 'tt', text: c.name })),
    h('div', { class: 'card-m' },
      done && c.doneAt ? badge('ok', t('doneOn', fmtDT(c.doneAt)), 'check', fmtDay(c.doneAt)) : null,
      badge('', t('estBadge', c.estimated ? fmtH(c.hours) : '?'), 'clock', c.estimated ? fmtH(c.hours) : '? ' + t('hoursUnit')),
      done && c.cycleTime != null ? badge('', t('cycleBadge', fmtDur(c.cycleTime)), 'cycle', fmtDur(c.cycleTime)) : null,
      c.linkedPRs.length ? badge('', t('prBadge', c.linkedPRs.map(function (n) { return '#' + n; }).join(', ')), 'prs', String(c.linkedPRs.length)) : null,
      c.issue && c.issue.number ? badge('', 'GitHub issue', null, '#' + c.issue.number) : null,
      state.sprint === 'all' ? badge('', t('sprint'), null, c.sprint ? sprintShort(c.sprint) : t('backlog')) : null,
      h('span', { class: 'mem', title: personName(c.owner), style: '--pc:' + pVar(c.owner) }, initials(c.owner))));
}
function howToMove() {
  var url = DATA.github && DATA.github.url;
  return h('div', { class: 'howto' }, h('b', { text: t('howToTitle') }),
    url ? h('span', null, h('a', { href: url, target: '_blank', rel: 'noopener', class: 'who' }, icon('ext', 14), t('howToLink')), ': ' + t('howToText'))
        : h('span', { text: t('howToNoLink') + ' ' + t('howToText').charAt(0).toUpperCase() + t('howToText').slice(1) }));
}
// Sprint summary above the board: what got done, when it closed, who did what, which PRs landed.
function sprintSummary(sp) {
  var cards = DATA.cards.filter(function (c) { return c.sprint === sp.id && c.status !== 'descoped'; });
  var done = cards.filter(function (c) { return c.status === 'DONE'; });
  var pct = sp.committedHours ? Math.round(100 * sp.doneHours / sp.committedHours) : (cards.length ? Math.round(100 * done.length / cards.length) : 0);
  var last = done.map(function (c) { return c.doneAt; }).filter(Boolean).sort().pop();
  var med = median(done.map(function (c) { return c.cycleTime; }).filter(function (x) { return x != null; }));
  var head, sub;
  if (sp.state === 'done') { head = t('sumDone', sp.name); sub = t('sumDoneSub', fmtDayKey(sp.end)); }
  else if (sp.state === 'active') {
    var left = Math.max(0, Math.round((Date.parse(sp.end + 'T12:00:00Z') - Date.parse((DATA.buildDay || DATA.today) + 'T12:00:00Z')) / 864e5));
    head = t('sumActive', sp.name); sub = t('sumActiveSub', left, fmtDayKey(sp.end));
  } else { head = t('sumFuture', sp.name); sub = fmtDayKey(sp.start) + ' – ' + fmtDayKey(sp.end); }
  var stat = function (big, label) { return h('div', { class: 'sum-s' }, h('b', { text: big }), h('span', { text: label })); };
  var people = h('div', { class: 'sum-people' });
  Object.keys(sp.perPerson || {}).forEach(function (p) {
    var pp = sp.perPerson[p]; if (!pp.cards) return;
    var w = pp.committedHours ? Math.round(100 * pp.doneHours / pp.committedHours) : 0;
    people.appendChild(h('div', { class: 'sum-p', title: personName(p) + ': ' + num(pp.doneHours) + ' / ' + fmtH(pp.committedHours) + ' · ' + pp.doneCards + ' / ' + pp.cards },
      h('span', { class: 'mem', style: '--pc:' + pVar(p) }, initials(p)),
      h('span', { class: 'sum-pn', text: personName(p) }),
      h('span', { class: 'sum-bar' }, h('i', { style: 'width:' + w + '%;background:' + pVar(p) })),
      h('span', { class: 'sum-pv', text: num(pp.doneHours) + ' / ' + fmtH(pp.committedHours) })));
  });
  var open = cards.filter(function (c) { return c.status !== 'DONE'; });
  return h('section', { class: 'sum ' + sp.state, 'aria-label': head },
    h('div', { class: 'sum-h' },
      h('span', { class: 'sum-ic' }, icon(sp.state === 'done' ? 'check' : 'clock', 16)),
      h('div', null, h('b', { text: head }), h('div', { class: 'muted small', text: sub })),
      h('div', { class: 'sum-pct', text: pct + '%' })),
    h('div', { class: 'sum-prog', role: 'progressbar', 'aria-valuenow': pct, 'aria-valuemin': 0, 'aria-valuemax': 100 }, h('i', { style: 'width:' + pct + '%' })),
    h('div', { class: 'sum-stats' },
      stat(done.length + ' / ' + cards.length, t('sumCards')),
      stat(num(sp.doneHours) + ' / ' + num(sp.committedHours), t('sumHours')),
      stat(String(sp.prsMerged.length), t('sumPRs')),
      stat(med == null ? t('none') : fmtDur(med), t('sumCycle')),
      stat(last ? fmtDay(last) : t('none'), t('sumLast'))),
    people.childNodes.length ? h('div', { class: 'sum-sec' }, h('div', { class: 'muted small', text: t('sumPerson') }), people) : null,
    sp.state === 'done' && open.length ? h('div', { class: 'muted small sum-left' }, t('sumLeft', open.map(function (c) { return c.name; }).join(' · '))) : null);
}
function renderBoard(el) {
  var cards = filteredCards();
  el.appendChild(h('div', { class: 'view-h' }, h('h2', { id: 'h-board', text: t('v_board') }), h('span', { class: 'count', text: t('shown', cards.length) })));
  if (state.sprint !== 'all') selectedSprints().forEach(function (sp) { el.appendChild(sprintSummary(sp)); });
  el.appendChild(howToMove());
  selectedSprints().forEach(function (sp) {
    var cap = sp.capacityCard; if (!cap) return;
    var per = Object.keys(cap.perPerson).map(function (p) { return p + ' ' + num(cap.perPerson[p]); }).join(' · ');
    el.appendChild(h('div', { class: 'capacity' }, h('b', { text: t('capacity', sp.name, num(cap.total)) }), h('span', { text: per }), h('span', { text: '(' + t('capacityNote') + ')' })));
  });
  var board = h('div', { class: 'board' + (state.descOpen ? ' has-open' : '') });
  ['TODO', 'IN PROGRESS', 'DONE', 'descoped'].forEach(function (st) {
    var list = cards.filter(function (c) { return c.status === st; });
    if (st === 'DONE') list.sort(function (a, b) { return (b.doneAt || '').localeCompare(a.doneAt || ''); });
    else list.sort(function (a, b) { return OWNERS.indexOf(a.owner) - OWNERS.indexOf(b.owner) || (a.sprint || 99) - (b.sprint || 99) || (a.doneAt || a.createdAt).localeCompare(b.doneAt || b.createdAt); });
    var hrs = list.reduce(function (s2, c) { return s2 + c.hours; }, 0);
    var head = [statusDot(st), h('span', { class: 'col-name', text: t(st) }), h('span', { class: 'n', text: list.length }), h('span', { class: 'hrs', text: fmtH(hrs) })];
    var col;
    if (st === 'descoped') {
      col = h('div', { class: 'col descoped-col' + (state.descOpen ? ' open' : '') },
        h('button', { type: 'button', class: 'col-toggle col-h', 'aria-expanded': state.descOpen ? 'true' : 'false', onclick: function () { state.descOpen = !state.descOpen; update(); } }, head));
      if (!state.descOpen) { board.appendChild(col); return; }
    } else col = h('div', { class: 'col col-' + stClass(st) }, h('div', { class: 'col-h' }, head));
    var body = h('div', { class: 'col-b' });
    if (!list.length) body.appendChild(h('div', { class: 'empty', text: t('noCards') }));
    if (state.group) {
      OWNERS.forEach(function (p) {
        var mine = list.filter(function (c) { return c.owner === p; }); if (!mine.length) return;
        body.appendChild(h('div', { class: 'grp' }, who(p), h('span', { text: '· ' + mine.length + ' · ' + fmtH(mine.reduce(function (a, c) { return a + c.hours; }, 0)) })));
        mine.forEach(function (c) { body.appendChild(cardEl(c)); });
      });
    } else list.forEach(function (c) { body.appendChild(cardEl(c)); });
    col.appendChild(body);
    if (st === 'DONE' && list.length) {
      var med = median(list.map(function (c) { return c.cycleTime; }).filter(function (x) { return x != null; }));
      var last = list.map(function (c) { return c.doneAt; }).filter(Boolean).sort().pop();
      col.appendChild(h('div', { class: 'col-f', text: t('colFootDone', med == null ? t('none') : fmtDur(med), last ? fmtDay(last) : t('none')) }));
    }
    board.appendChild(col);
  });
  el.appendChild(h('div', { class: 'board-bg' }, board));
}

// ---------- table ----------
var COLS = [
  { key: 'sprint', get: function (c) { return c.sprint || 99; }, show: function (c) { return sprintName(c.sprint); } },
  { key: 'title', get: function (c) { return fold(c.name); }, cell: function (c) { return h('td', { class: 'wrap-c' }, h('button', { type: 'button', class: 'linkbtn', 'data-card': c.shortLink, text: c.name })); } },
  { key: 'owner', get: function (c) { return c.owner || ''; }, cell: function (c) { return h('td', null, who(c.owner)); } },
  { key: 'us', get: function (c) { return c.userStory ? parseInt(c.userStory.slice(3), 10) : 999; }, show: function (c) { return c.userStory || t('none'); } },
  { key: 'hours', num: true, get: function (c) { return c.hours; }, show: function (c) { return c.estimated ? num(c.hours) : '?'; } },
  { key: 'status', get: function (c) { return ['TODO', 'IN PROGRESS', 'DONE', 'descoped'].indexOf(c.status); }, cell: function (c) { return h('td', null, h('span', { class: 'who' }, statusDot(c.status), t(c.status))); } },
  { key: 'created', get: function (c) { return c.createdAt || ''; }, show: function (c) { return fmtDT(c.createdAt); } },
  { key: 'started', get: function (c) { return c.startedAt || ''; }, show: function (c) { return fmtDT(c.startedAt); } },
  { key: 'doneAt', get: function (c) { return c.doneAt || ''; }, show: function (c) { return fmtDT(c.doneAt); } },
  { key: 'cycle', num: true, get: function (c) { return c.cycleTime == null ? -1 : c.cycleTime; }, show: function (c) { return fmtDur(c.cycleTime); } },
  { key: 'moves', num: true, get: function (c) { return c.moves; }, show: function (c) { return c.moves; } },
  { key: 'prsCol', num: true, get: function (c) { return c.linkedPRs.length; }, show: function (c) { return c.linkedPRs.map(function (n) { return '#' + n; }).join(', ') || t('none'); } }
];
function renderTable(el) {
  var cards = filteredCards();
  var col = COLS.filter(function (x) { return x.key === state.sort.key; })[0] || COLS[6];
  var dir = state.sort.dir;
  cards.sort(function (a, b) { var x = col.get(a), y = col.get(b); return (x < y ? -1 : x > y ? 1 : 0) * dir || a.createdAt.localeCompare(b.createdAt); });
  el.appendChild(h('div', { class: 'view-h' }, h('h2', { text: t('v_table') }), h('span', { class: 'count', text: t('shown', cards.length) })));
  var tr = h('tr');
  COLS.forEach(function (c) {
    var sorted = c.key === col.key;
    tr.appendChild(h('th', { scope: 'col', class: c.num ? 'num' : null, 'aria-sort': sorted ? (dir > 0 ? 'ascending' : 'descending') : 'none' },
      h('button', { type: 'button', onclick: function () { if (state.sort.key === c.key) state.sort.dir = -state.sort.dir; else state.sort = { key: c.key, dir: 1 }; save(); renderView(); var b = document.querySelector('th[aria-sort]:not([aria-sort="none"]) button'); if (b) b.focus(); } }, t(c.key === 'doneAt' ? 'doneAt' : c.key))));
  });
  var tb = h('tbody');
  cards.forEach(function (c) {
    var row = h('tr');
    COLS.forEach(function (k) { row.appendChild(k.cell ? k.cell(c) : h('td', { class: k.num ? 'num' : null, text: k.show(c) })); });
    tb.appendChild(row);
  });
  el.appendChild(h('div', { class: 'tbl-wrap' }, h('table', null, h('thead', null, tr), tb)));
}

// ---------- tooltip ----------
var tip = document.getElementById('tip');
function showTip(target, x, y) {
  var text = target.getAttribute('data-tip'); if (!text) return;
  tip.textContent = text; tip.style.display = 'block'; tip.style.whiteSpace = 'pre-line';
  var r = tip.getBoundingClientRect();
  var left = Math.min(window.innerWidth - r.width - 8, Math.max(8, x + 12));
  var top = y - r.height - 12; if (top < 8) top = y + 16;
  tip.style.left = left + 'px'; tip.style.top = top + 'px';
}
function hideTip() { tip.style.display = 'none'; }
document.addEventListener('pointermove', function (e) {
  var tg = e.target.closest && e.target.closest('[data-tip]');
  if (tg) showTip(tg, e.clientX, e.clientY); else hideTip();
});
document.addEventListener('focusin', function (e) {
  var tg = e.target.closest && e.target.closest('[data-tip]');
  if (tg) { var r = tg.getBoundingClientRect(); showTip(tg, r.left + r.width / 2, r.top); } else hideTip();
});
window.addEventListener('scroll', hideTip, { passive: true });

// ---------- timeline ----------
function renderTimeline(el) {
  var cards = filteredCards();
  el.appendChild(h('div', { class: 'view-h' }, h('h2', { text: t('tlTitle') }), h('span', { class: 'count', text: t('shown', cards.length) })));
  el.appendChild(h('p', { class: 'muted small', text: t('tlSub') }));
  el.appendChild(h('div', { class: 'tl-legend' },
    h('span', null, h('i'), t('tlStarted')), h('span', null, h('i', { class: 'est' }), t('tlNotStarted')),
    h('span', null, h('i', { class: 'open' }), t('tlOpen')), h('span', null, h('i', { style: 'background:none;border:1.5px dashed var(--st-desc)' }), t('tlDescoped')),
    h('span', null, h('i', { class: 'band' }), t('tlBand'))));
  var box = h('div', { class: 'chart', 'data-chart': 'timeline' });
  el.appendChild(h('div', { class: 'panel' }, box));
  drawLater(box, function (W) { drawTimeline(box, W, cards); });
}
function archivedAt(c) {
  for (var i = c.history.length - 1; i >= 0; i--) { var a = DATA.activity[c.history[i]]; if (a.kind === 'archive') return a.ts; }
  return null;
}
function drawTimeline(box, W, cards) {
  clear(box);
  if (!cards.length) { box.appendChild(h('div', { class: 'empty', text: t('noCards') })); return; }
  var snap = Date.parse(DATA.snapshotTime);
  var bars = cards.map(function (c) {
    var startIso = c.startedAt || c.createdAt;
    var end, kind;
    if (c.status === 'descoped') { end = archivedAt(c) || DATA.snapshotTime; kind = 'descoped'; }
    else if (c.status === 'DONE' && c.doneAt) { end = c.doneAt; kind = c.startedAt ? 'done' : 'est'; }
    else { end = DATA.snapshotTime; kind = 'open'; }
    return { c: c, a: Date.parse(startIso), b: Math.max(Date.parse(end), Date.parse(startIso)), kind: kind, startIso: startIso, endIso: end };
  });
  var minA = Math.min.apply(null, bars.map(function (b) { return b.a; }));
  var maxB = Math.max(snap, Math.max.apply(null, bars.map(function (b) { return b.b; })));
  selectedSprints().forEach(function (sp) { minA = Math.min(minA, Date.parse(sp.startTs)); maxB = Math.max(maxB, Date.parse(sp.endTs)); });
  var day0 = dayKey(new Date(minA).toISOString()), dayN = dayKey(new Date(maxB).toISOString());
  var x0 = Date.parse(day0 + 'T00:00:00Z') - 3600e3, x1 = Date.parse(dayN + 'T00:00:00Z') + 23 * 3600e3;
  var narrow = W < 640;
  var L = narrow ? 0 : Math.min(260, Math.round(W * 0.3));
  var rowH = narrow ? 40 : 26, grpH = 32, axisH = 40;
  var groups = OWNERS.map(function (p) { return { p: p, bars: bars.filter(function (b) { return b.c.owner === p; }).sort(function (u, v) { return u.a - v.a || u.b - v.b; }) }; }).filter(function (g) { return g.bars.length; });
  var H = axisH + groups.reduce(function (acc, g) { return acc + grpH + g.bars.length * rowH; }, 0) + 8;
  var plotW = W - L - 8;
  function X(ms) { return L + (ms - x0) / (x1 - x0) * plotW; }
  var svg = s('svg', { width: W, height: H, viewBox: '0 0 ' + W + ' ' + H, role: 'img', 'aria-label': t('tlTitle') });
  var defs = s('defs');
  OWNERS.forEach(function (p) {
    defs.appendChild(s('pattern', { id: 'hatch-' + p, width: 6, height: 6, patternUnits: 'userSpaceOnUse', patternTransform: 'rotate(45)' },
      s('rect', { width: 6, height: 6, style: 'fill:' + pVar(p), 'fill-opacity': '.18' }), s('rect', { width: 2.5, height: 6, style: 'fill:' + pVar(p) })));
  });
  svg.appendChild(defs);
  // sprint bands
  DATA.sprints.forEach(function (sp) {
    // clamp to the plot so a sprint outside the shown range never widens the page
    var a = Math.max(L, X(Date.parse(sp.startTs))), b = Math.min(W - 8, X(Date.parse(sp.endTs)));
    if (b - a < 1) return;
    svg.appendChild(s('rect', { x: a, y: 18, width: b - a, height: H - 18, style: 'fill:var(--band)' }));
    if (b - a > 60) svg.appendChild(s('text', { x: a + 4, y: 13, class: 'ink', 'font-weight': 600, text: sp.name }));
  });
  // day grid + labels
  var days = Math.round((x1 - x0) / 864e5);
  var pxDay = plotW / days;
  var step = pxDay >= 56 ? 1 : pxDay >= 28 ? 2 : pxDay >= 14 ? 4 : 7;
  for (var i = 0; i <= days; i++) {
    var dms = Date.parse(day0 + 'T00:00:00Z') + i * 864e5 - 3600e3;
    var x = X(dms);
    svg.appendChild(s('line', { x1: x, x2: x, y1: axisH - 6, y2: H, style: 'stroke:var(--grid)', 'stroke-width': 1 }));
    if (i % step === 0 && i < days) svg.appendChild(s('text', { x: x + 3, y: axisH - 10, text: fmtDay(new Date(dms + 7200e3).toISOString()) }));
  }
  // snapshot line
  var xs = X(snap);
  svg.appendChild(s('line', { x1: xs, x2: xs, y1: 18, y2: H, style: 'stroke:var(--text-2)', 'stroke-dasharray': '3 3' }));
  var y = axisH;
  groups.forEach(function (g) {
    var gy = y;
    svg.appendChild(s('circle', { cx: 9, cy: gy + 18, r: 6, style: 'fill:' + pVar(g.p) }));
    svg.appendChild(s('text', { x: 22, y: gy + 23, class: 'ink', 'font-weight': 600, text: personName(g.p) + ' · ' + g.bars.length }));
    svg.appendChild(s('line', { x1: 0, x2: W, y1: gy + 0.5, y2: gy + 0.5, style: 'stroke:var(--border)' }));
    y += grpH;
    g.bars.forEach(function (b) {
      var c = b.c;
      var bx = X(b.a), bw = Math.max(4, X(b.b) - bx);
      var barY = narrow ? y + 22 : y + 6, barH = narrow ? 12 : 14;
      var title = c.name;
      var tipText = c.name + '\n' + personName(c.owner) + ' · ' + t(c.status) + ' · ' + (c.estimated ? fmtH(c.hours) : '?') +
        '\n' + fmtDT(b.startIso) + ' → ' + (b.kind === 'open' ? t('tlOpen') : fmtDT(b.endIso)) + (c.cycleTime != null ? '\n' + t('cycle') + ': ' + fmtDur(c.cycleTime) : '');
      var gEl = s('g', { class: 'hit', tabindex: 0, role: 'button', 'data-card': c.shortLink, 'data-tip': tipText, 'aria-label': title });
      gEl.appendChild(s('rect', { x: 0, y: y, width: W, height: rowH, fill: 'transparent' }));
      var maxChars = narrow ? Math.floor(W / 7.4) : Math.floor((L - 16) / 7.2);
      var label = title.length > maxChars ? title.slice(0, Math.max(1, maxChars - 1)) + '…' : title;
      gEl.appendChild(s('text', { x: narrow ? 4 : 16, y: narrow ? y + 16 : y + 18, class: 'ink', text: label }));
      var style;
      if (b.kind === 'open') style = 'fill:url(#hatch-' + c.owner + ');stroke:' + pVar(c.owner);
      else if (b.kind === 'descoped') style = 'fill:none;stroke:var(--st-desc);stroke-dasharray:3 2';
      else style = 'fill:' + pVar(c.owner) + (b.kind === 'est' ? ';fill-opacity:.35' : '');
      gEl.appendChild(s('rect', { class: 'bar', x: bx, y: barY, width: bw, height: barH, rx: 3, style: style }));
      svg.appendChild(gEl);
      y += rowH;
    });
  });
  box.appendChild(svg);
}

// ---------- insights ----------
function renderInsights(el) {
  var sps = selectedSprints();
  el.appendChild(h('div', { class: 'view-h' }, h('h2', { text: t('v_insights') })));
  var grid = h('div', { class: 'charts' });
  el.appendChild(grid);

  // burndown
  var bp = h('div', { class: 'panel' });
  var findings = sps.map(function (sp) {
    var actual = sp.burndown.filter(function (d) { return d.remaining != null; });
    if (!actual.length) return t('burnFuture', sp.name, num(sp.committedHours));
    var prev = sp.committedHours, big = 0, bigDay = null;
    actual.forEach(function (d) { var drop = prev - d.remaining; if (drop > big) { big = drop; bigDay = d.day; } prev = d.remaining; });
    var lastD = actual[actual.length - 1], end = lastD.remaining;
    if (sp.state === 'active') return t('burnActive', sp.name, num(sp.committedHours), num(end), fmtDayKey(lastD.day));
    return bigDay ? t('burnFinding', sp.name, num(sp.committedHours), num(end), num(big), fmtDayKey(bigDay)) : t('burnFindingNone', sp.name, num(sp.committedHours), num(end));
  });
  bp.appendChild(h('h3', { text: t('burnTitle') + ': ' + findings.join(' ') }));
  bp.appendChild(h('p', { class: 'sub', text: t('burnSub') }));
  bp.appendChild(h('div', { class: 'legend' }, h('span', null, h('i'), t('actual')), h('span', null, h('i', { style: 'background:repeating-linear-gradient(90deg,var(--chart-mid) 0 4px,transparent 4px 7px)' }), t('ideal'))));
  var burns = h('div', { class: 'burns' });
  sps.forEach(function (sp) {
    var box = h('div', { class: 'chart' });
    burns.appendChild(h('div', null, h('h4', { text: sprintLabel(sp) }), box));
    drawLater(box, function (W) { drawBurn(box, W, sp); });
  });
  bp.appendChild(burns);
  grid.appendChild(bp);

  // velocity
  var vp = h('div', { class: 'panel' });
  var last = sps[sps.length - 1];
  vp.appendChild(h('h3', { text: t('velTitle') + ': ' + sps.map(function (sp) { return t('velFinding', sprintLabel(sp), num(sp.plannedHours), num(sp.doneHours), num(sp.committedHours)); }).join(' ') }));
  vp.appendChild(h('p', { class: 'sub', text: t('velSub') }));
  var series = [['planned', 'var(--chart-soft)'], ['committed', 'var(--chart-mid)'], ['done', 'var(--chart-ink)']];
  vp.appendChild(h('div', { class: 'legend' }, series.map(function (x) { return h('span', null, h('i', { class: 'box', style: 'background:' + x[1] }), t(x[0])); })));
  var vbox = h('div', { class: 'chart' });
  vp.appendChild(vbox);
  drawLater(vbox, function (W) {
    var groups = sps.map(function (sp) { return { label: sp.name, sub: sp.state === 'active' || sp.state === 'future' ? t('st_' + sp.state) : null, vals: [sp.plannedHours || 0, sp.committedHours, sp.doneHours] }; });
    drawGroupedBars(vbox, W, groups, series);
  });
  grid.appendChild(vp);

  // per person
  var pp = h('div', { class: 'panel' });
  var totals = TEAM.map(function (p) { return { p: p, v: sps.reduce(function (a, sp) { return a + ((sp.perPerson[p] || {}).doneHours || 0); }, 0) }; });
  var top = totals.slice().sort(function (a, b) { return b.v - a.v; })[0];
  pp.appendChild(h('h3', { text: t('personTitle') + ': ' + t('personFinding', top.p, num(top.v)) }));
  pp.appendChild(h('p', { class: 'sub', text: t('personSub') }));
  var pbox = h('div', { class: 'chart' });
  pp.appendChild(pbox);
  drawLater(pbox, function (W) { drawPersonBars(pbox, W, sps); });
  grid.appendChild(pp);

  // cycle histogram
  var cp = h('div', { class: 'panel' });
  var done = DATA.cards.filter(function (c) { return inSprint(c.sprint) && c.status === 'DONE'; });
  var cts = done.filter(function (c) { return c.cycleTime != null; }).map(function (c) { return c.cycleTime; }).sort(function (a, b) { return a - b; });
  var med = cts.length ? (cts.length % 2 ? cts[(cts.length - 1) / 2] : (cts[cts.length / 2 - 1] + cts[cts.length / 2]) / 2) : null;
  var never = done.filter(function (c) { return !c.startedAt; }).length;
  cp.appendChild(h('h3', { text: t('cycleTitle') + ': ' + t('cycleFinding', fmtDur(med), cts.length, never) }));
  cp.appendChild(h('p', { class: 'sub', text: t('cycleSub') }));
  var cbox = h('div', { class: 'chart' });
  cp.appendChild(cbox);
  drawLater(cbox, function (W) { drawHistogram(cbox, W, cts); });
  grid.appendChild(cp);
}
function niceMax(v) { if (v <= 0) return 1; var p = Math.pow(10, Math.floor(Math.log10(v))); var n = v / p; return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10) * p; }
function yAxis(svg, L, R, T, B, max, ticks) {
  for (var i = 0; i <= ticks; i++) {
    var v = max * i / ticks, y = B - (B - T) * i / ticks;
    svg.appendChild(s('line', { x1: L, x2: R, y1: y, y2: y, style: 'stroke:' + (i ? 'var(--grid)' : 'var(--border)') }));
    svg.appendChild(s('text', { x: L - 6, y: y + 4, 'text-anchor': 'end', text: num(v, 0) }));
  }
}
function drawBurn(box, W, sp) {
  clear(box);
  var H = 200, L = 36, R = W - 8, T = 10, B = H - 26;
  var started = sp.burndown.some(function (d) { return d.remaining != null; });
  var pts = [{ label: t('start'), remaining: started ? sp.committedHours : null, ideal: sp.committedHours }].concat(sp.burndown.map(function (d) { return { label: fmtDay(d.day + 'T12:00:00Z'), remaining: d.remaining, ideal: d.ideal }; }));
  var act = pts.filter(function (p) { return p.remaining != null; }); // in-progress sprint: actual line stops today
  var max = niceMax(sp.committedHours);
  var svg = s('svg', { width: W, height: H, viewBox: '0 0 ' + W + ' ' + H, role: 'img', 'aria-label': t('burnTitle') + ' ' + sp.name });
  yAxis(svg, L, R, T, B, max, 4);
  function X(i) { return L + (R - L) * i / (pts.length - 1); }
  function Y(v) { return B - (B - T) * v / max; }
  svg.appendChild(s('polyline', { points: pts.map(function (p, i) { return X(i) + ',' + Y(p.ideal); }).join(' '), fill: 'none', style: 'stroke:var(--chart-mid)', 'stroke-width': 2, 'stroke-dasharray': '5 4' }));
  var d = '';
  act.forEach(function (p, i) { d += (i ? ' H' + X(i) + ' V' + Y(p.remaining) : 'M' + X(i) + ',' + Y(p.remaining)); });
  if (d) svg.appendChild(s('path', { d: d, fill: 'none', style: 'stroke:var(--chart-ink)', 'stroke-width': 2, 'stroke-linejoin': 'round' }));
  var every = Math.ceil(pts.length / Math.max(2, Math.floor((R - L) / 56)));
  pts.forEach(function (p, i) {
    if (p.remaining != null) svg.appendChild(s('circle', { cx: X(i), cy: Y(p.remaining), r: 4, style: 'fill:var(--chart-ink);stroke:var(--card)', 'stroke-width': 2 }));
    if (i % every === 0 || i === pts.length - 1) svg.appendChild(s('text', { x: X(i), y: H - 6, 'text-anchor': i === 0 ? 'start' : i === pts.length - 1 ? 'end' : 'middle', text: p.label }));
    var w = (R - L) / (pts.length - 1);
    svg.appendChild(s('rect', { x: X(i) - w / 2, y: T, width: w, height: B - T, fill: 'transparent', tabindex: 0, 'data-tip': p.label + '\n' + (p.remaining != null ? t('remaining', num(p.remaining)) + '\n' : '') + t('idealTip', num(p.ideal)) }));
  });
  box.appendChild(svg);
}
function drawGroupedBars(box, W, groups, series) {
  clear(box);
  var hasSub = groups.some(function (g) { return g.sub; });
  var H = hasSub ? 238 : 220, L = 40, R = W - 8, T = 18, B = H - (hasSub ? 46 : 28);
  var max = niceMax(Math.max.apply(null, groups.map(function (g) { return Math.max.apply(null, g.vals); })));
  var svg = s('svg', { width: W, height: H, viewBox: '0 0 ' + W + ' ' + H, role: 'img', 'aria-label': t('velTitle') });
  yAxis(svg, L, R, T, B, max, 4);
  var gw = (R - L) / groups.length, bw = Math.min(48, (gw * 0.7) / series.length - 2);
  groups.forEach(function (g, gi) {
    var gx = L + gw * gi + (gw - (bw + 2) * series.length) / 2;
    g.vals.forEach(function (v, si) {
      var x = gx + si * (bw + 2), y = B - (B - T) * v / max;
      var gEl = s('g', { class: 'hit', tabindex: 0, 'data-tip': g.label + ' · ' + t(series[si][0]) + ': ' + num(v) + ' ' + t('hoursUnit') });
      gEl.appendChild(s('path', { class: 'bar', d: roundTop(x, y, bw, B - y, 4), style: 'fill:' + series[si][1] }));
      gEl.appendChild(s('text', { x: x + bw / 2, y: y - 4, 'text-anchor': 'middle', class: 'ink', text: num(v) }));
      svg.appendChild(gEl);
    });
    svg.appendChild(s('text', { x: L + gw * gi + gw / 2, y: hasSub ? H - 26 : H - 8, 'text-anchor': 'middle', text: g.label }));
    if (g.sub) svg.appendChild(s('text', { x: L + gw * gi + gw / 2, y: H - 8, 'text-anchor': 'middle', style: 'fill:var(--st-prog)', text: g.sub }));
  });
  box.appendChild(svg);
}
function roundTop(x, y, w, hgt, r) {
  if (hgt <= 0) return 'M' + x + ',' + y + 'h' + w;
  r = Math.min(r, hgt, w / 2);
  return 'M' + x + ',' + (y + hgt) + 'V' + (y + r) + 'Q' + x + ',' + y + ' ' + (x + r) + ',' + y + 'H' + (x + w - r) + 'Q' + (x + w) + ',' + y + ' ' + (x + w) + ',' + (y + r) + 'V' + (y + hgt) + 'Z';
}
function roundRight(x, y, w, hgt, r) {
  if (w <= 0) return '';
  r = Math.min(r, w, hgt / 2);
  return 'M' + x + ',' + y + 'H' + (x + w - r) + 'Q' + (x + w) + ',' + y + ' ' + (x + w) + ',' + (y + r) + 'V' + (y + hgt - r) + 'Q' + (x + w) + ',' + (y + hgt) + ' ' + (x + w - r) + ',' + (y + hgt) + 'H' + x + 'Z';
}
function drawPersonBars(box, W, sps) {
  clear(box);
  var L = 76, R = W - 44, barH = 12, gap = 2, rowH = sps.length * (barH + gap) + 14;
  var H = TEAM.length * rowH + 4;
  var max = niceMax(Math.max.apply(null, TEAM.map(function (p) { return Math.max.apply(null, sps.map(function (sp) { return (sp.perPerson[p] || {}).doneHours || 0; })); })));
  var svg = s('svg', { width: W, height: H, viewBox: '0 0 ' + W + ' ' + H, role: 'img', 'aria-label': t('personTitle') });
  TEAM.forEach(function (p, i) {
    var y = i * rowH + 6;
    svg.appendChild(s('circle', { cx: 6, cy: y + (sps.length * (barH + gap)) / 2, r: 5, style: 'fill:' + pVar(p) }));
    svg.appendChild(s('text', { x: 16, y: y + (sps.length * (barH + gap)) / 2 + 4, class: 'ink', text: p }));
    sps.forEach(function (sp, j) {
      var pv = sp.perPerson[p] || { doneHours: 0, doneCards: 0 };
      var by = y + j * (barH + gap), bw = (R - L) * pv.doneHours / max;
      var gEl = s('g', { class: 'hit', tabindex: 0, 'data-tip': p + ' · ' + sp.name + ': ' + num(pv.doneHours) + ' ' + t('hoursUnit') + ', ' + t('cards', pv.doneCards) });
      gEl.appendChild(s('rect', { x: L, y: by, width: R - L, height: barH, fill: 'transparent' }));
      gEl.appendChild(s('path', { class: 'bar', d: roundRight(L, by, bw, barH, 3), style: 'fill:' + pVar(p) + ';fill-opacity:' + [1, 0.6, 0.35][j % 3] }));
      gEl.appendChild(s('text', { x: L + bw + 6, y: by + barH - 2, text: sprintShort(sp.id) + ' ' + num(pv.doneHours) }));
      svg.appendChild(gEl);
    });
  });
  box.appendChild(svg);
}
function drawHistogram(box, W, cts) {
  clear(box);
  var bins = [[0, 1, '<1 ' + t('hoursUnit')], [1, 4, '1–4 ' + t('hoursUnit')], [4, 24, '4–24 ' + t('hoursUnit')], [24, 72, '1–3 ' + t('daysUnit')], [72, 168, '3–7 ' + t('daysUnit')], [168, Infinity, '>7 ' + t('daysUnit')]];
  var counts = bins.map(function (b) { return cts.filter(function (v) { return v >= b[0] && v < b[1]; }).length; });
  var H = 220, L = 32, R = W - 8, T = 18, B = H - 28;
  var max = niceMax(Math.max.apply(null, counts.concat([1])));
  var svg = s('svg', { width: W, height: H, viewBox: '0 0 ' + W + ' ' + H, role: 'img', 'aria-label': t('cycleTitle') });
  yAxis(svg, L, R, T, B, max, Math.min(4, max));
  var bw = (R - L) / bins.length;
  bins.forEach(function (b, i) {
    var v = counts[i], x = L + bw * i + 1, y = B - (B - T) * v / max, w = bw - 2;
    var gEl = s('g', { class: 'hit', tabindex: 0, 'data-tip': b[2] + ': ' + t('cards', v) });
    gEl.appendChild(s('rect', { x: x, y: T, width: w, height: B - T, fill: 'transparent' }));
    gEl.appendChild(s('path', { class: 'bar', d: roundTop(x, y, w, B - y, 4), style: 'fill:var(--chart-ink)' }));
    if (v) gEl.appendChild(s('text', { x: x + w / 2, y: y - 4, 'text-anchor': 'middle', class: 'ink', text: v }));
    svg.appendChild(gEl);
    svg.appendChild(s('text', { x: x + w / 2, y: H - 8, 'text-anchor': 'middle', text: b[2] }));
  });
  box.appendChild(svg);
}

// ---------- resize-driven drawing ----------
var drawers = [];
var ro = typeof ResizeObserver === 'function' ? new ResizeObserver(function (entries) {
  entries.forEach(function (en) {
    var d = drawers.filter(function (x) { return x.el === en.target; })[0];
    if (!d) return;
    var w = Math.floor(en.target.clientWidth);
    if (w > 0 && w !== d.w) { d.w = w; d.fn(w); }
  });
}) : null;
function drawLater(el, fn) {
  var d = { el: el, fn: fn, w: 0 };
  drawers.push(d);
  if (ro) ro.observe(el);
  requestAnimationFrame(function () { var w = Math.floor(el.clientWidth); if (w > 0 && w !== d.w) { d.w = w; fn(w); } });
}
function resetDrawers() { if (ro) drawers.forEach(function (d) { ro.unobserve(d.el); }); drawers = []; }

// ---------- activity ----------
var actLimit = 200;
function listLabel(l) {
  if (!l) return t('none');
  if (l.person) return l.person + (l.column ? ' · ' + t(l.column) : '');
  return l.name || t('none');
}
function cardRef(a) {
  var c = a.shortLink && cardBy[a.shortLink];
  var name = (a.kind === 'rename' ? a.newName : a.cardName) || '';
  if (c) return h('button', { type: 'button', class: 'linkbtn', 'data-card': c.shortLink, text: name });
  return h('b', { text: name });
}
function actionParts(a) {
  var map = {
    actor: h('b', { text: a.actor || '?' }), card: a.shortLink ? cardRef(a) : '', from: listLabel(a.from), to: listLabel(a.to),
    old: a.oldName || '', list: a.list ? listLabel(a.list) : (a.listName || ''), other: a.otherBoard || '?', board: a.board, type: a.type, pr: a.pr || ''
  };
  if (a.kind === 'status') { map.from = a.fromStatus || t('none'); map.to = a.toStatus || t('none'); }
  var key = 'a_' + (a.kind === 'closed' && a.pr ? 'closedPr' : a.kind);
  if (!STR.hu[key]) key = 'a_other';
  return parts(t(key), map);
}
function renderActivity(el) {
  var kinds = state.kind ? KIND_GROUPS[state.kind] : null;
  var q = fold(state.q);
  var list = DATA.activity.filter(function (a) {
    if (!inSprint(a.sprint)) return false;
    if (state.person && a.actor !== state.person) {
      var c = a.shortLink && cardBy[a.shortLink];
      if (!c || c.owner !== state.person) return false;
    }
    if (state.us) { var cc = a.shortLink && cardBy[a.shortLink]; if (!cc || (state.us === '__none' ? cc.userStory : cc.userStory !== state.us)) return false; }
    if (kinds && kinds.indexOf(a.kind) < 0) return false;
    if (q && fold([a.actor, a.cardName, a.newName, a.oldName, a.listName, a.from && listLabel(a.from), a.to && listLabel(a.to), a.fromStatus, a.toStatus, a.source, a.pr ? '#' + a.pr : ''].join(' ')).indexOf(q) < 0) return false;
    return true;
  });
  if (state.newest) list = list.slice().reverse();
  el.appendChild(h('div', { class: 'view-h' }, h('h2', { text: t('actTitle') }),
    h('span', { class: 'count' }, t('events', list.length), ' · ', h('button', { type: 'button', class: 'linkbtn', onclick: function () { state.newest = !state.newest; actLimit = 200; update(); } }, state.newest ? t('oldestFirst') : t('newestFirst')))));
  el.appendChild(h('p', { class: 'muted small', text: t('actSub') }));
  var feed = h('div', { class: 'feed' });
  var lastDay = null;
  list.slice(0, actLimit).forEach(function (a) {
    var dk = dayKey(a.ts);
    if (dk !== lastDay) { feed.appendChild(h('div', { class: 'feed-day', text: fmtDayKey(dk) })); lastDay = dk; }
    feed.appendChild(h('div', { class: 'ev' }, h('time', { datetime: a.ts, text: fmtTime(a.ts) }),
      h('div', { class: 'txt' }, actionParts(a), state.sprint === 'all' && a.source !== 'GitHub' ? h('span', { class: 'muted small', text: ' · ' + a.board }) : null, sourceChip(a.source || 'Trello'))));
  });
  if (!list.length) feed.appendChild(h('div', { class: 'empty', style: 'padding:12px', text: t('noCards') }));
  el.appendChild(feed);
  if (list.length > actLimit) el.appendChild(h('div', { class: 'more' }, h('button', { type: 'button', class: 'btn', onclick: function () { actLimit += 300; renderView(); } }, t('showMore', list.length - actLimit))));
}

// ---------- PRs ----------
function prMatches(p) {
  if (state.sprint !== 'all' && sprintBy[state.sprint].prsMerged.indexOf(p.number) < 0) return false;
  if (state.person && p.creditedAll.indexOf(state.person) < 0) return false;
  if (state.us === '__none' ? p.userStories.length : (state.us && p.userStories.indexOf(state.us) < 0)) return false;
  if (state.q && fold(p.title + ' ' + p.branch + ' #' + p.number + ' ' + p.openedBy).indexOf(fold(state.q)) < 0) return false;
  return true;
}
function renderPRs(el) {
  var prs = DATA.prs.filter(prMatches).sort(function (a, b) { return b.mergedAt.localeCompare(a.mergedAt); });
  el.appendChild(h('div', { class: 'view-h' }, h('h2', { text: t('prTitle') }), h('span', { class: 'count', text: prs.length + ' PR' })));
  el.appendChild(h('p', { class: 'muted small', text: t('prSub') }));
  var list = h('div', { class: 'pr-list' });
  prs.forEach(function (p) {
    var credited = h('span', { class: 'who' }); p.creditedAll.forEach(function (n, i) { if (i) credited.appendChild(document.createTextNode(', ')); credited.appendChild(who(n)); });
    list.appendChild(h('div', { class: 'pr' }, icon('prs', 16),
      h('div', { style: 'min-width:0' },
        h('div', { class: 'pr-t' }, h('a', { href: p.url, target: '_blank', rel: 'noopener' }, p.title), ' ', h('span', { class: 'muted', style: 'font-weight:400', text: '#' + p.number })),
        h('div', { class: 'pr-m' },
          h('span', { text: t('merged', fmtDT(p.mergedAt)) }),
          h('span', null, parts(t('creditedTo', '{x}'), { x: credited })),
          h('span', { text: t('openedBy', p.openedBy) }),
          p.mergedBy && p.mergedBy !== p.openedBy ? h('span', { text: t('mergedBy', p.mergedBy) }) : null,
          h('span', null, h('span', { class: 'add', text: '+' + num(p.additions, 0) }), ' ', h('span', { class: 'del', text: '−' + num(p.deletions, 0) })),
          h('span', { text: t('files', p.changedFiles) }),
          p.userStories.map(function (u) { return h('span', { class: 'chip', text: u }); })),
        h('div', { class: 'pr-cards' }, p.linkedCards.length ? p.linkedCards.map(function (sl) {
          var c = cardBy[sl]; return h('button', { type: 'button', class: 'card-link', 'data-card': sl }, statusDot(c.status), h('span', { text: c.name }));
        }) : h('span', { class: 'muted small', text: t('noLinked') })))));
  });
  if (!prs.length) list.appendChild(h('div', { class: 'empty', style: 'padding:12px', text: t('none') }));
  el.appendChild(list);

  var commits = DATA.commits.filter(function (c) {
    if (state.sprint !== 'all') { var sp = sprintBy[state.sprint]; if (c.ts < sp.startTs || c.ts >= sp.endTs) return false; }
    if (state.person && c.person !== state.person) return false;
    if (state.q && fold(c.subject + ' ' + c.author + ' ' + c.hash).indexOf(fold(state.q)) < 0) return false;
    return true;
  });
  var tb = h('tbody');
  commits.forEach(function (c) {
    tb.appendChild(h('tr', null, h('td', null, h('code', { text: c.hash })), h('td', { text: fmtDT(c.ts) }), h('td', { text: c.author }),
      h('td', null, c.ai ? h('span', { class: 'chip ai', text: t('ai') }) : who(c.person)),
      h('td', { text: c.pr ? '#' + c.pr : t('none') }), h('td', { class: 'wrap-c', text: c.subject })));
  });
  el.appendChild(h('details', { class: 'commits' }, h('summary', { text: t('commitsTitle', commits.length) }),
    h('div', { class: 'tbl-wrap' }, h('table', null, h('thead', null, h('tr', null, ['hash', 'date', 'author', 'credited', 'prsCol', 'subject'].map(function (k) { return h('th', { scope: 'col', text: k === 'prsCol' ? 'PR' : t(k) }); }))), tb))));
}

// ---------- drawer ----------
var drawer = document.getElementById('drawer'), scrim = document.getElementById('scrim');
var opener = null, openCard = null;
function renderMarkdown(src) {
  var lines = esc(src || '').split(/\r?\n/);
  var out = [], inList = false;
  function inline(x) { return x.replace(/\*\*([^*]+?)\*\*/g, '<strong>$1</strong>'); }
  lines.forEach(function (ln) {
    var m = /^\s*[-*]\s+(.*)$/.exec(ln);
    if (m) { if (!inList) { out.push('<ul>'); inList = true; } out.push('<li>' + inline(m[1]) + '</li>'); return; }
    if (inList) { out.push('</ul>'); inList = false; }
    out.push(ln.trim() === '' ? '<br>' : inline(ln) + '<br>');
  });
  if (inList) out.push('</ul>');
  return out.join('').replace(/(<br>){3,}/g, '<br><br>');
}
function openDrawer(sl, from) {
  var c = cardBy[sl]; if (!c) return;
  opener = from || document.activeElement; openCard = sl;
  renderDrawer();
  drawer.hidden = false; scrim.hidden = false;
  document.body.style.overflow = 'hidden';
  var btn = drawer.querySelector('.dr-close'); if (btn) btn.focus();
}
function closeDrawer() {
  if (drawer.hidden) return;
  drawer.hidden = true; scrim.hidden = true; document.body.style.overflow = '';
  var target = opener && document.contains(opener) ? opener : document.querySelector('[data-card="' + (openCard || '').replace(/[^\w-]/g, '') + '"]');
  openCard = null;
  if (target && target.focus) target.focus();
}
function renderDrawer() {
  var c = cardBy[openCard]; if (!c) return;
  clear(drawer);
  drawer.appendChild(h('div', { class: 'dr-h' },
    h('div', { style: 'flex:1;min-width:0' },
      h('div', { class: 'who small muted' }, statusDot(c.status), t(c.status), ' · ', sprintName(c.sprint), ' · ', c.issue ? '#' + c.issue.number : c.shortLink, ' · ', sourceChip(c.source || 'Trello', c)),
      h('h2', { id: 'drTitle', text: c.title })),
    h('button', { type: 'button', class: 'btn dr-close', 'aria-label': t('close'), onclick: closeDrawer }, icon('close', 16))));
  var b = h('div', { class: 'dr-b' });
  var kv = h('dl', { class: 'kv' });
  function row(k, v) { kv.appendChild(h('dt', { text: k })); kv.appendChild(h('dd', null, v)); }
  row(t('owner'), who(c.owner));
  row(t('hours'), c.estimated ? fmtH(c.hours) : t('noEstimate'));
  row(t('us'), c.userStory || t('none'));
  row(t('created'), fmtDT(c.createdAt));
  row(t('started'), fmtDT(c.startedAt));
  row(t('doneAt'), [fmtDT(c.doneAt), c.flags.indexOf('doneWithoutMove') >= 0 ? h('div', { class: 'flag', text: c.doneAt ? t('doneWithoutMove') : t('doneNoDate') }) : null]);
  row(t('cycle'), fmtDur(c.cycleTime));
  row(t('leadTime'), fmtDur(c.leadTime));
  row(t('moves'), String(c.moves) + (c.reassignments ? ' · ' + t('reassign') + ': ' + c.reassignments : ''));
  row(t('movedBy'), c.movedBy.length ? c.movedBy.join(', ') : t('none'));
  b.appendChild(kv);
  row(t('source'), sourceChip(c.source || 'Trello', c));
  var links = h('p', { style: 'display:flex;flex-wrap:wrap;gap:4px 20px' });
  if (c.issue && c.issue.url) links.appendChild(h('a', { href: c.issue.url, target: '_blank', rel: 'noopener', class: 'who' }, icon('ext', 14), t('openIssue', c.issue.number)));
  if (c.origin !== 'GitHub') links.appendChild(h('a', { href: c.url, target: '_blank', rel: 'noopener', class: 'who' }, icon('ext', 14), t('openTrello')));
  b.appendChild(links);
  var srcLabel = c.linkSource ? c.linkSource.split('+github').filter(Boolean).map(function (x) { return t('linkSrc_' + x); }).concat(/\+github$/.test(c.linkSource) ? [t('linkSrc_github')] : []).join(' + ') : '';
  b.appendChild(h('h3', { text: t('prsCol') + (srcLabel ? ' · ' + srcLabel : '') }));
  if (c.linkedPRs.length) {
    var ul = h('ul', { style: 'margin:0;padding-left:20px' });
    c.linkedPRs.forEach(function (n) { var p = prBy[n]; ul.appendChild(h('li', null, h('a', { href: p.url, target: '_blank', rel: 'noopener', text: '#' + n + ' ' + p.title }), h('span', { class: 'muted small', text: ' · ' + t('creditedTo', p.creditedAll.join(', ')) + ' · ' + fmtDay(p.mergedAt) }))); });
    b.appendChild(ul);
  } else b.appendChild(h('p', { class: 'muted small', text: t('noLinked') }));
  b.appendChild(h('h3', { text: t('description') }));
  var d = h('div', { class: 'desc', lang: 'hu' });
  if (c.desc) d.innerHTML = renderMarkdown(c.desc); else d.textContent = t('noDesc');
  b.appendChild(d);
  b.appendChild(h('h3', { text: t('history') + ' (' + c.history.length + ')' }));
  var hl = h('ol', { class: 'hist' });
  c.history.forEach(function (i) {
    var a = DATA.activity[i];
    var cls = 'k-' + (a.kind === 'status' ? 'move' : a.kind) + ((a.to && a.to.column === 'DONE') || /^done$/i.test(a.toStatus || '') ? ' k-done' : '');
    hl.appendChild(h('li', { class: cls }, h('time', { datetime: a.ts }, fmtDT(a.ts) + ' · ' + a.board + ' ', a.source === 'GitHub' ? sourceChip('GitHub') : null), actionParts(a)));
  });
  b.appendChild(hl);
  drawer.appendChild(b);
}
scrim.addEventListener('click', closeDrawer);
document.addEventListener('keydown', function (e) {
  if (e.key === 'Escape' && !drawer.hidden) { e.preventDefault(); closeDrawer(); return; }
  if (e.key === 'Tab' && !drawer.hidden) {
    var f = drawer.querySelectorAll('a[href],button,[tabindex="0"]');
    if (!f.length) return;
    var first = f[0], last = f[f.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    else if (!drawer.contains(document.activeElement)) { e.preventDefault(); first.focus(); }
  }
  if ((e.key === 'Enter' || e.key === ' ') && e.target.matches && e.target.matches('[role="button"][data-card]')) { e.preventDefault(); openDrawer(e.target.getAttribute('data-card'), e.target); }
});
document.addEventListener('click', function (e) {
  var el = e.target.closest && e.target.closest('[data-card]');
  if (el && !drawer.contains(el)) { e.preventDefault(); openDrawer(el.getAttribute('data-card'), el); }
  else if (el && drawer.contains(el)) { e.preventDefault(); openCard = el.getAttribute('data-card'); renderDrawer(); }
});

// ---------- routing & render ----------
function renderView() {
  resetDrawers(); hideTip();
  VIEWS.forEach(function (v) { var el = document.getElementById('view-' + v); el.hidden = v !== state.view; if (v !== state.view) clear(el); });
  var el = clear(document.getElementById('view-' + state.view));
  ({ board: renderBoard, table: renderTable, timeline: renderTimeline, insights: renderInsights, activity: renderActivity, prs: renderPRs })[state.view](el);
}
function update() { save(); renderHeader(); renderFilters(); renderView(); if (!drawer.hidden) renderDrawer(); }
function applyTheme() { if (state.theme === 'auto') document.documentElement.removeAttribute('data-theme'); else document.documentElement.setAttribute('data-theme', state.theme); }
function route() {
  var v = (location.hash || '').replace('#', '');
  if (VIEWS.indexOf(v) < 0) v = VIEWS.indexOf(state.view) >= 0 ? state.view : 'board';
  if (v !== state.view) actLimit = 200;
  state.view = v; update();
}
document.getElementById('langBtn').addEventListener('click', function () { state.lang = state.lang === 'hu' ? 'en' : 'hu'; update(); });
document.getElementById('themeBtn').addEventListener('click', function () { state.theme = state.theme === 'auto' ? 'light' : state.theme === 'light' ? 'dark' : 'auto'; applyTheme(); update(); });
window.addEventListener('hashchange', route);
if (['all'].concat(DATA.sprints.map(function (x) { return String(x.id); })).indexOf(String(state.sprint)) < 0) state.sprint = defaultSprint();
if (OWNERS.indexOf(state.person) < 0) state.person = '';
applyTheme();
route();
})();
