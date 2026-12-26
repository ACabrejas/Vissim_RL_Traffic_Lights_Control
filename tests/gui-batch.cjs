'use strict';
// Run node --test tests/gui-batch.cjs with Playwright and Edge on Windows
// or Playwright Chromium on other systems. All HTTP requests are intercepted.
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const {chromium} = require('playwright');

const gui = path.join(__dirname, '..', 'src', 'junctionrl', 'gui');
const origin = 'http://127.0.0.1:43210';
const jobId = 'b'.repeat(32);
const attemptId = 'jr-' + 'a'.repeat(32);
const approval = 'c'.repeat(64);
const digest = '5'.repeat(64);
const budget = {enabled:true, revision:2, currency:'EUR', limit:'5', committed:'3.75',
  remaining:'1.25', estimated:'1.25', assumptions:'900 seconds plus storage',
  allowed:true, approval, reason:null};
const unknown = {...budget, estimated:null, assumptions:null, approval:null, allowed:false,
  reason:'A gross estimate in the billing currency is required.'};
const disabled = {...budget, enabled:false, allowed:false, approval:null, reason:'Cloud spending is off.'};
const archive = 'artifacts-' + 'd'.repeat(32) + '.tar.gz';
const config = {
  algorithm: {name: 'ppo', device: 'cpu'},
  environment: {scenario: 'protected_cross', duration_s: 108, decision_s: 6},
  training: {policy_seeds: [11], traffic_seeds: [101,102,103,104,105,106], episodes: 6},
  validation: {traffic_seeds: [23]}, evaluation: {traffic_seeds: [24,25]}
};
const resources = {
  allocation:{nodes:1, cpus:1, memory_mib:3072, machine_type:'e2-standard-2'},
  wall_time_limit_seconds:900, minimum_free_bytes:64 * 1024 ** 2,
  max_job_storage_bytes:100_000_000_000, estimated_wall_seconds:600,
  estimated_output_bytes:1_000_000, warnings:['The mounted volume check cannot verify cloud quotas.']
};
const review = {
  job_id: jobId, attempt: attemptId, predecessor: null, definition_id: 'e'.repeat(64), variant: 2,
  project: 'test-project', region: 'us-central1', bucket: 'test-output',
  files: {'plan.json': JSON.stringify({resolved: config, resources}), 'config.yaml': JSON.stringify(config),
          'run.sh': '# Offline fixture'},
  job: {
    taskGroups: [{taskSpec: {
      runnables: [{container: {imageUri: 'us-central1-docker.pkg.dev/test-project/repo/demo@sha256:' + '1'.repeat(64)}}],
      computeResource: {cpuMilli: 1000, memoryMib: 3072}, maxRunDuration: '900s', maxRetryCount: 0
    }}],
    allocationPolicy: {instances: [{policy: {machineType: 'e2-standard-2'}}],
                       serviceAccount: {email: 'worker@test-project.iam.gserviceaccount.com'}}
  }
};

const definition = {
  definitionId: review.definition_id,
  variants: [9, 6].map(decision_s => ({
    label: decision_s + ' s', config: {...config, environment: {...config.environment, decision_s}}
  }))
};
const target = {
  project: review.project, region: review.region, bucket: review.bucket,
  image: review.job.taskGroups[0].taskSpec.runnables[0].container.imageUri,
  service_account: review.job.allocationPolicy.serviceAccount.email
};

const styles = ['style','workbench','jobs','batch'].map(name => '/' + name + '.css');
const shell = `<!doctype html><meta charset="utf-8">
  ${styles.map(url => '<link rel="stylesheet" href="'+url+'">').join('')}
  <div id="toolbar"><button id="anchor">Local</button></div><script>
  window.esc = value => {
    const node = document.createElement('span');
    node.textContent = value ?? '';
    return node.innerHTML.replaceAll('"', '&quot;').replaceAll("'", '&#39;');
  };
  </script><script src="/batch.js"></script>
  <script>
  window.Workbench = {settings: () => { window.closedBeforeSettings = !document.querySelector('dialog[open]'); }};
  window.ready = Promise.all([
    Batch.historyButton(document.getElementById('toolbar')),
    Batch.reviewButton(document.getElementById('anchor'), ${JSON.stringify(definition)}, () => true)
  ]);
  </script>`;

