'use strict';
// node --test tests/gui-execution.cjs tests/gui-batch.cjs
// Every request is intercepted, including navigation. The offline ZIP case
// needs Python with the GUI extra. Set PYTHON and PYTHONPATH for a wheel.
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const {execFileSync} = require('node:child_process');
const {readFile} = require('node:fs/promises');
const {chromium} = require('playwright');
const gui = path.join(__dirname,'..','src','junctionrl','gui');
const origin = 'http://127.0.0.1:43210';
const assets = ['style.css','jobs.css','deploy.css','workbench.css','planner.js','jobs.js','deploy.js'];
const shell = `<!doctype html><meta charset="utf-8">
  ${assets.map(name => name.endsWith('css') ? '<link rel="stylesheet" href="/'+name+'">' :
    '<script src="/'+name+'"></script>').join('')}
  <body class="wb"><div id="canvas"><main><div id="toolbar"></div><div id="view"></div>
  <button onclick="Jobs.prepare(doc,{warnings:[]},'Morning traffic',()=>valid,window.workerCount??2,window.draft)" id="run">Review</button>
  <button onclick="Deploy.show(doc,()=>valid)" id="zip">Export</button></main></div>
  <script>
    window.esc = v => {
      const e = document.createElement('span');
      e.textContent = v;
      return e.innerHTML.replaceAll('"','&quot;');
    };
    window.valid = true;
    window.Workbench = {jobs:id=>window.submitted=id,settings:()=>window.settings=true,studies:()=>window.studies=true};
    window.Research = {forJob:id=>window.investigation=id};
  </script>`;
const definitionId = '1234abcd'.repeat(8);
const config = {algorithm:{name:'ppo'},environment:{scenario:'cross'},training:{episodes:20,
  policy_seeds:[11,22],traffic_seeds:[31,32]},validation:{traffic_seeds:[41]},evaluation:{traffic_seeds:[51]}};
const doc = {definitionId,packageVersion:'test',variants:['Baseline','Variant 1'].map((label,i)=>({label,
  config:{...config,environment:{...config.environment,decision_s:i?6:9}}}))};
const id = 'ab019d47'.repeat(4);
const attemptId = 'ac96'.repeat(8);
const updatedAt = '2026-01-12T11:13:06Z';
const sample = {id,definitionId,attemptId,attempt:2,variant:1,total:2,state:'running',stage:'train',
  createdAt:updatedAt,updatedAt,workers:2,message:'Running train.',progressInfo:{
    attemptId,variant:1,stage:'train',learners:[11,22].map((policySeed,i)=>({
      policySeed,requestedEpisodes:20,liveStatus:'observed',
      live:{completedEpisodes:10+i,currentEpisode:11+i,currentEpisodeDecisions:i?12:594,decisions:i?6612:6594,
        attemptDecisionsPerSecond:39,updatedAt},committed:{episodes:10,decisions:6000}
    }))
  }};
let browser;
test.before(async()=>{browser=await chromium.launch({
  channel:process.platform==='win32'?'msedge':undefined,args:['--disable-background-networking','--disable-gpu']
})});
test.after(async()=>browser?.close());

async function fixture(t){
  const context=await browser.newContext({serviceWorkers:'block',locale:'en-US',viewport:{width:1366,height:940}});
  const errors=[],calls=[];
  context.setDefaultTimeout(4000);
  context.on('page',tab=>tab.on('pageerror',e=>errors.push(e.message)));
  const page=await context.newPage();
  const job=structuredClone(sample);
  const data={job,history:[job,{...job,id:'8ce7'.repeat(8),state:'completed',stage:'report'},
    {...job,id:'78ba'.repeat(8),state:'failed',stage:'evaluate'}],
    logs:{stdout:'Training learners 11 and 22',stderr:'No errors'},ready:true};
  await context.route('**/*',route=>{
    const req=route.request(),url=new URL(req.url()),p=url.pathname;
    const send=json=>route.fulfill({json});
    if(url.origin===origin){
      if(p==='/')return route.fulfill({contentType:'text/html',body:shell});
      if(assets.includes(p.slice(1)))return route.fulfill({path:path.join(gui,p)});
      if(p==='/jobs')return send(data.history);
      if(p==='/jobs/'+id)return send(data.override||job);
      if(p==='/logs/'+id)return data.offline?route.abort():send(data.logs);
      const body=req.postDataJSON();
      calls.push([p,body]);
      if(p==='/submit'&&data.expired)return route.fulfill({status:400,json:{error:'Confirmation expired or settings changed.'}});
      if(p==='/submit'&&data.lostReply)return route.abort();
      if(p==='/cancel'||p==='/recover'||p==='/submit')return send({id});
      if(p==='/prepare')return send({jobId:id,definitionId,workers:2,effectiveLearnerWorkers:2,
        ready:data.ready,output:'local/results',yaml:['algorithm: ppo','algorithm: ppo'],
        reason:data.reason||'Insufficient disk space',exposure:[{training:{requested_episodes_per_learner:20}}],
        ...data.preparation});
      if(p==='/deploy')return send({name:'junctionrl-'+body.target+'-'+(body.variant===1?'baseline':'variant-1')+'.zip',
        files:['plan.json','config.yaml'],bytes:data.badZip?50:3,archive:'YWJj'});
      if(p==='/study/inspect')return send({plan:null,results:{definitionId,jobId:id,attemptId,complete:true,
        comparisons:[],units:{queue:'vehicles'},variants:[data.variant||{variant:1,attemptId,verified:true,citations:[],
          evaluationProtocol:{reference_controllers:['fixed']},coverage:{verified:1,expected:1},
          metrics:{queue:{mean:3,min:3,max:3}}}]}});
      if(p==='/study/artifacts')return send(data.artifacts||{attemptId,definitionId,
        files:[{name:'comparison.csv',mediaType:'text/csv',text:'queue\n3'}]});
    }
    errors.push('Unexpected request '+req.url());
    return route.abort();
  });
  t.after(async()=>{await context.close();assert.deepEqual(errors,[])});
  await page.goto(origin);
  await page.evaluate(d=>{window.doc=d},doc);
  const q=s=>page.locator(s);
  const show=async()=>{await page.evaluate(()=>Jobs.show());await q('#jobChecked:not(:empty)').waitFor()};
  const refresh=async()=>{
    const pending=page.waitForResponse(r=>r.url().endsWith('/logs/'+id));
    await page.evaluate(()=>document.getElementById('jobsRefresh').click());
    await pending;
    await page.waitForFunction(()=>document.querySelector('#jobChecked')?.textContent);
  };
  return {page,q,job,data,calls,show,refresh};
}

