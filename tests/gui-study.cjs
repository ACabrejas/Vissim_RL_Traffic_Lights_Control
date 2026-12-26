'use strict';
// node --test tests/gui-study.cjs. Synthetic jobs, all HTTP traffic intercepted.
const test=require('node:test');
const assert=require('node:assert/strict');
const path=require('node:path');
const {chromium}=require('playwright');
const gui=path.join(__dirname,'../src/junctionrl/gui');
const origin='http://127.0.0.1:43210';
const job={id:'a'.repeat(32),attemptId:'b'.repeat(32),definitionId:'c'.repeat(64),studyId:'d'.repeat(64),
  attempt:2,variant:2,total:2,state:'completed',stage:'report',results:['v1','v2']};
const normal={...job,id:'e'.repeat(32),studyId:undefined,state:'failed'};
const metrics=['mean_queue_vehicles','arrived'];
const plan={schemaVersion:1,studyId:job.studyId,target:'local',question:'Queue <img src=x> & arrivals?',
  workload:{learners:4,episodes:8,workers:1,seconds:864,recordingBytes:0},metrics,
  changes:[{variant:2,fields:['algorithm.name']}],warnings:[],
  definition:{definitionId:job.definitionId,variants:['ppo','dqn'].map(name=>({label:name,config:{
    algorithm:{name},environment:{kind:'junction'},training:{episodes:2,policy_seeds:[8,3],traffic_seeds:[7,1]},
    validation:{traffic_seeds:[4,9]},evaluation:{traffic_seeds:[6,5]}
  }}))}};
function summary(mean){return {mean,min:mean-1,max:mean+1,learnerMeans:[mean-1,mean+1]}}
const results={schemaVersion:1,studyId:job.studyId,jobId:job.id,attemptId:job.attemptId,state:'completed',complete:true,
  units:{mean_queue_vehicles:'vehicles',arrived:'vehicles'},limitations:['Not confidence limits.'],
  variants:[1,2].map(variant=>({variant,verified:true,coverage:{verified:4,expected:4},
    attemptId:variant===1?'f'.repeat(32):job.attemptId,policySeeds:[8,3],trafficSeeds:[6,5],
    citations:[{path:'v'+variant+'/evaluation.json',sha256:'1'.repeat(64)}],
    metrics:{mean_queue_vehicles:summary(7-variant),arrived:summary(200+variant)}})),
  comparisons:[{left:1,right:2,differences:{mean_queue_vehicles:summary(-1),arrived:summary(1)}}]};

