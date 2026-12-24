const assert = require('assert');
const fs = require('fs');
const path = require('path');

const source = fs.readFileSync(path.join(__dirname, '../static/app.js'), 'utf8');
const start = source.indexOf('  async function loadCalendarSlate(');
const end = source.indexOf('  window.loadCalendarSlate = loadCalendarSlate;', start);
assert(start >= 0 && end > start, 'daily slate loader is present');
const loaderSource = source.slice(start, end);

function createHarness(api) {
  const applied = [];
  const skeletons = [];
  const calls = [];
  const storage = new Map();
  const state = { calendar: { selectedDate: '', selectedEndpoint: 'all' } };
  const cache = new Map();
  let requestId = 0;
  let activeKey = null;
  let activePromise = null;
  const dependencies = {
    INITIAL_CALENDAR_PAGE_SIZE: 25,
    activeSlateRequestKey: activeKey,
    activeSlateRequestPromise: activePromise,
    api: async (...args) => {
      calls.push(args[0]);
      return api(...args);
    },
    applyCalendarSlateData: data => applied.push(data),
    clientSlateMemoryCache: {
      delete: key => cache.delete(key),
      get: key => cache.get(key),
      set: (key, value) => cache.set(key, value),
    },
    currentSlateRequestId: requestId,
    dom: { calendarMatchesFeed: {} },
    esc: value => String(value),
    getSystemTodayDateStr: () => '2026-12-24',
    isFreshClientSlateCacheEntry: entry => Date.now() - entry.cachedAt < 300000,
    isMainPyHomepagePrediction: match => match.prediction_eligible === true,
    renderShimmeringSkeletonCards: () => skeletons.push(true),
    sessionStorage: {
      getItem: key => storage.get(key) || null,
      removeItem: key => storage.delete(key),
      setItem: (key, value) => storage.set(key, value),
    },
    setTimeout: callback => {
      callback();
      return 1;
    },
    state,
    window: {},
  };
  const makeLoader = new Function('deps', `
    let {
      activeSlateRequestKey, activeSlateRequestPromise, api, applyCalendarSlateData,
      clientSlateMemoryCache, currentSlateRequestId, dom, esc, getSystemTodayDateStr,
      isFreshClientSlateCacheEntry, isMainPyHomepagePrediction, renderShimmeringSkeletonCards,
      sessionStorage, setTimeout, state, window
    } = deps;
    const INITIAL_CALENDAR_PAGE_SIZE = deps.INITIAL_CALENDAR_PAGE_SIZE;
    ${loaderSource}
    return { loadCalendarSlate };
  `);
  return { ...makeLoader(dependencies), applied, calls, skeletons };
}

(async () => {
  const eligible = {
    matches: [{ external_id: 'fixture-1', prediction_eligible: true }],
    status: 'ok',
    provider_status: 'ok',
  };
  const firstLoadHarness = createHarness(async () => (
    firstLoadHarness.calls.length === 1 ? { matches: [], status: 'ok' } : eligible
  ));
  await firstLoadHarness.loadCalendarSlate('2026-12-24', 'all');
  assert.strictEqual(firstLoadHarness.calls.length, 2, 'cold empty response triggers initial-load recovery');
  assert(!firstLoadHarness.calls[0].includes('refresh=1'), 'first request is a normal cold request');
  assert(firstLoadHarness.calls[1].includes('refresh=1'), 'recovery bypasses stale server cache');
  assert.strictEqual(firstLoadHarness.applied.length, 1, 'intermediate empty response is not rendered');
  assert.strictEqual(firstLoadHarness.applied[0], eligible, 'eligible evaluation is shown after recovery');
  assert.strictEqual(firstLoadHarness.skeletons.length, 1, 'loading skeleton is shown before evaluation completes');

  let resolveOlder;
  const newer = {
    matches: [{ external_id: 'newer', prediction_eligible: true }],
    status: 'ok',
    provider_status: 'ok',
  };
  const older = {
    matches: [{ external_id: 'older', prediction_eligible: true }],
    status: 'ok',
    provider_status: 'ok',
  };
  const overlapHarness = createHarness(url => (
    url.includes('date=2026-12-23')
      ? new Promise(resolve => { resolveOlder = resolve; })
      : Promise.resolve(newer)
  ));
  const olderRequest = overlapHarness.loadCalendarSlate('2026-12-23', 'all');
  await overlapHarness.loadCalendarSlate('2026-12-24', 'all');
  resolveOlder(older);
  await olderRequest;
  assert.deepStrictEqual(
    overlapHarness.applied.map(data => data.matches[0].external_id),
    ['newer'],
    'an older response cannot overwrite the currently selected slate',
  );

  console.log('Daily slate frontend loading checks passed.');
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
