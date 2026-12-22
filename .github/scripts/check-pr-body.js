'use strict';
// Fails a pull request whose description does not say which issue it belongs to (AGENTS.md → Ágak, commitok, pull requestek).
// Accepted, each on its own line: "Closes #12" (also Fixes/Resolves), "Refs #12", or "Nincs issue: <indok>".

const HELP = 'Írd a PR leírásába, külön sorba: "Closes #<szám>" (issue-nként egy sor), részmunkánál "Refs #<szám>", '
  + 'issue nélküli munkánál "Nincs issue: <indok>". Lásd AGENTS.md → Ágak, commitok, pull requestek.';

/** Returns the error text, or null if the description is fine. */
function checkBody(body) {
  const lines = String(body || '').replace(/<!--[\s\S]*?-->/g, '').split(/\r?\n/).map(l => l.trim().replace(/^[-*]\s+/, ''));
  const several = lines.find(l => /^(closes|fixes|resolves)\s+#\d+\s*(,|és\b|and\b)\s*#\d+/i.test(l));
  if (several) return `A "${several}" sor csak az első issue-t zárja le. ${HELP}`;
  if (lines.some(l => /^(closes|fixes|resolves|refs)\s+#[1-9]\d*\b/i.test(l) || /^nincs issue:\s*\S/i.test(l))) return null;
  return `A leírásból hiányzik az issue. ${HELP}`;
}

module.exports = { checkBody };

if (require.main === module) {
  const error = checkBody(process.env.PR_BODY);
  if (error) { console.log(`::error title=PR-leírás::${error}`); process.exit(1); }
  console.log('A PR leírása rendben.');
}