// Materialise both genuine offline recipes in memory. No server, provider
// tools or scheduler are involved. The browser must download these exact bytes.
function offlineRecipes(){
  const source=String.raw`
import base64, hashlib, io, json, sys, zipfile
def deny(event, args):
    if event in ("socket.connect", "socket.getaddrinfo", "socket.sendto", "subprocess.Popen",
                 "os.system", "os.exec", "os.posix_spawn"):
        raise RuntimeError(event)
sys.addaudithook(deny)
import yaml
from junctionrl.gui import deploy, execution

configs = [execution.starter()["config"] for _ in range(2)]
for config, seconds in zip(configs, [9, 6]):
    config["environment"]["decision_s"] = seconds
    config["training"]["policy_seeds"] = [22, 11]
    config["evaluation"]["traffic_seeds"] = [25, 24]
core = dict(format="junctionrl.workbench.definition", version=1,
            packageVersion=execution.capabilities()["version"])
identity = hashlib.sha256(execution.canonical(dict(core, configs=configs)).encode()).hexdigest()
doc = dict(core, definitionId=identity, seedMode="explicit", execution="planning-only",
           comparison=dict(path="environment.decision_s", values=[6]),
           variants=[dict(label=name, config=cfg) for name, cfg in zip(["Baseline", "Variant 1"], configs)])
configs, texts, _ = execution.validated(doc)
result = {"definition": doc}
for target in ("slurm", "batch"):
    packet = deploy.export_plan(dict(definition=doc, target=target, variant=2), configs, texts)
    with zipfile.ZipFile(io.BytesIO(base64.b64decode(packet["archive"]))) as archive:
        raw = archive.read("config.yaml")
        result[target] = dict(packet=packet, names=archive.namelist(), config=yaml.safe_load(raw),
                              digest=hashlib.sha256(raw).hexdigest(), plan=json.loads(archive.read("plan.json")))
print(json.dumps(result))
`;
  const env={...process.env};
  if(env.JUNCTIONRL_GUI_SOURCE==='1')env.PYTHONPATH=path.resolve(__dirname,'../src');
  return JSON.parse(execFileSync(env.PYTHON||'python',['-B','-c',source],{env,encoding:'utf8',windowsHide:true}));
}

test('Live and saved counts, silence, log pause, focus, stale data and narrow reflow',async t=>{
  const {page,q,job,data,show,refresh}=await fixture(t);
  await page.clock.install();
  await show();
  assert.deepEqual(await q('#jobLearners progress').evaluateAll(bars=>bars.map(b=>b.value)),[10,10,11,10]);
  assert.match(await q('#jobLearners').innerText(),/Episode 11 · 594 decisions/);
  assert.match(await q('#jobLearners').innerText(),/6,594 total decisions/);
  assert.match(await q('#jobLearners').innerText(),/6,000 decisions/);
  await q('#jobPause').click();
  data.logs.stdout='New lines';
  await q('#jobSearch').fill('failed');
  assert.equal(await q('#jobList button:visible').count(),1);
  await refresh();
  assert.ok(await q('#jobSearch:focus').count());
  assert.doesNotMatch(await q('#jobLog').innerText(),/New lines/);
  await q('#jobPause').click();
  assert.match(await q('#jobLog').innerText(),/New lines/);
  await q('#jobSearch').fill('');
  await q('#jobList button').first().focus();
  await page.clock.fastForward(32000);
  await q('#jobLearners .job-warning').waitFor();
  assert.equal(await q('#jobStatus').innerText(),'Running');
  assert.ok(await q('#jobRecover').isHidden());
  assert.ok(await q('#jobList button:focus').count());
  job.progressInfo.attemptId='previous';
  await refresh();
  await q('#jobLearners progress').first().waitFor({state:'detached'});
  job.progressInfo=structuredClone(sample.progressInfo);
  job.progressInfo.learners[0].live.decisions++;
  job.progressInfo.learners[0].live.currentEpisodeDecisions++;
  await refresh();
  await q('#jobLearners progress').first().waitFor();
  assert.equal(await q('#jobLearners .job-warning').count(),0);
  await page.setViewportSize({width:360,height:780});
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  assert.ok(await q('#jobLearners').evaluate(el=>el.scrollWidth<=el.clientWidth));
  data.offline=true;
  await q('#jobsRefresh').click();
  await q('.job-connection:not(:empty)').waitFor();
  assert.ok(await q('#jobCancel').isDisabled());
});

test('Cancellation rechecks attempt, preserves focus and submits only once',async t=>{
  const {page,q,data,calls,show,job}=await fixture(t);
  Object.assign(job,{state:'queued',progressInfo:null,queuedAt:updatedAt});
  await show();
  assert.match(await q('#jobLearners').innerText(),/approved attempt is queued/);
  assert.equal(await q('#jobLearners progress').count(),0);
  await q('#jobCancel').press('Enter');
  await q('#dismissRun:focus').waitFor();
  await page.keyboard.press('Escape');
  await q('#jobCancel:focus').waitFor();
  await q('#jobCancel').click();
  data.override={...job,attemptId:'replacement'};
  await q('#confirmJobAction').click();
  await q('#jobAction .job-error:not(:empty)').waitFor();
  assert.equal(calls.length,0);
  data.override=null;
  await q('#dismissRun').click();
  await q('#jobsRefresh').click();
  await q('#jobCancel').click();
  await q('#confirmJobAction').press('Enter');
  await q('#jobAction').waitFor({state:'detached'});
  assert.deepEqual(calls,[['/cancel',{jobId:id,attemptId}]]);
});

