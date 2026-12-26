'use strict';
// node --test tests/gui-authoring.cjs (requires Playwright and Python with [gui]).
// Set PYTHON to the wheel's interpreter, or JUNCTIONRL_GUI_SOURCE=1 for src/.
// Use Edge on Windows and Playwright Chromium elsewhere.
const test = require('node:test');
const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const { once } = require('node:events');
const { mkdir, mkdtemp, readdir, rm, writeFile } = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const { createInterface } = require('node:readline');
const { chromium, expect: baseExpect } = require('playwright/test');

const expect = baseExpect.configure({ timeout: 6000 });
const limit = { timeout: 45000 };
const source = path.resolve(__dirname, '../src');
const serverScript = String.raw`
import sys

from junctionrl import study_catalog
from junctionrl.gui import main, execution, runner
from junctionrl.experiments import local_storage

def forbid(*args, **kwargs):
    print("Forbidden execution in the GUI test", file=sys.stderr, flush=True)
    raise RuntimeError("Execution is disabled in this test")

def guard(event, args):
    if event in {"subprocess.Popen", "os.system", "os.exec", "os.posix_spawn", "socket.connect", "socket.getaddrinfo"}:
        forbid()

runner.submit = runner.cancel = runner.recover = forbid
sys.addaudithook(guard)

# Prepare real YAML and validate the definition without depending on the test
# machine's disk space or on installation of a simulator or learning stack.
find_spec = execution.find_spec
optional_training = {"gymnasium", "torch", "stable_baselines3", "libsumo", "traci"}
execution.find_spec = lambda name: object() if name in optional_training else find_spec(name)
installed = study_catalog._installed
catalog_packages = {"gymnasium", "numpy", "torch", "stable-baselines3", "libsumo", "traci"}
study_catalog._installed = lambda name: "test" if name in catalog_packages else installed(name)
study_catalog._binary = lambda name: name == "sumo"
local_storage.check_run_headroom = lambda *args, **kwargs: None
main(["--no-browser", "--workspace", sys.argv[1]])
`;

async function startWorkbench(t,{width=1280,height=900,deviceScaleFactor=1,nativeZoom=false}={}) {
  const workspace = await mkdtemp(path.join(os.tmpdir(), 'junctionrl-journey-'));
  const env = { ...process.env };
  if (env.JUNCTIONRL_GUI_SOURCE === '1') env.PYTHONPATH = source;
  const server = spawn(env.PYTHON || 'python', ['-B', '-c', serverScript, workspace], {
    cwd: workspace, env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'],
  });
  const closed = once(server, 'close');
  closed.catch(() => {});
  const lines = createInterface({ input: server.stdout });
  let serverLog = '';
  let browser;
  server.stderr.on('data', data => { serverLog += data; });
  t.after(async () => {
    try {
      if (browser) await browser.close();
    } finally {
      lines.close();
      server.kill();
      try {
        await closed;
      } finally {
        await rm(workspace, { recursive: true, force: true });
      }
    }
    assert.doesNotMatch(serverLog, /Forbidden execution/);
  });
  const timeout = new AbortController();
  const timer = setTimeout(() => timeout.abort(), 10000);
  let url;
  try {
    [url] = await Promise.race([
      once(lines, 'line', { signal: timeout.signal }),
      closed.then(([code]) => { throw Error('Workbench exited (' + code + ').\n' + serverLog); }),
    ]);
  } finally {
    clearTimeout(timer);
  }
  assert.match(url, /^http:\/\/127\.0\.0\.1:\d+\/$/);
  const origin = new URL(url).origin;
  let context;
  const channel=process.platform==='win32'?'msedge':undefined;
  if(nativeZoom){
    const extension=path.join(workspace,'local-zoom');
    await mkdir(extension);
    await writeFile(path.join(extension,'manifest.json'),JSON.stringify({
      manifest_version:3,name:'Isolated zoom test',version:'1',permissions:['tabs'],
      background:{service_worker:'worker.js'},
    }));
    await writeFile(path.join(extension,'worker.js'),'chrome.runtime.onInstalled.addListener(()=>{});');
    context=browser=await chromium.launchPersistentContext(path.join(workspace,'browser'),{
      channel,headless:true,viewport:null,reducedMotion:'reduce',
      ignoreDefaultArgs:['--disable-extensions','--headless'],
      args:['--headless=new','--disable-background-networking','--disable-gpu','--disable-sync',
        '--window-size=1306,893','--force-device-scale-factor=1',
        '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1',
        '--disable-extensions-except='+extension,'--load-extension='+extension],
    });
  }else{
    browser = await chromium.launch({
      channel, args: ['--disable-background-networking'],
    });
    context = await browser.newContext({
      serviceWorkers: 'block', locale: 'en-US', viewport: { width, height }, deviceScaleFactor,
    });
  }
  const errors = [], unexpectedRequests = [], prepares = [], submissions = [];
  const attempts={drafts:0,prepare:0,submit:0};
  const version=context.browser().version(),started=new Date();
  context.on('request',request=>{
    if(request.method()!=='POST')return;
    const endpoint=new URL(request.url()).pathname.slice(1);
    if(Object.hasOwn(attempts,endpoint))attempts[endpoint]++;
  });
  t.after(()=>t.diagnostic(JSON.stringify({version,started,viewport:nativeZoom?'native':{width,height},attempts})));
  const safePosts = new Set(['/validate', '/study/preview', '/drafts', '/prepare']);
  let simulateSubmitFailure = false;
  await context.route('**/*', route => {
    const request = route.request();
    const target = new URL(request.url());
    const method = request.method();
    if (target.origin === origin) {
      if (method === 'GET') return route.continue();
      if (method === 'POST' && safePosts.has(target.pathname)) {
        if (target.pathname === '/prepare') prepares.push(request.postDataJSON());
        return route.continue();
      }
      if (method === 'POST' && target.pathname === '/submit' && simulateSubmitFailure) {
        submissions.push(request.postDataJSON());
        return route.fulfill({ status: 409, json: { error: 'Confirmation expired. Review the study again.' } });
      }
    }
    unexpectedRequests.push(method + ' ' + target.href);
    return route.abort();
  });
  context.on('page', page => page.on('pageerror', error => errors.push(error.message)));
  const page = await context.newPage();
  page.setDefaultTimeout(6000);
  async function assertNoExecution() {
    assert.deepEqual(unexpectedRequests, []);
    assert.deepEqual(errors, []);
    const response = await context.request.get(origin + '/jobs');
    assert.equal(response.ok(), true);
    assert.deepEqual(await response.json(), []);
    assert.deepEqual(await readdir(path.join(workspace, 'jobs')).catch(error => {
      if (error.code === 'ENOENT') return [];
      throw error;
    }), []);
  }
  return { context, page, url, prepares, submissions, assertNoExecution,
    allowSimulatedSubmitFailure: () => { simulateSubmitFailure = true; } };
}

const field = (page, key) => page.locator('[data-field="' + key + '"]');
const navigate = (page, name) => page.getByRole('navigation', { name: 'Workbench' })
  .getByRole('button', { name, exact: true });
const reviewButton = page => page.locator('#studio').getByRole('button', { name: /Review & jobs/ });
const help = (page, label) => page.getByRole('button', { name: label });

async function assertReflow(page) {
  const widths = await page.evaluate(() => ({ viewport: innerWidth, document: document.documentElement.scrollWidth }));
  assert.ok(widths.document <= widths.viewport + 1, JSON.stringify(widths));
}

const section = (page,index)=>page.locator('[data-page="'+index+'"]');
async function capture(page,name){
  await expect(page.locator('#d-aside')).not.toHaveAttribute('aria-busy','true');
  await assertReflow(page);
  if(process.env.JUNCTIONRL_SHOTS){
    await page.screenshot({path:path.join(process.env.JUNCTIONRL_SHOTS,'author-'+name+'.png')});
  }
}

test('clock preview and advanced controller settings', limit, async t=>{
  const { page, url, assertNoExecution } = await startWorkbench(t);
  await page.goto(url+'#designer/new-demo');
  await expect(page.locator('#reviewDraft')).toBeVisible();
  const saved=page.locator('#d-saved');
  const original=await saved.innerText();
  await page.locator('.vj-stages button').nth(1).press('Enter');
  await expect(page.locator('.vj-stages button').nth(1)).toHaveAttribute('aria-pressed','true');
  await expect(saved).toHaveText(original);
  await page.keyboard.press('Escape');
  await capture(page,'scenario');
  await page.locator('.d-next button').press('Enter');
  const advanced=page.locator('.vj-advanced summary');
  await advanced.press('Enter');
  await page.locator('.vj-explain').check();
  const batch=field(page,'algorithm.parameters.batch_size');
  const steps=field(page,'algorithm.parameters.n_steps');
  await page.locator('.vj-find').selectOption(await batch.getAttribute('id'));
  await expect(batch).toBeFocused();
  await capture(page,'params');
  await expect(page.locator('.vj-discount')).toContainText('620.7');
  const kl=field(page,'algorithm.parameters.target_kl');
  await kl.press('e');
  await expect(kl).toHaveAttribute('aria-invalid','true');
  await kl.fill('0.1');
  await expect(kl).not.toHaveAttribute('aria-invalid','true');
  await batch.fill('1');
  await steps.fill('1');
  const issues=page.locator('#d-validation button');
  await expect(issues).toHaveCount(2);
  await advanced.press('Enter');
  await issues.filter({hasText:/batch size/i}).first().press('Enter');
  await expect(batch).toBeFocused();
  await batch.fill('6');
  await steps.fill('6');
  await expect(issues).toHaveCount(0);
  page.on('dialog',dialog=>dialog.accept());
  await page.locator('.vj-linkReward').click();
  await field(page,'environment.interval_reward.objective').selectOption('speed');
  await field(page,'environment.interval_reward.discount_s').fill('150');
  const scale=field(page,'environment.interval_reward.scale');
  await scale.fill('0');
  await expect(scale).toHaveAttribute('aria-invalid','true');
  await scale.fill('2.5');
  await expect(page.locator('.vj-discount')).toContainText('0.94176');
  await page.locator('.d-next button').press('Enter');
  await expect(page.locator('#matrix')).toContainText('Baseline');
  await capture(page,'study');
  await page.locator('#alternatives').fill('7');
  await expect(page.locator('#alternatives')).toHaveAttribute('aria-invalid','true');
  await page.locator('#alternatives').fill('6');
  await expect(page.locator('#matrix tbody tr')).toHaveCount(2);
  await reviewButton(page).click();
  await expect(page.locator('#exportDefinition')).toBeEnabled();
  const resolved=JSON.parse(await readFile(await download(page,'#resolved'),'utf8'));
  assert.deepEqual(resolved.variants.map(v=>v.config.environment.decision_s),[9,6]);
  for(const {config} of resolved.variants){
    assert.deepEqual(config.environment.interval_reward,{objective:'speed',discount_s:150,scale:2.5});
    assert.ok(Math.abs(config.algorithm.parameters.gamma-Math.exp(-config.environment.decision_s/150))<1e-9);
  }
  await capture(page,'review');
  await page.locator('.d-exposure').first().evaluate(el=>el.scrollIntoView());
  await capture(page,'exposure');
  await page.getByRole('button',{name:'Edit Reward',exact:true}).press('Enter');
  await expect(field(page,'environment.interval_reward.objective')).toBeFocused();
  await assertNoExecution();
});

