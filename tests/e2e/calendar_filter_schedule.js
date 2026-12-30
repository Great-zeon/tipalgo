const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');

const root = path.resolve(__dirname, '../..');
const origin = 'http://localhost:8179';
const date = '2026-12-31';
const savedKey = 'sportymill_saved_schedule_v3';

function fixture(external_id, home_team, provider_competition_id) {
  return {
    external_id, home_team, away_team: 'City', country: 'England', provider_competition_id,
    match_date_utc: date + 'T18:00:00Z', fixture_status: 'scheduled',
    prediction_status: 'READY', prediction_eligible: true,
    prediction_provenance: { probability_source: 'offline-model' },
    top_tip: { endpoint_id: 'home-win', label: 'Home Win', prob_pct: 72 },
    qualified_endpoints: ['home-win']
  };
}

async function verify(browser, viewport) {
  const context = await browser.newContext({ viewport });
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  await page.clock.setFixedTime(new Date(date + 'T10:00:00Z'));
  await page.addInitScript(() => localStorage.setItem('tipalgo_token', 'offline-browser-test'));
  const fixtures = [fixture('10001', 'United', 1), fixture('10002', 'Rovers', 2)];

  await context.route('**/*', async route => {
    const url = new URL(route.request().url());
    if (url.origin !== origin) return route.abort();
    if (url.pathname === '/') return route.fulfill({ path: path.join(root, 'static/index.html'), contentType: 'text/html' });
    if (url.pathname.startsWith('/static/')) {
      const file = path.join(root, url.pathname);
      return fs.existsSync(file) && fs.statSync(file).isFile() ? route.fulfill({ path: file }) : route.fulfill({ status: 404 });
    }
    if (url.pathname === '/auth/verify-session') {
      return route.fulfill({ json: { valid: true, user: { username: 'offline_qa', subscription_status: 'active' } } });
    }
    if (url.pathname === '/api/calendar/daily-slate') {
      const matches = url.searchParams.has('league_key') ? [] : fixtures;
      return route.fulfill({ json: {
        status: 'ok', provider_status: 'ok', selected_date: date, active_endpoint: 'all',
        eligibility_filtered: true, dates_covered: [date], matches, total_fixtures: matches.length,
        endpoints: [], leagues: [{ id: 'england::1', name: 'League One', count: 1 }]
      } });
    }
    return route.fulfill({ json: [] });
  });

  try {
    await page.goto(origin, { waitUntil: 'domcontentloaded' });
    const feed = page.locator('#calendarMatchesFeed');
    await feed.locator('[data-fx-id="10002"]').first().waitFor();
    const saved = () => page.evaluate(key => JSON.parse(localStorage.getItem(key)), savedKey);
    const unfiltered = await saved();
    assert.deepEqual(unfiltered.fixtures.map(match => match.home), ['United', 'Rovers']);

    await page.locator('#btnOpenFilterDrawer').click();
    const filtered = page.waitForResponse(response => response.url().includes('league_key=england%3A%3A1'));
    await page.locator('#calendarLeagueDropdown').selectOption('england::1');
    await filtered;
    await feed.locator('.calendar-empty-state-card').waitFor();
    await page.locator('#btnCloseFilterDrawer').click();
    await page.locator('#calDropdownTriggerBox').press('Enter');
    const available = await page.locator(`#calDaysGrid [data-date="${date}"]`).getAttribute('class');
    assert.deepEqual(
      { available: /\bhas-fixtures\b/.test(available), schedule: await saved() },
      { available: true, schedule: unfiltered },
      'A filter with no matches must preserve the confirmed date and saved schedule'
    );
  } finally {
    await context.close();
  }
}

(async () => {
  const browser = await chromium.launch({ channel: 'chrome' });
  try {
    for (const viewport of [{ width: 1440, height: 900 }, { width: 390, height: 844 }]) {
      await verify(browser, viewport);
      console.log(`PASS Calendar filter recovery at ${viewport.width} × ${viewport.height}`);
    }
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