test('Completed before cancellation and new cap evidence before recovery both prevent writes',async t=>{
  const {q,show,refresh,data,job,calls}=await fixture(t);
  await show();
  await q('#jobCancel').click();
  assert.match(await q('#jobAction').innerText(),/last durable checkpoint/);
  data.override={...job,state:'completed',stage:'report',exitCode:0};
  await q('#confirmJobAction').click();
  await q('#jobAction .job-error:not(:empty)').waitFor();
  assert.match(await q('#jobAction .job-error').innerText(),/changed/);
  await q('#dismissRun').click();
  data.override=null;
  Object.assign(job,{state:'failed',message:'train exited with 1.',exitCode:1});
  data.logs.stderr='[time] Attempt 1 / variant 1 / train\nDataset byte limit reached before writing the episode';
  await refresh();
  await q('#jobRecover:enabled').waitFor();
  assert.doesNotMatch(await q('#jobFailure').innerText(),/recording cap/);
  await q('#jobRecover').click();
  data.logs.stderr+='\n[time] Attempt 2 / variant 1 / train\nDataset byte limit reached before writing the episode';
  await q('#confirmJobAction').click();
  await q('#jobAction .job-error:not(:empty)').waitFor();
  assert.match(await q('#jobAction .job-error').innerText(),/exhausted recording cap/);
  await q('#dismissRun').click();
  await q('#jobRecover:disabled').waitFor();
  assert.equal(calls.length,0);
});

test('Matched cap blocks recovery, disk error gives next action, external study redirects recovery',async t=>{
  const {q,job,data,calls,show,refresh,page}=await fixture(t);
  job.state='failed';
  job.message='train exited with 1. See stderr.';
  data.logs.stderr='[time] Attempt 2 / variant 1 / train\nDataset byte limit reached before writing the episode';
  await show();
  assert.ok(await q('#jobRecover').isDisabled());
  await q('#jobErrors').click();
  assert.ok(await q('#jobLog:focus').count());
  job.recordingLimit={policySeed:11,totalCapBytes:100,requiredBytes:150};
  data.logs.stderr='Staging episode 11';
  await refresh();
  await page.getByText(/150 B required/).waitFor();
  assert.ok(await q('#jobRecover').isDisabled());
  assert.match(await q('#jobLearners').innerText(),/10 complete/);
  assert.match(await q('#jobLearners').innerText(),/6,000 decisions/);
  assert.doesNotMatch(await q('#jobLearners').innerText(),/11 complete|6,594 total decisions/);
  assert.match(await q('#jobLog').innerText(),/Staging episode 11/);
  assert.match(await q('#jobFailure').innerText(),/Create a separate draft.*Review and approve/);
  assert.ok(await q('#jobFailure').evaluate(node=>node.getBoundingClientRect().bottom<=
    document.querySelector('#jobLog').getBoundingClientRect().top));
  job.studyId='d'.repeat(64);
  await refresh();
  await page.getByText(/study copy-without-cap/).waitFor();
  assert.ok(await q('#jobRecover').isHidden());
  delete job.recordingLimit;
  delete job.studyId;
  data.logs.stderr='[time] Attempt 2 / variant 1 / train\njunctionrl: error: Invalid checkpoint';
  await refresh();
  await page.getByText(/Check the saved model/).waitFor();
  await q('#jobSettings').click();
  await q('#jobDrafts').click();
  assert.ok(await page.evaluate(()=>window.settings&&window.studies));
  job.studyId='external';
  data.logs.stderr='[time] Attempt 2 / variant 1 / train\njunctionrl: error: No space left';
  await refresh();
  await q('#jobRecover').waitFor({state:'hidden'});
  assert.match(await q('#jobFailure').innerText(),/temporary drives/);
  assert.match(await q('#jobMessage').innerText(),/study recover.*approved study ID and current attempt/);
  await page.getByText('Job IDs, timestamps and exit code').click();
  assert.match(await q('#jobMeta').innerText(),/external/);
  assert.match(await q('#jobMeta').innerText(),new RegExp(attemptId));
  delete job.studyId;
  await refresh();
  await q('#jobRecover').click();
  await q('#confirmJobAction').evaluate(b=>{b.click();b.click()});
  await q('#jobAction').waitFor({state:'detached'});
  assert.deepEqual(calls,[['/recover',{jobId:id,attemptId}]]);
});

test('Output and temporary space failures retain the path and guidance, separate from the recording cap',async t=>{
  const {q,job,data,calls,show,refresh}=await fixture(t);
  Object.assign(job,{state:'failed',exitCode:1});
  for(const directory of ['local/results/variant-1','local/simulator-temp']){
    job.message="[Errno 28] Free space 120 B cannot preserve the configured 512 B reserve with a 0 B write: '"+directory+"'";
    data.logs.stderr='[time] Attempt 1 / variant 1 / train\nDataset byte limit reached before writing the episode';
    if(directory.includes('results'))await show();else await refresh();
    await q('#jobRecover:enabled').waitFor();
    assert.ok((await q('#jobMessage').innerText()).includes(directory));
    assert.match(await q('#jobFailure').innerText(),/Free space on the output and temporary drives/);
    assert.doesNotMatch(await q('#jobFailure').innerText(),/recording cap/);
    assert.ok(await q('#jobSettings').isVisible());
  }
  assert.deepEqual(calls,[]);
});

test('Blocked preparation and stale review cannot submit. New review preserves worker count',async t=>{
  const {page,q,calls,data}=await fixture(t);
  data.ready=false;
  await q('#run').click();
  await q('#jobConfirm .job-error:not(:empty)').waitFor();
  assert.ok(await q('#confirmRun').isDisabled());
  await q('#dismissRun').click();
  for(const reason of ['Install the experiment dependencies. Missing torch','Insufficient output space','Insufficient temporary space']){
    data.reason=reason;
    await q('#run').click();
    await q('#dismissRun:focus').waitFor();
    await q('#jobConfirm .job-error:not(:empty)').waitFor();
    assert.ok((await q('#jobConfirm .job-error').innerText()).includes(reason));
    assert.ok(await q('#confirmRun').isDisabled());
    await page.keyboard.press('Escape');
    await q('#jobConfirm').waitFor({state:'detached'});
  }
  data.ready=true;
  await q('#run').click();
  await q('#confirmRun:enabled').waitFor();
  assert.match(await q('#jobConfirm .job-body').innerText(),/Effective workers/);
  assert.match(await q('#jobConfirm .job-body').innerText(),/local\/results/);
  await page.getByText('Variant 1 · YAML').click();
  assert.match(await q('#jobConfirm pre:visible').innerText(),/algorithm: ppo/);
  await page.evaluate(()=>{window.valid=false});
  await q('#confirmRun').click();
  await q('#jobConfirm .job-error:not(:empty)').waitFor();
  assert.ok(!calls.some(([p])=>p==='/submit'));
  await q('#dismissRun').click();
  await page.evaluate(()=>{window.valid=true});
  await q('#run').click();
  await q('#confirmRun').click();
  await page.waitForFunction(()=>window.submitted);
  assert.deepEqual(calls.at(-1),['/submit',{definition:doc,workers:2,jobId:id}]);
});