const { readFile } = require('node:fs/promises');
async function download(page,selector){
  const [file]=await Promise.all([page.waitForEvent('download'),page.locator(selector).click()]);
  return file.path();
}
async function choose(page,selector,file){
  const [chooser]=await Promise.all([page.waitForEvent('filechooser'),page.locator(selector).click()]);
  await chooser.setFiles(file);
}

test('large five-leg study resolves with the requested PPO and seed settings',limit,async t=>{
  const {page,url,assertNoExecution}=await startWorkbench(t);
  await page.goto(url+'#designer/new-demo');
  await expect(page.locator('#d-panel')).toContainText('command-line experiment for a corridor');
  await field(page,'environment.scenario').selectOption('five_leg');
  await expect(page.locator('.vj-lanes')).toContainText('NE');
  await expect(page.locator('.vj-rates-host')).toContainText('45%');
  await field(page,'environment.duration_s').fill('3600');
  await field(page,'environment.decision_s').fill('6');
  await section(page,1).click();
  await field(page,'environment.reward').selectOption('queue_pln');
  await page.locator('.vj-advanced summary').click();
  await field(page,'algorithm.parameters.batch_size').fill('32');
  await section(page,2).click();
  await field(page,'training.episodes').fill('1500');
  await field(page,'training.checkpoint_every_episodes').fill('5');
  await field(page,'training.recording.byte_limit').fill('');
  await reviewButton(page).press('Enter');
  const file=await download(page,'#resolved');
  const {variants,exposure,workload,draft}=JSON.parse(await readFile(file,'utf8'));
  assert.equal(draft.workers,1);
  assert.equal(variants.length,1);
  assert.equal(workload.seconds,5400000);
  assert.equal(workload.decisions,900000);
  assert.equal(exposure[0].checkpoints.count_per_learner,300);
  assert.equal(exposure[0].learning.configured_batch_size,32);
  assert.equal(exposure[0].learning.effective_batch_size,6);
  const {environment,algorithm,training,validation,evaluation}=variants[0].config;
  assert.equal(environment.duration_s,3600);
  assert.equal(environment.decision_s,6);
  assert.equal(environment.demand,'arterial');
  assert.equal(environment.reward,'queue_pln');
  assert.equal(algorithm.inputs,'traffic_v1');
  assert.equal(algorithm.device,'cpu');
  assert.equal(training.checkpoint_every_episodes,5);
  assert.equal(training.recording.profile,'research');
  assert.equal(training.recording.every_episodes,1);
  assert.equal(environment.scenario,'five_leg');
  assert.equal(algorithm.name,'ppo');
  assert.equal(algorithm.parameters.n_steps,6);
  assert.equal(algorithm.parameters.batch_size,32);
  assert.deepEqual(training.policy_seeds,[11]);
  assert.deepEqual(training.traffic_seeds,[101,102,103,104,105,106]);
  assert.deepEqual(validation.traffic_seeds,[23]);
  assert.deepEqual(evaluation.traffic_seeds,[24,25]);
  assert.equal(training.episodes,1500);
  assert.ok((await page.locator('#d-aside').innerText()).includes('Each schedule is used 250 times.'));
  assert.equal(training.recording.byte_limit,undefined);
  assert.ok((await readFile(await download(page,'#summary'),'utf8')).includes('five_leg'));
  await assertNoExecution();
});

test('narrow study repairs seed, alternative, recording and detector errors',limit,async t=>{
  const {page,url,assertNoExecution}=await startWorkbench(t);
  await page.setViewportSize({width:375,height:812});
  await page.goto(url+'#designer/new-demo');
  await expect(page.locator('#reviewDraft')).toBeVisible();
  await capture(page,'mobile');
  await section(page,2).press('Enter');
  const alternatives=page.locator('#alternatives');
  await alternatives.fill('9');
  await expect(alternatives).toHaveAttribute('aria-invalid','true');
  await alternatives.fill('6, 12');
  await expect(page.locator('#matrix tr')).toHaveCount(4);
  await page.locator('#factor').selectOption('algorithm.inputs');
  await page.locator('.d-options input[value="raw"]').check();
  await expect(page.locator('#matrix tr')).toHaveCount(3);
  await capture(page,'variants');
  await page.locator('.d-jump [data-edit="training.policy_seeds"]').press('Enter');
  const validation=field(page,'validation.traffic_seeds');
  await validation.fill('101');
  await page.locator('#studyNext').press('Enter');
  await expect(page.locator('#d-validation')).toBeFocused();
  await page.locator('#d-validation button').press('Enter');
  await expect(validation).toBeFocused();
  await capture(page,'seed-error');
  await validation.fill('23');
  const cap=field(page,'training.recording.byte_limit');
  await cap.fill('1');
  await expect(cap).toHaveAttribute('aria-invalid','true');
  await cap.fill('1234567');
  await field(page,'training.recording.every_episodes').fill('3');
  await field(page,'training.checkpoint_every_episodes').fill('4');
  await page.locator('#profile').selectOption('off');
  await expect(cap).toHaveCount(0);
  await page.locator('#profile').selectOption('diagnostic');
  await expect(cap).toHaveValue('1234567');
  await expect(field(page,'training.recording.every_episodes')).toHaveValue('3');
  await expect(field(page,'training.checkpoint_every_episodes')).toHaveValue('4');
  await page.locator('#detectorDropout').check();
  const lane=page.locator('#dropout-lane_id');
  await expect(lane).toHaveAttribute('aria-invalid','true');
  await page.locator('#d-validation button').press('Enter');
  await expect(lane).toBeFocused();
  await capture(page,'lane');
  await lane.selectOption({index:1});
  const end=page.locator('#dropout-end_s');
  await end.fill('999');
  await expect(end).toHaveAttribute('aria-invalid','true');
  await end.fill('108');
  await page.locator('#studyNext').press('Enter');
  await expect(page.locator('#exportDefinition')).toBeEnabled();
  await capture(page,'mobile-review');
  await page.locator('#jumpPortable').press('Enter');
  await expect(page.locator('#port-title')).toBeFocused();
  await capture(page,'portable');
  await assertNoExecution();
});

test('proposals, undo, independent JSON drafts and portable study exports',limit,async t=>{
  const {page,url,assertNoExecution}=await startWorkbench(t);
  await page.goto(url+'#designer/new-demo');
  await section(page,3).press('Enter');
  const original=page.url();
  const proposal=await download(page,'#template');
  const target=JSON.parse(await readFile(proposal,'utf8'));
  assert.equal(target.revision,1);
  assert.ok(original.endsWith(target.draftId));
  await page.locator('#sample').press('Enter');
  await page.locator('#rejectProposal').click();
  await expect(page.locator('#proposalPreview')).toContainText('unchanged');
  await choose(page,'#loadProposal',{name:'malformed.json',mimeType:'application/json',buffer:Buffer.from('{')});
  await expect(page.locator('#proposalPreview')).toContainText('not valid JSON');
  await expect(page.locator('#acceptProposal')).toHaveCount(0);
  await choose(page,'#loadProposal',proposal);
  await expect(page.locator('#acceptProposal')).toBeEnabled();
  await expect(page.locator('#proposalPreview')).toContainText(target.draftId);
  await expect(page.locator('#proposalPreview')).toContainText('revision 1');
  await page.locator('#proposalPreview').evaluate(e=>e.scrollIntoView({block:'center'}));
  await capture(page,'proposal');
  await page.locator('#acceptProposal').press('Enter');
  await expect(page.locator('#d-aside')).toContainText('Example researcher');
  await reviewButton(page).click();
  const accepted=JSON.parse(await readFile(await download(page,'#resolved'),'utf8'));
  assert.equal(accepted.draft.id,target.draftId);
  assert.equal(accepted.draft.revision,2);
  assert.equal(accepted.origin.author,target.author);
  assert.equal(accepted.origin.reason,target.reason);
  assert.equal(accepted.origin.revision,1);
  assert.equal(accepted.draft.config.environment.decision_s,6);
  await page.locator('#backDesigner').click();
  await section(page,3).press('Enter');
  await choose(page,'#loadProposal',proposal);
  await expect(page.locator('#proposalPreview')).toContainText('Stale proposal');
  await page.locator('#undoDraft').click();
  await section(page,0).press('Enter');
  await expect(field(page,'environment.decision_s')).toHaveValue('9');
  await page.locator('.d-tools summary').press('Enter');
  const draft=await download(page,'#exportDraft');
  await page.locator('.d-tools summary').press('Enter');
  await choose(page,'#importDraft',draft);
  await expect(page).not.toHaveURL(original);
  await reviewButton(page).click();
  const file=await download(page,'#exportDefinition');
  await choose(page,'#checkDefinition',file);
  await expect(page.locator('#definitionStatus')).toContainText('Matched.');
  const before=page.url();
  await page.locator('#restoreDefinition').click();
  await expect(page).not.toHaveURL(before);
  await expect(page.locator('#draftName')).toHaveValue(/^Imported /);
  await assertNoExecution();
});

