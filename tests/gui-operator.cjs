'use strict';
// Set PYTHON to an experiment-enabled interpreter, and PYTHONPATH to src for development.
// node --test tests/gui-operator.cjs. OPERATOR_CAPTURE optionally receives screenshots.
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const os = require('node:os');
const fs = require('node:fs/promises');
const { spawn } = require('node:child_process');
const { once } = require('node:events');
const { createInterface } = require('node:readline');
const { chromium, expect } = require('playwright/test');

const serverScript = String.raw`
import sys
def deny(*args):
    print("Forbidden operation", file=sys.stderr, flush=True)
    raise RuntimeError("Fixture execution disabled")
def audit(event, args):
    if event in {"subprocess.Popen", "os.system", "os.exec", "os.posix_spawn",
                 "socket.connect", "socket.getaddrinfo", "socket.sendto"}:
        deny()
sys.addaudithook(audit)
from junctionrl.gui import main, runner
runner.submit = runner.cancel = runner.recover = deny
main(["--no-browser", "--port", "0", "--workspace", sys.argv[1]])
`;

const captures = process.env.OPERATOR_CAPTURE;
let browser;

test.before(async () => {
  browser = await chromium.launch({
    channel: process.platform === 'win32' ? 'msedge' : undefined,
    args: ['--disable-background-networking', '--disable-gpu', '--proxy-server=http://127.0.0.1:1',
      '--proxy-bypass-list=127.0.0.1', '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1'],
  });
  if (captures) console.log('Browser', browser.version());
});
test.after(async () => browser?.close());

async function fixture(t, width = 1280) {
  const workspace = await fs.mkdtemp(path.join(os.tmpdir(), 'operator-'));
  const server = spawn(process.env.PYTHON || 'python', ['-B', '-u', '-c', serverScript, workspace], {
    cwd: workspace, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'],
  });
  const closed = once(server, 'close');
  const lines = createInterface({input: server.stdout});
  let log = '';
  server.stderr.on('data', part => { log += part; });
  const context = await browser.newContext({ serviceWorkers: 'block', reducedMotion: 'reduce',
    viewport: { width, height: width < 600 ? 844 : 800 } });
  const errors = [];
  t.after(async () => {
    await context.close();
    lines.close();
    server.kill();
    await closed;
    const jobs = await fs.readdir(path.join(workspace, 'jobs')).catch(error => {
      if (error.code !== 'ENOENT') throw error;
      return [];
    });
    await fs.rm(workspace, {recursive: true, force: true});
    assert.deepEqual(jobs, []);
    assert.doesNotMatch(log, /Forbidden operation/);
    assert.deepEqual(errors, []);
  });
  const [url] = await Promise.race([
    once(lines, 'line', {signal: AbortSignal.timeout(15000)}),
    closed.then(() => { throw Error(log); }),
  ]);
  assert.match(url, /^http:\/\/127\.0\.0\.1:\d+\/$/);
  const state = { submissions: [], job: null, source: null, failStudies: false };
  const allowed = new Set(['/validate', '/study/preview', '/drafts', '/prepare', '/budget/read']);
  await context.route('**/*', async route => {
    const req = route.request(), target = new URL(req.url()), p = target.pathname;
    const reply = (json, status = 200) => route.fulfill({json, status});
    if (target.origin === new URL(url).origin) {
      if (req.method() === 'GET') {
        if (p === '/studies' && state.failStudies) return reply({error:'Fixture index unavailable'}, 503);
        if (state.job) {
          if (p === '/jobs') return reply(state.other ? [state.other,state.job] : [state.job]);
          if (state.other && p === '/jobs/' + state.other.id) return reply(state.other);
          if (state.other && p === '/logs/' + state.other.id) return reply({stdout:'Other fixture',stderr:''});
          if (p === '/jobs/' + state.job.id) return reply(state.job);
          if (p === '/logs/' + state.job.id) return reply({stdout:'Fixture complete', stderr:''});
        }
        if (state.source) {
          if (p === '/runs') return reply(['Starter study', state.source.name]);
          if (p === '/catalog/1' || p === '/data/1') return reply(state.source);
        }
        return route.continue();
      }
      if (req.method() === 'POST') {
        if (allowed.has(p)) return route.continue();
        if (p === '/submit' && state.confirm) {
          const body = req.postDataJSON();
          state.submissions.push(body);
          state.job = completed(body);
          return reply({id: body.jobId});
        }
        if (p === '/results') {
          if (state.source && req.postDataJSON().jobId === (state.other || state.job)?.id)
            return reply({indices:[1], available:1, total:1});
          return reply({error:'Fixture result missing'}, 404);
        }
      }
    }
    errors.push(req.method() + ' ' + target.href);
    return route.abort();
  });
  context.on('page', tab => {
    tab.setDefaultTimeout(5500);
    tab.on('pageerror', e => errors.push(e.message));
  });
  const page = await context.newPage();
  return {page, context, url, state};
}

