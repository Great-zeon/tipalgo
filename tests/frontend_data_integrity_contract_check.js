const fs = require('fs');
const path = require('path');
const assert = require('assert');

const app = fs.readFileSync(path.join(__dirname, '../static/app.js'), 'utf8');
const streak = app.slice(app.indexOf('function renderStreakBadges'), app.indexOf('// Render Odds Breakup Grid'));
const builder = app.slice(app.indexOf('function buildFixturePayload'), app.indexOf('// Execute Live Prediction'));
const endpointList = app.slice(app.indexOf('allEndpoints: ['), app.indexOf('// DOM Elements Cache'));
const endpointPaths = [...endpointList.matchAll(/path:\s*'([^']+)'/g)].map(match => match[1]);
const quoteSpec = app.slice(app.indexOf('const quoteSpec = {'), app.indexOf('}[path];', app.indexOf('const quoteSpec = {')));
const quoteMappedPaths = new Set([...quoteSpec.matchAll(/'([^']+)':\s*\[/g)].map(match => match[1]));
const blockedPaths = new Set([
  '/predict/correct-score', '/predict/corners-1x2', '/predict/team-to-score',
  '/predict/accumulator', '/predict/batch-scan'
]);

assert(streak.includes('No verified history'), 'empty history must be reported as unavailable');
assert(!/\{\s*result:\s*'W'\s*\}/.test(streak), 'empty history must not be filled with synthetic results');
assert(!/home_odds:\s*1\.65|draw_odds:\s*3\.80|away_odds:\s*5\.20/.test(builder), 'request builder must not invent 1X2 odds');
assert(builder.includes("getQuote('double_chance_1x')") && builder.includes("getQuote('double_chance_x2')"), 'double chance must carry its independent market quotes');
assert(app.includes('Verified bookmaker odds for this exact market are unavailable'), 'prediction actions must fail closed without exact verified quotes');
assert(app.includes("'/predict/correct-score', '/predict/corners-1x2', '/predict/team-to-score'"), 'markets without correctly wired quote fields must be blocked');
assert(endpointPaths.length === 33, `the frontend exposes exactly 33 endpoint entries (found ${endpointPaths.length})`);
assert(endpointPaths.every(endpoint => quoteMappedPaths.has(endpoint) || blockedPaths.has(endpoint)), 'every endpoint is exact-market mapped or explicitly blocked');

console.log('Frontend data integrity contract checks passed.');