test('Prepared identity, warnings and worker limit stay tied to the local confirmation',async t=>{
  const {page,q,calls,data}=await fixture(t);
  await page.evaluate(()=>{window.workerCount=3});
  const plan={workers:3,effectiveLearnerWorkers:2,output:'local/results/'+id,
    yaml:['decision_s: 9','decision_s: 6'],exposure:[{training:{requested_episodes_per_learner:20},
      learning:{configured_batch_size:32,effective_batch_size:6,rollout_decisions:6},
      warnings:['Only six samples are available.']}]};
  data.preparation=plan;
  await q('#run').press('Enter');
  await q('#confirmRun:enabled').waitFor();
  await q('#dismissRun:focus').waitFor();
  const body=q('#jobConfirm .job-body');
  const field=label=>body.locator('.job-fields div').filter({hasText:label}).locator('b').innerText();
  assert.equal(await field('Requested worker limit'),'3');
  assert.equal(await field('Effective workers'),'2');
  assert.equal(await field('Configured batch size'),'32');
  assert.equal(await field('Effective batch size'),'6');
  assert.equal(await field('Learner runs'),'4');
  assert.match(await body.innerText(),/Local CPU/);
  assert.match(await body.innerText(),/Only six samples/);
  await page.getByText(/Settings to approve/).click();
  assert.deepEqual(await body.locator('.job-path').allTextContents(),[plan.output,definitionId,id]);
  await page.getByText('Baseline · YAML').click();
  await page.getByText('Variant 1 · YAML').click();
  assert.deepEqual(await body.locator('pre:visible').allTextContents(),plan.yaml);
  await q('#dismissRun').press('Enter');
  await q('#run:focus').waitFor();
  await q('#run').click();
  await q('#confirmRun:enabled').waitFor();
  await page.keyboard.press('Escape');
  await q('#run:focus').waitFor();
  for(const fault of [{workers:1},{definitionId:'mismatch'},{yaml:plan.yaml.slice(0,1)}]){
    data.preparation={...plan,...fault};
    await q('#run').click();
    await q('#jobConfirm .job-error:not(:empty)').waitFor();
    assert.ok(await q('#confirmRun').isDisabled());
    assert.match(await q('#jobConfirm .job-error').innerText(),/prepared settings differ/);
    await q('#dismissRun').click();
  }
  assert.equal(calls.length,5);
  for(const call of calls)assert.deepEqual(call,['/prepare',{definition:doc,workers:3}]);
});

test('Two tabs sharing one draft revision reconcile one accepted intent after a lost response',async t=>{
  const {page,job,calls,data}=await fixture(t);
  const other=await page.context().newPage();
  await other.goto(origin);
  await other.evaluate(value=>{window.doc=value},doc);
  const tabs=[page,other],requests=[],accepted=[];
  const draft={id:'00000000-0000-4000-8000-000000000000',token:'a'.repeat(64)};
  const secondId='3'.repeat(32);
  // Model the server's duplicate guard for overlapping preparations.
  for(const tab of tabs){
    data.preparation={jobId:tab===page?id:secondId};
    await tab.evaluate(d=>{window.draft=d;Workbench.jobs=jobId=>Jobs.show(jobId)},draft);
    await tab.route(origin+'/submit',async route=>{
      const payload=route.request().postDataJSON();
      requests.push(payload);
      if(accepted.length){
        return route.fulfill({status:409,json:{error:'An identical review was already confirmed.',jobId:accepted[0]}});
      }
      accepted.push(payload.jobId);
      return route.abort();
    });
    await tab.click('#run');
    await tab.waitForSelector('#confirmRun:enabled');
  }
  for(const tab of tabs){
    await tab.locator('#confirmRun').evaluate(b=>{b.click();b.click()});
    await tab.waitForSelector('#checkSubmission');
  }
  const errors=await Promise.all(tabs.map(tab=>tab.innerText('#jobConfirm .job-error')));
  assert.equal(errors.filter(message=>message.includes('already confirmed')).length,1);
  assert.ok(errors.every(message=>message.includes(id)));
  assert.deepEqual(accepted,[id]);
  assert.deepEqual(requests,[id,secondId].map(jobId=>({definition:doc,workers:2,jobId})));
  for(const tab of tabs){
    assert.ok(await tab.isDisabled('#confirmRun'));
    await tab.click('#checkSubmission');
    await tab.waitForSelector('#jobChecked:not(:empty)');
    assert.equal(new URL(tab.url()).searchParams.get('monitor'),id);
    await tab.reload();
    await tab.evaluate(()=>Jobs.show(new URL(location.href).searchParams.get('monitor')));
    await tab.waitForSelector('#jobChecked:not(:empty)');
    await tab.getByText('Job IDs, timestamps and exit code').click();
    assert.match(await tab.innerText('#jobMeta'),new RegExp(job.attemptId));
  }
  assert.equal(requests.length,2);
  assert.deepEqual(calls,tabs.map(()=>['/prepare',{definition:doc,workers:2,draft}]));
  t.diagnostic('Two tabs, two reviewed job IDs, one accepted receipt '+id+', both reconnected to '+attemptId);
});

test('Saved revision conflicts return to Studies without presenting a nonexistent job',async t=>{
  const {page,q}=await fixture(t);
  const draft={id:'00000000-0000-4000-8000-000000000000',token:'b'.repeat(64)};
  await page.evaluate(d=>{window.draft=d},draft);
  let writes=0;
  await page.route(origin+'/submit',route=>{
    writes++;
    return route.fulfill({status:409,json:{error:'Another tab has saved a newer revision.'}});
  });
  await q('#run').click();
  await q('#confirmRun').click();
  await q('#jobConfirm .job-error:not(:empty)').waitFor();
  assert.match(await q('#jobConfirm .job-error').innerText(),/No job started/);
  assert.ok(await q('#confirmRun').isDisabled());
  assert.equal(await q('#checkSubmission').count(),0);
  await page.getByRole('button',{name:'Open Studies'}).click();
  assert.equal(await page.evaluate(()=>window.studies),true);
  assert.equal(writes,1);
});