test('Local jobs inspects only the selected external study on explicit request',async t=>{
  const browser=await chromium.launch({channel:process.platform==='win32'?'msedge':undefined,
    args:['--disable-gpu','--disable-background-networking']});
  t.after(()=>browser.close());
  const page=await browser.newPage();
  page.setDefaultTimeout(4000);
  const unexpected=[],requests=[],exports=[];
  let response={plan,results},artifactAttempt=normal.attemptId;
  page.on('pageerror',e=>unexpected.push(e.message));
  await page.route('**/*',route=>{
    const req=route.request(),url=new URL(req.url()),p=url.pathname;
    if(url.origin===origin&&req.method()==='GET'){
      if(p==='/')return route.fulfill({contentType:'text/html',body:`<!doctype html><meta charset="utf-8">
        <link rel="stylesheet" href="style.css"><link rel="stylesheet" href="jobs.css">
        <main><div id="toolbar"></div><div id="view"></div></main>
        <script>function esc(v){const s=document.createElement('span');s.textContent=v??'';return s.innerHTML}</script>
        <script src="planner.js"></script><script src="jobs.js"></script><script>Jobs.show()</script>`});
      if(['/style.css','/jobs.css','/planner.js','/jobs.js'].includes(p))return route.fulfill({path:path.join(gui,p)});
      if(p==='/jobs')return route.fulfill({json:[job,normal]});
      for(const row of [job,normal]){
        if(p==='/jobs/'+row.id)return route.fulfill({json:row});
        if(p==='/logs/'+row.id)return route.fulfill({json:{stdout:'Synthetic output'}});
      }
    }
    if(url.origin===origin&&p==='/study/inspect'&&req.method()==='POST'){
      requests.push(req.postDataJSON());
      return route.fulfill({json:response});
    }
    if(url.origin===origin&&p==='/study/artifacts'&&req.method()==='POST'){
      exports.push(req.postDataJSON());
      return route.fulfill({json:{attemptId:artifactAttempt,definitionId:normal.definitionId,files:[
        {name:'comparison.csv',mediaType:'text/csv',text:'traffic_seed,clean,dropout\n6,5,8\n'},
        {name:'comparison.svg',mediaType:'image/svg+xml',text:'<svg xmlns="http://www.w3.org/2000/svg"/>'}
      ]}});
    }
    unexpected.push(req.url());
    return route.abort();
  });
  await page.goto(origin);
  const inspect=page.locator('#jobStudy'),dialog=page.locator('#studyDetails');
  const close=()=>dialog.locator('#dismissRun').click();
  await inspect.waitFor();
  assert.equal(requests.length,0);
  await inspect.click();
  const table=dialog.locator('.study-values table');
  await table.waitFor();
  assert.match(await table.innerText(),/vehicles.*learners/);
  assert.match(await table.innerText(),/4 \/ 4/);
  assert.match(await table.innerText(),/V2 − V1\s+-1/);
  assert.equal(await dialog.locator('img').count(),0);
  await dialog.locator('select').selectOption('arrived');
  assert.match(await table.innerText(),/201/);
  assert.deepEqual(requests,[{jobId:job.id}]);
  await dialog.getByText('Variants, ordered seeds and workload').click();
  for(const text of ['8, 3','7, 1','4, 9','6, 5',job.studyId,'algorithm.name','Not confidence limits.'])
    assert.ok((await dialog.innerText()).includes(text));
  assert.match(await dialog.innerText(),/Recording · Off/);
  await dialog.getByText('V1 · Evidence and learner means').click();
  for(const text of ['v1/evaluation.json','1'.repeat(64),'f'.repeat(32)])
    assert.ok((await dialog.innerText()).includes(text));
  await page.setViewportSize({width:390,height:844});
  assert.ok(await dialog.locator('.job-body').evaluate(el=>el.scrollWidth<=el.clientWidth));
  await close();
  for(const [limits,total,caption] of [
    [[null,null],null,'Enabled, no explicit cap'],
    [[null,250],null,'Mixed · see each variant'],
    [[250,250],1000,'1,000 B total']
  ]){
    const copy=structuredClone(plan);
    copy.workload.recordingBytes=total;
    copy.definition.variants.forEach(({config},i)=>{
      config.training.recording={profile:'research',every_episodes:1};
      if(limits[i]!=null)config.training.recording.byte_limit=limits[i];
    });
    response={plan:copy,results};
    await inspect.click();
    await dialog.getByText('Variants, ordered seeds and workload').click();
    assert.ok((await dialog.innerText()).includes(caption));
    if(limits[1])assert.ok((await dialog.innerText()).includes('250 B per learner'));
    await close();
  }
  response={plan,results:{...results,complete:false,variants:[results.variants[0],
    {variant:2,verified:false,exclusion:'Report unavailable'}]}};
  await inspect.click();
  await dialog.getByText('Excluded · Report unavailable').waitFor();
  assert.doesNotMatch(await table.innerText(),/V2 − V1/);
  await close();
  response={plan,results:{...results,comparisons:[]}};
  await inspect.click();
  assert.doesNotMatch(await table.innerText(),/V2 − V1/);
  await close();
  response={plan,results:null,error:'Verification unavailable'};
  await inspect.click();
  await dialog.getByText('Verification unavailable').waitFor();
  assert.ok((await dialog.innerText()).includes(job.studyId));
  await close();
  response={plan,results:{...results,attemptId:'stale'}};
  await inspect.click();
  await dialog.getByText(/attempt differs/).waitFor();
  assert.equal(await table.count(),0);
  await close();
  job.state='failed';
  await page.locator('#jobsRefresh').click();
  await page.getByText(/approved study ID and current attempt/).waitFor();
  assert.equal(await page.locator('#jobRecover').isVisible(),false);
  assert.equal(await inspect.isVisible(),true);
  await page.locator('[data-job-id="'+normal.id+'"]').click();
  await page.locator('#jobRecover').waitFor();
  assert.equal(await inspect.isVisible(),false);
  normal.reviewedEvaluation=true;
  const pair={clean:{mean_queue_vehicles:5},dropout:{mean_queue_vehicles:8},dropout_minus_clean:{mean_queue_vehicles:3}};
  response={plan:null,results:{...results,studyId:null,jobId:normal.id,definitionId:normal.definitionId,variants:[
    {...results.variants[0],evaluationProtocol:{reference_controllers:{max_pressure:{links:[]}},
      detector_dropout:{lane_id:'incoming_0',fallback:0}},
      dropoutComparison:[{traffic_seed:6,interval_s:[11,20],policies:{8:pair},baselines:{max_pressure:pair}}],
      trafficAccounting:[{trafficSeed:6,baselines:{max_pressure:{mean_queue_vehicles:5}}}]},
    {variant:2,verified:false,exclusion:'Report unavailable'}
  ],comparisons:[]}};
  await page.locator('#jobsRefresh').click();
  await inspect.click();
  assert.equal(await page.locator('#jobRecover').isVisible(),true);
  await dialog.getByText('V1 · Evidence and learner means').click();
  const matched=dialog.getByRole('table',{name:/seed 6/});
  assert.match(await matched.innerText(),/dropout 11–20 s/);
  assert.match(await matched.innerText(),/Max-pressure reference\s+Mean queue \(vehicles\)\s+5\s+8\s+3/);
  await dialog.getByText('Clean controller results by draw').click();
  assert.match(await dialog.getByLabel('Clean controller results table').innerText(),/Max-pressure reference · seed 6/);
  assert.equal(await dialog.locator('[data-export-variant="2"]').count(),0);
  for(const [label,name] of [['data','comparison.csv'],['figure','comparison.svg']]){
    const [download]=await Promise.all([page.waitForEvent('download'),dialog.getByRole('button',{name:new RegExp('Download comparison '+label)}).click()]);
    assert.equal(download.suggestedFilename(),name);
  }
  artifactAttempt='f'.repeat(32);
  await dialog.getByRole('button',{name:/Download comparison data/}).click();
  await dialog.getByText(/attempt changed/).waitFor();
  assert.deepEqual(exports,Array.from({length:3},()=>({jobId:normal.id,variant:1})));
  assert.deepEqual(unexpected,[]);
});