test('Batch history and explicit actions stay behind the capability gate', async t => {
  const browser = await chromium.launch({
    channel: process.platform === 'win32' ? 'msedge' : undefined,
    args: ['--disable-gpu', '--disable-background-networking']
  });
  t.after(() => browser.close());
  const page = await browser.newPage({serviceWorkers: 'block'});
  page.setDefaultTimeout(3500);
  const errors = [], calls = [];
  page.on('pageerror', e => errors.push(e.message));
  let loseRefresh = false;
  let capabilities, currentOverride, modeAfterRead, checked = false;
  const receipt = {review, review_sha256: digest, budget, state: 'PREPARED', local_verified: false,
                   updated: '2026-01-01T00:00:00Z'};
  await page.route('**/*', async route => {
    const req = route.request(), url = new URL(req.url());
    const session = req.headers()['x-junctionrl-batch-session'];
    const expected = req.method() === 'POST' && capabilities.live ? capabilities.session : undefined;
    if (session !== expected) errors.push('Incorrect session header on ' + url.pathname);
    if (url.origin === origin) {
      const p = url.pathname;
      if (p === '/') return route.fulfill({contentType: 'text/html', body: shell});
      if (p === '/batch.js' || styles.includes(p)) return route.fulfill({path: path.join(gui,p)});
      if (p === '/batch-capabilities' && req.method() === 'GET') {
        checked = true;
        return route.fulfill({json: capabilities});
      }
      if (p.startsWith('/batch/') && req.method() === 'POST') {
        const action = p.slice(7), data = req.postDataJSON();
        if (!checked) errors.push('Missing capability check before ' + p);
        checked = false;
        calls.push([action, data]);
        const send = body => route.fulfill({json: {...body, live: capabilities.live}});
        switch (action) {
          case 'prepare': return send(receipt);
          case 'quote':
            receipt.budget = {...receipt.budget, estimated:data.amount, assumptions:data.assumptions};
            return send(receipt);
          case 'list': return send({jobs: [receipt]});
          case 'current': {
            const reply = send(currentOverride ?? receipt);
            if (modeAfterRead) capabilities = modeAfterRead;
            return reply;
          }
          case 'history': return send({attempts: [receipt]});
          case 'submit': receipt.state = 'SUBMISSION_UNKNOWN'; return send(receipt);
          case 'reconcile':
            receipt.budget = {...disabled, committed:'2.5', remaining:'2.5', can_reconcile_locally:false};
            return send(receipt);
          case 'refresh':
            if (loseRefresh) { loseRefresh = false; return route.abort(); }
            receipt.state = 'RUNNING';
            return send(receipt);
          case 'cancel': receipt.state = 'CANCEL_REQUESTED'; return send(receipt);
          case 'open': return send({indices:[0]});
          case 'retry':
            return send({...receipt, budget:unknown, state:'PREPARED', review_sha256:'9'.repeat(64),
                         review:{...review, predecessor:attemptId, attempt:'jr-' + '8'.repeat(32)}});
          case 'retrieve':
            Object.assign(receipt, {local_verified: true, archive, archive_sha256: 'f'.repeat(64)});
            return send(receipt);
        }
      }
    }
    errors.push('Unexpected request ' + req.method() + ' ' + req.url());
    return route.abort();
  });

  const button = id => page.locator('#batch' + id);
  const click = id => button(id).click();
  const blocked = async id => !await button(id).isVisible() || !await button(id).isEnabled();
  const actions = () => calls.filter(([a]) => !['list', 'current', 'history', 'prepare','quote'].includes(a));
  async function reopen() {
    await page.goto(origin);
    await click('History');
    await button('Dialog').waitFor();
  }

  const offline = {enabled:true, live:false, simulated:false};
  const live = {enabled:true, live:true, simulated:false, session:'s'.repeat(43)};
  const ids = {jobId, attemptId};
  for (capabilities of [
    {...offline, enabled:false}, {...offline, enabled:'true'}, {enabled:true, simulated:false},
    {enabled:true, live:false}, {enabled:true, live:true}, {...live, simulated:'false'},
    {...offline, simulated:'true'}, {...live, simulated:true}, {...live, session:undefined},
    {...live, session:'too-short'}, {...offline, session:live.session}
  ]) {
    await page.goto(origin);
    await page.evaluate(() => window.ready);
    assert.equal(await button('History').isVisible(), false);
    assert.equal(await button('Review').isVisible(), false);
    assert.deepEqual(calls, []);
  }
  capabilities = offline;
  for (const state of ['PREPARED','RUNNING','FAILED','SUCCEEDED']) {
    receipt.state = state;
    await reopen();
    await page.locator('.batchState').waitFor();
    for (const id of ['Submit','Refresh','Cancel','Retry','Retrieve']) {
      assert.ok(await blocked(id), id + ' exposed in offline mode');
    }
  }
  assert.deepEqual(actions(), []);
  receipt.state = 'PREPARED';
  // A local estimate is permitted even with both spending and transport off.
  receipt.budget = {...unknown, enabled:false};
  await page.setViewportSize({width:375,height:812});
  await reopen();
  await click('Estimate');
  const fits = () => page.locator('#batchDialog .job-body').evaluate(el => el.scrollWidth <= el.clientWidth);
  assert.ok(await fits());
  const assumptions = '900 s <img src=x> & storage';
  await button('Assumptions').fill(assumptions);
  for (const amount of ['0','-1','0.0000001','1e2']) {
    await button('Amount').fill(amount);
    await click('SaveEstimate');
    assert.ok(await button('Amount').evaluate(input => !input.validity.valid));
  }
  await button('Amount').fill('1.25');
  await click('SaveEstimate');
  await button('Estimate').waitFor();
  assert.deepEqual(calls.filter(([a]) => a === 'quote'), [['quote', {...ids, review_sha256:digest,
    currency:'EUR', amount:'1.25', assumptions}]]);
  const panel = page.locator('.batchBudget');
  assert.ok((await panel.innerText()).includes(assumptions));
  assert.equal(await panel.locator('img').count(),0);
  assert.ok(await fits());
  await page.setViewportSize({width:1280,height:820});
  assert.ok(await blocked('Submit'));
  capabilities = live;
  // A legacy review is readable, but lacks the runtime storage guard.
  receipt.budget = budget;
  const legacy = structuredClone(receipt);
  legacy.review.files['plan.json'] = JSON.stringify({resolved:config});
  for (const [state, action] of [['PREPARED','Submit'],['FAILED','Retry']]) {
    currentOverride = {...legacy, state};
    await reopen();
    await page.getByText(/legacy receipt/).waitFor();
    assert.ok(await blocked(action));
  }
  currentOverride = undefined;
  for (const [view,reason] of [
    [undefined,'Spending details unavailable'],[unknown,unknown.reason],[disabled,'Cloud spending · Off'],
    [{...disabled,committed:null,remaining:null,reason:'Ledger unavailable'},'Ledger unavailable'],
    [{...budget,limit:'0',committed:'0',remaining:'0',approval:null,allowed:false,
      reason:'Zero limit'},'Zero limit'],
    [{...disabled,assumptions:'Covered by promotional credits'},'Cloud spending · Off'],
    [{...budget,approval:null},'Submission blocked'],
    [{...budget,revision:-1},'Saved settings revision · Unknown'],
    [{...budget,revision:'2'},'Saved settings revision · Unknown'],
    [{...budget,remaining:null},'Unknown'],
    [{...budget,allowed:false,approval:null,estimated:'1.250001',reason:'Over allowance'},'Over allowance']
  ]) {
    receipt.budget = view;
    await reopen();
    await page.locator('.batchState').waitFor();
    assert.ok((await button('Page').innerText()).includes(reason));
    assert.ok(await blocked('Submit'));
  }
  receipt.budget = disabled;
  receipt.state = 'FAILED';
  await reopen();
  await page.locator('.batchState').waitFor();
  assert.ok(await blocked('Retry'));
  await click('Settings');
  assert.equal(await page.evaluate(() => window.closedBeforeSettings),true);
  assert.deepEqual(actions(), []);
  receipt.state = 'RUNNING';
  await reopen();
  await button('Refresh').waitFor();
  assert.ok(await button('Cancel').isEnabled());
  receipt.state = 'PREPARED';
  receipt.budget = {...budget,estimated:'1.249999'};
  await reopen();
  await button('Submit').waitFor();
  assert.deepEqual(actions(), []);
  receipt.budget = budget;
  capabilities = {enabled:true, live:false, simulated:true};
  await page.goto(origin);
  await click('Review');
  const field = name => page.locator('#batchForm [name="' + name + '"]');
  await field('variant').selectOption('2');
  for (const [name,value] of Object.entries(target)) await field(name).fill(value);
  assert.match(await button('Science').innerText(), /6 s/);
  assert.match(await button('Science').innerText(), /101, 102, 103, 104, 105, 106/);
  await click('Prepare');
  await button('Submit').waitFor();
  assert.deepEqual(calls.filter(([a]) => a === 'prepare'), [['prepare', {definition, variant:2, target}]]);
  assert.deepEqual(actions(), []);
  assert.match(await button('Page').textContent(), /Variant 2/);
  assert.ok((await button('Page').textContent()).includes(definition.definitionId));

  await reopen();
  await button('Submit').waitFor();
  assert.ok(calls.some(([a,d]) => a === 'current' && d.jobId === jobId));
  assert.ok(calls.some(([a,d]) => a === 'history' && d.jobId === jobId));
  assert.deepEqual(actions(), []);
  await click('Submit');
  await button('Confirm').waitFor();
  assert.deepEqual(actions(), []);
  await click('Back');
  assert.deepEqual(actions(), []);
  await click('Submit');
  await click('Confirm');
  await button('Refresh').waitFor();
  assert.deepEqual(actions(), [['submit', {...ids, approved_sha256: approval}]]);

  await reopen();
  await button('Refresh').waitFor();
  for (const id of ['Submit','Retry','Cancel','Retrieve']) assert.ok(await blocked(id), id);
  assert.equal(actions().length, 1);
  await click('Refresh');
  await click('Cancel');
  await button('Confirm').waitFor();
  assert.deepEqual(actions().at(-1), ['refresh', ids]);
  await click('Confirm');
  await page.getByText('Cancellation requested.', {exact:false}).first().waitFor();
  assert.deepEqual(actions().slice(1), [['refresh', ids], ['cancel', ids]]);
  assert.ok(await blocked('Cancel'));

  // Success can win the cancellation race. Opening a stored receipt is passive.
  receipt.state = 'SUCCEEDED';
  await reopen();
  assert.ok(await blocked('Open'));
  await button('Archive').fill('../' + archive);
  assert.ok(await button('Retrieve').isDisabled());
  await button('Archive').fill(archive);
  assert.equal(actions().length, 3);
  await click('Retrieve');
  await page.getByText('Verified locally', {exact:false}).first().waitFor();
  assert.deepEqual(actions().at(-1), ['retrieve', {...ids, archive}]);
  assert.ok((await button('Page').textContent()).includes(receipt.archive_sha256));

  await click('Open');
  await click('Back');
  assert.equal(actions().length, 4);
  await click('Open');
  await Promise.all([
    page.waitForRequest(req => req.isNavigationRequest() && req.resourceType() === 'document'),
    click('Confirm')
  ]);
  await page.waitForURL(origin + '/#library');
  await button('History').waitFor();
  assert.deepEqual(actions().at(-1), ['open', ids]);

  // Replay the other cancellation outcome. Retry creates a separate review.
  Object.assign(receipt, {state:'CANCELLED', local_verified:false});
  delete receipt.archive;
  delete receipt.archive_sha256;
  await reopen();
  await click('Retry');
  await button('Confirm').waitFor();
  assert.equal(actions().length, 5);
  await click('Confirm');
  await button('Estimate').waitFor();
  assert.ok(await blocked('Submit'));
  assert.match(await panel.innerText(), /EUR 3\.75/);
  assert.match(await panel.innerText(), /Unknown/);
  assert.deepEqual(actions().at(-1), ['retry', ids]);
  assert.equal(actions().length, 6);
  const successor = await button('Page').textContent();
  assert.ok(successor.includes('jr-' + '8'.repeat(32)));
  assert.ok(successor.includes(attemptId));
  assert.ok(successor.includes('9'.repeat(64)));
  // Exercise the live UI entirely against Playwright interception. No server,
  // provider, account, credentials or external network is involved.
  for (const [id, state] of [['Submit','PREPARED'], ['Cancel','RUNNING']]) {
    receipt.budget = id === 'Cancel' ? disabled : budget;
    const action = id.toLowerCase();
    const initial = actions().length;
    for (const branch of ['mode changed','session changed','mode changed after read','session changed after read',
                          'digest changed','attempt changed','resources changed',
                          ...(id === 'Submit' ? ['off','reconfigured','requote'] : []),'approved']) {
      receipt.state = state;
      capabilities = live;
      await reopen();
      await click(id);
      const submit = button('Confirm'), match = button('Match'), cost = button('Cost');
      await submit.waitFor();
      assert.ok(await submit.isDisabled());
      const text = await button('Dialog').innerText();
      assert.ok(!text.includes(live.session));
      assert.match(text, /cost|charg|spend/i);
      if (id === 'Submit') {
        for (const value of ['EUR 1.25','EUR 3.75','Remaining of EUR 5',budget.assumptions]) {
          assert.ok(text.includes(value),value);
        }
      }
      for (const value of ['e2-standard-2','3072','900s',attemptId, ...Object.values(target)]) {
        assert.ok(text.includes(value), 'Missing review detail ' + value);
      }
      if (branch === 'approved') {
        await match.fill(attemptId);
        assert.ok(await submit.isDisabled());
        await cost.check();
        assert.ok(await submit.isEnabled());
        await match.fill('jr-' + '0'.repeat(32));
        assert.ok(await submit.isDisabled());
        await click('Back');
        await click(id);
        assert.equal(await match.inputValue(), '');
        assert.equal(await cost.isChecked(), false);
        assert.ok(await submit.isDisabled());
      }
      await cost.check();
      assert.ok(await submit.isDisabled());
      await match.fill(attemptId);
      assert.ok(await submit.isEnabled());
      assert.equal(actions().length, initial);
      if (branch === 'mode changed') capabilities = offline;
      if (branch === 'mode changed after read') modeAfterRead = offline;
      if (branch === 'session changed') capabilities = {...live, session:'t'.repeat(43)};
      if (branch === 'session changed after read') modeAfterRead = {...live, session:'t'.repeat(43)};
      if (branch === 'resources changed') {
        const changed = structuredClone(receipt);
        changed.review.job.taskGroups[0].taskSpec.maxRunDuration = '1800s';
        currentOverride = changed;
      }
      if (branch === 'digest changed') currentOverride = {...receipt, review_sha256:'0'.repeat(64)};
      if (branch === 'off') currentOverride = {...receipt,budget:disabled};
      if (branch === 'reconfigured') currentOverride = {...receipt,budget:{...budget,revision:4}};
      if (branch === 'requote') currentOverride = {...receipt,budget:{...budget,approval:'2'.repeat(64)}};
      if (branch === 'attempt changed') currentOverride = {...receipt, review:{...review, attempt:'jr-' + '0'.repeat(32)}};
      const start = calls.length;
      await click('Confirm');
      if (branch !== 'approved') {
        await page.locator('#batchDialog [role=alert]').waitFor();
        assert.deepEqual(calls.slice(start), ['mode changed','session changed'].includes(branch)
          ? [] : [['current', {jobId}]]);
        modeAfterRead = currentOverride = undefined;
      } else {
        await button('Refresh').waitFor();
        const payload = id === 'Submit' ? {...ids, approved_sha256:approval} : ids;
        assert.deepEqual(calls.slice(start), [['current', {jobId}], [action, payload]]);
        assert.equal(actions().length, initial + 1);
      }
    }
  }
  // A local reservation can be released offline, even with spending disabled.
  capabilities = offline;
  Object.assign(receipt, {state:'PREPARED', budget:{...disabled, can_reconcile_locally:true}});
  await reopen();
  await click('Reconcile');
  currentOverride = {...receipt, state:'STAGING'};
  const beforeStaging = calls.length;
  await click('Confirm');
  await page.getByText(/reviewed attempt has changed/).waitFor();
  assert.deepEqual(calls.slice(beforeStaging), [['current',{jobId}]]);
  currentOverride = undefined;
  await reopen();
  await click('Reconcile');
  const beforeRelease = calls.length;
  await click('Confirm');
  await button('Reconcile').waitFor({state:'detached'});
  await button('Estimate').waitFor();
  assert.deepEqual(calls.slice(beforeRelease), [['current',{jobId}], ['reconcile',ids]]);
  assert.ok(await blocked('Submit'));

  // Staging and uncertain outcomes must never unlock a replacement attempt.
  capabilities = live;
  receipt.budget = budget;
  for (const state of ['STAGING','SUBMISSION_UNKNOWN','CANCEL_FAILED','CANCEL_UNCERTAIN',
                       'CANCEL_REQUESTED','CANCELLATION_IN_PROGRESS']) {
    receipt.state = state;
    const before = actions().length;
    await reopen();
    await page.locator('.batchState').waitFor();
    for (const id of ['Reconcile','Submit','Cancel','Retry','Retrieve','Open'])
      assert.ok(await blocked(id), state + ' exposed ' + id);
    assert.equal(await blocked('Refresh'), state === 'STAGING');
    assert.equal(actions().length, before);
  }

  // Losing a refresh response is not evidence of a failed job.
  receipt.state = 'SUBMISSION_UNKNOWN';
  await reopen();
  const beforeRefresh = actions().length;
  loseRefresh = true;
  await click('Refresh');
  await page.getByText(/outcome is unknown/i).first().waitFor();
  await click('Reload');
  await button('Refresh').waitFor();
  assert.ok(await blocked('Retry') && await blocked('Submit'));
  assert.deepEqual(actions().slice(beforeRefresh), [['refresh',ids]]);

  // Permission or allowance can disappear while the retry prompt is open.
  receipt.state = 'FAILED';
  for (const changed of [disabled, {...budget, committed:'5', remaining:'0', allowed:false, approval:null}]) {
    await reopen();
    await click('Retry');
    currentOverride = {...receipt, budget:changed};
    const before = calls.length;
    await click('Confirm');
    await page.getByText(/requires enabled spending/).waitFor();
    assert.deepEqual(calls.slice(before), [['current',{jobId}]]);
    currentOverride = undefined;
  }

  await reopen();
  await click('Retry');
  const beforeRetry = calls.length;
  await click('Confirm');
  await button('Estimate').waitFor();
  assert.deepEqual(calls.slice(beforeRetry), [['current',{jobId}], ['retry',ids]]);
  assert.ok(await blocked('Submit'));
  assert.match(await panel.innerText(), /Unknown/);

  // Spending off still permits retrieval. Recheck identity before transfer.
  Object.assign(receipt, {state:'SUCCEEDED', budget:disabled, local_verified:false});
  await reopen();
  await button('Archive').fill(archive);
  currentOverride = {...receipt, review:{...review, attempt:'jr-' + '0'.repeat(32)}};
  assert.match(await button('ArchiveHelp').innerText(), /transfer charges.*spending is off/i);
  const beforeTransfer = calls.length;
  await click('Retrieve');
  await page.getByText(/reviewed attempt has changed/).waitFor();
  assert.deepEqual(calls.slice(beforeTransfer), [['current',{jobId}]]);
  currentOverride = undefined;
  await reopen();
  await button('Archive').fill(archive);
  await click('Retrieve');
  await button('Open').waitFor();
  assert.deepEqual(actions().at(-1), ['retrieve',{...ids,archive}]);
  assert.ok(await blocked('Retrieve'));

  // Unversioned evidence remains usable, without inferring a generation.
  assert.match(await button('Current').innerText(), /generation.*unknown/i);
  receipt.archive_generation = '9007199254740993';
  await reopen();
  await button('Open').waitFor();
  const proof = await button('Current').innerText();
  for (const value of [review.bucket, attemptId, archive, receipt.archive_generation, receipt.archive_sha256])
    assert.ok(proof.includes(value), value);
  await click('Open');
  currentOverride = {...receipt, archive_generation:'9007199254740994'};
  const beforeTrust = calls.length;
  await click('Confirm');
  await page.getByText(/verified archive changed/).waitFor();
  assert.deepEqual(calls.slice(beforeTrust), [['current',{jobId}]]);
  currentOverride = undefined;

  // An incomplete verification record must not unlock local import.
  capabilities = offline;
  receipt.archive_generation = 9007199254740992;
  await reopen();
  await page.locator('.batchState').waitFor();
  assert.ok(await blocked('Open'));
  receipt.archive_generation = null;
  receipt.archive_sha256 = 'f'.repeat(63);
  await reopen();
  await page.locator('.batchState').waitFor();
  assert.ok(await blocked('Open'));
  assert.ok(await blocked('Retrieve'));
  assert.deepEqual(errors, []);
});