function completed(body) {
  const stamp = '2026-01-01T12:00:00Z';
  return {id:body.jobId, definitionId:body.definition.definitionId, state:'completed',
    stage:'report', attemptId:'ab'.repeat(16), attempt:1, exitCode:0, variant:1, total:1,
    createdAt:stamp, updatedAt:stamp, workers:1, message:'Fixture complete', results:['variant-1']};
}

async function resultSource(context, url, config) {
  const base = await (await context.request.get(url + 'data/0')).json();
  const metrics = loss => ({vehicle_time_loss_s:loss, mean_queue_vehicles:2, scheduled:20,
    inserted:18, arrived:16, routes_sha256:'b'.repeat(64), teleports:0, colliding_vehicles:0});
  const final = [24,25].map(seed => ({traffic_seed:seed, ...metrics(seed * 10),
    baselines:{fixed:metrics(300), queue:metrics(200)}}));
  return {...base, index:1, source:'c'.repeat(64), started_at:'2026-01-01T12:00:00Z',
    name:'Morning route', template:false, config:config || base.config, final, errors:[]};
}

const nav = (page, key) => page.locator('#rail [data-nav="' + key + '"]');
const field = (page, key) => page.locator('[data-field="' + key + '"]');
const starter = (page, key) => page.locator('[data-new-study="' + key + '"]');

async function frame(page, label) {
  await page.evaluate(() => document.fonts.ready);
  const {width} = page.viewportSize();
  if (captures) {
    const unnamed = await page.getByRole('button',{name:'',exact:true}).evaluateAll(nodes=>nodes.map(n=>n.outerHTML.slice(0,90)));
    if (unnamed.length) console.log(label,'unnamed buttons',unnamed.slice(0,3));
  }
  if (captures) await page.screenshot({path:path.join(captures, label + '-' + width + '.png')});
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
  assert.ok(overflow <= 1, label + ' overflows by ' + overflow + 'px');
}


