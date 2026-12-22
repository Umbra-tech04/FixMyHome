'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const path = require('path');
const { checkBody } = require('./check-pr-body.js');

const template = fs.readFileSync(path.join(__dirname, '..', 'pull_request_template.md'), 'utf8');

test('accepted descriptions', () => {
  for (const body of ['Closes #89\r\nCloses #90', '- fixes #7', 'Refs #12 (a szűrés hátravan)', 'Nincs issue: elgépelés javítása',
    template.replace(/^Closes #$/m, 'Closes #101')]) assert.strictEqual(checkBody(body), null, body);
});

test('refused descriptions', () => {
  for (const body of ['', null, template, 'Closes #', 'lásd #89', '<!-- Closes #89 -->', 'Nincs issue:', 'Closes #89, #90', 'Closes #89 és #90']) {
    assert.ok(checkBody(body), String(body));
  }
});
