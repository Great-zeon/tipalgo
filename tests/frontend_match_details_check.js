// Run the production renderers against the IDs actually present in index.html.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const app = fs.readFileSync(__dirname + '/../static/app.js', 'utf8');
const html = fs.readFileSync(__dirname + '/../static/index.html', 'utf8');
const elements = new Map([...html.matchAll(/\bid="([^"]+)"/g)].map(([, id]) =>
  [id, { style: {}, classList: { add() {}, remove() {}, toggle() {} }, setAttribute() {}, querySelectorAll: () => [] }]));
const context = vm.createContext({
  document: { getElementById: id => elements.get(id), querySelector: () => null },
  state: { calendar: {}, personalityMode: 'PROFESSIONAL' }, getClubBadge: () => ''
});
function section(start, end) {
  const i = app.indexOf(start);
  const j = app.indexOf(end, i);
  assert(i >= 0 && j > i);
  return app.slice(i, j);
}
vm.runInContext(section('function esc(s)', '// Fractional Kelly') +
  section('function selectedAnalyticsFixture', 'function openMatchAnalytics') +
  section('function isUpcomingSlipFixture', 'function addToSlip') +
  section('function renderMatchAnalytics', '// TACTICAL FOOTBALL PITCH'), context);
const sameTeams = ['1', '2'].map(external_id => ({external_id, home_team: 'A', away_team: 'B'}));
assert.equal(context.selectedAnalyticsFixture({getAttribute: () => '2'}, sameTeams), sameTeams[1]);
context.renderMatchAnalytics({
  match_info: { home_team: 'A', away_team: 'B', prediction_status: 'READY', home_lambda: 2, away_lambda: 1 },
  probs: { home_win: .66, draw: .21, away_win: .13, over_2_5: .57, cards_over_35: .62 },
  model_totals: { cards: 4.1 },
  form_and_h2h: { home: {name: 'A', form: 'WWDWW'}, away: { name: 'B', form: 'DLLDW' } },
  recommended_tickets: [{selection: 'A or Draw', probability: '87%'}],
  audit_endpoints: [
    { name: 'Double Chance', selection: 'A or Draw', category: 'outcomes', model_prob: '87%' },
    { name: 'Over 2.5', selection: 'Over 2.5 Goals', category: 'goals', model_prob: '57%' }
  ]
});
assert.equal(elements.get('footyOver25Pct').textContent, '57%');
assert.equal(elements.get('footyCardsPct').textContent, '62%');
assert.match(elements.get('footyFormComparisonTables').innerHTML, /WWDWW/);
assert.match(elements.get('footyGoalsMatrixWrap').textContent, /2.00 xG/);
const table = elements.get('endpointsAuditTable');
assert.match(table.innerHTML, /A or Draw/);
assert.match(table.innerHTML, /Over 2.5 Goals/);
assert.doesNotMatch(table.innerHTML, /FAIR ODDS|NaN|null|undefined/);
context.renderAuditTable('goals');
assert.doesNotMatch(table.innerHTML, /A or Draw/);
assert.match(table.innerHTML, /Over 2.5 Goals/);
console.log('Match detail rendering checks passed');

// Simulate the initial calendar call, including delayed and stale responses.
async function checkRecovery() {
  const ready = { matches: [{ prediction_eligible: true }] };
  const pending = { matches: [{ prediction_eligible: false }] };
  const applied = [];
  let calls = 0;
  Object.assign(context, {
    dom: { calendarMatchesFeed: {} }, currentSlateRequestId: 0,
    activeSlateRequestKey: null, activeSlateRequestPromise: null,
    clientSlateMemoryCache: new Map(), isFreshClientSlateCacheEntry: () => false,
    getSystemTodayDateStr: () => 'today', renderShimmeringSkeletonCards() {},
    readSavedCalendarSchedule: () => null, saveCalendarSchedule() {},
    renderCalendarMatchesFeed() {}, setTimeout: fn => fn(),
    isMainPyHomepagePrediction: m => m.prediction_eligible,
    applyCalendarSlateData(data) {
      context.state.calendar.data = data;
      applied.push(data);
    },
    api: async () => ++calls === 3 ? ready : pending
  });
  vm.runInContext(section('const INITIAL_CALENDAR_PAGE_SIZE', 'window.loadCalendarSlate ='), context);
  await context.loadCalendarSlate('today');
  assert.equal(calls, 3);
  assert.equal(applied.at(-1), ready);
  calls = 0;
  context.api = async () => { calls++; return pending; };
  await context.loadCalendarSlate('today');
  assert.equal(calls, 4);
  assert.equal(pending.recheckingPredictions, false);
  calls = 0;
  context.setTimeout = fn => { context.currentSlateRequestId++; fn(); };
  await context.loadCalendarSlate('today');
  assert.equal(calls, 1);
  console.log('Automatic recovery and cancellation checks passed');
}
checkRecovery().catch(err => { console.error(err); process.exitCode = 1; });