test('Batch tabs share a stale review, lose one reply and recover one reservation', async t => {
  const browser = await chromium.launch({
    channel: process.platform === 'win32' ? 'msedge' : undefined,
    args: ['--disable-gpu', '--disable-background-networking']
  });
  t.after(() => browser.close());
  const context = await browser.newContext({serviceWorkers:'block'});
  context.setDefaultTimeout(5000);
  const mode = {enabled:true, live:true, simulated:false, session:'z'.repeat(43)};
  const receipt = {review, review_sha256:digest, budget, state:'PREPARED', local_verified:false};
  const ledger = new Map(), calls = [], errors = [];
  let racing = false;
  const snapshots = [];
  await context.route('**/*', async route => {
    const req = route.request(), url = new URL(req.url()), p = url.pathname;
    if (url.origin === origin) {
      if (p === '/') return route.fulfill({contentType:'text/html', body:shell});
      if (p === '/batch.js' || styles.includes(p)) return route.fulfill({path:path.join(gui,p)});
      if (p === '/batch-capabilities') return route.fulfill({json:mode});
      if (req.method() === 'POST' && req.headers()['x-junctionrl-batch-session'] === mode.session) {
        const send = body => route.fulfill({json:{...body, live:true}});
        calls.push([p, req.postDataJSON()]);
        if (p === '/batch/list') return send({jobs:[receipt]});
        if (p === '/batch/history') return send({attempts:[receipt]});
        if (p === '/batch/current') {
          if (!racing) return send(receipt);
          // Both checks must finish against the same snapshot before either write.
          snapshots.push(send);
          if (snapshots.length === 2) {
            racing = false;
            await Promise.all(snapshots.map(reply => reply(structuredClone(receipt))));
          }
          return;
        }
        if (p === '/batch/submit') {
          if (ledger.has(attemptId)) return route.fulfill({status:400,
            json:{error:'Batch job busy. Reopen the current attempt.'}});
          ledger.set(attemptId, budget.estimated);
          receipt.state = 'SUBMISSION_UNKNOWN';
          receipt.budget = {...budget, allowed:false, approval:null, committed:'5', remaining:'0'};
          return route.abort();
        }
      }
    }
    errors.push(p);
    return route.abort();
  });
  const tabs = await Promise.all([context.newPage(), context.newPage()]);
  async function confirmView(tab) {
    await tab.goto(origin);
    await tab.click('#batchHistory');
    const revision = 'Saved settings revision · ' + receipt.budget.revision;
    await tab.locator('.batchBudget').getByText(revision,{exact:true}).waitFor();
    await tab.click('#batchSubmit');
    await tab.locator('.batchBudget').getByText(revision,{exact:true}).waitFor();
    const text = await tab.locator('#batchDialog').innerText();
    for (const value of ['LIVE','credits',review.bucket,attemptId,'EUR 1.25'])
      assert.ok(text.includes(value), value);
    await tab.fill('#batchMatch',attemptId);
    await tab.check('#batchCost');
  }
  await confirmView(tabs[0]);
  // Isolate revision drift. Even the old approval hash and allowance match.
  receipt.budget = {...budget,revision:3};
  const beforeRevision = calls.length;
  await tabs[0].click('#batchConfirm');
  const stale = tabs[0].locator('#batchDialog [role=alert]');
  await stale.waitFor();
  assert.match(await stale.innerText(),/revision 2 to 3.*No submission sent.*Reopen history/);
  const updated = tabs[0].locator('.batchBudget');
  await updated.getByText('Saved settings revision · 3',{exact:true}).waitFor();
  assert.match(await updated.innerText(),/EUR 1\.25/);
  assert.equal(await tabs[0].locator('#batchConfirm,#batchCost,#batchMatch,#batchSubmit').count(),0);
  assert.deepEqual(calls.slice(beforeRevision),[['/batch/current',{jobId}]]);
  assert.equal(ledger.size,0);
  assert.equal(calls.filter(([p]) => p === '/batch/submit').length,0);
  // At desktop zoom the header, alert and footer can exceed the viewport.
  // Keep the reviewed revision readable, then use the keyboard to start over.
  const tab = tabs[0];
  await tab.setViewportSize({width:512,height:300});
  const revision = updated.getByText('Saved settings revision · 3',{exact:true});
  await revision.scrollIntoViewIfNeeded();
  const inside = el => {
    const rect = el.getBoundingClientRect(), dialog = el.closest('dialog').getBoundingClientRect();
    return rect.top >= dialog.top && rect.bottom <= dialog.bottom && rect.left >= dialog.left && rect.right <= dialog.right;
  };
  assert.ok(await revision.evaluate(inside));
  assert.ok(await tab.locator('#batchDialog .job-body').evaluate(el=>el.clientHeight>=80));
  await stale.focus();
  await stale.press('Tab');
  const reload=tab.locator('#batchReload');
  assert.ok(await reload.evaluate(el=>el===document.activeElement));
  assert.ok(await reload.evaluate(inside));
  await reload.press('Enter');
  await tab.setViewportSize({width:1280,height:800});
  await tabs[0].click('#batchSubmit');
  await updated.getByText('Saved settings revision · 3',{exact:true}).waitFor();
  assert.equal(await tabs[0].inputValue('#batchMatch'),'');
  assert.equal(await tabs[0].isChecked('#batchCost'),false);
  assert.ok(await tabs[0].isDisabled('#batchConfirm'));
  await tabs[0].fill('#batchMatch',attemptId);
  await tabs[0].check('#batchCost');
  // A second session's saved settings arrive through the shared receipt.
  receipt.budget = {...disabled, revision:4};
  await tabs[0].click('#batchConfirm');
  await tabs[0].getByText(/No submission sent/).waitFor();
  assert.equal(calls.filter(([p]) => p === '/batch/submit').length, 0);
  assert.equal(ledger.size, 0);

  receipt.budget = {...budget, revision:5, approval:'7'.repeat(64)};
  await Promise.all(tabs.map(confirmView));
  racing = true;
  await Promise.all(tabs.map(tab => tab.click('#batchConfirm')));
  const alerts = await Promise.all(tabs.map(async tab => {
    const alert = tab.locator('#batchDialog [role=alert]');
    await alert.waitFor();
    return alert.innerText();
  }));
  assert.ok(alerts.some(text => /busy.*Reopen/.test(text)));
  assert.ok(alerts.some(text => /outcome is unknown/.test(text)));
  for (const tab of tabs) {
    await tab.click('#batchReload');
    await tab.locator('#batchRefresh').waitFor();
    assert.equal(await tab.locator('#batchSubmit,#batchRetry,#batchReconcile').count(), 0);
  }
  const posts = calls.filter(([p]) => p === '/batch/submit');
  assert.equal(posts.length, 2);
  for (const [, body] of posts)
    assert.deepEqual(body, {jobId, attemptId, approved_sha256:'7'.repeat(64)});
  assert.deepEqual([...ledger], [[attemptId,'1.25']]);
  assert.deepEqual(errors, []);
});
