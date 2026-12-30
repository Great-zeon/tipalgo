const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');

const root = path.resolve(__dirname, '../..');
const testOrigin = 'http://localhost:8179';
const today = '2026-12-27';
const target = '2027-01-05';
const historicalDay = '2026-11-30';
const observation = '2026-12-27T12:00:00Z';
const user = { username: 'offline_qa', bankroll: 2000, subscription_status: 'active' };

function card(id, day, home = 'Example United') {
  const kickoff = day + 'T18:00:00Z';
  return {
    external_id: String(id), home_team_id: '11', away_team_id: '22', home_team: home, away_team: 'Example City',
    match: home + ' vs Example City', league_id: 'PL', league_name: 'Premier League',
    provider: 'live-football-api', fixture_status: 'scheduled', status: 'scheduled',
    match_date: kickoff, match_date_utc: kickoff, time_wat: '19:00', odds_status: 'unavailable',
    market: 'home-win', market_id: 'home-win', selection: 'Home Win', model_prob: 0.84,
    prediction_eligible: true, prediction_status: 'READY', prediction_provenance: { probability_source: 'verified' },
    top_tip: { endpoint_id: 'home-win', market: 'Home Win', label: 'Home Win', prob_pct: 84, odds: 1.19 },
    qualified_endpoints: ['home-win']
  };
}