test('Offline ZIP retries, selection resets and both targets stay local',async t=>{
  const {page,q,data,calls}=await fixture(t);
  await page.setViewportSize({width:360,height:780});
  await q('#zip').press('Enter');
  await q('#deploy-target:focus').waitFor();
  data.badZip=true;
  await q('#deploy-build').click();
  await q('.deploy-error').waitFor();
  assert.ok(await q('#deploy-download').isHidden());
  data.badZip=false;
  await q('#deploy-build').click();
  await q('#deploy-download:focus').waitFor();
  await q('#deploy-target').selectOption('slurm');
  assert.ok(await q('#deploy-download').isHidden());
  await q('#deploy-variant').selectOption('2');
  assert.match(await q('#deploy-plan').innerText(),/Variant 1 · slot 2 · 1 worker/);
  assert.match(await q('#deploy-config').innerText(),/6 s decisions/);
  await q('#deploy-build').press('Enter');
  await q('#deploy-download:focus').waitFor();
  const download=page.waitForEvent('download');
  await q('#deploy-download').press('Enter');
  assert.equal((await download).suggestedFilename(),'junctionrl-slurm-variant-1.zip');
  assert.deepEqual(calls.map(([,v])=>v.target),['batch','batch','slurm']);
  assert.ok(await q('#deploy-dialog').evaluate(el=>el.scrollWidth<=el.clientWidth));
  await page.evaluate(()=>{doc.variants[0].config.training.episodes++});
  await q('#deploy-download').press('Enter');
  await q('.deploy-error').waitFor();
  assert.ok(await q('#deploy-download').isHidden());
  await page.keyboard.press('Escape');
  await q('#zip:focus').waitFor();
});

test('Offline exports keep slot 2, ordered YAML and one worker across Slurm and Batch',async t=>{
  const recipes=offlineRecipes();
  const {page,q,calls}=await fixture(t);
  const sent=[],downloads=[];
  let release;
  const held=new Promise(done=>{release=done});
  await page.route(origin+'/deploy',async route=>{
    const request=route.request().postDataJSON();
    sent.push(request);
    if(request.target==='batch')await held;
    await route.fulfill({json:recipes[request.target].packet});
  });
  page.on('download',d=>downloads.push(d.suggestedFilename()));
  await page.evaluate(value=>{window.doc=value},recipes.definition);
  await q('#zip').click();
  await q('#deploy-target').selectOption('slurm');
  await q('#deploy-variant').selectOption('2');
  const link=q('#deploy-download');
  const inspect=async target=>{
    const {packet,names,plan,digest,config}=recipes[target];
    await q('#deploy-download:focus').waitFor();
    assert.deepEqual(sent.at(-1),{target,variant:2,definition:recipes.definition});
    assert.match(await q('#deploy-plan').innerText(),/Variant 1 · slot 2 · 1 worker/);
    assert.match(await q('#deploy-config').innerText(),/6 s decisions/);
    assert.deepEqual(await q('#deploy-result li').allTextContents(),names);
    assert.ok(names.includes(target==='batch'?'job.json':'job.sbatch'));
    const [download]=await Promise.all([page.waitForEvent('download'),link.click()]);
    assert.equal(download.suggestedFilename(),'junctionrl-'+target+'-variant-1.zip');
    const bytes=await readFile(await download.path());
    assert.equal(bytes.length,packet.bytes);
    assert.equal(bytes.toString('base64'),packet.archive);
    assert.equal(plan.input_sha256,digest);
    assert.equal(plan.workers,1);
    assert.equal(plan.target,target);
    assert.ok(plan.resources.allocation.cpus>=1);
    assert.deepEqual(plan.resolved,config);
    assert.deepEqual(config,recipes.definition.variants[1].config);
    assert.deepEqual(config.training.policy_seeds,[22,11]);
    assert.deepEqual(config.evaluation.traffic_seeds,[25,24]);
    assert.equal(config.environment.decision_s,6);
    t.diagnostic(target+' slot 2, one worker, YAML '+digest+', '+names.join(', '));
  };
  await q('#deploy-build').click();
  await inspect('slurm');
  const old=await link.getAttribute('href');
  await q('#deploy-target').selectOption('batch');
  const pending=page.waitForRequest(origin+'/deploy');
  await q('#deploy-build').click();
  await pending;
  try{
    assert.ok(await link.isHidden());
    assert.equal(await link.getAttribute('href'),null);
    assert.ok(await q('#deploy-target').isDisabled());
    assert.equal(await page.evaluate(url=>fetch(url).then(()=>true,()=>false),old),false);
    await link.evaluate(el=>el.click());
    assert.equal(downloads.length,1);
  }finally{release()}
  await inspect('batch');
  assert.deepEqual(downloads,['junctionrl-slurm-variant-1.zip','junctionrl-batch-variant-1.zip']);
  assert.equal(sent.length,2);
  assert.deepEqual(calls,[]);
});

test('Worker-only review changes block offline preparation, delivery and download',async t=>{
  const {page,q,calls}=await fixture(t);
  const change=valid=>page.evaluate(value=>{window.valid=value},valid);
  const downloads=[];
  page.on('download',d=>downloads.push(d.suggestedFilename()));
  await q('#zip').click();
  await change(false);
  await q('#deploy-build').click();
  await q('.deploy-error').waitFor();
  assert.equal(calls.length,0);
  await change(true);
  await page.route(origin+'/deploy',async route=>{
    await change(false);
    await route.fulfill({json:{name:'junctionrl-batch-baseline.zip',files:['config.yaml'],bytes:3,archive:'YWJj'}});
  },{times:1});
  await q('#deploy-build').click();
  await q('#deploy-build:enabled').waitFor();
  await q('.deploy-error').waitFor();
  assert.match(await q('.deploy-error').innerText(),/Study changed/);
  assert.ok(await q('#deploy-download').isHidden());
  await change(true);
  await q('#deploy-build').click();
  await q('#deploy-download:focus').waitFor();
  await change(false);
  await q('#deploy-download').click();
  await q('.deploy-error').waitFor();
  assert.equal(await q('#deploy-download').getAttribute('href'),null);
  assert.deepEqual(downloads,[]);
  assert.deepEqual(calls,[['/deploy',{definition:doc,target:'batch',variant:1}]]);
});

