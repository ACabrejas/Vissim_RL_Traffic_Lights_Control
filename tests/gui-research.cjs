'use strict';
// From the source checkout, set PYTHON to a Python with pytest and the GUI
// dependencies. Run node --test tests/gui-research.cjs with Playwright installed.
const test = require('node:test');
const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const {once} = require('node:events');
const path = require('node:path');
const {chromium} = require('playwright');

const root = path.resolve(__dirname, '..');
const server = String.raw`
import subprocess, sys, tempfile
from pathlib import Path
from threading import Thread
from uuid import uuid4
sys.path.insert(0, 'tests')
from test_research_notebook import bundle
from junctionrl.deployment.operator import BatchOperator
from junctionrl.experiments.storage import write_json
from junctionrl.gui import app, runner

blocked = []
def forbidden(*args, **kwargs):
    blocked.append(True)
    raise AssertionError("Work execution or provider access attempted")
subprocess.Popen = runner.submit = runner.recover = BatchOperator._call = forbidden

with tempfile.TemporaryDirectory() as temp:
    workspace = Path(temp)
    recording = bundle.__wrapped__(workspace)
    # The notebook fixture needs only an empty checkpoint. The Workbench
    # catalog additionally reads the committed training history.
    state = next((recording / 'policies/11/checkpoints').glob('*/state.json'))
    write_json(state, dict(completed_episodes=1, decisions=12,
                           episodes=[dict(episode=1, traffic_metrics={})]))
    row = app.load_catalog_entry(recording, 11)
    assert row['recording']['available']
    with app.WorkbenchServer(('127.0.0.1', 0), app.Handler) as http:
        app.initialize(http, [recording], workspace)
        draft = dict(schema=1, id=str(uuid4()), revision=1, name='Nine seconds',
                     source=app.source_id(row), workers=1, config=row['config'],
                     comparison=dict(path='', values=[]))
        app.save_entry(http.library, dict(draft=draft))
        thread = Thread(target=http.serve_forever, daemon=True)
        thread.start()
        print(http.server_port, flush=True)
        sys.stdin.read()
        http.shutdown()
        thread.join()
        assert not blocked
`;

async function fixture(t) {
  const python = spawn(process.env.PYTHON || 'python', ['-B', '-c', server], {
    cwd:root, windowsHide:true, env:{...process.env, PYTHONPATH:process.env.PYTHONPATH||path.join(root,'src')}
  });
  let errors = '';
  python.stderr.on('data', chunk => { errors += chunk; });
  const closed = once(python, 'close');
  t.after(async () => {
    python.stdin.end();
    assert.equal((await closed)[0], 0, errors);
  });
  const port = await Promise.race([
    once(python.stdout,'data').then(([data]) => Number(data.toString().trim())),
    closed.then(() => { throw Error('Fixture server stopped. ' + errors); })
  ]);
  assert.ok(Number.isInteger(port) && port > 0);
  return 'http://127.0.0.1:' + port;
}