for (const width of [1280,390]) {
  test('Home and Studies starters, display preferences and help at ' + width, async t => {
    const {page, context, url, state} = await fixture(t, width);
    await page.goto(url);
    await expect(page.locator('#wb-job-overview')).toContainText('No local jobs');
    await frame(page,'home');
    await page.keyboard.press('Tab');
    await expect(page.getByRole('link',{name:'Skip to content'})).toBeFocused();
    await page.keyboard.press('Enter');
    await expect(page.locator('#view')).toBeFocused();
    if (width < 600) {
      await page.locator('#menu').press('Enter');
      await expect(nav(page,'dashboard')).toBeFocused();
      await page.keyboard.press('Escape');
      await expect(page.locator('#menu')).toBeFocused();
    }
    for (const choice of ['demo','research','tempe_i744','import']) {
      await expect(starter(page, choice)).toBeVisible();
    }
    await page.locator('#resume-saved').press('Enter');
    await expect(page.locator('#saved')).toContainText('No saved studies');
    await frame(page,'studies');
    for (const choice of ['demo','research','tempe_i744','import']) {
      await expect(starter(page, choice)).toBeVisible();
    }
    await page.goBack();
    await expect(page.locator('#wb-tour')).toBeVisible();
    await page.locator('#wb-tour').press('Enter');
    await expect(page.getByRole('dialog')).toBeVisible();
    await frame(page,'walkthrough');
    await page.keyboard.press('Escape');
    await expect(page.locator('#wb-tour')).toBeFocused();
    if (width < 600) await page.locator('#menu').press('Enter');
    await nav(page,'settings').press('Enter');
    await expect(page.locator('#cs-saved')).toContainText(/Off/);
    await frame(page,'settings');
    const keys = page.locator('#cs-keys');
    const other = await context.newPage();
    await other.goto(url+'#settings');
    await expect(other.locator('#cs-keys')).toBeChecked();
    await keys.uncheck();
    await page.locator('#cs-compact').check();
    if (width >= 1000) await page.locator('#cs-rail').press('End');
    else await expect(page.locator('#cs-rail')).toBeHidden();
    await expect(other.locator('#cs-keys')).not.toBeChecked();
    await expect(other.locator('#cs-compact')).toBeChecked();
    await page.reload();
    await expect(keys).not.toBeChecked();
    if (width >= 1000) await expect(page.locator('#cs-rail')).toHaveValue('270');
    await page.keyboard.press('?');
    await expect(page.locator('#manual')).toBeHidden();
    await keys.check();
    await page.locator('[data-jump="cs-layout"]').click();
    await page.keyboard.press('?');
    await expect(page.locator('#manual')).toBeVisible();
    await frame(page,'guide');
    const search = page.getByRole('searchbox',{name:'Search field guide'});
    for (const term of ['queue_sum','queue_pln']) {
      await search.fill(term);
      const topic = page.locator('#manual details:visible').filter({hasText:/queue_sum and queue_pln/});
      await expect(topic).toBeVisible();
      await expect(topic.locator('p')).toContainText(/queue_sum.*every second.*vehicle-seconds.*queue_pln.*final queue.*actual decision duration.*vehicles per second/);
      await expect(topic.locator('p')).toContainText('−9 and −4/3');
    }
    await page.keyboard.press('Escape');
    // Edge clears a nonempty native search field on the first Escape.
    if (await page.locator('#manual').isVisible()) {
      await expect(search).toHaveValue('');
      await page.keyboard.press('Escape');
    }
    await expect(page.locator('#manual')).toBeHidden();
    await expect(page.locator('#cs-layout')).toBeFocused();
    await page.locator('#cs-studies').press('Enter');
    await expect(page).toHaveURL(/#studies$/, {timeout:1500});
    await expect(page.locator('#saved')).toContainText('No saved studies');
    assert.equal(state.submissions.length,0);
  });
}

test('Missing draft, source, comparison and job links offer explicit recovery', async t => {
  const {page, url, state} = await fixture(t,390);
  await page.goto(url+'#designer/00000000-0000-4000-8000-000000000000');
  await expect(page.getByRole('heading',{name:'Draft unavailable'})).toBeVisible();
  await frame(page,'missing-draft');
  await page.getByRole('link',{name:'Open Studies',exact:true}).press('Enter');
  await expect(page.locator('#saved')).toContainText('No saved studies');
  await page.goto(url+'?run=missing#overview');
  await expect(page.locator('#alerts')).toContainText('Source unavailable');
  await page.locator('#locate-draft').press('Enter');
  await expect(page.locator('#saved')).toContainText('No saved studies');
  await page.goto(url+'?set=gone,other#compare');
  await expect(page.locator('#toast')).toContainText(/comparison is incomplete/);
  await expect(page.locator('#toast')).toBeVisible();
  await page.goto(url+'?job='+'f'.repeat(32)+'#library');
  await expect(page).toHaveURL(/monitor=f{32}#jobs/);
  await expect(page.locator('#view')).toContainText('linked job is unavailable');
  await frame(page,'missing-job');
  await expect(page.locator('#jobResults')).toBeHidden();
  assert.equal(state.submissions.length,0);
});

for (const width of [1280,390]) test('Saved study through corrected review, intercepted approval and scoped result at '+width, async t => {
  const {page, context, url, state} = await fixture(t,width);
  await page.goto(url);
  await starter(page,'demo').press('Enter');
  const name = page.getByRole('textbox',{name:'Draft name'});
  await name.fill('Morning route');
  const draft = page.url();
  const [saved] = await Promise.all([page.waitForResponse(r=>r.url()===url+'drafts' && r.ok()), page.locator('#saveDraft').click()]);
  const entry = await saved.json();
  assert.equal(new URL(draft).hash,'#designer/'+entry.draft.id);
  assert.ok(entry.token);
  await expect(page.locator('#saveDraft')).toBeDisabled();
  await page.goto(url+'#studies');
  await page.reload();
  const card = page.getByRole('article').filter({hasText:'Morning route'});
  await card.getByRole('button',{name:'Edit draft'}).press('Enter');
  await expect(page).toHaveURL(draft);
  await expect(page.locator('#d-saved')).toContainText('Saved locally');
  await expect(page.locator('#d-saved')).toContainText('Rev '+entry.draft.revision);
  await page.getByRole('navigation',{name:'Designer sections'}).getByRole('button',{name:/Study/}).click();
  const validation = field(page,'validation.traffic_seeds');
  await validation.fill('101');
  const problem = page.locator('#d-validation').getByRole('button',{name:/101.*training/i});
  await expect(problem).toBeVisible();
  await frame(page,'correction');
  const hint = page.locator('button.helpBtn:visible').first();
  await hint.press('Enter');
  await expect(hint).toHaveAttribute('aria-pressed','true');
  await page.keyboard.press('Escape');
  await expect(hint).toHaveAttribute('aria-pressed','false');
  await problem.press('Enter');
  await expect(validation).toBeFocused();
  await validation.fill('23');
  await expect(problem).toHaveCount(0);
  await page.getByRole('button',{name:/Review study/}).press('Enter');
  const run = page.locator('#runLocal');
  await expect(run).toBeEnabled();
  await frame(page,'review');
  const pending = page.waitForResponse(r=>r.url()===url+'prepare');
  await run.press('Enter');
  const response = await pending;
  const approved = await response.json();
  const reviewed = response.request().postDataJSON();
  // The server pins the saved version at prepare. Submit references it by job ID.
  assert.deepEqual(reviewed.draft,{id:entry.draft.id,token:entry.token});
  const config = reviewed.definition.variants[0].config;
  assert.deepEqual(config.validation.traffic_seeds,[23]);
  assert.deepEqual(config.evaluation.traffic_seeds,[24,25]);
  assert.deepEqual(config.training.traffic_seeds,[101,102,103,104,105,106]);
  assert.equal(state.submissions.length,0);
  state.source = await resultSource(context,url,config);
  state.confirm = true;
  await page.getByRole('button',{name:'Confirm and run'}).press('Enter');
  await expect(page.locator('#jobResults')).toBeEnabled();
  state.confirm = false;
  assert.deepEqual(state.submissions,[{definition:reviewed.definition,workers:reviewed.workers,jobId:approved.jobId}]);
  await expect(page.locator('#jobMeta')).toContainText(state.job.attemptId);
  assert.equal(new URL(page.url()).searchParams.get('monitor'),approved.jobId);
  await expect(page.locator('#view')).toContainText(approved.jobId.slice(0,12));
  t.diagnostic(['Fixture',draft,'revision',entry.draft.revision,'job',approved.jobId,'definition',reviewed.definition.definitionId,'attempt',state.job.attemptId,'source',state.source.source].join(' '));
  await frame(page,'execution');
  await page.locator('#jobResults').click();
  await expect(page.locator('.wb-scope')).toContainText(approved.jobId.slice(0,12));
  await page.locator('[data-open]').press('Enter');
  await page.locator('#draw').selectOption('25');
  await page.reload();
  await expect(page.locator('#draw')).toHaveValue('25');
  assert.equal(new URL(page.url()).searchParams.get('run'),state.source.source.slice(0,16));
  await expect(page.locator('.result-service-scroll').first()).toContainText('250.00');
  await frame(page,'result');
  if (width < 600) {
    const region = page.getByRole('region',{name:'Held-out outcomes and service'});
    await region.focus();
    if (await region.evaluate(el=>el.scrollWidth > el.clientWidth)) {
      await page.keyboard.press('ArrowRight');
      await expect.poll(()=>region.evaluate(el=>el.scrollLeft)).toBeGreaterThan(0);
      await page.keyboard.press('Home');
    }
  }
  if (captures) {
    await page.locator('.result-service-scroll').first().scrollIntoViewIfNeeded();
    await frame(page,'evidence');
  }
  assert.equal(new URL(page.url()).searchParams.get('job'),approved.jobId);
  const linked = page.url();
  const settings = await context.newPage();
  await settings.goto(url+'#settings');
  await settings.locator('#cs-keys').uncheck();
  await page.keyboard.press('/');
  await expect(page.locator('#draw')).toHaveValue('25');
  await settings.locator('#cs-keys').check();
  await page.keyboard.press('/');
  await expect(page.locator('#wb-search')).toBeFocused();
  await page.keyboard.type('Morning/?');
  await expect(page.locator('#wb-search')).toHaveValue('Morning/?');
  await expect(page.locator('#manual')).toBeHidden();
  // A different job still has results bearing the same name in the catalogue.
  state.job.investigation = {question:state.source.name};
  state.other = {...state.job,id:'e'.repeat(32),attemptId:'f'.repeat(32),definitionId:'a'.repeat(64)};
  state.source = {...state.source,source:'d'.repeat(64)};
  await page.goto(url+'#jobs');
  await page.goto(linked);
  await expect(page).toHaveURL(new RegExp('monitor='+approved.jobId+'#jobs'));
  await expect(page.locator('#toast')).toContainText('Fixture result missing');
  await expect(page.locator('#draw')).toHaveCount(0);
  await expect(page.locator('#jobTitle')).toContainText(approved.jobId.slice(0,12));
  await expect(page.locator('#jobMeta')).toContainText(state.job.attemptId);
  await expect(page.locator('#view')).toContainText(state.other.id.slice(0,12));
  await expect(page.locator('.job-question').filter({hasText:'Morning route'})).toHaveCount(2);
  await frame(page,'stale-result');
  await page.getByRole('button',{name:new RegExp(state.other.id.slice(0,12))}).click();
  await expect(page.locator('#jobMeta')).toContainText(state.other.attemptId);
  await page.locator('#jobResults').click();
  await expect(page.locator('.wb-scope')).toContainText(state.other.id.slice(0,12));
  await page.locator('[data-open]').click();
  await expect(page.locator('#draw')).toBeVisible();
  assert.equal(new URL(page.url()).searchParams.get('run'),state.source.source.slice(0,16));
  assert.equal(state.submissions.length,1);
});

test('Settings reload reads saved limits again without persisting an edit', async t => {
  const {page,url} = await fixture(t);
  await page.goto(url+'#settings');
  await expect(page.locator('#cs-saved')).toContainText(/Off/);
  const limit = page.locator('#cs-limit');
  const saved = await limit.inputValue();
  await limit.fill('13.24');
  const reload = page.getByRole('button',{name:'Reload',exact:true});
  await reload.click();
  await expect(limit).toHaveValue(saved, {timeout:1500});
  await expect(reload).toBeFocused();
});

test('Budget controls wait for pending saves and leave keyboard focus where the operator moved it', async t => {
  const {page,context,url}=await fixture(t,390);
  const budgetAttempts=[];
  context.on('request',r=>{if(r.url()===url+'budget/save')budgetAttempts.push(r.postDataJSON().limit)});
  const peer=await context.newPage();
  await peer.goto(url+'#settings');
  await peer.locator('#cs-keys').uncheck();
  await page.goto(url+'#settings');
  await expect(page.locator('#cs-keys')).not.toBeChecked();
  await page.locator('[data-jump="cs-cloud"]').focus();
  await page.keyboard.press('Tab');
  await expect(page.locator('#cs-compact')).toBeFocused();
  const limit=page.locator('#cs-limit');
  const reload=page.getByRole('button',{name:'Reload',exact:true});
  const save=page.getByRole('button',{name:'Save changes'});
  const toStudies=page.locator('#cs-studies');
  await expect(limit).toHaveValue('0');
  await limit.fill('13.24');
  await toStudies.click();
  await expect(page).toHaveURL(/#studies$/);
  await page.goBack();
  await expect(limit).toHaveValue('13.24');
  await expect(page.locator('#cs-feedback')).toContainText('Restored unsaved');
  let release,entered;
  const arrived=new Promise(r=>entered=r),gate=new Promise(r=>release=r);
  await page.route('**/budget/read',async r=>{entered();await gate;await r.continue()},{times:1});
  await reload.press('Enter');
  await arrived;
  await page.locator('[data-jump="cs-layout"]').click();
  await page.keyboard.press('Tab');
  release();
  await expect(limit).toHaveValue('0');
  await expect(page.locator('#cs-compact')).toBeFocused();

  assert.deepEqual(budgetAttempts,[]);
  let writes=0,forward,started;
  const wait=new Promise(r=>forward=r),inFlight=new Promise(r=>started=r);
  await page.route('**/budget/save',async r=>{
    const data=r.request().postDataJSON();
    assert.equal(data.enabled,false);
    assert.equal(data.limit,'7');
    writes++;started();await wait;
    await r.continue();
  });
  await limit.fill('7');
  await save.click();
  await inFlight;
  await toStudies.click();
  await expect(page).toHaveURL(/#studies$/);
  await page.goBack();
  await expect(page.locator('#cs-feedback')).toContainText('Waiting for the pending save');
  await expect(limit).toBeDisabled();
  forward();
  await expect(limit).toHaveValue('7');
  await expect(limit).toBeEnabled();
  await expect(page.locator('#allowCloudSpending')).not.toBeChecked();
  await reload.click();
  await expect(limit).toBeEnabled();
  await expect(limit).toHaveValue('7');
  assert.equal(writes,1);
  assert.deepEqual(budgetAttempts,['7']);
});

test('Failed Studies index recovers and both starter lists open independent drafts', async t => {
  const {page,url,state} = await fixture(t,390);
  state.failStudies = true;
  await page.goto(url+'#studies');
  await expect(page.locator('#saved')).toContainText('Cannot read saved studies');
  state.failStudies = false;
  await page.reload();
  await expect(page.locator('#saved')).toContainText('No saved studies');
  const ids = new Set();
  for (const start of ['#studies','#dashboard']) {
    for (const [choice,label] of Object.entries({demo:'Demonstration', research:'Research example',tempe_i744:'Tempe i744',import:null})) {
      await page.goto(url+start);
      await starter(page,choice).click();
      if (captures) console.log('Starter',start,choice,page.url());
      if (!label) {
        await expect(page.getByRole('heading',{name:'Import a study definition'})).toBeFocused({timeout:12000}).catch(async error=>{
          await frame(page,'import-failure');
          throw error;
        });
        continue;
      }
      await expect(page.getByRole('textbox',{name:'Draft name'})).toHaveValue(new RegExp('^'+label));
      await expect(page).toHaveURL(/#designer\/[a-f0-9-]{36}$/);
      ids.add(new URL(page.url()).hash);
      if (choice==='tempe_i744') await frame(page,'tempe');
    }
  }
  assert.equal(ids.size,6);
  assert.equal(state.submissions.length,0);
});

test('Missing draft source stays identifiable and leads to Execution', async t => {
  const {page,url} = await fixture(t,390);
  const name = 'Arterial_'+'a'.repeat(60)+'_west';
  await page.route(url+'studies', route => route.fulfill({json:[{
    name, source:'d'.repeat(64), method:'ppo', scenario:'protected_cross',
    revision:1, variants:1, savedAt:'2026-01-01T12:00:00Z', id:'a'.repeat(32)
  }]}));
  await page.goto(url+'#studies');
  const card = page.getByRole('article').filter({hasText:name});
  await expect(card).toContainText('Source unavailable');
  await expect(card.locator('[data-edit],[data-study]')).toHaveCount(0);
  await card.scrollIntoViewIfNeeded();
  await frame(page,'stale-draft');
  await card.getByRole('button',{name:'Open Execution'}).press('Enter');
  await expect(page).toHaveURL(/#jobs$/);
  await expect(page.locator('#view')).toContainText('No saved jobs');
});

test('An unavailable saved bookmark cannot select the remaining demo with the same name', async t => {
  const {page,context,url,state}=await fixture(t,390);
  const makeDemo=async(edited=false)=>{
    await page.goto(url+'#studies');
    await starter(page,'demo').click();
    await expect(page.locator('#draftName')).toHaveValue('Demonstration');
    if (edited) {
      await page.locator('#draftName').fill('Second copy');
      await page.locator('#draftName').fill('Demonstration');
    }
    const link=page.url();
    const [response]=await Promise.all([page.waitForResponse(url+'drafts'),page.locator('#saveDraft').click()]);
    const {draft}=await response.json();
    assert.equal(new URL(link).hash,'#designer/'+draft.id);
    await expect(page.locator('#d-saved')).toContainText('Saved locally');
    return {link,id:draft.id,revision:draft.revision};
  };
  const gone=await makeDemo(), kept=await makeDemo(true);
  assert.notEqual(kept.revision,gone.revision);
  assert.notEqual(gone.id,kept.id);
  t.diagnostic(JSON.stringify({gone,kept}));
  const tab=await context.newPage();
  const writes=[];
  tab.on('request',r=>{
    if(r.method()==='POST' && ['/drafts','/prepare','/submit'].includes(new URL(r.url()).pathname))
      writes.push(r.url());
  });
  // Remove the bookmarked ID from both public reads without modifying the saved files.
  await tab.route(url+'drafts/*',async route=>{
    const data=await (await route.fetch()).json();
    data.items=data.items.filter(e=>e.draft.id!==gone.id);
    await route.fulfill({json:data});
  });
  await tab.route(url+'studies',async route=>{
    const data=await (await route.fetch()).json();
    await route.fulfill({json:data.filter(e=>e.id!==gone.id)});
  });
  const missing=async()=>{
    await expect(tab).toHaveURL(gone.link);
    await expect(tab.getByRole('heading',{name:'Draft unavailable'})).toBeFocused();
    await expect(tab.locator('#draftName,#library,#saveDraft,#runLocal')).toHaveCount(0);
  };
  await tab.goto(gone.link);
  await missing();
  await tab.reload();
  await missing();
  await tab.getByRole('link',{name:'Open Studies'}).click();
  await expect(tab.locator('#saved article')).toHaveCount(1);
  await tab.getByRole('button',{name:'Edit draft'}).click();
  await expect(tab).toHaveURL(kept.link);
  await expect(tab.locator('#draftName')).toHaveValue('Demonstration');
  await expect(tab.locator('#library option:checked')).toHaveText('Demonstration');
  await expect(tab.locator('#d-saved')).toContainText('Saved locally');
  await expect(tab.locator('#d-saved')).toContainText('Rev '+kept.revision);
  await tab.goBack();
  await expect(tab.locator('#saved article')).toHaveCount(1);
  await tab.goBack();
  await missing();
  assert.deepEqual(writes,[]);
  assert.equal(state.submissions.length,0);
});

test('Studies reopens the revision selected after another tab updates a clean draft', async t => {
  const {page,context,url,state}=await fixture(t,390);
  async function save(tab,name) {
    await tab.locator('#draftName').fill(name);
    const [response]=await Promise.all([tab.waitForResponse(url+'drafts'),tab.locator('#saveDraft').click()]);
    assert.equal(response.status(),200);
    const {draft}=await response.json();
    await expect(tab.locator('#d-saved')).toContainText('Saved locally');
    return draft;
  }
  await page.goto(url);
  await starter(page,'demo').click();
  const first=await save(page,'Baseline');
  const peer=await context.newPage();
  await peer.goto(page.url());
  await expect(peer.locator('#draftName')).toHaveValue(first.name);
  const latest=await save(peer,'Newer');
  assert.equal(latest.id,first.id);
  assert.ok(latest.revision>first.revision);
  for (const action of ['Edit draft','Review']) {
    await page.locator('#menu').click();
    await nav(page,'studies').click();
    const card=page.getByRole('article').filter({hasText:latest.name});
    await expect(card).toContainText('Revision '+latest.revision);
    await card.getByRole('button',{name:action,exact:true}).click();
    await expect(page).toHaveURL(new RegExp('#'+(action==='Review'?'review':'designer')+'/'+latest.id+'$'));
    await expect(page.locator('#draftName')).toHaveValue(latest.name);
    await expect(page.locator('#d-saved')).toContainText('Rev '+latest.revision);
  }
  assert.equal(state.submissions.length,0);
});