test('Completed study exposes scoped results, verified export and investigation',async t=>{
  const {page,q,job,show}=await fixture(t);
  Object.assign(job,{state:'completed',stage:'report',total:1,results:['variant-1'],
    investigation:{question:'What changes with longer cycles?'},reviewedEvaluation:true});
  await show();
  await q('#jobInvestigation').click();
  assert.equal(await page.evaluate(()=>window.investigation),id);
  await q('#jobStudy').click();
  await q('.study-results details summary').first().click();
  const download=page.waitForEvent('download');
  await q('[data-mime="text/csv"]').click();
  assert.equal((await download).suggestedFilename(),'comparison.csv');
  await page.keyboard.press('Escape');
  await q('#jobResults').click();
  await page.waitForURL(origin+'/?job='+id+'#library');
});

test('Lost confirmation reply directs to the same job with no second submission',async t=>{
  const {page,q,calls,data}=await fixture(t);
  data.expired=true;
  await q('#run').click();
  await q('#confirmRun').click();
  await q('#checkSubmission').waitFor();
  assert.match(await q('#jobConfirm .job-error').innerText(),/expired/);
  assert.ok(await q('#confirmRun').isDisabled());
  assert.deepEqual(calls.filter(([p])=>p==='/submit'),[['/submit',{definition:doc,workers:2,jobId:id}]]);
  assert.equal(await page.evaluate(()=>window.submitted),undefined);
  await q('#dismissRun').click();
  calls.length=0;
  data.expired=false;
  data.lostReply=true;
  await q('#run').click();
  await q('#confirmRun:enabled').waitFor();
  await q('#confirmRun').evaluate(b=>{b.click();b.click()});
  await q('#checkSubmission').waitFor();
  assert.ok(await q('#confirmRun').isDisabled());
  assert.match(await q('#jobConfirm .job-error').innerText(),new RegExp(id));
  await q('#checkSubmission').click();
  assert.equal(await page.evaluate(()=>window.submitted),id);
  assert.deepEqual(calls.filter(([p])=>p==='/submit'),[['/submit',{definition:doc,workers:2,jobId:id}]]);
});

test('Late log response cannot replace selected job, reload keeps the link and stale actions stay blocked',async t=>{
  const {page,q,data,job,show}=await fixture(t);
  await show();
  const other=data.history[1];
  other.state='interrupted';
  await page.route(origin+'/jobs/'+other.id,route=>route.fulfill({json:other}));
  await page.route(origin+'/logs/'+other.id,route=>route.fulfill({json:{stdout:'Other job'}}));
  let release;
  const held=new Promise(resolve=>{release=resolve});
  await page.route(origin+'/logs/'+id,async route=>{await held;await route.fulfill({json:{stdout:'Old job'}})});
  const pending=page.waitForRequest(origin+'/logs/'+id);
  await q('#jobsRefresh').click();
  await pending;
  await q('#jobList button').nth(1).click();
  await page.waitForFunction(()=>document.querySelector('#jobLog').textContent==='Other job');
  const reply=page.waitForResponse(origin+'/logs/'+id);
  release();
  await reply;
  assert.equal(await q('#jobLog').innerText(),'Other job');
  assert.match(await q('#jobTitle').innerText(),new RegExp(other.id.slice(0,12)));
  assert.equal(new URL(page.url()).searchParams.get('monitor'),other.id);
  await page.reload();
  await page.evaluate(()=>Jobs.show(new URL(location.href).searchParams.get('monitor')));
  await q('#jobRecover:enabled').waitFor();
  await q('#jobRecover').click();
  other.state='completed';
  await q('#confirmJobAction').click();
  await q('#jobAction .job-error:not(:empty)').waitFor();
  assert.match(await q('#jobAction .job-error').innerText(),/changed/);
  assert.notEqual(other.id,job.id);
});

test('Delayed status after reconnect cannot replace a newer job or its attempt metadata',async t=>{
  const {page,q,data,job,show,calls}=await fixture(t);
  // Hold polling time fixed during the race so only manual refreshes intervene.
  await page.clock.install({time:new Date('2026-01-12T11:13:06Z')});
  await page.clock.pauseAt(new Date('2026-01-12T11:14:06Z'));
  const other=data.history[1];
  Object.assign(other,{variant:2,attempt:3,workers:1,exitCode:0,attemptId:'7'.repeat(32),
    updatedAt:'2026-01-12T11:13:30Z',message:'Report completed.',progressInfo:null});
  await page.route(origin+'/jobs/'+other.id,route=>route.fulfill({json:other}));
  await page.route(origin+'/logs/'+other.id,route=>route.fulfill({json:{stdout:'Final report',stderr:'None'}}));
  await show();
  data.offline=true;
  await q('#jobsRefresh').click();
  await q('.job-connection:not(:empty)').waitFor();
  assert.ok(await q('#jobCancel').isDisabled());
  data.offline=false;
  let release;
  const gate=new Promise(resolve=>{release=resolve});
  const previous=origin+'/jobs/'+id;
  await page.route(previous,async route=>{
    await gate;
    await route.fulfill({json:{...job,state:'failed',exitCode:1}});
  });
  const pending=page.waitForRequest(previous);
  await q('#jobsRefresh').click();
  await pending;
  const reply=page.waitForResponse(previous);
  try{
    await q('#jobList button').nth(1).click();
    await page.getByText('Final report',{exact:true}).waitFor();
  }finally{release()}
  await reply;
  await page.getByText('Job IDs, timestamps and exit code').click();
  const values=await q('#jobMetrics b').allTextContents();
  assert.deepEqual(values,['2 / 2','Report','3','1']);
  const metadata=await q('#jobMeta').evaluate(dl=>Object.fromEntries(
    [...dl.querySelectorAll('dt')].map(dt=>[dt.textContent,dt.nextElementSibling.textContent])));
  assert.equal(metadata['Job ID'],other.id);
  assert.equal(metadata['Attempt ID'],other.attemptId);
  assert.equal(metadata.Definition,definitionId);
  assert.equal(metadata['Exit code'],'0');
  for(const [label,stamp] of [['Created',other.createdAt],['Stage updated',other.updatedAt]]){
    assert.equal(metadata[label],await page.evaluate(v=>new Date(v).toLocaleString(),stamp));
  }
  assert.equal(new URL(page.url()).searchParams.get('monitor'),other.id);
  assert.equal(await q('#jobLog').innerText(),'Final report');
  assert.ok(await q('#jobCancel').isHidden()&&await q('#jobRecover').isHidden());
  assert.equal(calls.length,0);
});