async function verify(browser, viewport) {
  const context = await browser.newContext({ viewport, isMobile: viewport.width <= 390, hasTouch: viewport.width <= 390, permissions: ['clipboard-read', 'clipboard-write'] });
  const page = await context.newPage();
  await page.clock.setFixedTime(new Date(observation));
  await page.addInitScript(() => localStorage.setItem('tipalgo_token', 'offline-browser-test'));
  const requestedDates = [];
  const thresholds = [];
  let detailsRequests = 0;
  const savedSlips = [];
  const main = {
    ...card(10001, today),
    home_form: ['W', 'D', 'L', 'W', 'W'],
    home_venue_listed_form: ['L', 'D', 'W', 'W', 'L'],
    home_venue_scope_verified: false,
    prediction_locked: true,
    qualified_endpoints: ['home-win', 'over-1-5'],
    endpoint_tips: {
      'over-1-5': { endpoint_id: 'over-1-5', market: 'Over 1.5 Goals', label: 'Over 1.5', prob_pct: 78, odds: 1.36, qualified: true }
    },
    away_venue_form: ['D', 'L', 'W'],
    away_venue_listed_form: []
  };
  const halftime = { ...card(10004, today, 'Halftime United'), status: 'live', fixture_status: 'live',
    provider_status: 'ht', home_score: 1, away_score: 0, prediction_status: 'BLOCKED', prediction_eligible: false };
  const finished = { ...card(10005, today, 'Finished United'), status: 'finished', fixture_status: 'finished',
    home_score: 2, away_score: 0, prediction_locked: true, settlement_outcome: 'correct' };
  const historical = { ...card(10006, historicalDay, 'Historical United'), status: 'finished',
    fixture_status: 'finished', home_score: 2, away_score: 0, prediction_locked: true };
  const backtest = { ...finished, external_id: '10007', home_team: 'Backtest United',
    prediction_status: 'BACKTEST', prediction_locked: false, prediction_provenance: { probability_source: 'verified', retrospective: true } };
  const dated = card(10002, target, 'January United');
  const next = card(10003, target, 'Page Two United');
  const quote = (fixture, odds) => ({
    ...fixture, odds, odds_status: 'provider_verified', odds_provider: 'offline-fixture',
    bookmaker: 'Example Bookmaker', observed_at: observation, quote_expires_at: '2026-12-27T12:10:00Z'
  });

  await context.route('**/*', async route => {
    const url = new URL(route.request().url());
    if (url.origin !== testOrigin) return route.abort();
    const respond = json => route.fulfill({ json });
    if (url.pathname === '/') return route.fulfill({ path: path.join(root, 'static/index.html'), contentType: 'text/html' });
    if (url.pathname.startsWith('/static/')) {
      const file = path.join(root, url.pathname);
      if (fs.existsSync(file) && fs.statSync(file).isFile()) return route.fulfill({ path: file });
      return route.fulfill({ status: 404 });
    }
    if (url.pathname === '/auth/verify-session') return respond({ valid: true, user });
    if (url.pathname === '/api/calendar/daily-slate') {
      const date = url.searchParams.get('date');
      const pageNo = Number(url.searchParams.get('page') || 1);
      requestedDates.push(date);
      if (date === '2027-01-06') return respond({ selected_date: date, status: 'error',
        provider_status: 'error', provider_message: 'Offline test provider failure', matches: [], endpoints: [] });
      if (date === '2027-01-07') return respond({ selected_date: date, status: 'ok',
        provider_status: 'schedule_unconfirmed', provider_message: 'Schedule unpublished', matches: [], endpoints: [] });
      const matches = date === today ? [main, halftime, finished, backtest] : date === target ? [pageNo === 1 ? dated : next] :
        date === historicalDay ? [historical] : [];
      return respond({ status: 'ok', provider_status: 'ok', selected_date: date, active_endpoint: url.searchParams.get('endpoint') || 'all',
        matches, total_pages: date === target ? 2 : 1, page: pageNo, limit: 25,
        total_fixtures: date === target ? 26 : matches.length, endpoints: [] });
    }
    if (url.pathname === '/api/match-analytics') {
      detailsRequests += 1;
      const fixture = [main, dated, next].find(match => match.external_id === url.searchParams.get('external_id'));
      assert.ok(fixture, 'Details must request the selected provider fixture');
      const endpoint = url.searchParams.get('prediction_endpoint');
      assert.equal(endpoint, fixture === main ? 'over-1-5' : fixture.top_tip.endpoint_id);
      const tip = fixture.endpoint_tips?.[endpoint] || fixture.top_tip;
      return respond({ status: 'success', match_info: { ...fixture, prediction: tip }, probs: { home_win: 0.84 },
        standings: [{ team_name: fixture.home_team, position: 1 }],
        form_and_h2h: {
          home: { name: fixture.home_team, form: 'WWDWL' },
          away: { name: fixture.away_team, form: 'LLDWL', away_form: 'W', away_label: 'Listed side only',
            away_matches: [{ opp: 'Western Sydney Wanderers', score: '1 - 2', team_score_display: '2 - 1',
              res: 'W', kickoff_utc: '2026-12-20T08:00:00Z', fixture_id: '100985', competition: 'Example League' }] }
        },
        recommended_tickets: [{ selection: tip.label, probability: `${tip.prob_pct}%`, odds: tip.odds }],
        audit_endpoints: [
          { name: 'Home Win', category: 'outcomes', endpoint_id: 'home-win', selection: 'Home Win', model_prob: '84%' },
          { name: 'Over 1.5 Goals', category: 'goals', endpoint_id: 'over-1-5', selection: 'Over 1.5', model_prob: '78%' }
        ] });
    }
    if (url.pathname === '/api/calendar/search-team') {
      if (url.searchParams.get('query') === 'Unavailable') {
        return route.fulfill({ status: 503, json: { detail: 'Search unavailable' } });
      }
      assert.equal(url.searchParams.get('query'), 'Example');
      return respond({ matches: [main, dated], coverage: { checked_dates: [today, target], complete: true } });
    }
    if (url.pathname === '/api/slips/save') {
      savedSlips.push(route.request().postDataJSON());
      return respond({ success: true, booking_code: 'TIP-TEST01' });
    }
    if (url.pathname === '/api/banker-slate') {
      const threshold = Number(url.searchParams.get('min_prob'));
      thresholds.push(threshold);
      return respond(threshold < 0.8 ? [{ ...main, model_prob: 0.75 }] : []);
    }
    if (url.pathname === '/predict/accumulator') {
      const { target_odds } = route.request().postDataJSON();
      if (target_odds === 10) return respond({ pattern_matched: true, achieved_odds: 10,
        number_of_legs: 2, legs: [quote(dated, 2.5), quote(next, 4)] });
      return respond({ pattern_matched: false, selection_only: true, message: 'Verified bookmaker prices are unavailable.',
        legs: [next], number_of_legs: 1 });
    }
    return respond(url.pathname === '/health' ? { status: 'ok' } : []);
  });

  try {
    await page.goto(testOrigin, { waitUntil: 'domcontentloaded' });
    const feed = page.locator('#calendarMatchesFeed');
    await feed.getByText(main.home_team, { exact: true }).first().waitFor();
    const floatingSlip = page.locator('#mobileFloatingSlipPopup');
    assert.equal(await floatingSlip.isVisible(), false, 'An empty slip has no floating launcher');
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1),
      'Calendar must fit the viewport without body overflow');
    if (process.env.SPORTYMILL_QA_SCREENSHOTS) {
      await page.screenshot({ path: `${process.env.SPORTYMILL_QA_SCREENSHOTS}/calendar-${viewport.width}.png` });
    }
    await page.locator('#btnOpenFilterDrawer').click();
    if (viewport.width <= 768) {
      await page.locator('#btnToggleEndpointsTree[aria-expanded="false"]').click();
    }
    const markets = page.locator('#endpointsCheckboxTree input[type="checkbox"]');
    const marketIds = await markets.evaluateAll(inputs => inputs.map(input => input.value));
    assert.equal(marketIds.length, 33);
    assert.equal(new Set(marketIds).size, 33);
    for (const id of marketIds) {
      const row = page.locator('#endpointsCheckboxTree [data-ep-id="' + id + '"]');
      await row.click();
      assert.ok(await row.locator('input').isChecked(), id);
    }
    await page.locator('#btnClearAllEndpoints').click();
    assert.equal(await page.locator('#endpointsCheckboxTree input:checked').count(), 0);
    await page.locator('#inputFilterSearchEndpoints').fill('btts-over-2-5');
    assert.deepEqual(await markets.evaluateAll(inputs => inputs.map(input => input.value)), ['btts-over-2-5']);
    await page.locator('#inputFilterSearchEndpoints').clear();
    await page.locator('#btnCloseFilterDrawer').click();
    await page.mouse.move(0, viewport.height - 1);
    const homeOverall = feed.locator('[data-proof-key="10001::h_gen"]').first();
    const homeListed = feed.locator('[data-proof-key="10001::h_home"]').first();
    const awayVerified = feed.locator('[data-proof-key="10001::a_away"]').first();
    assert.equal(await homeOverall.locator('.em-form-text-lbl').textContent(), 'Overall');
    assert.equal(await homeListed.locator('.em-form-text-lbl').textContent(), 'Home (listed)');
    assert.equal(await awayVerified.locator('.em-form-text-lbl').textContent(), 'Away');
    assert.deepEqual(await homeOverall.locator('.em-form-pill').allTextContents(), main.home_form);
    assert.deepEqual(await homeListed.locator('.em-form-pill').allTextContents(), main.home_venue_listed_form);
    assert.deepEqual(await awayVerified.locator('.em-form-pill').allTextContents(), main.away_venue_form);
    assert.equal(await feed.getByText(halftime.home_team, { exact: true }).count(), 0);
    assert.equal(await feed.getByText(backtest.home_team, { exact: true }).count(), 0);
    assert.doesNotMatch(await feed.innerText(), /backtest pick|predictions ineligible/i);
    const shownPrice = feed.locator('[data-fx-id="10001"] .pick-trigger .em-canva-odds-badge').first();
    await shownPrice.click();
    let picks = await page.evaluate(() => JSON.parse(localStorage.getItem('sportymill_betslip')));
    assert.equal(picks[0].market_id, 'home-win');
    assert.equal(picks[0].odds, null);
    assert.equal(picks[0].reference_odds, 1.19);
    assert.equal(await page.locator('#slipTotalOdds').textContent(), '1.19');
    assert.match(await page.locator('#slipOddsLabel').textContent(), /Estimated Combined Odds/);
    const olderLeg = { ...dated, market: 'Home Win', odds: null, top_tip: { ...dated.top_tip, odds: 1.38 } };
    await page.evaluate(leg => window.addToSlip(leg), olderLeg);
    assert.equal(await page.locator('#slipTotalOdds').textContent(), '1.64');
    await page.evaluate(() => document.querySelector('#btnFloatingSlipTrigger').click());
    await page.locator('#btnCopySelections').click();
    const estimatedCopy = await page.evaluate(() => navigator.clipboard.readText());
    assert.match(estimatedCopy, /@1\.38 est\./);
    assert.match(estimatedCopy, /Estimated combined odds: 1\.64/);
    await page.evaluate(leg => window.addToSlip(leg), olderLeg);
    if (viewport.width < 920) await page.locator('#btnCloseBetslip').click();
    await shownPrice.click();

    await page.locator('#btnViewModeGrid').click();
    const alternativePrice = feed.locator('[data-fx-id="10001"] button.grid-odds-val[data-pick-endpoint="over-1-5"]').first();
    await alternativePrice.click();
    picks = await page.evaluate(() => JSON.parse(localStorage.getItem('sportymill_betslip')));
    assert.equal(picks[0].market_id, 'over-1-5');
    assert.equal(picks[0].model_prob, .78);
    assert.equal(picks[0].odds, null);
    assert.equal(picks[0].reference_odds, 1.36);
    await alternativePrice.locator('xpath=ancestor::*[@data-fx-id]').locator('.btn-card-view-analytics').click();
    await page.locator('#heroSinglePickMarket').getByText('Over 1.5', { exact: true }).waitFor();
    assert.equal(await page.locator('#heroSinglePickProb').textContent(), '78%');
    assert.equal(await page.locator('#heroSinglePickOdd').textContent(), 'Model ref @1.36');
    await page.locator('#btnAnalyticsHeroTopPick').click();
    assert.deepEqual(await page.evaluate(() => JSON.parse(localStorage.getItem('sportymill_betslip'))), []);
    await page.locator('#btnBackToOverview').click();

    assert.equal(await feed.getByText(halftime.home_team, { exact: true }).count(), 0);
    assert.equal(await feed.getByText(backtest.home_team, { exact: true }).count(), 0);
    await page.locator('#btnViewModeTable').click();
    await feed.getByText(finished.home_team, { exact: true }).first().waitFor();
    assert.equal(await feed.getByRole('button', { name: 'Prediction Won' }).count(), 1);
    await page.locator('#calDropdownTriggerBox').click();
    await page.locator('#btnCalMenuNextMonth').click();
    await page.locator('#calDaysGrid [data-date="2027-01-05"]').click();
    await feed.getByText(dated.home_team, { exact: true }).first().waitFor();
    await feed.getByRole('button', { name: 'Next page' }).click();
    await feed.getByText(next.home_team, { exact: true }).first().waitFor();
    await feed.locator('.btn-grid-details, .btn-card-view-analytics').filter({ visible: true }).first().click();
    await page.locator('#endpointsAuditTable').getByText('Home Win', { exact: true }).first().waitFor();
    await page.locator('#endpointsAuditTable').getByText('Over 1.5 Goals', { exact: true }).waitFor();
    await page.locator('#btnAnalyticsHeroTopPick').click();
    const detailLegs = await page.evaluate(() => JSON.parse(localStorage.getItem('sportymill_betslip')));
    assert.equal(detailLegs.length, 1);
    assert.equal(detailLegs[0].external_id, next.external_id);
    assert.equal(detailLegs[0].market_id, 'home-win');
    assert.equal(detailLegs[0].odds, null);
    assert.equal(detailLegs[0].reference_odds, 1.19);
    assert.equal(await floatingSlip.isVisible(), viewport.width <= 919, 'Only a populated mobile slip has a floating launcher');
    await page.locator('#btnAnalyticsHeroTopPick').click();
    assert.equal(detailsRequests, 2);
    const form = page.locator('#footyFormComparisonTables');
    await form.getByText('WWDWL', { exact: false }).first().waitFor();
    const awayForm = form.getByText('Away results (listed)', { exact: false });
    await awayForm.click();
    await form.getByText('Western Sydney Wanderers', { exact: false }).waitFor();
    assert.equal(await form.locator('.form-match-result strong').textContent(), '2 - 1');
    assert.match(await form.locator('.form-match-evidence small').textContent(), /2026-12-20.*#100985/);
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1),
      'Match Details must fit the viewport without body overflow');
    if (process.env.SPORTYMILL_QA_SCREENSHOTS) {
      await page.screenshot({ path: `${process.env.SPORTYMILL_QA_SCREENSHOTS}/details-${viewport.width}.png` });
    }

    await page.evaluate(() => window.switchTab('view-calendar'));
    await page.locator('#calDropdownTriggerBox').click();
    await page.locator('#calDaysGrid [data-date="2027-01-06"]').click();
    await feed.getByText('Offline test provider failure', { exact: true }).waitFor();
    await page.locator('#calDropdownTriggerBox').click();
    await page.locator('#calDaysGrid [data-date="2027-01-07"]').click();
    await feed.getByText('Schedule not confirmed', { exact: true }).waitFor();
    if (viewport.width >= 1024) {
      for (const day of [1, 2, 3, 4, ...Array.from({ length: 24 }, (_, i) => i + 8)]) {
        const date = `2027-01-${String(day).padStart(2, '0')}`;
        await page.locator('#calDropdownTriggerBox').click();
        const cell = page.locator(`#calDaysGrid [data-date="${date}"]`);
        const request = page.waitForResponse(res =>
          res.url().includes('/api/calendar/daily-slate') && new URL(res.url()).searchParams.get('date') === date);
        await cell.click();
        await request;
        await feed.getByText('No Matches Scheduled', { exact: true }).waitFor();
      }
    }

    await page.locator('#calDropdownTriggerBox').click();
    await page.locator('#btnCalMenuPrevMonth').click();
    await page.locator('#btnCalMenuPrevMonth').click();
    await page.locator('#calDaysGrid [data-date="' + historicalDay + '"]').click();
    await feed.getByText(historical.home_team, { exact: true }).first().waitFor();
    assert.ok(requestedDates.includes(historicalDay));

    await page.locator('#inputCalendarSearchTeam').fill('Example');
    await feed.getByText(dated.home_team, { exact: true }).first().waitFor();
    await feed.getByText(main.home_team, { exact: true }).first().waitFor();
    await page.locator('#inputCalendarSearchTeam').fill('Unavailable');
    await feed.getByText('Team search unavailable', { exact: true }).waitFor();
    assert.equal(await feed.getByText(dated.home_team, { exact: true }).count(), 0);

    await page.locator('#inputCalendarSearchTeam').fill('Example');
    await feed.getByText(dated.home_team, { exact: true }).first().waitFor();
    await page.locator('#calDropdownTriggerBox').click();
    const checkedDate = page.locator(`#calDaysGrid [data-date="${historicalDay}"]`);
    assert.match(await checkedDate.getAttribute('class'), /has-fixtures/);
    await page.locator('#btnCalMenuNextMonth').click();
    const dateAfterSearch = page.locator('#calDaysGrid [data-date="2026-12-25"]');
    assert.doesNotMatch(await dateAfterSearch.getAttribute('class'), /has-fixtures/);
    await dateAfterSearch.press('Enter');
    await feed.getByText('No Matches Scheduled', { exact: true }).waitFor();
    assert.equal(await page.locator('#inputCalendarSearchTeam').inputValue(), '');

    await page.evaluate(() => window.switchTab('view-bankers'));
    await page.locator('#bankersSlateGrid').getByText('No 80%+ Bankers Today', { exact: true }).waitFor();
    await page.locator('#bankerThresholdPills [data-prob="0.70"]').click();
    await page.locator('#bankersSlateGrid .btn-banker-add-slip').click();
    assert.ok(thresholds.includes(0.7));
    await page.evaluate(() => window.switchTab('view-accumulator'));
    await page.locator('#btnGenerateAccuTicket').click();
    await page.locator('#btnLoadAccuToSlip').click();
    await page.evaluate(() => {
      document.querySelector('#btnFloatingSlipTrigger').click();
    });
    await page.locator('#betslipSidebar').getByText('Odds unavailable', { exact: true }).first().waitFor();
    await page.locator('#btnCopySelections').click();
    const copied = await page.evaluate(() => navigator.clipboard.readText());
    assert.match(copied, /January|Page Two/);
    assert.match(copied, /Combined bookmaker odds unavailable/);

    await page.locator('#btnQuickSaveSlip').click();
    await page.waitForFunction(() => JSON.parse(localStorage.getItem('sportymill_saved_slips') || '[]')
      .some(slip => slip.booking_code === 'TIP-TEST01'));
    assert.equal(savedSlips.length, 1);
    assert.equal(savedSlips[0].stake, 0);
    assert.equal(savedSlips[0].potential_payout, 0);
    await page.locator('#btnClearSlip').click();
    if (viewport.width < 1024) await page.locator('#btnCloseBetslip').click();
    await page.locator('#accuTargetOdds').fill('10');
    await page.locator('#btnGenerateAccuTicket').click();
    await page.locator('#accuTicketDisplay').getByText('Combined odds: 10.00', { exact: true }).waitFor();
    await page.locator('#btnLoadAccuToSlip').click();
    await page.evaluate(() => document.querySelector('#btnFloatingSlipTrigger').click());
    assert.equal(await page.locator('#slipTotalOdds').textContent(), '10.00');
    assert.equal(await page.locator('#betslipSidebar #slipStakeInput').count(), 0);
    assert.doesNotMatch(await page.locator('#betslipSidebar').innerText(), /potential (gross|profit)|print slip/i);
    await page.locator('#btnCopySelections').click();
    const pricedCopy = await page.evaluate(() => navigator.clipboard.readText());
    assert.match(pricedCopy, /Combined odds: 10.00/);
    assert.doesNotMatch(pricedCopy, /Gross:|Profit:|Stake:/);
    assert.ok(requestedDates.includes(target));
    const rejected = await page.evaluate(leg => window.addToSlip(leg), {
      ...quote(main, 2), match_date_utc: '2026-12-27T11:00:00Z'
    });
    assert.equal(rejected, false);
    const expired = { ...quote(main, 2), quote_expires_at: observation };
    await page.evaluate(leg => window.addToSlip(leg), expired);
    assert.equal(await page.locator('#slipTotalOdds').textContent(), 'Unavailable');
    if (viewport.width >= 1024) {
      const endpointResponse = page.waitForResponse(response =>
        response.url().includes('/api/calendar/daily-slate') &&
        new URL(response.url()).searchParams.get('endpoint') === 'home-win');
      await page.locator('#btnDropdownEndpoints').click();
      const menu = page.locator('#navDropdownEndpoints');
      assert.equal(await menu.locator('#topNavGrand').isVisible(), true);
      await menu.locator('[data-endpoint-target="home-win"]').click();
      assert.equal((await (await endpointResponse).json()).active_endpoint, 'home-win');
    }
    console.log(`PASS ${viewport.width}×${viewport.height} · calendar, lifecycle, search, Details, Banker, Accu-Forge, copy and quote arithmetic`);
  } catch (err) {
    await page.screenshot({ path: `/tmp/sportymill-core-${viewport.width}-failure.png` });
    throw err;
  } finally {
    await context.close();
  }
}

