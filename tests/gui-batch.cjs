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
const archive = 'artifacts-' + 'd'.repeat(32) + '.tar.gz';
const config = {
  algorithm: {name: 'ppo', device: 'cpu'},
  environment: {scenario: 'protected_cross', duration_s: 108, decision_s: 6},
  training: {policy_seeds: [11], traffic_seeds: [101,102,103,104,105,106], episodes: 6},
  validation: {traffic_seeds: [23]}, evaluation: {traffic_seeds: [24,25]}
};
const review = {
  job_id: jobId, attempt: attemptId, predecessor: null, definition_id: 'e'.repeat(64), variant: 2,
  project: 'test-project', region: 'us-central1', bucket: 'test-output',
  files: {'plan.json': JSON.stringify({resolved: config}), 'config.yaml': JSON.stringify(config),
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

const shell = `<!doctype html><meta charset="utf-8"><link rel="stylesheet" href="/batch.css">
  <div id="toolbar"><button id="anchor">Local</button></div><script>
  window.esc = value => {
    const node = document.createElement('span');
    node.textContent = value ?? '';
    return node.innerHTML.replaceAll('"', '&quot;').replaceAll("'", '&#39;');
  };
  </script><script src="/batch.js"></script>
  <script>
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
  let capabilities, currentOverride, modeAfterRead, checked = false;
  const receipt = {review, review_sha256: approval, state: 'PREPARED', local_verified: false,
                   updated: '2026-01-01T00:00:00Z'};
  await page.route('**/*', async route => {
    const req = route.request(), url = new URL(req.url());
    const session = req.headers()['x-junctionrl-batch-session'];
    const expected = req.method() === 'POST' && capabilities.live ? capabilities.session : undefined;
    if (session !== expected) errors.push('Incorrect session header on ' + url.pathname);
    if (url.origin === origin) {
      const p = url.pathname;
      if (p === '/') return route.fulfill({contentType: 'text/html', body: shell});
      if (['/batch.js', '/batch.css'].includes(p)) return route.fulfill({path: path.join(gui,p)});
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
          case 'list': return send({jobs: [receipt]});
          case 'current': {
            const reply = send(currentOverride ?? receipt);
            if (modeAfterRead) capabilities = modeAfterRead;
            return reply;
          }
          case 'history': return send({attempts: [receipt]});
          case 'submit': receipt.state = 'SUBMISSION_UNKNOWN'; return send(receipt);
          case 'refresh': receipt.state = 'RUNNING'; return send(receipt);
          case 'cancel': receipt.state = 'CANCEL_REQUESTED'; return send(receipt);
          case 'open': return send({indices:[0]});
          case 'retry':
            return send({...receipt, state:'PREPARED', review_sha256:'9'.repeat(64),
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
  const actions = () => calls.filter(([a]) => !['list', 'current', 'history', 'prepare'].includes(a));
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
  await button('Submit').waitFor();
  assert.deepEqual(actions().at(-1), ['retry', ids]);
  assert.equal(actions().length, 6);
  const successor = await button('Page').textContent();
  assert.ok(successor.includes('jr-' + '8'.repeat(32)));
  assert.ok(successor.includes(attemptId));
  assert.ok(successor.includes('9'.repeat(64)));
  // Exercise the live UI entirely against Playwright interception. No server,
  // provider, account, credentials or external network is involved.
  for (const [id, state] of [['Submit','PREPARED'], ['Cancel','RUNNING']]) {
    const action = id.toLowerCase();
    const initial = actions().length;
    for (const branch of ['mode changed','session changed','mode changed after read','session changed after read',
                          'digest changed','attempt changed','resources changed','approved']) {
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
  assert.deepEqual(errors, []);
});