async function workbench(t) {
  const origin = await fixture(t);
  const browser = await chromium.launch({
    channel:process.platform === 'win32' ? 'msedge' : undefined,
    args:['--disable-gpu','--disable-background-networking']
  });
  t.after(() => browser.close());
  const context = await browser.newContext({serviceWorkers:'block'});
  const page = await context.newPage();
  page.setDefaultTimeout(5000);
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/*', async route => {
    const req = route.request(), url = new URL(req.url());
    if (url.origin !== origin || /^\/(?:batch\/|(?:submit|recover|cancel|deploy)$)/.test(url.pathname)) {
      errors.push('Unexpected request ' + url.pathname);
      return route.abort();
    }
    if (['/research/run','/research/commentary'].includes(url.pathname)) {
      errors.push('Unexpected action ' + url.pathname);
      return route.abort();
    }
    return route.continue();
  });
  return {origin,page,errors,context};
}

test('Workspace cloud setting persists without Batch access', async t => {
  const {origin,page,errors}=await workbench(t);
  await page.goto(origin);
  await page.click('[data-nav=settings]');
  await page.waitForSelector('#allowCloudSpending:enabled');
  const toggle=page.getByRole('switch',{name:'Allow cloud spending'});
  const save=page.getByRole('button',{name:'Save changes'});
  assert.equal(await toggle.isChecked(),false);
  assert.equal(await page.inputValue('#cs-limit'),'0');
  await page.selectOption('#cs-currency','GBP');
  await page.fill('#cs-limit','5.25');
  await save.click();
  await page.waitForSelector('#allowCloudSpending:enabled');
  assert.equal(await toggle.isChecked(),false);
  await toggle.check();
  await save.click();
  await page.waitForSelector('.cs-on');
  await page.reload();
  await page.waitForSelector('.cs-on');
  assert.equal(await toggle.isChecked(),true);
  assert.equal(await page.inputValue('#cs-limit'),'5.25');
  assert.equal(await page.inputValue('#cs-currency'),'GBP');
  await page.setViewportSize({width:375,height:812});
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  await page.fill('#cs-limit','invalid');
  await toggle.uncheck();
  await save.click();
  await page.waitForSelector('#cs-saved:not(.cs-on)');
  await page.reload();
  await page.waitForSelector('#allowCloudSpending:enabled');
  assert.equal(await toggle.isChecked(),false);
  assert.deepEqual(errors,[]);
});

test('Cite signals, append a correction and review a bounded local comparison', async t => {
  const {origin,page,errors,context}=await workbench(t);
  const runs=[];
  const click = selector => page.locator(selector).click();
  async function action(selector, name) {
    const [reply] = await Promise.all([
      page.waitForResponse(r => r.url() === origin + '/research/' + name),
      click(selector)
    ]);
    const body = await reply.json();
    assert.ok(reply.ok(), name + ' failed: ' + body.error);
    return body;
  }

  async function local(path, data) {
    const response = await page.request.post(origin + path, {data,headers:{Origin:origin}});
    assert.ok(response.ok(), path + ' failed: ' + response.status());
    return response.json();
  }
  const {source} = await (await page.request.get(origin + '/catalog/0')).json();
  await page.goto(origin + '/?run=' + source.slice(0,16) + '&episode=1&step=5&interval=0#decisions');
  await page.waitForSelector('[data-ji=d4][aria-pressed=true]');
  await page.getByText('All recorded lanes',{exact:true}).press('Enter');
  const lanes=page.getByRole('region',{name:'All recorded lane queues'});
  assert.equal(await lanes.getByRole('rowheader',{name:'1',exact:true}).count(),1);
  const amber=page.getByRole('button',{name:/Amber · 3 s\s*39–42 s/});
  await amber.press('Enter');
  assert.equal(await amber.getAttribute('aria-pressed'),'true');
  assert.equal(await amber.evaluate(el=>el===document.activeElement),true);
  assert.equal(await lanes.isVisible(),true);
  await page.locator('[data-ji=p0]').press('Enter');
  await page.getByRole('button',{name:'Zoom diagrams in'}).press('Enter');
  const diagram=page.locator('.ji-diagram').first();
  const centered=await diagram.getAttribute('viewBox');
  await page.getByRole('button',{name:'Pan diagrams right'}).press('Enter');
  assert.notEqual(await diagram.getAttribute('viewBox'),centered);
  await diagram.press('ArrowLeft');
  assert.equal(await diagram.getAttribute('viewBox'),centered);
  await diagram.press('Home');
  const request = (await action('#citeInterval','cite')).citation;
  await click('[data-ji=next]');
  const onset = (await action('#citeInterval','cite')).citation;
  assert.equal(request.requestedStage, 7);
  assert.equal(request.decisionStartSeconds, 36);
  assert.equal(onset.intervalStartSeconds, 45);
  assert.equal(onset.greenStage, 7);
  assert.equal(onset.requestedStage, 6);

  await click('#useCitations');
  const field = name => page.locator('[name="' + name + '"]');
  const question = 'Does the decision interval affect signal response?';
  const inert = 'A single event <b id="note-marker">cannot</b> establish cause.';
  await field('question').fill(question);
  await field('author').fill('Reviewer');
  await field('hypothesis').fill('A shorter interval may reduce the wait for green.');
  await field('intendedTest').fill('Compare 9 s and 6 s with matched traffic and three learners.');
  await field('uncertainty').fill(inert);
  await field('status').selectOption('inconclusive');
  await page.selectOption('#claimKind','reconstructed');
  await page.fill('#claimText','Green began nine seconds after the request.');
  await click('#addClaim');
  const first = (await action('#saveNote','save')).entry;
  assert.deepEqual(first.claims[0].citationIds, [request.citationId,onset.citationId]);
  await page.waitForSelector('#editNote');
  assert.equal(await page.locator('#note-marker').count(), 0);
  assert.ok((await page.textContent('#view')).includes(inert));

  await click('#editNote');
  await page.selectOption('#claimKind','inferred');
  await page.selectOption('#claimRole','contrary');
  await page.fill('#claimText','Clearance alone could explain the wait.');
  await click('#addClaim');
  const second = (await action('#saveNote','save')).entry;
  assert.equal(second.predecessor, first.entryId);
  assert.equal(second.noteId, first.noteId);
  assert.equal(second.claims.at(-1).role,'contrary');

  await page.waitForSelector('#planNote');
  await page.reload();
  await page.waitForSelector('#planNote');
  await page.locator('[data-evidence]').nth(1).click();
  await page.waitForSelector('[data-ji=d5][aria-pressed=true]');
  await page.waitForSelector('[data-ji=p0][aria-pressed=true]');
  await click('[data-nav=notebook]');
  const note = await action('[data-note]', 'read');
  assert.deepEqual(note.entries, [first, second]);
  assert.equal(note.locations[onset.citationId], 0);
  assert.equal(note.checks[request.citationId], 'verified');

  async function fitPhone() {
    await page.setViewportSize({width:390, height:844});
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
      'The page should fit a phone screen');
    await page.setViewportSize({width:1280, height:720});
  }
  await page.waitForSelector('#planNote');
  await fitPhone();

  async function preview(reviewer, draftId, exact=false) {
    await click('#planNote');
    if (draftId) await page.selectOption('#researchDraft',draftId);
    await page.fill('#researchReviewer',reviewer);
    if (!exact) await page.fill('#researchAlternative','6');
    await page.selectOption('#researchMetric','response');
    const plan = await action('#researchPreview','preview');
    assert.deepEqual(plan.definition.variants.map(v => v.config.environment.decision_s), [9,6]);
    assert.deepEqual(plan.request.evidence,second.citations);
    assert.equal(plan.target,'local');
    const learnerRuns = plan.definition.variants.reduce((n,v) => n + v.config.training.policy_seeds.length,0);
    assert.equal(learnerRuns,6);
    assert.equal(plan.workload.learners,learnerRuns);
    assert.equal(plan.workload.episodes,36);
    assert.equal(plan.workload.seconds,3888);
    for (const {config:c} of plan.definition.variants) {
      assert.deepEqual(c.training.policy_seeds,[11,12,13]);
      assert.deepEqual(c.training.traffic_seeds,[101,102,103,104,105,106]);
      assert.deepEqual(c.validation.traffic_seeds,[23]);
      assert.deepEqual(c.evaluation.traffic_seeds,[24,25]);
    }
    await page.waitForSelector('#researchPropose');
    assert.match(await page.locator('#researchPlan').innerText(), /Offline comparison helper/);
    const runsTile = page.locator('#researchPlan .rr-stats > div').filter({hasText:'Learner runs'});
    assert.equal(await runsTile.locator('b').innerText(), String(learnerRuns));
    return plan;
  }
  async function decide(id,reason,revision) {
    await page.fill('#researchReason',reason);
    const [result, request] = await Promise.all([
      action('#research' + id,'decide'),
      page.waitForRequest(r => r.url() === origin + '/research/decide')
    ]);
    assert.equal(request.postDataJSON().revision, revision);
    return result;
  }
  const plan = await preview('Reviewer');
  await fitPhone();
  const proposal = await action('#researchPropose','propose');
  assert.equal(proposal.mode,'propose');
  assert.equal(proposal.plan.planId,plan.planId);
  assert.equal(proposal.jobId,null);
  assert.equal(proposal.proposal.author,'JunctionRL offline comparison helper');
  assert.deepEqual(proposal.proposal.citationIds,first.claims[0].citationIds);
  await page.waitForSelector('#researchCorrect');
  await fitPhone();
  // A second reviewer opened the original version before the correction.
  const other = await context.newPage();
  other.setDefaultTimeout(5000);
  await other.route('**/*', route => {
    const req=route.request(), url=new URL(req.url());
    if (url.origin !== origin || (req.method() !== 'GET' &&
        !['/research/detail','/research/decide'].includes(url.pathname))) {
      errors.push('Unexpected second-tab request ' + url.pathname);
      return route.abort();
    }
    return route.continue();
  });
  await other.goto(page.url());
  await other.waitForSelector('#researchAccept');
  const corrected = await decide('Correct','Explain how route matching and exclusions affect coverage.',proposal.history.length);
  assert.equal(corrected.history.at(-1).decision,'correct');
  assert.deepEqual(corrected.history.at(-1).proposal,proposal.proposal);
  assert.notEqual(corrected.proposal.rationale, proposal.proposal.rationale);
  await page.getByText(corrected.proposal.rationale, {exact:false}).first().waitFor();
  await other.fill('#researchReason','A different review of the original proposal.');
  const [staleReview] = await Promise.all([
    other.waitForResponse(r => r.url() === origin + '/research/decide'),
    other.click('#researchAccept')
  ]);
  assert.equal(staleReview.request().postDataJSON().revision,proposal.history.length);
  assert.equal(staleReview.status(),409);
  await other.locator('#view [role=alert]:visible').first().waitFor();
  assert.equal((await local('/research/list',{})).drafts.length,1);
  await other.click('#rnRefresh');
  await other.getByText(corrected.proposal.rationale,{exact:false}).first().waitFor();
  await other.close();
  const accepted = await decide('Accept','Keep the approved matched comparison.',corrected.history.length);
  assert.equal(accepted.status,'accepted');
  assert.ok(accepted.childId);
  assert.notEqual(accepted.childId,plan.draftId);
  assert.equal(accepted.jobId,null);

  async function reopen() {
    await page.goto(origin + '/#notebook');
    await click('[data-note]');
    await page.waitForSelector('#planNote');
  }
  await page.getByText('Draft saved.',{exact:false}).first().waitFor();
  await click('#researchChild');
  await page.waitForSelector('#draftInvestigation');
  assert.ok(page.url().endsWith('#review/'+accepted.childId));
  await click('#draftInvestigation');
  await page.waitForSelector('#researchChild');
  assert.ok(page.url().endsWith('#notebook/detail/'+accepted.id));
  await reopen();
  const duplicate = await local('/research/decide',{id:accepted.id, decision:'accept', revision:corrected.history.length,
    reviewer:'Reviewer',reason:'Keep the approved matched comparison.'});
  assert.equal(duplicate.childId,accepted.childId);
  const {drafts} = await local('/research/list',{});
  assert.equal(drafts.length,2);

  // An otherwise identical revision from another source must be identifiable
  // before preview. Force matching short prefixes and a long name on a phone.
  {
    const picker = await context.newPage();
    const original = structuredClone(drafts.find(d=>d.draft.id===plan.draftId));
    original.draft.name = 'Morning crossing '.repeat(5).trim();
    const different = id => id.slice(0,-1)+(id.endsWith('1')?'2':'1');
    const twin = {...original.draft,id:different(original.draft.id),source:different(original.draft.source)};
    await picker.route('**/*', async r=>{
      const request=r.request(), url=new URL(request.url());
      if(url.origin!==origin||!(request.method()==='GET'||['/research/read','/research/list'].includes(url.pathname))){
        errors.push('Unexpected picker request '+url.pathname);
        return r.abort();
      }
      if(url.pathname==='/research/list'){
        const data=await (await r.fetch()).json();
        return r.fulfill({json:{...data,drafts:[original,{...original,draft:twin}]}});
      }
      return r.continue();
    });
    await picker.setViewportSize({width:320,height:720});
    await picker.goto(origin+'/#notebook');
    await picker.click('[data-note]');
    await picker.click('#planNote');
    await picker.waitForSelector('#researchDraft');
    const options=await picker.locator('#researchDraft option').allTextContents();
    assert.equal(options.length,2);
    assert.notEqual(options[0],options[1]);
    await picker.getByText('Full draft and source IDs',{exact:true}).press('Enter');
    for(const [index,d] of [original.draft,twin].entries()){
      await picker.selectOption('#researchDraft',d.id);
      const summary=await picker.innerText('#researchSelection');
      const ids=await picker.innerText('#researchIDs');
      assert.ok(summary.includes(d.name));
      for(const id of [d.id,d.source]){
        assert.ok(options[index].includes(id));
        assert.ok(summary.includes(id));
        assert.ok(ids.includes(id));
      }
      assert.ok(await picker.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    }
    await picker.close();
  }

  // An edit from another tab invalidates the old proposal, even for the same seeds.
  await preview('Reviewer B',plan.draftId);
  await action('#researchPropose','propose');
  await page.waitForSelector('#researchAccept');
  const base = drafts.find(d => d.draft.id === plan.draftId);
  base.draft.revision++;
  base.draft.name = 'Updated baseline';
  await local('/drafts',{draft:base.draft,token:base.token});
  const [stale] = await Promise.all([
    page.waitForResponse(r => r.url() === origin + '/research/decide'),
    click('#researchAccept')
  ]);
  assert.equal(stale.status(),409);
  await page.locator('#view [role=alert]:visible').first().waitFor();
  assert.equal((await local('/research/list',{})).drafts.length,2);

  await reopen();
  await preview('Second reviewer',plan.draftId);
  await action('#researchPropose','propose');
  const rejected = await decide('Reject','Do not duplicate this proposal.',0);
  assert.equal(rejected.status,'rejected');
  assert.equal(rejected.jobId,null);

  await page.locator('.rr .tag',{hasText:'rejected'}).waitFor();
  await reopen();
  const exact = await preview('Reviewer',accepted.childId,true);
  assert.equal(exact.alternative,null);
  assert.equal(exact.draftId,accepted.childId);
  // Render a synthetic completed result. Neither command ever reaches Python.
  const report = {
    jobId:'fake-job', attemptId:'second', attempts:['first','second'],
    summary:{metric:'response', phase:'training', unit:'seconds', reference:'Baseline',
      definition:'First request to matching green', limitations:['Incomplete recording'],
      coverage:{expected:36,verified:35,matched:17,complete:false,variants:[]},
      findings:{inconclusive:true,description:'Insufficient matched coverage.'},
      citations:[{id:'recording-1'}]},
    commentary:null, commentaryError:'Interpretation unavailable'
  };
  const result = {id:exact.planId,mode:'run',plan:exact,status:'submitted',
                  jobId:report.jobId,history:[],report,proposal:corrected.proposal};
  let retries = 0;
  await page.route(origin + '/jobs/' + report.jobId, r =>
    r.fulfill({json:{id:report.jobId,state:'completed',total:2,attempt:2,variant:2}}));
  await page.route(origin + '/research/detail', r => r.request().postDataJSON().id === result.id
    ? r.fulfill({json:result}) : r.fallback());
  await page.route(origin + '/research/commentary', r => {
    ++retries;
    report.commentaryError = null;
    report.commentary = {author:proposal.proposal.author,text:'Coverage prevents inference.',citationIds:['recording-1']};
    return r.fulfill({json:result});
  });
  await page.route(origin + '/research/run', r => {
    runs.push(r.request().postDataJSON());
    return r.fulfill({json:result});
  });
  await click('#researchRun');
  await page.waitForSelector('#researchConfirmRun');
  assert.deepEqual(runs,[]);
  await click('#researchConfirmRun');
  await page.getByText('Insufficient matched coverage.',{exact:true}).waitFor();
  await fitPhone();
  assert.equal(retries,0);
  await click('#researchCommentary');
  await page.getByText('Coverage prevents inference.',{exact:true}).waitFor();
  assert.equal(retries,1);
  assert.deepEqual(runs,[{planId:exact.planId,confirm:true}]);
  await reopen();
  assert.equal(runs.length,1);
  // An unavailable citation remains visible but cannot launch a plan or link.
  await page.route(origin + '/research/read', r => r.fulfill({json:{
    ...note, checks:{...note.checks,[onset.citationId]:'changed'},locations:{}
  }}));
  await page.reload();
  await page.waitForSelector('#planNote:disabled');
  assert.ok(await page.locator('[data-evidence]').nth(1).isDisabled());
  await page.getByText('changed',{exact:true}).first().waitFor();
  await page.getByRole('button',{name:'Go to affected citation'}).press('Enter');
  const affected=page.locator('.rn-source[data-citation-unavailable]').first();
  assert.equal(await affected.evaluate(el=>el===document.activeElement),true);
  await affected.getByRole('button',{name:'Recheck citation'}).press('Enter');
  await page.waitForSelector('#planNote:disabled');
  assert.equal(await page.locator('#rnRefresh').evaluate(el=>el===document.activeElement),true);
  assert.deepEqual(errors,[]);
});