async function verifyReturnVisit(browser) {
  const context = await browser.newContext({ viewport: { width: 375, height: 812 } });
  const page = await context.newPage();
  await page.clock.setFixedTime(new Date(observation));
  await page.addInitScript(() => localStorage.setItem('tipalgo_token', 'offline-browser-test'));
  const withCachedForm = fixture => {
    const form = ['W', 'D', 'L', 'W', 'D'];
    const details = form.map(result => ({ result, history_synced_at: '2026-12-27T09:00:00Z' }));
    for (const key of ['home_form', 'away_form', 'home_venue_listed_form', 'away_venue_listed_form']) {
      fixture[key] = form;
      fixture[key + '_details'] = details;
    }
    return fixture;
  };
  const eligible = withCachedForm(card(55501, today, 'Saved United'));
  const early = { ...withCachedForm(card(55502, today, 'Already Started FC')), match_date_utc: today + 'T13:00:00Z' };
  const current = withCachedForm(card(55503, today, 'Refreshed United'));
  let calls = 0;
  const historyChecks = [];
  let phase = 'initial';
  let finish;
  let wait = new Promise(resolve => { finish = resolve; });
  await context.route('**/*', async route => {
    const url = new URL(route.request().url());
    if (url.origin !== testOrigin) return route.abort();
    if (url.pathname === '/') return route.fulfill({ path: path.join(root, 'static/index.html'), contentType: 'text/html' });
    if (url.pathname.startsWith('/static/')) {
      const file = path.join(root, url.pathname);
      return fs.existsSync(file) && fs.statSync(file).isFile()
        ? route.fulfill({ path: file }) : route.fulfill({ status: 404 });
    }
    if (url.pathname === '/auth/verify-session') return route.fulfill({ json: { valid: true, user } });
    if (url.pathname === '/api/calendar/hydrate-forms') {
      historyChecks.push(...route.request().postDataJSON().fixtures);
      return route.fulfill({ json: { forms: {} } });
    }
    if (url.pathname !== '/api/calendar/daily-slate') return route.fulfill({ json: {} });
    calls++;
    if (phase !== 'initial') await wait;
    const matches = phase === 'initial' ? [eligible, early] : phase === 'failure' ? [] : [current];
    return route.fulfill({ json: {
      status: phase === 'failure' ? 'error' : 'ok',
      provider_status: phase === 'failure' ? 'error' : 'ok',
      provider_message: phase === 'failure' ? 'Provider unavailable' : '',
      selected_date: today, active_endpoint: 'all', matches, total_fixtures: matches.length, endpoints: []
    } });
  });

  try {
    await page.goto(testOrigin);
    await page.getByText('Saved United', { exact: true }).first().waitFor();
    assert.equal(calls, 1);
    await page.evaluate(() => sessionStorage.clear());
    await page.clock.setFixedTime(new Date('2026-12-27T15:00:00Z'));
    phase = 'failure';
    await page.reload({ waitUntil: 'domcontentloaded' });
    const preview = page.getByRole('region', { name: 'Saved schedule' });
    await preview.getByText('Saved United vs Example City', { exact: true }).waitFor();
    assert.equal(await preview.getByText(/Already Started FC/).count(), 0);
    assert.equal(await preview.getByRole('button').count(), 0);
    assert.equal(await preview.locator('time').first().getAttribute('datetime'), eligible.match_date_utc);
    assert.doesNotMatch(await preview.innerText(), /84%|Home Win/);
    finish();
    await preview.getByText(/Refresh unavailable/).waitFor();
    assert.equal(calls, 2);
    phase = 'updated';
    wait = new Promise(resolve => { finish = resolve; });
    await preview.getByRole('button', { name: 'Retry schedule' }).click();
    await preview.getByText(/Checking current fixtures/).waitFor();
    finish();
    await page.getByText('Refreshed United', { exact: true }).first().waitFor();
    assert.equal(await preview.count(), 0);
    assert.equal(await page.locator('#calendarMatchesFeed.calendar-schedule-enter').count(), 1);
    assert.equal(calls, 3);
    assert.equal(historyChecks.length, 0, 'A completed sample is reused during passive Calendar visits');
    const historyRequest = page.waitForResponse(res => res.url().endsWith('/api/calendar/hydrate-forms'));
    await page.locator('#calendarMatchesFeed .btn-grid-details, #calendarMatchesFeed .btn-card-view-analytics')
      .filter({ visible: true }).first().click();
    await historyRequest;
    assert.deepEqual(historyChecks.map(item => [item.external_id, item.refresh_history]), [[current.external_id, true]]);
    await page.evaluate(() => {
      sessionStorage.clear();
      history.replaceState(null, '', '/');
    });
    await page.clock.setFixedTime(new Date('2026-12-27T19:01:00Z'));
    wait = new Promise(resolve => { finish = resolve; });
    await page.reload({ waitUntil: 'domcontentloaded' });
    await page.getByRole('status').filter({ hasText: 'Loading fixtures' }).waitFor();
    assert.equal(await preview.count(), 0);
    finish();
    console.log('PASS three-hour return, expired kickoffs, outage, retry and saved-schedule cutoff');
  } finally {
    finish();
    await context.close();
  }
}

(async () => {
  const browser = await chromium.launch({ channel: 'chrome', headless: true });
  try {
    await verify(browser, { width: 1440, height: 900 });
    await verify(browser, { width: 390, height: 844 });
    await verify(browser, { width: 375, height: 812 });
    await verifyReturnVisit(browser);
  } finally {
    await browser.close();
  }
})().catch(err => { console.error(err); process.exitCode = 1; });