test('direct route, duplicate, reset and benchmark preset with reviewed defaults',limit,async t=>{
  const {page,url,assertNoExecution}=await startWorkbench(t);
  await page.goto(url+'#designer');
  await expect(page.locator('#draftName')).toBeEditable();
  const base=page.url();
  await page.locator('#duplicate').click();
  await expect(page).not.toHaveURL(base);
  const duration=field(page,'environment.duration_s');
  const original=await duration.inputValue();
  await duration.fill('77');
  page.once('dialog',dialog=>dialog.dismiss());
  await page.locator('.d-tools summary').click();
  await page.locator('#resetDraft').click();
  await expect(duration).toHaveValue('77');
  await page.keyboard.press('Escape');
  page.once('dialog',dialog=>dialog.accept());
  await page.locator('.d-tools summary').click();
  await page.locator('#resetDraft').click();
  await expect(duration).toHaveValue(original);
  await page.locator('#undoDraft').click();
  await expect(duration).toHaveValue('77');
  await page.locator('#openPresets').click();
  await page.getByRole('button',{name:/Create editable draft from .*Tempe/i}).click();
  await expect(page.locator('#draftName')).toHaveValue(/Tempe/);
  await section(page,2).click();
  await expect(page.locator('#detectorDropout')).toBeChecked();
  await expect(page.locator('#matrix')).toContainText('Baseline');
  await page.locator('[data-reference="webster"]').uncheck();
  await page.locator('[data-reference="webster"]').check();
  await page.locator('#detectorDropout').uncheck();
  await page.locator('#detectorDropout').check();
  await page.locator('#studyNext').click();
  await expect(page.locator('#exportDefinition')).toBeEnabled();
  await expect(page.locator('.d-recap')).toContainText('tempe');
  await capture(page,'benchmark');
  await assertNoExecution();
});

test('custom demand, signal controls, history and weighted measurements round-trip exactly',limit,async t=>{
  const {page,url,assertNoExecution}=await startWorkbench(t);
  await page.goto(url+'#designer/new-demo');
  await field(page,'environment.demand').selectOption('custom');
  const rates=field(page,'environment.demand.E');
  await rates.fill('100, X');
  await expect(rates).toHaveAttribute('aria-invalid','true');
  await rates.fill('210, 220, 230, 240, 250');
  await expect(page.locator('.vj-rates-host')).toContainText('250');
  await expect(page.locator('.vj-demand')).toContainText('Peak veh/h');
  await page.locator('.vj-timing summary').click();
  await expect(page.locator('.vj-timing')).toContainText('Exact replay requires the default signal timing');
  await field(page,'environment.pedestrians').fill('150');
  const maximum=field(page,'environment.signal_timing.maximum_green_s');
  await maximum.fill('3');
  await expect(maximum).toHaveAttribute('aria-invalid','true');
  await maximum.fill('42');
  await field(page,'environment.fixed_green_s').fill('20');
  await section(page,1).click();
  await field(page,'algorithm.inputs').selectOption('profile');
  await page.locator('[data-reading="stage"]').uncheck();
  const history=field(page,'environment.observation_profile.history');
  await history.fill('9');
  await expect(history).toHaveAttribute('aria-invalid','true');
  await history.fill('3');
  await expect(page.locator('.vj-width')).toContainText('54 policy inputs');
  await expect(page.locator('.vj-observation')).toContainText('decision inspection and exact replay');
  await capture(page,'history');
  await page.setViewportSize({width:375,height:812});
  await history.evaluate(el=>el.scrollIntoView({block:'center'}));
  await capture(page,'mobile-history');
  await page.locator('.vj-advanced summary').click();
  await capture(page,'mobile-advanced');
  await page.locator('.vj-advanced summary').click();
  const reward=field(page,'environment.reward');
  await expect(page.locator('.vj-formula')).toContainText('Native junction scoring');
  await page.locator('.vj-formula summary').press('Enter');
  await expect(page.locator('.vj-formula')).toContainText('10 vehicle-seconds and score −10');
  await expect(page.locator('.vj-formula')).toContainText('contributes 0 at weight 1');
  await page.locator('.vj-formula details').evaluate(e=>e.scrollIntoView({block:'center'}));
  await capture(page,'score-clock');
  await reward.selectOption('queue_pln');
  await expect(page.locator('.vj-formula')).toContainText('actual hold');
  await reward.selectOption('queue_integral');
  await expect(page.locator('.vj-formula')).toContainText('integral');
  await reward.selectOption('switch_penalty');
  await field(page,'environment.reward_parameters.penalty').fill('2.5');
  page.on('dialog',dialog=>dialog.accept());
  await reward.selectOption('weighted');
  await expect(page.locator('.vj-formula')).toContainText('ending queues');
  await expect(page.locator('.vj-formula')).toContainText('exclude C51, Rainbow and exact replay');
  const term='environment.reward_combination.terms.';
  await field(page,term+'0.name').selectOption('switch_penalty');
  await field(page,term+'0.parameters.penalty').fill('2.25');
  await field(page,term+'1.weight').fill('0');
  await expect(field(page,term+'1.weight')).toHaveAttribute('aria-invalid','true');
  await field(page,term+'1.weight').fill('0.75');
  await page.locator('.vj-add').click();
  await page.locator('[data-remove="2"]').click();
  await capture(page,'mobile-weighted');
  await page.setViewportSize({width:1280,height:900});
  await field(page,term+'0.name').evaluate(el=>el.scrollIntoView({block:'center'}));
  await capture(page,'weighted');
  await section(page,2).click();
  await page.locator('#alternatives').fill('6');
  await expect(page.locator('#matrix')).toContainText('620.708 s');
  await expect(page.locator('#matrix')).toContainText('413.805 s');
  await reviewButton(page).click();
  const file=await download(page,'#exportDefinition');
  const doc=JSON.parse(await readFile(file,'utf8'));
  const {environment,algorithm}=doc.variants[0].config;
  assert.equal(algorithm.inputs,'raw');
  assert.deepEqual(doc.variants.map(v=>v.config.environment.decision_s),[9,6]);
  assert.deepEqual(doc.variants[1].config.environment.observation_profile,environment.observation_profile);
  assert.equal(environment.signal_timing.maximum_green_s,42);
  assert.equal(environment.pedestrians,150);
  assert.equal(environment.demand.E[2],230);
  assert.equal(environment.observation_profile.history,3);
  assert.deepEqual(environment.observation_profile.fields,['queues','green_age','clearance_remaining','target_stage','remaining_time']);
  const controls=page.locator('.d-reviewed-controls').first();
  await expect(controls).toContainText('Omitted fieldsstage');
  await expect(controls).toContainText('vehicles per incoming lane');
  await expect(controls).toContainText('repeat initial observation');
  await expect(controls).toContainText('oldest to newest');
  await expect(controls).toContainText('Frame width18');
  await expect(controls).toContainText('Effective stacked width54');
  await expect(controls).toContainText('0.75 × throughput');
  await expect(controls).toContainText('2.25');
  assert.equal(environment.reward_combination.terms[0].parameters.penalty,2.25);
  assert.equal(environment.reward_combination.terms[1].weight,0.75);
  await choose(page,'#checkDefinition',file);
  await page.locator('#restoreDefinition').click();
  await reviewButton(page).click();
  const again=JSON.parse(await readFile(await download(page,'#exportDefinition'),'utf8'));
  assert.deepEqual(again,doc);
  await assertNoExecution();
});

test('pinned Tempe route shows the actual timing, movement labels and fault lane',limit,async t=>{
  const {page,url,assertNoExecution}=await startWorkbench(t);
  await page.goto(url+'#designer/new-tempe_i744');
  await expect(page.locator('#draftName')).toHaveValue(/Tempe/);
  await expect(page.locator('.vj-description')).toContainText('→');
  await expect(page.locator('.vj-diagram')).toHaveCount(0);
  await expect(page.locator('[data-clock="minimum_green_s"]')).toHaveText('9 s');
  await expect(page.locator('[data-clock="maximum_green_s"]')).toHaveText('50 s');
  await page.locator('.vj-lanes summary').press('Enter');
  await expect(page.locator('.vj-lanes')).toContainText('17 incoming lanes');
  await capture(page,'tempe');
  const duration=field(page,'environment.duration_s');
  await duration.fill('99999');
  await expect(duration).toHaveAttribute('aria-invalid','true');
  await duration.fill('300');
  const clock=field(page,'environment.decision_s');
  await clock.fill('6');
  await expect(page.locator('#d-error-list')).toContainText('Set the decision interval to 1 s');
  await page.locator('#d-error-list button').first().press('Enter');
  await expect(clock).toBeFocused();
  await clock.fill('1');
  await expect(page.locator('#d-validation')).toBeHidden();
  await section(page,2).click();
  await expect(page.locator('#dropout-seed')).toHaveValue('1041');
  await expect(page.locator('#dropout-start_s')).toHaveValue('90');
  await expect(page.locator('#dropout-end_s')).toHaveValue('240');
  await expect(page.locator('#dropout-lane_id option')).toHaveCount(18);
  const protocol=page.locator('#d-evaluation-preview');
  await expect(protocol).toContainText('source clock');
  for(const label of ['training · route 30','validation · route 40','evaluation · route 50','Queue reference · clean and dropout','Max-pressure reference · clean and dropout','Fixed reference · clean only','Webster reference · clean only','Detector-actuated reference · clean only'])
    await expect(protocol).toContainText(label);
  await expect(page.locator('#d-panel')).toContainText('includes the start and excludes the end');
  const lane=page.locator('#dropout-lane_id');
  const previous=await lane.inputValue();
  assert.equal(previous,'118_744_0');
  await expect(protocol).toContainText('Route 50 · outage starts at 103 s · restored at 163 s');
  await expect(protocol).toContainText('Route 51 · outage starts at 153 s · restored at 213 s');
  await expect(protocol).toContainText('Route 52 · outage starts at 140 s · restored at 200 s');
  await expect(protocol).toContainText('strictly before its end');
  await protocol.getByText(/Route 50 · outage starts/).evaluate(e=>e.scrollIntoView({block:'center'}));
  await capture(page,'tempe-fault');
  await lane.selectOption('');
  await expect(lane).toHaveAttribute('aria-invalid','true');
  await lane.selectOption(previous);
  await expect(lane).not.toHaveAttribute('aria-invalid','true');
  await reviewButton(page).click();
  const benchmark=JSON.parse(await readFile(await download(page,'#resolved'),'utf8'));
  assert.equal(benchmark.variants[0].config.environment.decision_s,1);
  assert.equal(benchmark.variants[0].config.evaluation.detector_dropout.duration_s,60);
  assert.equal(benchmark.referenceControls[0].signalTiming.minimum_green_s,9);
  await assertNoExecution();
});