test('A partial report stays labelled and reconnect restores only eligible controls',async t=>{
  const {q,data,job,show,refresh,calls}=await fixture(t);
  Object.assign(job,{state:'failed',stage:'report',variant:2,results:['variant-1'],message:'report exited with 1.'});
  await show();
  assert.match(await q('#jobResults').innerText(),/partial/);
  assert.match(await q('#jobFailure').innerText(),/incomplete/);
  data.offline=true;
  await q('#jobsRefresh').click();
  await q('.job-connection:not(:empty)').waitFor();
  assert.ok(await q('#jobRecover').isDisabled());
  data.offline=false;
  await refresh();
  await q('#jobRecover:enabled').waitFor();
  await q('#jobRecover').click();
  assert.match(await q('#jobAction').innerText(),/Variant 2 · Report/);
  assert.match(await q('#jobAction .job-warning').innerText(),/failed later stage is retried directly/);
  await q('#confirmJobAction').evaluate(el=>{el.click();el.click()});
  await q('#jobAction').waitFor({state:'detached'});
  assert.deepEqual(calls,[['/recover',{jobId:id,attemptId}]]);
  Object.assign(job,{state:'running',attempt:3,attemptId:'42'.repeat(16),message:'Running report.'});
  await refresh();
  await q('#jobCancel:enabled').waitFor();
  assert.match(await q('#jobResults').innerText(),/partial/);
  assert.match(await q('#jobMeta').textContent(),/variant-1/);
  job.state='cancelling';
  await refresh();
  await q('#jobRecover').waitFor({state:'hidden'});
  assert.ok(await q('#jobCancel').isHidden());
});

test('Tempe evidence separates clean controllers, matched fault interval and missing or damaged exports',async t=>{
  const {q,job,page,show,data}=await fixture(t);
  Object.assign(job,{state:'completed',stage:'report',total:1,reviewedEvaluation:true});
  const clean={mean_queue_vehicles:5,arrived:90};
  const pair={clean,dropout:{mean_queue_vehicles:8},dropout_minus_clean:{mean_queue_vehicles:3}};
  const baselines={fixed:clean,webster:clean,detector_actuated:clean,queue:clean,max_pressure:clean};
  data.variant={variant:1,attemptId,verified:true,citations:['evaluation.json','comparison.csv','comparison.svg']
    .map(name=>({path:'variant-1/'+name,sha256:'1'.repeat(64)})),
    training:[{policySeed:11,episodes:20,decisions:3000,checkpoint:'checkpoint-20'}],
    checkpointValidation:{status:'verified',rows:4},coverage:{verified:1,expected:1},
    metrics:{queue:{mean:5,min:5,max:5}},
    evaluationProtocol:{reference_controllers:{webster:{},detector_actuated:{},max_pressure:{}},
      detector_dropout:{lane_id:'incoming_0',fallback:0}},
    trafficAccounting:[{trafficSeed:6,policies:{11:clean},baselines,
      benchmark:{source_url:'Tempe fixture',route_seed:6,source_begin_s:120,source_end_s:240,scheduled:120}}],
    dropoutComparison:[{traffic_seed:6,interval_s:[11,20],policies:{11:pair},baselines:{queue:pair,max_pressure:pair}}]};
  const open=async()=>{
    await q('#jobStudy').click();
    await page.getByText('V1 · Evidence and learner means').click();
  };
  await show();
  await open();
  assert.match(await q('.study-results').innerText(),/checkpoint-20/);
  assert.match(await q('.study-results').innerText(),/Tempe fixture/);
  const paired=page.getByRole('table',{name:/dropout 11–20 s/});
  assert.equal(await paired.locator('tbody tr').count(),12);
  for(const name of ['Learner 11','Queue reference','Max-pressure reference']){
    const row=paired.locator('tr').filter({hasText:name}).first();
    assert.deepEqual(await row.locator('td').allTextContents(),['Mean queue (vehicles)','5','8','3']);
  }
  assert.doesNotMatch(await paired.innerText(),/Fixed|Webster|Detector-actuated/);
  assert.match(await paired.innerText(),/—/);
  await page.getByText('Clean controller results by draw').click();
  const cleanTable=await q('[aria-label="Clean controller results table"]').innerText();
  for(const name of ['Fixed','Webster','Detector-actuated'])assert.ok(cleanTable.includes(name));
  let downloads=0;
  page.on('download',()=>downloads++);
  data.artifacts={attemptId,definitionId,files:[]};
  await q('[data-mime="text/csv"]').click();
  await page.getByText(/comparison.csv is missing/).waitFor();
  data.artifacts={error:'Comparison export changed since report verification.'};
  await q('[data-mime="image/svg+xml"]').click();
  await page.getByText(/changed since report verification/).waitFor();
  assert.equal(downloads,0);
  await q('#dismissRun').click();
  data.variant.citations.pop();
  await open();
  assert.equal(await q('[data-mime="image/svg+xml"]').count(),0);
  await page.getByText('comparison.svg unavailable in the verified report.').waitFor();
  await q('#dismissRun').click();
  data.variant.checkpointValidation={status:'invalid',reason:'Mismatched retained model'};
  await open();
  assert.equal(await q('[data-export-variant]').count(),0);
  await page.getByText(/because checkpoint validation failed/).waitFor();
});