test('concurrent edits refresh without overwriting the earlier draft',limit,async t=>{
  const {context,page,url,assertNoExecution}=await startWorkbench(t);
  await page.goto(url+'#designer/new-demo');
  await page.locator('#saveDraft').click();
  await expect(page.locator('#d-message')).toContainText('Saved locally');
  const other=await context.newPage();
  await other.goto(page.url());
  await expect(other.locator('#draftName')).toHaveValue('Demonstration');
  await page.locator('#draftName').fill('Newer version');
  await page.locator('#saveDraft').click();
  await expect(page.locator('#d-message')).toContainText('Saved locally');
  await other.locator('#draftName').fill('Local changes');
  await other.locator('#saveDraft').click();
  await expect(other.locator('#refreshDraft')).toBeVisible();
  await capture(other,'conflict');
  await other.locator('#refreshDraft').press('Enter');
  await expect(other.locator('#draftName')).toHaveValue('Newer version');
  await other.locator('#library').selectOption({index:0});
  await expect(other.locator('#draftName')).toHaveValue('Local changes copy');
  await assertNoExecution();
});

test('advanced controller defaults, comparison limits and latest revision across delayed validation',limit,async t=>{
  const {page,url,assertNoExecution}=await startWorkbench(t);
  await page.goto(url+'#designer/new-demo');
  await section(page,1).click();
  const algo=field(page,'algorithm.name');
  page.once('dialog',dialog=>dialog.dismiss());
  await algo.selectOption('dqn');
  await expect(algo).toHaveValue('ppo');
  page.on('dialog',dialog=>dialog.accept());
  await algo.selectOption('dqn');
  await page.locator('.vj-advanced summary').click();
  await expect(field(page,'algorithm.parameters.buffer_size')).toHaveValue('20000');
  await expect(field(page,'algorithm.parameters.exploration_fraction')).toBeEditable();
  await field(page,'algorithm.parameters.learning_starts').fill('99999');
  await reviewButton(page).click();
  await expect(page.locator('.d-exposure').first()).toContainText('No learner training calls');
  await page.locator('#d-aside [data-fix="algorithm.parameters.learning_starts"]').first().press('Enter');
  await expect(field(page,'algorithm.parameters.learning_starts')).toBeFocused();
  await field(page,'algorithm.parameters.learning_starts').fill('8');
  await reviewButton(page).click();
  const trained=JSON.parse(await readFile(await download(page,'#resolved'),'utf8'));
  assert.ok(trained.exposure[0].learning.training_calls_per_learner>0);
  await page.locator('[data-edit="algorithm.name"]').click();
  await algo.selectOption('a2c');
  await page.locator('.vj-advanced summary').click();
  await field(page,'algorithm.parameters.use_rms_prop').selectOption('false');
  await expect(field(page,'algorithm.parameters.rms_prop_eps')).toBeEditable();
  await page.locator('.vj-advanced summary').click();
  await algo.selectOption('ppo');
  await page.locator('.vj-advanced summary').click();
  await expect(field(page,'algorithm.parameters.n_steps')).toHaveValue('128');
  await expect(field(page,'algorithm.parameters.batch_size')).toHaveValue('32');
  await expect(field(page,'algorithm.parameters.clip_range')).toBeEditable();
  await expect(page.locator('.vj-method')).toContainText('Device · cpu');
  const steps=field(page,'algorithm.parameters.n_steps');
  await steps.fill('6');
  await steps.fill('');
  await expect(steps).toHaveValue('');
  await expect(steps).toHaveAttribute('placeholder','128');
  await expect(page.locator('[data-default-for="n_steps"]')).toContainText('128');
  await reviewButton(page).click();
  const overshoot=JSON.parse(await readFile(await download(page,'#resolved'),'utf8'));
  assert.equal(overshoot.exposure[0].training.overshoot_decisions_per_learner,56);
  assert.equal(overshoot.variants[0].config.algorithm.parameters.n_steps,128);
  assert.equal(overshoot.exposure[0].learning.configured_batch_size,32);
  await page.locator('[data-edit="algorithm.name"]').click();
  await section(page,2).click();
  const factor=page.locator('#factor');
  for(const key of ['environment.reward','environment.demand','algorithm.inputs']){
    await factor.selectOption(key);
    await page.locator('.d-options input').first().check();
    await expect(page.locator('#matrix tr')).toHaveCount(3);
  }
  for(const key of ['environment.duration_s','training.episodes','environment.decision_s']){
    await factor.selectOption(key);
    await page.locator('#alternatives').fill('12, 15, 18, 21, 24, 27');
    await expect(page.locator('#alternatives')).toHaveAttribute('aria-invalid','true');
    await page.locator('#alternatives').fill('12, 15, 18, 21, 24');
    await expect(page.locator('#matrix tr')).toHaveCount(7);
  }
  await page.locator('#alternatives').fill('');
  await field(page,'training.policy_seeds').fill('13, 11');
  await field(page,'workers').fill('2');
  await expect(page.locator('#d-aside')).not.toHaveAttribute('aria-busy','true');
  let resume,started;
  const paused=new Promise(resolve=>resume=resolve);
  const request=new Promise(resolve=>started=resolve);
  await page.route(url+'validate',async route=>{
    started();
    await paused;
    await route.continue();
  },{times:1});
  const name=page.locator('#draftName');
  await name.fill('Previous');
  const scroll=await page.evaluate(()=>window.scrollY);
  await request;
  await expect(page.locator('#d-aside')).toContainText('Previous estimate shown');
  await name.fill('Latest');
  await expect(page.locator('#d-aside')).not.toHaveAttribute('aria-busy','true');
  resume();
  await expect(name).toBeFocused();
  assert.equal(await name.evaluate(input=>input.selectionStart),6);
  assert.equal(await page.evaluate(()=>window.scrollY),scroll);
  await reviewButton(page).click();
  await expect(page.locator('#reviewDraftLabel')).toContainText('Latest');
  const original=JSON.parse(await readFile(await download(page,'#exportDefinition'),'utf8'));
  assert.deepEqual(original.variants[0].config.training.policy_seeds,[13,11]);
  original.variants[0].config.training.policy_seeds.reverse();
  await choose(page,'#checkDefinition',{name:'changed.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(original))});
  await expect(page.locator('#definitionStatus')).toContainText('Definition ID differs');
  await expect(page.locator('#restoreDefinition')).toBeHidden();
  await page.locator('#backDesigner').click();
  await field(page,'workers').fill('1');
  await reviewButton(page).click();
  const next=JSON.parse(await readFile(await download(page,'#exportDefinition'),'utf8'));
  assert.equal(original.definitionId,next.definitionId);
  await assertNoExecution();
});

test('portable exchange into a separate server preserves planning when local launch is unavailable',limit,async t=>{
  const origin=await startWorkbench(t);
  const target=await startWorkbench(t);
  const {page,url}=target;
  await origin.page.goto(origin.url+'#designer/new-demo');
  await section(origin.page,2).click();
  await origin.page.locator('#alternatives').fill('6');
  await reviewButton(origin.page).click();
  const definition=await download(origin.page,'#exportDefinition');
  const doc=JSON.parse(await readFile(definition,'utf8'));
  const baseline=JSON.parse(await readFile(await download(origin.page,'#resolved'),'utf8'));
  assert.deepEqual(baseline.workload.jobs.map(j=>j.decisions),[72,108]);
  await page.route(url+'study/preview',async route=>{
    const response=await route.fetch();
    const preview=await response.json();
    await route.fulfill({response,json:{...preview,locallyRunnable:false,reasons:['Required learning provider is unavailable.']}});
  });
  await page.setViewportSize({width:320,height:700});
  await page.goto(url+'#review/import');
  await choose(page,'#checkDefinition',{name:'wrong-version.json',mimeType:'application/json',
    buffer:Buffer.from(JSON.stringify({...doc,packageVersion:'incompatible'}))});
  await expect(page.locator('#definitionStatus')).toContainText('Package version differs');
  await expect(page.locator('#restoreDefinition')).toBeHidden();
  await choose(page,'#checkDefinition',definition);
  await page.locator('#restoreDefinition').click();
  await reviewButton(page).click();
  await expect(page.locator('#exportDefinition')).toBeEnabled();
  await expect(page.locator('#runLocal')).toBeDisabled();
  await expect(page.locator('#d-aside')).toContainText('Required learning provider is unavailable.');
  await page.locator('#draftName').fill('Planning offline');
  await expect(page.locator('#d-aside')).not.toHaveAttribute('aria-busy','true');
  await page.reload();
  await expect(page.locator('#draftName')).toHaveValue('Planning offline');
  await expect(page.locator('#runLocal')).toBeDisabled();
  await page.locator('#recheckLocal').scrollIntoViewIfNeeded();
  await capture(page,'unavailable');
  const exported=JSON.parse(await readFile(await download(page,'#exportDefinition'),'utf8'));
  assert.deepEqual(doc,exported);
  const checked=JSON.parse(await readFile(await download(page,'#resolved'),'utf8'));
  assert.notEqual(checked.draft.id,baseline.draft.id);
  assert.equal(checked.definitionId,baseline.definitionId);
  assert.deepEqual(checked.workload,baseline.workload);
  assert.deepEqual(checked.variants,baseline.variants);
  await origin.assertNoExecution();
  await target.assertNoExecution();
});

test('first study explains the controller, matched timing and which file to share',limit,async t=>{
  const {page,url,assertNoExecution}=await startWorkbench(t);
  await page.goto(url+'#designer/new-demo');
  await page.locator('#draftName').fill('Six versus nine');
  await section(page,1).click();
  await expect(page.locator('#d-panel')).toContainText('learner observes traffic');
  await page.locator('.vj-method-info summary').press('Enter');
  await expect(page.locator('.vj-method-info')).toContainText('Proximal Policy Optimization');
  await expect(page.locator('.vj-method-info')).toContainText('MlpPolicy');
  await expect(page.locator('#d-panel')).not.toContainText('Source example');
  await capture(page,'controller-help');
  await section(page,2).click();
  await expect(page.locator('#d-seed-format')).toContainText('learner seed 11 starts one learner');
  await page.locator('#alternatives').fill('6, 6');
  await expect(page.locator('#alternatives')).toHaveAttribute('aria-invalid','true');
  await page.locator('#alternatives').fill('6');
  await expect(page.locator('#matrix tbody tr')).toHaveCount(2);
  for(const [i,requests,half,interval] of [[0,'12','620.708 s','9 s'],[1,'18','413.805 s','6 s']]){
    const row=page.locator('#matrix tbody tr').nth(i);
    await expect(row.locator('td').nth(2)).toHaveText(requests);
    await expect(row.locator('td').nth(4)).toHaveAttribute('data-label','Training (s)');
    await expect(row.locator('td').nth(4)).toHaveText('648');
    await expect(row.locator('td').nth(5)).toHaveText(half);
    await expect(row.locator('td').nth(6)).toHaveText(interval);
  }
  await page.locator('#saveDraft').click();
  await expect(page.locator('#d-message')).toHaveText('Saved locally.');
  await reviewButton(page).click();
  const share=page.getByRole('button',{name:'Share or import study definition'});
  await expect(share).toBeVisible();
  await expect(page.locator('.d-share')).toContainText('Home → Import definition opens junctionrl-definition.json');
  await expect(page.locator('.d-recap')).toContainText('Scaled traffic and stage indicators (traffic_v1)');
  await expect(page.locator('.d-recap')).toContainText('Negative accumulated queue (queue_sum)');
  await expect(page.locator('#d-panel')).not.toContainText('Source run');
  await expect(page.locator('#d-aside')).toContainText('3,456 s');
  await expect(page.locator('#d-aside')).toContainText('2 MB explicit limit');
  await capture(page,'sharing');
  const plan=JSON.parse(await readFile(await download(page,'#resolved'),'utf8'));
  assert.equal(plan.sourceRun,null);
  assert.deepEqual(plan.workload.jobs.map(job=>job.decisions),[72,108]);
  assert.deepEqual(plan.workload.jobs.map(job=>job.seconds),[648,648]);
  assert.deepEqual(['seconds','validationSeconds','finalValidationSeconds','evaluationSeconds','referenceSeconds']
    .map(key=>plan.workload[key]),[1296,648,216,432,864]);
  assert.deepEqual(plan.referenceControls.map(r=>r.requestSeconds),[9,6]);
  assert.deepEqual(plan.exposure.map(e=>[e.learning.rollout_decisions,e.learning.configured_batch_size]),[[6,6],[6,6]]);
  await expect(page.locator('#d-aside')).toContainText('Total disk / wall time');
  await expect(page.locator('#d-aside')).toContainText('Unknown');
  const report=await readFile(await download(page,'#summary'),'utf8');
  assert.doesNotMatch(report,/Source learner|Source run/);
  await page.setViewportSize({width:320,height:844});
  await share.evaluate(el=>el.scrollIntoView({block:'center'}));
  await capture(page,'sharing-mobile');
  await share.press('Enter');
  await expect(page.locator('#port-title')).toBeFocused();
  const file=await download(page,'#exportDefinition');
  await choose(page,'#checkDefinition',file);
  await expect(page.locator('#definitionStatus')).toHaveText('Matched. All configurations and ordered seeds agree. Opening creates a separate draft with one worker.');
  await expect(page.locator('.port-shared')).toBeVisible();
  await expect(page.locator('.port-shared')).toContainText('101, 102, 103, 104, 105, 106');
  await page.locator('#definitionStatus').scrollIntoViewIfNeeded();
  await capture(page,'sharing-match');
  await page.locator('#restoreDefinition').click();
  await expect(page.locator('#d-message')).toContainText('Opened a separate draft with one worker.');
  await expect(page.locator('#d-message')).not.toContainText('local reference');
  await page.locator('.d-tools summary').press('Enter');
  await choose(page,'#importDraft',file);
  await expect(page.locator('#d-message')).toContainText('Home → Import definition');
  await assertNoExecution();
});

test('real reference wording stays distinct from the independent saved draft',limit,async t=>{
  const {page,url,assertNoExecution}=await startWorkbench(t);
  // Provide a recorded-source identity without starting a run.
  for(const endpoint of ['catalog/0','data/0']){
    await page.route(url+endpoint,async route=>{
      const response=await route.fetch();
      const data=await response.json();
      await route.fulfill({response,json:{...data,template:false,started_at:'2000-01-01T00:00:00Z',
        learner:{...data.learner,checkpoint:'fixture'}}});
    });
  }
  await page.goto(url+'#designer');
  await page.locator('#draftName').fill('Independent draft');
  await page.locator('#saveDraft').click();
  await expect(page.locator('#d-message')).toHaveText('Saved locally. Source run unchanged.');
  await section(page,1).click();
  await expect(page.locator('#d-panel')).toContainText('Source example');
  await expect(page.locator('#d-panel')).toContainText('require a new run');
  await reviewButton(page).click();
  const plan=JSON.parse(await readFile(await download(page,'#resolved'),'utf8'));
  assert.equal(plan.sourceRun.learner.checkpoint,'fixture');
  assert.equal(plan.sourceRun.startedAt,'2000-01-01T00:00:00Z');
  const file=await download(page,'#exportDefinition');
  await choose(page,'#checkDefinition',file);
  await expect(page.locator('#definitionStatus')).toContainText('The selected run becomes its local reference.');
  await page.locator('#restoreDefinition').click();
  await expect(page.locator('#draftName')).toHaveValue(/^Imported/);
  await page.locator('#library').selectOption({label:'Independent draft'});
  await expect(page.locator('#draftName')).toHaveValue('Independent draft');
  await assertNoExecution();
});

test('concurrent designer reloads serve the complete shell and restore each draft',limit,async t=>{
  const {context,url,page,assertNoExecution}=await startWorkbench(t);
  const pages=[page,await context.newPage()];
  const failures=[];
  for(const tab of pages){
    tab.on('requestfailed',request=>{
      if(['script','stylesheet'].includes(request.resourceType()))
        failures.push(new URL(request.url()).pathname+' '+request.failure()?.errorText);
    });
    tab.on('response',response=>{
      if(response.status()>=400)failures.push(new URL(response.url()).pathname+' '+response.status());
    });
  }
  await Promise.all(pages.map((tab,index)=>tab.goto(url+(index?'#designer/new-research':'#designer/new-demo'))));
  for(let i=0;i<4;i++){
    if(i)await Promise.all(pages.map(tab=>tab.reload()));
    assert.deepEqual(failures,[]);
    await Promise.all(pages.map(async(tab,index)=>{
      await expect(field(tab,'environment.duration_s')).toHaveValue(index?'900':'108');
      await expect(field(tab,'environment.demand')).toBeVisible();
      await expect(tab.locator('#reviewDraft')).toBeEnabled();
    }));
  }
  await assertNoExecution();
});

test('unsupported scenarios and measurements cannot replace a valid draft',limit,async t=>{
  const {page,url,assertNoExecution}=await startWorkbench(t);
  await page.goto(url+'#designer/new-research');
  await section(page,2).click();
  await expect(field(page,'training.recording.byte_limit')).toHaveValue('');
  await expect(page.locator('#d-aside')).toContainText('no explicit cap');
  const validTotal=await page.locator('.d-large').textContent();
  const validation=field(page,'validation.traffic_seeds');
  await validation.fill('10000');
  await expect(page.locator('#d-aside')).toContainText('Estimate from the last valid settings');
  await expect(page.locator('.d-large')).toHaveText(validTotal);
  await validation.fill('501, 502, 503, 504');
  await expect(page.locator('#d-aside')).not.toHaveAttribute('aria-busy','true');
  await page.locator('.d-tools summary').click();
  const draft=JSON.parse(await readFile(await download(page,'#exportDraft'),'utf8'));
  const before=page.url();
  const invalid=async (configuration,error)=>{
    await page.locator('.d-tools summary').click();
    await choose(page,'#importDraft',{name:'incompatible.json',mimeType:'application/json',
      buffer:Buffer.from(JSON.stringify({...draft,config:configuration}))});
    await expect(page.locator('#d-message')).toContainText(error);
    await expect(page).toHaveURL(before);
    await expect(page.locator('#draftName')).toHaveValue('Research example');
  };
  const corridor=structuredClone(draft.config);
  corridor.environment.kind='corridor';
  await invalid(corridor,'currently supports junctions');
  const missing=structuredClone(draft.config);
  delete missing.environment.interval_reward;
  missing.environment.reward='weighted';
  missing.environment.reward_combination={version:1,terms:[{name:'queue_integral',weight:1},{name:'person_throughput',weight:1}]};
  await invalid(missing,/Term 2.*unavailable/i);
  await expect(page.locator('#d-message')).toContainText('Choose a supported measurement');
  const foreign={...draft,source:'another-source'};
  await page.locator('.d-tools summary').click();
  await choose(page,'#importDraft',{name:'different.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(foreign))});
  await expect(page.locator('#d-message')).toContainText('different local reference');
  await expect(page).toHaveURL(before);
  await reviewButton(page).click();
  await expect(page.locator('#exportDefinition')).toBeEnabled();
  await assertNoExecution();
});

test('current unsaved edits and last saved revision remain distinct across review, reload and save',limit,async t=>{
  const {page,url,assertNoExecution}=await startWorkbench(t);
  await page.goto(url+'#designer/new-demo');
  const label=page.locator('#d-saved');
  const name=page.locator('#draftName');
  const title='A long descriptive title for a six second comparison at a protected crossing';
  await expect(label).toContainText('Unsaved draft · Rev 1');
  await name.fill(title);
  await page.locator('#saveDraft').click();
  await expect(label).toContainText('Saved locally · Rev 2');
  await expect(page.locator('#library option:checked')).toHaveText(title);
  const stale=await page.context().newPage();
  await stale.goto(page.url());
  await expect(stale.locator('#draftName')).toHaveValue(title);
  await field(page,'environment.decision_s').fill('6');
  await reviewButton(page).click();
  await expect(label).toContainText('Unsaved changes · Rev 3 · Last saved rev 2');
  await expect(page.locator('#library option:checked')).toHaveText('Unsaved · '+title);
  await capture(page,'unsaved');
  await page.setViewportSize({width:390,height:844});
  await page.reload();
  await expect(label).toContainText('Unsaved changes · Rev 3 · Last saved rev 2');
  await expect(page.locator('#library')).toHaveAttribute('title','Unsaved · '+title);
  await capture(page,'unsaved-mobile');
  let saving,release;
  const paused=new Promise(resolve=>release=resolve);
  const sent=new Promise(resolve=>saving=resolve);
  await page.route(url+'drafts',async route=>{
    const response=await route.fetch();
    assert.equal(response.status(),200);
    saving();
    await paused;
    await route.fulfill({response});
  },{times:1});
  await page.locator('#saveDraft').click();
  await sent;
  await name.fill('Changes during save');
  release();
  await expect(page.locator('#d-message')).toContainText('Saved revision 3. Newer edits are still unsaved.');
  await expect(label).toContainText('Unsaved changes · Rev 4 · Last saved rev 3');
  await stale.locator('#draftName').fill('From stale tab');
  await stale.locator('#saveDraft').click();
  await expect(stale.locator('#refreshDraft')).toBeVisible();
  await expect(stale.locator('#draftName')).toHaveValue('From stale tab');
  await stale.locator('#refreshDraft').click();
  await expect(stale.locator('#d-saved')).toContainText('Saved locally · Rev 3');
  await expect(stale.locator('#draftName')).toHaveValue(title);
  await stale.locator('.d-tools summary').click();
  const saved=JSON.parse(await readFile(await download(stale,'#exportDraft'),'utf8'));
  assert.equal(saved.revision,3);
  assert.equal(saved.config.environment.decision_s,6);
  await page.reload();
  await expect(label).toContainText('Unsaved changes · Rev 4 · Last saved rev 3');
  await expect(page.locator('#library option:checked')).toHaveText('Unsaved · Changes during save');
  await page.locator('#saveDraft').click();
  await expect(label).toContainText('Saved locally · Rev 4');
  await expect(label).not.toContainText('Unsaved');
  await assertNoExecution();
});

test('detector-actuated reference points at its checkbox and recovers on 9/6 and 1 second studies',limit,async t=>{
  const {page,url,assertNoExecution}=await startWorkbench(t);
  await page.goto(url+'#designer/new-demo');
  await section(page,2).click();
  await page.locator('#alternatives').fill('6');
  await expect(page.locator('#matrix tbody tr')).toHaveCount(2);
  const reference=page.locator('[data-reference="detector_actuated"]');
  await reference.check();
  await page.locator('#studyNext').click();
  const issue=page.locator('#d-validation button');
  await expect(issue).toHaveCount(1);
  await expect(issue).toContainText('Study · Detector-actuated');
  await expect(issue).toContainText('Uncheck Detector-actuated under Study → Evaluation or use vehicle-only traffic with a 1 s decision interval in every variant.');
  await expect(issue).not.toContainText('Scenario · config');
  await issue.press('Enter');
  await expect(reference).toBeFocused();
  await expect(reference).toHaveAttribute('aria-invalid','true');
  await capture(page,'actuated-error');
  await reference.press('Space');
  await expect(page.locator('#matrix tbody tr')).toHaveCount(2);
  await expect(page.locator('#d-validation')).toBeHidden();
  await expect(page.locator('#alternatives')).toHaveValue('6');
  await reviewButton(page).click();
  await expect(page.locator('#exportDefinition')).toBeEnabled();
  await page.locator('[data-edit="comparison.path"]').click();
  await page.locator('#alternatives').fill('');
  await section(page,0).click();
  await field(page,'environment.decision_s').fill('1');
  await section(page,2).click();
  await reference.check();
  await expect(page.locator('#d-evaluation-preview')).toContainText('Detector-actuated reference');
  await reviewButton(page).click();
  const valid=JSON.parse(await readFile(await download(page,'#exportDefinition'),'utf8'));
  assert.equal(valid.variants.length,1);
  assert.equal(valid.variants[0].config.environment.decision_s,1);
  assert.equal(valid.variants[0].config.evaluation.reference_controllers.detector_actuated.gap_s,3);
  await assertNoExecution();
});

test('authoring at 200 percent equivalent reflows and preserves keyboard navigation',limit,async t=>{
  // 1280 × 900 physical pixels at 2 device pixels per CSS pixel.
  const {page,url,assertNoExecution}=await startWorkbench(t,{width:640,height:450,deviceScaleFactor:2});
  await page.goto(url+'#designer/new-demo');
  assert.deepEqual(await page.evaluate(()=>[innerWidth,innerHeight,devicePixelRatio]),[640,450,2]);
  await expect(field(page,'environment.duration_s')).toBeEditable();
  await page.locator('.d-next button').press('Enter');
  await expect(page.locator('#d-panel')).toBeFocused();
  await expect(page.locator('.vj-method')).toContainText('fraction of the episode remaining');
  await capture(page,'zoom-controller');
  await page.locator('.d-next button').press('Enter');
  await page.locator('#alternatives').fill('6');
  await expect(page.locator('#matrix tbody tr')).toHaveCount(2);
  await page.locator('#studyNext').press('Enter');
  await page.locator('#jumpPortable').press('Enter');
  await expect(page.locator('#port-title')).toBeFocused();
  await capture(page,'zoom-sharing');
  await assertNoExecution();
});

for(const committed of [true,false])test('interrupted draft save '+(committed?'after local write':'before forwarding'),limit,async t=>{
  const {page,url,assertNoExecution}=await startWorkbench(t);
  await page.goto(url+'#designer/new-demo');
  const name=page.locator('#draftName'),save=page.locator('#saveDraft'),check=page.locator('#compareDraft');
  await name.fill('Original');
  await save.click();
  await expect(page.locator('#d-saved')).toContainText('Saved locally · Rev 2');
  let writes=0;
  page.on('request',request=>{if(request.url()===url+'drafts'&&request.method()==='POST')writes++});
  const interrupt=()=>page.route(url+'drafts',async route=>{
    if(committed)assert.equal((await route.fetch()).status(),200);
    await route.abort('failed');
  },{times:1});
  await interrupt();
  await name.fill('Revision three');
  await save.click();
  await expect(check).toBeVisible();
  await expect(save).toBeDisabled();
  await expect(page.locator('#d-saved')).toContainText('Save outcome unknown');
  await reviewButton(page).click();
  await expect(page.locator('#runLocal')).toBeDisabled();
  await expect(page.locator('#runSaveStatus')).toContainText('Compare with the saved draft');
  await page.locator('#backDesigner').click();
  await page.reload();
  await expect(name).toHaveValue('Revision three');
  await expect(check).toBeVisible();
  await page.route(url+'drafts/*',route=>route.abort(),{times:1});
  await check.press('Enter');
  await expect(page.locator('#saveDifference')).toContainText('Could not verify');
  await expect(save).toBeDisabled();
  await expect(name).toHaveValue('Revision three');
  await capture(page,'interrupted-'+committed);
  await check.press('Enter');
  await expect(check).toBeHidden();
  await expect(page.locator('#d-message')).toContainText(committed?'Saved revision 3 · Revision three. Matches this draft':'Saved revision 2 · Original.');
  assert.equal(await page.locator('#saveCheck').isHidden(),true);
  await expect(name).toHaveValue('Revision three');
  assert.equal(writes,1);
  if(committed){
    await expect(save).toBeDisabled();
    await interrupt();
    await name.fill('Revision four');
    await save.click();
    await expect(check).toBeVisible();
    await name.fill('More local edits');
    await check.click();
    await expect(page.locator('#d-message')).toContainText('Newer edits are still unsaved');
    await expect(name).toHaveValue('More local edits');
  }
  await expect(page.locator('#draftComparison')).toContainText(committed?'More local edits':'Original');
  await capture(page,'draft-compare-'+committed);
  await save.click();
  await expect(page.locator('#d-saved')).toContainText(committed?'Saved locally · Rev 5':'Saved locally · Rev 3');
  await expect(page.locator('#refreshDraft')).toHaveCount(0);
  await field(page,'environment.duration_s').fill('0');
  await expect(page.locator('#d-validation')).toBeVisible();
  await expect(page.locator('#d-validation')).toContainText('remaining settings are checked again');
  await assertNoExecution();
});

for(const nativeZoom of [false,true])test('keyboard remedies for reused traffic and delayed saves '+(nativeZoom?'at native Edge 200%':'at 375 px'),
  {...limit,skip:nativeZoom&&process.platform!=='win32'},async t=>{
  const {page,url,context,assertNoExecution}=await startWorkbench(t,{width:375,height:812,nativeZoom});
  await page.goto(url+'#designer/new-demo');
  await expect(page.locator('#reviewDraft')).toBeVisible();
  const dimensions=()=>page.evaluate(()=>[innerWidth,innerHeight,devicePixelRatio,visualViewport.scale]);
  if(nativeZoom){
    const before=await dimensions();
    const worker=context.serviceWorkers().find(worker=>worker.url().startsWith('chrome-extension:'))||
      await context.waitForEvent('serviceworker',{timeout:5000});
    const zoom=await worker.evaluate(async origin=>{
      const tab=(await chrome.tabs.query({})).find(tab=>tab.url.startsWith(origin));
      const initial=await chrome.tabs.getZoom(tab.id);
      await chrome.tabs.setZoom(tab.id,2);
      return [initial,await chrome.tabs.getZoom(tab.id)];
    },url);
    assert.deepEqual(zoom,[1,2]);
    await expect.poll(dimensions).toEqual([Math.ceil(before[0]/2),Math.ceil(before[1]/2),2,1]);
    t.diagnostic(JSON.stringify({before,zoom}));
  }
  t.diagnostic(JSON.stringify({browser:context.browser().version(),dimensions:await dimensions(),time:new Date()}));
  const session=await context.newCDPSession(page);
  async function focusShot(control,name){
    await expect(control).toBeFocused();
    await expect(control).toBeInViewport();
    await assertReflow(page);
    assert.ok(await control.evaluate(el=>el.matches(':focus-visible')&&getComputedStyle(el).outlineStyle!=='none'));
    if(process.env.JUNCTIONRL_SHOTS){
      const {data}=await session.send('Page.captureScreenshot',{format:'png',fromSurface:true,captureBeyondViewport:false});
      await writeFile(path.join(process.env.JUNCTIONRL_SHOTS,'author-'+(nativeZoom?'edge200-':'375-')+name+'.png'),Buffer.from(data,'base64'));
    }
  }
  const type=async (target,value)=>{
    await target.press('Control+a');
    await page.keyboard.type(value);
    await expect(page.locator('#d-aside')).not.toHaveAttribute('aria-busy','true');
  };
  const episodes=field(page,'training.episodes'),traffic=field(page,'training.traffic_seeds');
  const repeated=page.locator('#d-aside [data-fix="training.traffic_seeds"]');
  const drift=page.locator('#d-aside [data-fix="training.checkpoint_every_episodes"]');
  await section(page,2).press('Enter');
  await type(episodes,'9');
  await expect(repeated).toContainText('3 episodes reuse');
  await expect(repeated).toContainText('9 distinct seeds');
  await expect(repeated).toContainText('6 or fewer');
  await repeated.press('Enter');
  await focusShot(traffic,'traffic');
  await type(traffic,'101,102,103,104,105,106,107,108,109');
  await expect(repeated).toHaveCount(0);
  await type(traffic,'101,102,103,104,105,106');
  await expect(repeated).toHaveCount(1);
  await type(episodes,'6');
  await expect(repeated).toHaveCount(0);
  const cadence=field(page,'training.checkpoint_every_episodes');
  await type(cadence,'3');
  await section(page,1).press('Enter');
  await page.locator('.vj-advanced summary').press('Enter');
  const steps=field(page,'algorithm.parameters.n_steps');
  await type(steps,'8');
  await expect(drift).toContainText('Next aligned Save every setting for this variant: 4 episodes');
  await drift.press('Enter');
  await focusShot(cadence,'cadence');
  await type(cadence,'4');
  await expect(drift).toHaveCount(0);
  await type(cadence,'3');
  await expect(drift).toHaveCount(1);
  await section(page,1).press('Enter');
  if(!(await steps.isVisible()))await page.locator('.vj-advanced summary').press('Enter');
  await type(steps,'6');
  await expect(drift).toHaveCount(0);
  await section(page,2).press('Enter');
  await type(page.locator('#alternatives'),'6');
  await expect(page.locator('#matrix tbody tr')).toHaveCount(2);
  const matrix=page.locator('#matrix [role="region"]');
  await matrix.focus();
  await matrix.press('ArrowRight');
  t.diagnostic('matrix client/scroll '+JSON.stringify(await matrix.evaluate(e=>[e.clientWidth,e.scrollWidth,e.scrollLeft])));
  await assertReflow(page);
  const validation=field(page,'validation.traffic_seeds');
  await type(validation,'101');
  await page.locator('#studyNext').press('Enter');
  await expect(page.locator('#d-validation')).toBeFocused();
  await expect(page.locator('#d-error-list')).toHaveAttribute('aria-live','polite');
  await page.locator('#d-validation button').first().press('Enter');
  await focusShot(validation,'validation');
  await type(validation,'23');
  await expect(page.locator('#d-validation')).toBeHidden();
  await expect(validation).toBeFocused();
  await page.locator('#studyNext').press('Enter');
  await expect(page.locator('#exportDefinition')).toBeEnabled();
  await assertNoExecution();
});

test('six comparison factors preserve ordered splits and repairs across sections',{timeout:65000},async t=>{
  const {page,url,assertNoExecution}=await startWorkbench(t);
  await page.goto(url+'#designer/new-demo');
  await section(page,2).click();
  await field(page,'training.policy_seeds').fill('13,11');
  await field(page,'workers').fill('2');
  const factor=page.locator('#factor'),alts=page.locator('#alternatives');
  for(const key of ['environment.reward','environment.demand','algorithm.inputs','training.episodes','environment.duration_s','environment.decision_s']){
    await factor.selectOption(key);
    const numeric=['training.episodes','environment.duration_s','environment.decision_s'].includes(key);
    if(!numeric)await page.locator('.d-options input').first().check();
    else{
      await alts.fill('12,12');
      await expect(alts).toHaveAttribute('aria-invalid','true');
      await alts.fill('12, 15, 18, 21, 24, 27');
      await expect(alts).toHaveAttribute('aria-invalid','true');
      await alts.fill('12, 15, 18, 21, 24');
    }
    const count=numeric?6:2;
    await expect(page.locator('#matrix tbody tr')).toHaveCount(count);
    if(key==='environment.decision_s'){
      const validation=field(page,'validation.traffic_seeds');
      await validation.fill('101');
      await section(page,1).press('Enter');
      await expect(validation).toHaveCount(0);
      await page.locator('#d-error-list button').first().press('Enter');
      await expect(validation).toBeFocused();
      await validation.fill('23');
      await expect(page.locator('#matrix tbody tr')).toHaveCount(6);
      await expect(field(page,'workers')).toHaveValue('2');
      await page.locator('#matrix').evaluate(e=>e.scrollIntoView({block:'center'}));
      await capture(page,'six-variants');
    }
    await reviewButton(page).press('Enter');
    const plan=JSON.parse(await readFile(await download(page,'#exportDefinition'),'utf8'));
    assert.equal(plan.variants.length,count);
    const values=plan.variants.map(({config})=>{
      assert.deepEqual(config.training.policy_seeds,[13,11]);
      assert.deepEqual(config.training.traffic_seeds,[101,102,103,104,105,106]);
      assert.deepEqual(config.validation.traffic_seeds,[23]);
      assert.deepEqual(config.evaluation.traffic_seeds,[24,25]);
      return key.split('.').reduce((parent,part)=>parent[part],config);
    });
    assert.equal(new Set(values).size,count);
    t.diagnostic(key+' '+JSON.stringify(values));
    await page.locator('[data-edit="comparison.path"]').click();
  }
  await assertNoExecution();
});

test('customised junction refuses foreign corridor and requires detector reselection',limit,async t=>{
  const {page,url,assertNoExecution}=await startWorkbench(t);
  await page.goto(url+'#designer/new-demo');
  const scenario=field(page,'environment.scenario');
  const initial=await scenario.inputValue();
  await field(page,'environment.demand').selectOption('custom');
  await field(page,'environment.demand.E').fill('210, 220, 230, 240, 250');
  await page.locator('.vj-timing summary').click();
  await field(page,'environment.signal_timing.maximum_green_s').fill('42');
  await field(page,'environment.pedestrians').fill('150');
  const revision=await page.locator('#d-saved').innerText();
  await page.locator('.vj-stages button').nth(1).press('Enter');
  await expect(page.locator('#d-saved')).toHaveText(revision);
  await expect(page.locator('.vj-rates-host')).toContainText('250');
  const exported=async()=>{
    await page.locator('.d-tools summary').click();
    return JSON.parse(await readFile(await download(page,'#exportDraft'),'utf8'));
  };
  const original=await exported();
  const invalid=structuredClone(original);
  invalid.config.environment.kind='corridor';
  await page.locator('.d-tools summary').click();
  await choose(page,'#importDraft',{name:'corridor.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(invalid))});
  await expect(page.locator('#d-message')).toContainText('command-line experiment for a corridor');
  assert.deepEqual(await exported(),original);
  t.diagnostic('retained draft '+JSON.stringify([original.id,original.source,original.revision]));
  await field(page,'environment.pedestrians').fill('0');
  await section(page,2).click();
  await page.locator('#detectorDropout').check();
  const lane=page.locator('#dropout-lane_id');
  await lane.selectOption({index:1});
  await expect(lane).not.toHaveAttribute('aria-invalid','true');
  await section(page,0).click();
  page.once('dialog',dialog=>dialog.dismiss());
  await scenario.selectOption('five_leg');
  await expect(scenario).toHaveValue(initial);
  page.once('dialog',dialog=>dialog.accept());
  await scenario.selectOption('five_leg');
  await expect(page.locator('.vj-rates-host')).toContainText('45%');
  await page.locator('#d-error-list button').first().press('Enter');
  await expect(lane).toBeFocused();
  await expect(lane).toHaveValue('');
  await lane.selectOption({index:1});
  await reviewButton(page).click();
  const final=JSON.parse(await readFile(await download(page,'#resolved'),'utf8'));
  assert.equal(final.draft.config.environment.scenario,'five_leg');
  assert.deepEqual(final.draft.config.environment.demand,original.config.environment.demand);
  assert.deepEqual(final.draft.config.environment.signal_timing,original.config.environment.signal_timing);
  await assertNoExecution();
});

test('late capped estimate cannot replace an invalid or repaired uncapped plan',limit,async t=>{
  const {page,url,assertNoExecution}=await startWorkbench(t);
  await page.goto(url+'#designer/new-demo');
  await section(page,2).press('Enter');
  const cap=field(page,'training.recording.byte_limit');
  const aside=page.locator('#d-aside');
  await expect(cap).toHaveValue('1000000');
  await expect(aside).toContainText('1 MB explicit limit');
  const profile=page.locator('#profile');
  await profile.selectOption('off');
  await expect(aside).toContainText('Disabled');
  await profile.selectOption('research');
  await expect(cap).toHaveValue('1000000');
  await expect(aside).toContainText('1 MB explicit limit');
  await expect(aside).not.toHaveAttribute('aria-busy','true');
  let started,resume,delivered;
  const sent=new Promise(resolve=>started=resolve);
  const older=new Promise(resolve=>resume=resolve);
  const done=new Promise(resolve=>delivered=resolve);
  await page.route(url+'study/preview',async route=>{
    const data=route.request().postDataJSON();
    const response=await route.fetch();
    started(data.configs[0].training.recording.byte_limit);
    await older;
    await route.fulfill({response});
    delivered();
  },{times:1});
  await cap.fill('2000000');
  assert.equal(await sent,2000000);
  await cap.fill('');
  await expect(aside).toContainText('Enabled · no explicit cap');
  await section(page,0).click();
  const duration=field(page,'environment.duration_s');
  await duration.fill('0');
  await expect(aside).toContainText('Estimate from the last valid settings');
  resume();
  await done;
  await expect(aside).toContainText('Enabled · no explicit cap');
  await expect(aside).not.toContainText('2 MB');
  await expect(duration).toBeFocused();
  await capture(page,'late-budget');
  await duration.fill('108');
  await section(page,2).click();
  await field(page,'training.recording.every_episodes').fill('3');
  await field(page,'workers').fill('2');
  await reviewButton(page).click();
  await expect(page.locator('#d-panel')).toContainText('Volume reserve');
  const plan=JSON.parse(await readFile(await download(page,'#resolved'),'utf8'));
  assert.equal(plan.draft.workers,2);
  const recording=plan.variants[0].config.training.recording;
  assert.equal(recording.profile,'research');
  assert.equal(recording.every_episodes,3);
  assert.equal(recording.byte_limit,undefined);
  assert.equal(plan.workload.recordingBytes,null);
  assert.equal(plan.workload.uncappedRecording,true);
  const mixed=await page.evaluate(variant=>{
    const capped=structuredClone(variant);
    capped.config.training.recording.byte_limit=1000000;
    return Planner.workload(Study.summary([variant,capped]));
  },plan.variants[0]);
  assert.match(mixed,/Uncapped and 1 MB in explicit limits/);
  await assertNoExecution();
});

test('held-out order invalidates definition and worker changes require new local review',limit,async t=>{
  const {page,url,prepares,submissions,assertNoExecution}=await startWorkbench(t);
  await page.goto(url+'#designer/new-demo');
  await section(page,2).press('Enter');
  await page.locator('#alternatives').fill('6');
  await field(page,'training.policy_seeds').fill('11,13');
  const saved=page.waitForResponse(r=>r.url()===url+'drafts'&&r.request().method()==='POST');
  await page.locator('#saveDraft').click();
  const receipt=await (await saved).json();
  await reviewButton(page).click();
  const original=JSON.parse(await readFile(await download(page,'#exportDefinition'),'utf8'));
  const dialog=page.getByRole('dialog',{name:'Run this study locally?'});
  const review=async workers=>{
    await page.locator('#runLocal').click();
    await expect(dialog.getByRole('button',{name:'Confirm and run',exact:true})).toBeEnabled();
    assert.equal(prepares.at(-1).workers,workers);
    assert.equal(prepares.at(-1).draft.id,receipt.draft.id);
    assert.equal(prepares.at(-1).draft.token,receipt.token);
    assert.equal(prepares.at(-1).definition.definitionId,original.definitionId);
    await page.keyboard.press('Escape');
    await expect(dialog).toBeHidden();
  };
  await review(1);
  const changed=structuredClone(original);
  for(const variant of changed.variants)variant.config.evaluation.traffic_seeds.reverse();
  await choose(page,'#checkDefinition',{name:'stale-order.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(changed))});
  await expect(page.locator('#definitionStatus')).toContainText('Definition ID differs');
  await expect(page.locator('#restoreDefinition')).toBeHidden();
  await page.locator('#backDesigner').click();
  await field(page,'workers').fill('2');
  await reviewButton(page).click();
  const updated=JSON.parse(await readFile(await download(page,'#exportDefinition'),'utf8'));
  assert.deepEqual(updated,original);
  assert.equal(prepares.length,1);
  await review(2);
  assert.equal(prepares.length,2);
  assert.equal(submissions.length,0);
  t.diagnostic('workers 1,2 definition '+original.definitionId+' prepares '+prepares.length+' submissions '+submissions.length);
  await assertNoExecution();
});

test('same-named second draft cannot receive a preview from another draft',limit,async t=>{
  const {page,url,prepares,submissions,assertNoExecution}=await startWorkbench(t);
  await page.goto(url+'#designer/new-demo');
  await section(page,3).click();
  const proposal=await download(page,'#template');
  const source=JSON.parse(await readFile(proposal,'utf8'));
  await choose(page,'#loadProposal',proposal);
  const accept=await page.locator('#acceptProposal').elementHandle();
  await page.locator('#duplicate').click();
  await page.locator('#draftName').fill('Demonstration');
  await section(page,3).click();
  await accept.evaluate(el=>el.click());
  await expect(page.locator('#acceptProposal')).toHaveCount(0);
  const expected=JSON.parse(await readFile(await download(page,'#template'),'utf8'));
  assert.notEqual(expected.draftId,source.draftId);
  const forged={...source,revision:expected.revision};
  await choose(page,'#loadProposal',{name:'other.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(forged))});
  await expect(page.locator('#proposalPreview')).toContainText('Stale proposal');
  await expect(page.locator('#acceptProposal')).toHaveCount(0);
  await reviewButton(page).click();
  const result=JSON.parse(await readFile(await download(page,'#resolved'),'utf8'));
  assert.equal(result.draft.name,'Demonstration');
  assert.equal(result.draft.id,expected.draftId);
  assert.equal(result.variants[0].config.environment.decision_s,9);
  assert.equal(result.origin,null);
  t.diagnostic('source / current '+JSON.stringify([source.draftId,expected.draftId]));
  const other=await page.context().newPage();
  const foreign='a'.repeat(64);
  for(const endpoint of ['catalog/0','starter','series/0','data/0','episode/0/*']){
    await other.route(url+endpoint,async route=>{
      const response=await route.fetch();
      await route.fulfill({response,json:{...await response.json(),source:foreign}});
    });
  }
  await other.route(url+'drafts/'+foreign,route=>route.fulfill({json:{items:[],skipped:0}}));
  await other.goto(url+'#designer/new-demo');
  await expect(other.locator('#draftName')).toHaveValue('Demonstration');
  await other.locator('.d-tools summary').click();
  const snapshot=JSON.parse(await readFile(await download(other,'#exportDraft'),'utf8'));
  assert.equal(snapshot.source,foreign);
  assert.equal(snapshot.revision,source.revision);
  await section(other,3).click();
  await choose(other,'#loadProposal',proposal);
  await expect(other.locator('#proposalPreview')).toContainText('Stale proposal');
  await expect(other.locator('#acceptProposal')).toHaveCount(0);
  await other.locator('#sample').press('Enter');
  await expect(other.locator('#proposalPreview')).toContainText(foreign);
  await other.locator('#rejectProposal').press('Enter');
  await other.locator('.d-tools summary').click();
  assert.deepEqual(JSON.parse(await readFile(await download(other,'#exportDraft'),'utf8')),snapshot);
  assert.equal(prepares.length+submissions.length,0);
  await assertNoExecution();
});

test('Studies preserves dirty edits and offers comparison before refreshing a changed draft',limit,async t=>{
  const {page,context,url,prepares,assertNoExecution}=await startWorkbench(t);
  await page.goto(url+'#designer/new-demo');
  await page.locator('#draftName').fill('Baseline');
  await page.locator('#saveDraft').click();
  await expect(page.locator('#d-saved')).toContainText('Saved locally · Rev 2');
  const savedURL=page.url();
  const peer=await context.newPage();
  await peer.goto(savedURL);
  await expect(peer.locator('#draftName')).toHaveValue('Baseline');
  await page.locator('#draftName').fill('My unsaved edits');
  await expect(page.locator('#d-aside')).not.toHaveAttribute('aria-busy','true');
  await peer.locator('#draftName').fill('Newer elsewhere');
  await peer.locator('#saveDraft').click();
  await expect(peer.locator('#d-saved')).toContainText('Saved locally · Rev 3');
  for(const action of ['Edit draft','Review']){
    await navigate(page,'Studies').click();
    await page.getByRole('article').filter({hasText:'Newer elsewhere'}).getByRole('button',{name:action,exact:true}).click();
    await expect(page.locator('#draftName')).toHaveValue('My unsaved edits');
    await expect(page.locator('#saveCheck')).toContainText('revision 3 · Newer elsewhere');
    await expect(page.locator('#saveDraft')).toBeDisabled();
  }
  await expect(page.locator('#runLocal')).toBeDisabled();
  await page.locator('#compareDraft').press('Enter');
  await expect(page.locator('#draftComparison')).toContainText('My unsaved edits');
  await expect(page.locator('#draftComparison')).toContainText('Newer elsewhere');
  await capture(page,'dirty-reopen');
  await page.locator('#refreshDraft').press('Enter');
  await expect(page.locator('#draftName')).toHaveValue('Newer elsewhere');
  await expect(page.locator('#d-saved')).toContainText('Saved locally · Rev 3');
  await page.locator('#library').selectOption({label:'Unsaved · My unsaved edits copy'});
  await expect(page.locator('#draftName')).toHaveValue('My unsaved edits copy');
  await expect(page).not.toHaveURL(savedURL);
  assert.equal(prepares.length,0);
  await assertNoExecution();
});

test('Back cannot reopen a removed clean draft from the in-memory library',limit,async t=>{
  const {page,url,prepares,assertNoExecution}=await startWorkbench(t);
  await page.goto(url+'#designer/new-demo');
  await page.locator('#saveDraft').click();
  await expect(page.locator('#d-saved')).toContainText('Saved locally');
  const original=page.url();
  await navigate(page,'Studies').click();
  await expect(page).toHaveURL(/#studies$/);
  await page.route(url+'drafts/*',route=>route.fulfill({json:{items:[],skipped:0}}));
  await page.goBack();
  await expect(page).toHaveURL(original);
  await expect(page.locator('#designer-title')).toHaveText('Draft unavailable');
  await expect(page.locator('#saveDraft')).toHaveCount(0);
  await expect(page.locator('#runLocal')).toHaveCount(0);
  await page.locator('.d-route a[href="#studies"]').click();
  await expect(page).toHaveURL(/#studies$/);
  assert.equal(prepares.length,0);
  await assertNoExecution();
});