test('Batch checks target identity, local reservation proof, price and archive trust on every action',async t=>{
  const {page,q}=await fixture(t);
  const target={project:'trial-local',region:'us-central1',bucket:'trial-local-directory',
    service_account:'worker@trial-local.iam.gserviceaccount.com',
    image:'us-central1-docker.pkg.dev/trial-local/repo/demo@sha256:'+'a'.repeat(64)};
  const review={definition_id:definitionId,job_id:id,variant:2,attempt:'jr-'+attemptId,
    project:target.project,region:target.region,bucket:target.bucket,
    job:{allocationPolicy:{serviceAccount:{email:target.service_account},instances:[{policy:{machineType:'e2-standard-2'}}]},
      taskGroups:[{taskSpec:{runnables:[{container:{imageUri:target.image}}],
        computeResource:{cpuMilli:1000,memoryMib:3072},maxRunDuration:'900s'}}]},
    files:{'plan.json':JSON.stringify({resolved:doc.variants[1].config,resources:{minimum_free_bytes:1000}})}};
  const budget={enabled:true,allowed:true,estimated:'1',limit:'2',committed:'0',remaining:'2',
    currency:'GBP',revision:1,assumptions:'before credits',approval:'4'.repeat(64)};
  const receipt={review,review_sha256:'f'.repeat(64),state:'PREPARED',budget};
  let current=receipt;
  const actions=[];
  await page.route(origin+'/batch-capabilities',route=>route.fulfill({json:{enabled:true,simulated:true,live:false}}));
  await page.route(origin+'/batch/*',route=>{
    const action=route.request().url().split('/').at(-1);
    const send=body=>route.fulfill({json:{...body,live:false,simulated:true}});
    if(action==='list')return send({jobs:[receipt]});
    if(action==='history')return send({attempts:[receipt]});
    if(action==='current')return send(current);
    if(action==='prepare')return send(receipt);
    actions.push(action);
    if(action==='reconcile')return send({...receipt,budget:{...budget,can_reconcile_locally:false}});
    if(action==='open')return send({error:'The downloaded archive changed after verification.'});
    return send({error:'Unexpected action'});
  });
  await page.addScriptTag({path:path.join(gui,'batch.js')});
  await page.addStyleTag({path:path.join(gui,'batch.css')});
  await page.evaluate(()=>Promise.all([Batch.reviewButton(document.querySelector('#run'),doc,()=>true),
    Batch.historyButton(document.querySelector('#toolbar'))]));
  await q('#batchReview').click();
  const field=k=>q('#batchForm [name='+k+']');
  await field('variant').selectOption('2');
  for(const [name,value] of Object.entries(target))await field(name).fill(value);
  await field('bucket').fill('changed-target');
  await q('#batchPrepare').click();
  await page.getByText(/saved destination differs/).waitFor();
  await field('bucket').fill(target.bucket);
  await q('#batchPrepare').click();
  await q('#batchSubmit').waitFor();
  assert.match(await q('#batchPage').innerText(),/Variant 2 in execution · Variant 1 in Designer/);
  const reload=async()=>{
    await q('#batchReload').click();
    await q('#batchCurrent .batchState').waitFor();
    await q('#batchReload:enabled').waitFor();
  };
  await q('#batchSubmit').click();
  current={...receipt,budget:{...budget,currency:'USD'}};
  await q('#batchConfirm').click();
  await page.getByText(/No submission sent/).waitFor();
  current=receipt;
  for(const patch of [{remaining:'0'},{estimated:null},{enabled:false},{estimated:'2.000001'},{committed:'2'}]){
    receipt.budget={...budget,...patch};
    await reload();
    assert.equal(await q('#batchSubmit').count(),0);
  }
  receipt.budget={...budget,can_reconcile_locally:true};
  await reload();
  await q('#batchReconcile').click();
  current={...receipt,budget};
  await q('#batchConfirm').click();
  await page.getByText(/no longer permits/).waitFor();
  assert.deepEqual(actions,[]);
  current=receipt;
  await reload();
  await q('#batchReconcile').click();
  await q('#batchConfirm').press('Enter');
  await q('#batchSubmit').waitFor();
  assert.deepEqual(actions,['reconcile']);
  Object.assign(receipt,{state:'CANCELLATION_IN_PROGRESS',provider_state:'RUNNING',
    provider_observed_at:'2025-01-01T12:00:00Z',budget});
  await reload();
  assert.match(await q('#batchCurrent').innerText(),/2025-01-01/);
  assert.equal(await q('#batchRetry,#batchCancel,#batchSubmit').count(),0);
  Object.assign(receipt,{state:'SUCCEEDED',archive:'artifacts-'+id+'.tar.gz',archive_sha256:'b'.repeat(64),
    local_verified:true});
  await reload();
  await q('#batchOpen').click();
  await q('#batchBack:focus').waitFor();
  await page.keyboard.press('Enter');
  assert.deepEqual(actions,['reconcile']);
  await q('#batchOpen').click();
  current={...receipt,local_verified:false};
  await q('#batchConfirm').click();
  await page.getByText(/verified archive changed/).waitFor();
  assert.deepEqual(actions,['reconcile']);
  current=receipt;
  await reload();
  await q('#batchOpen').click();
  await q('#batchConfirm').click();
  await page.getByText(/downloaded archive changed/).waitFor();
  assert.deepEqual(actions,['reconcile','open']);
  assert.equal(new URL(page.url()).hash,'');
});

test('Waiting before the first save and independent log scroll through polling',async t=>{
  const {page,q,data,job,show,refresh}=await fixture(t);
  const row=job.progressInfo.learners[0];
  job.progressInfo.learners=[row];
  row.committed=null;
  row.liveStatus='unknown';
  data.logs.stdout='Progress update\n'.repeat(100);
  await show();
  await page.getByText(/Waiting for activity/).waitFor();
  assert.equal(await q('#jobLearners progress').count(),0);
  await q('#jobLog').focus();
  await q('#jobLog').evaluate(el=>{el.scrollTop=100});
  row.liveStatus='observed';
  Object.assign(row.live,{completedEpisodes:3,currentEpisode:4,currentEpisodeDecisions:27,decisions:1827});
  data.logs.stdout+='One more line';
  await refresh();
  await page.getByText(/Episode 4 ·/).waitFor();
  assert.equal(await q('#jobLearners progress').count(),1);
  assert.match(await q('#jobLearners').innerText(),/1,827 total decisions/);
  row.committed={episodes:5,decisions:3000};
  Object.assign(row.live,{completedEpisodes:5,currentEpisode:6,currentEpisodeDecisions:2,decisions:3002});
  await refresh();
  await page.getByText(/3,002 total decisions/).waitFor();
  assert.match(await q('#jobLearners').innerText(),/3,000 decisions/);
  row.liveStatus='unknown';
  row.live=null;
  await refresh();
  await page.getByText('No recent observation').waitFor();
  assert.doesNotMatch(await q('#jobLearners').innerText(),/3,002 total decisions/);
  assert.match(await q('#jobLearners').innerText(),/3,000 decisions/);
  assert.equal(await q('#jobLog').evaluate(el=>el.scrollTop),100);
  assert.ok(await q('#jobLog:focus').count());
  await q('[data-stream=stderr]').click();
  assert.match(await q('#jobLog').innerText(),/No errors/);
  await q('[data-stream=stdout]').click();
  assert.match(await q('#jobLog').innerText(),/One more line/);
});
