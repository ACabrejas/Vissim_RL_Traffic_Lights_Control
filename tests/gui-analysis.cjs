'use strict';
// No GUI server, training, provider or network access. Run node --test tests/gui-analysis.cjs.
const {test}=require('node:test');
const assert=require('node:assert/strict');
const path=require('node:path');
const {chromium}=require('playwright');
const gui=path.resolve(__dirname,'../src/junctionrl/gui');

async function session(t) {
  const browser=await chromium.launch({channel:process.platform==='win32'?'msedge':undefined,
    args:['--disable-background-networking','--disable-gpu']});
  const page=await browser.newPage({viewport:{width:1280,height:960}});
  const errors=[];
  t.after(async()=>{await browser.close();assert.deepEqual(errors,[])});
  page.setDefaultTimeout(4000);
  page.on('pageerror',e=>errors.push(e.message));
  await page.route('**/*',route=>{
    if(route.request().url()==='https://fixture.local/')
      return route.fulfill({contentType:'text/html',body:'<!doctype html><body class="wb"><div id="toolbar"></div><div id="alerts"></div><section id="view"></section><div id="hint" hidden></div>'});
    errors.push(route.request().url());
    return route.abort();
  });
  return page;
}

async function harness(t) {
  const page=await session(t);
  await page.goto('https://fixture.local/');
  for(const name of ['style','inspector','curves','compare','research','review','workbench'])
    await page.addStyleTag({path:path.join(gui,name+'.css')});
  await page.evaluate(()=>window.Workbench={start(){},results(){window.resultsOpened=true}});
  for(const name of ['app','curves','compare','inspector','research','review'])
    await page.addScriptTag({path:path.join(gui,name+'.js')});
  return page;
}

async function inspect(page,name,width=1280) {
  await page.setViewportSize({width,height:960});
  await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),name+' must fit the page');
  if(process.env.GUI_ANALYSIS_SHOTS)
    await page.screenshot({path:path.join(process.env.GUI_ANALYSIS_SHOTS,name+'.png')});
}

test('Comparison → final evaluation keeps the selected draw and export through reload and Back',async t=>{
  const page=await session(t);
  t.diagnostic('Browser '+page.context().browser().version()+' · '+new Date().toISOString());
  const config={environment:{kind:'junction',scenario:'protected_cross',demand:'arterial',duration_s:108,decision_s:9,reward:'queue_sum'},
    algorithm:{name:'ppo'},training:{policy_seeds:[11,12,13],traffic_seeds:[101],episodes:6},
    validation:{traffic_seeds:[23]},evaluation:{traffic_seeds:[24,25]}};
  const common={scheduled:50,inserted:49,arrived:11,mean_queue_vehicles:1,routes_sha256:'a'.repeat(64)};
  const runs=[11,12,13].map((seed,index)=>{
    const learner={seed,algorithm:'ppo',checkpoint:'after-6',episodes:6,decisions:72};
    const training=Array.from({length:6},(_,i)=>({...common,episode:i+1,traffic_seed:101,vehicle_time_loss_s:i+110}));
    const validation=[3,6].map(episode=>({...common,episode,traffic_seed:23,checkpoint:'after-'+episode,vehicle_time_loss_s:episode+100}));
    const final=[24,25].map(traffic_seed=>({...common,traffic_seed,checkpoint:learner.checkpoint,
      vehicle_time_loss_s:(traffic_seed===25?1282.49:652.15)+index,baselines:{
        fixed:{...common,vehicle_time_loss_s:1465.36},queue:{...common,vehicle_time_loss_s:736.48}}}));
    return {index,name:'Learner '+seed,source:String(seed).repeat(32),config,learner,training,validation,final,errors:[],
      recording:{available:true},availableEpisodes:[1],learnerCount:3,stages:['Gr','rG'],
      decisions:[{episode:1,step:1,action:1,time_s:0,duration_s:9,traffic_seed:101,
        executed:[[3,['Gr']],[3,['yr']],[3,['rr']]],reward:-12,measurements:{previous_queues:[1,2],queues:[2,1]}}]};
  });
  runs[2].final[0].vehicle_time_loss_s=1370.62; // −94.74 vs Fixed
  runs[2].final[1].vehicle_time_loss_s=1510.04; // +44.68 vs Fixed
  runs[0].provenance={source_revision:'fixture-rev',runtime:{python:'3.11.5',packages:{example:'1.2.3'}}};
  runs[0].name='bundle';
  const duplicate={...runs[0],index:3,name:'variant-1',source:'b'.repeat(64)};
  const catalog=[...runs,duplicate];
  const endpoints={'/runs':catalog.map(r=>r.name),'/starter':{template:true,name:'Starter',source:'s'.repeat(64)},
    '/capabilities':{scenarios:{}},'/presets':{},'/studies':[],'/batch-capabilities':{enabled:false}};
  for(const run of catalog){
    for(const group of ['catalog','series','data'])endpoints['/'+group+'/'+run.index]=run;
    endpoints['/drafts/'+run.source]={items:[],skipped:0};
  }
  await page.route('https://fixture.local/**',route=>{
    if(route.request().method()!=='GET')return route.fallback();
    const {pathname}=new URL(route.request().url());
    if(pathname==='/')return route.fulfill({path:path.join(gui,'workbench.html')});
    if(/^\/[a-z]+\.(css|js|svg)$/.test(pathname))return route.fulfill({path:path.join(gui,pathname.slice(1))});
    if(Object.hasOwn(endpoints,pathname))return route.fulfill({json:endpoints[pathname]});
    return route.fallback();
  });
  const set=runs.map(run=>run.source.slice(0,16)).join(',');
  await page.goto('https://fixture.local/?set='+set+'#compare');
  await page.waitForSelector('[data-cmp-ref]:enabled');
  await page.selectOption('[data-cmp-ref]','queue');
  for(const seed of ['25','24','all']){
    await page.selectOption('[data-cmp-draw]',seed);
    await page.reload();
    await page.waitForSelector('[data-cmp-draw]');
    assert.equal(await page.inputValue('[data-cmp-draw]'),seed);
    assert.equal(await page.inputValue('[data-cmp-ref]'),'queue');
    if(seed==='25'){
      assert.match(await page.innerText('.cmp-advice'),/Reference reversal.*-182\.87.*\+546\.01/);
      await page.press('.cmp-advice [data-open="0"]','Enter');
    }else await page.press('.cmp-outcomes [data-open="0"]','Enter');
    await page.waitForSelector('#final h2:focus').catch(async e=>{
      t.diagnostic(await page.evaluate(()=>[location.href,document.activeElement.outerHTML.slice(0,80),document.querySelector('#view').innerText.slice(0,300)].join('\n')));
      throw e;
    });
    assert.equal(await page.inputValue('#draw'),seed);
    assert.equal(new URL(page.url()).searchParams.get('run'),runs[0].source.slice(0,16));
    assert.match(await page.innerText('#inspect'),/training/i);
    assert.match(await page.innerText('.tabs button:nth-child(2)'),/training decisions/i);
    if(seed==='25'){
      assert.match(await page.innerText('#final'),/1,282\.49/);
      assert.match(await page.innerText('#final'),/49.*11/s);
      const residuals=page.locator('#final table').nth(1).locator('tbody tr').first();
      assert.deepEqual((await residuals.locator('td').allTextContents()).slice(0,3),['1','38','98 / 22']);
      await page.press('.provenance summary','Enter');
      for(const value of ['fixture-rev','3.11.5','1.2.3','after-6',runs[0].source])
        assert.ok((await page.innerText('.provenance')).includes(value));
      await page.press('[data-check="3"].pick','Enter');
      await page.selectOption('#metric','arrived');
      await page.reload();
      await page.waitForSelector('#draw');
      assert.equal(await page.getAttribute('.pick[aria-pressed=true]','data-check'),'3');
      assert.equal(await page.inputValue('#metric'),'arrived');
      assert.equal(await page.inputValue('#draw'),seed);
      await page.evaluate(()=>document.querySelector('#final').scrollIntoView());
      await inspect(page,'single-draw');
      await inspect(page,'single-draw-mobile',390);
    }
    assert.match(await page.innerText('#exportService'),new RegExp(seed));
    const file=JSON.parse(await downloadText(page,'#exportService'));
    assert.equal(file.source,runs[0].source);
    assert.equal(file.learner.seed,11);
    assert.equal(file.routesVerified,true);
    assert.deepEqual(file.draws,runs[0].final.filter(r=>seed==='all'||String(r.traffic_seed)===seed));
    await page.goBack();
    await page.waitForSelector('[data-cmp-draw]');
    assert.equal(await page.inputValue('[data-cmp-draw]'),seed);
    assert.equal(await page.inputValue('[data-cmp-ref]'),'queue');
  }
  // The direction flips on one held-out draw. A different scope changes the conclusion.
  await page.selectOption('[data-cmp-ref]','fixed');
  for(const [seed,expected] of [['25',44.68],['all',-25.03]]){
    await page.selectOption('[data-cmp-draw]',seed);
    const csv=await downloadText(page,'[data-csv]');
    const cells=csv.trim().split(/\r?\n/).slice(1).map(row=>row.slice(1,-1).split('","')).filter(row=>row[3]==='13');
    assert.deepEqual(cells.map(row=>row[6]),seed==='all'?['24','25']:['25']);
    for(const row of cells){
      assert.equal(row[1],runs[2].source);
      assert.equal(row[12],'veh·s');
      assert.equal(row[14],'Fixed');
      assert.equal(row[29],common.routes_sha256);
      assert.equal(row[30],'Matched');
    }
    assert.equal((cells.reduce((s,row)=>s+Number(row[16]),0)/cells.length).toFixed(2),String(expected));
    await page.press('.cmp-outcomes [data-open="2"]','Enter');
    await page.waitForSelector('#final h2:focus');
    await page.reload();
    await page.waitForSelector('#draw');
    assert.equal(await page.inputValue('#draw'),seed);
    assert.equal(await page.locator('#final tbody').first().locator('tr').nth(1).locator('td').nth(1).innerText(),
      expected>0?'+'+expected:String(expected));
    const file=JSON.parse(await downloadText(page,'#exportService'));
    assert.equal(file.learner.seed,13);
    assert.deepEqual(file.draws,runs[2].final.filter(r=>seed==='all'||String(r.traffic_seed)===seed));
    await page.goBack();
    await page.waitForSelector('[data-cmp-draw]');
    assert.equal(await page.inputValue('[data-cmp-draw]'),seed);
    assert.equal(await page.inputValue('[data-cmp-ref]'),'fixed');
    assert.equal(await page.inputValue('[data-cmp-metric]'),'vehicle_time_loss_s');
  }
  await page.selectOption('[data-cmp-ref]','queue');
  // A chart link always opens a training recording, even with a single evaluation draw selected.
  await page.selectOption('[data-cmp-draw]','25');
  await page.selectOption('.cr-smooth','10');
  await page.selectOption('.cr-linked','arrived');
  await page.press('[data-line="2"]','Enter');
  await page.press('.cr-plot','Home');
  await page.press('.cr-plot','Enter');
  await page.press('[data-cr-episode="1"]','Enter');
  await page.waitForSelector('[data-ji=d0][aria-pressed=true]');
  assert.equal(new URL(page.url()).searchParams.get('run'),runs[1].source.slice(0,16));
  assert.match(await page.innerText('.ji-recorded'),/Training · Traffic seed 101/);
  await page.getByRole('button',{name:/Amber · 3 s\s*3–6 s/}).press('Enter');
  await page.reload();
  await page.waitForSelector('[data-ji=p1][aria-pressed=true]');
  await page.press('#wb-return','Enter');
  await page.waitForSelector('[data-cr-episode="1"]:focus');
  assert.equal(await page.inputValue('[data-cmp-draw]'),'25');
  assert.equal(await page.inputValue('[data-cmp-ref]'),'queue');
  assert.equal(await page.inputValue('.cr-smooth'),'10');
  assert.equal(await page.inputValue('.cr-linked'),'arrived');
  assert.match(await page.innerText('.cr-reading'),/2 visible of 3/);
  assert.match(await page.innerText('.cr-pinned'),/Training episode 1/);
  runs[1].recording={inspectionReason:'This recording profile does not contain decision intervals.'};
  await page.press('[data-cr-episode="1"]','Enter');
  await page.waitForSelector('#view .box:not([role=status])');
  assert.match(await page.innerText('#view'),/does not contain decision intervals/);
  assert.equal(await page.locator('#citeInterval').count(),0);
  await page.press('#wb-return','Enter');
  await page.waitForSelector('.cr-pinned [data-action=unpin]:focus');
  assert.ok(await page.isDisabled('[data-cr-episode="1"]'));
  assert.match(await page.innerText('.cr-pinned'),/does not contain decision intervals/);
  const keys=[runs[0],duplicate].map(run=>run.source.slice(0,16)).join(',');
  await page.goto('https://fixture.local/?set='+keys+'#compare');
  await page.waitForSelector('.cmp-notes');
  assert.match(await page.innerText('.cmp-notes'),/Repeated learner seeds/);
  assert.equal(await page.locator('.cmp-range').count(),0);
  const both=await downloadText(page,'[data-csv]');
  for(const run of [runs[0],duplicate])assert.ok(both.includes('"'+run.name+'","'+run.source+'","ppo","11"'));
  await page.press('#wb-change','Enter');
  await page.fill('#wb-search','bundle');
  await page.waitForSelector('[data-pick="3"]',{state:'detached'});
  assert.match(await page.innerText('#wb-tray'),/2 of 6 selected/);
  assert.match(await page.innerText('[data-drop="3"]'),/variant-1 · PPO · Seed 11/);
  await inspect(page,'hidden-selection',390);
  await page.press('[data-drop="3"]','Enter');
  assert.match(await page.innerText('#wb-tray'),/1 of 6 selected/);
  assert.equal(await page.locator('[data-drop="3"]').count(),0);
  // Only the affected learner loses a damaged draw. Preserve access to intact evidence.
  duplicate.errors=['Final evaluation: corrupt evidence'];
  duplicate.partialFinal=[runs[0].final[0]];
  duplicate.final=[];
  await page.goto('https://fixture.local/?set='+keys+'&traffic=25#compare');
  await page.waitForSelector('.cmp-block');
  assert.match(await page.innerText('.cmp-block'),/corrupt evidence/);
  assert.equal(await page.locator('.cmp-reading').count(),0);
  await page.press('.cmp-outcomes [data-open="1"]','Enter');
  await page.waitForSelector('#final h2:focus');
  assert.match(await page.innerText('#final'),/incomplete/);
  assert.equal(await page.locator('#exportService').count(),0);
  await page.goBack();
  await page.press('.cmp-outcomes [data-open="0"]','Enter');
  await page.waitForSelector('#final h2:focus');
  assert.equal(await page.inputValue('#draw'),'25');
  assert.equal(JSON.parse(await downloadText(page,'#exportService')).source,runs[0].source);
});

test('Paired evidence, 20k observations, recovery, keyboard and narrow display',async t=>{
  const page=await harness(t);
  await page.evaluate(()=>{
    window.runs=[6,9].map((decision_s,index)=>{
      const learner={algorithm:'ppo',seed:11,checkpoint:'episode-20000',episodes:20000};
      const config={environment:{kind:'junction',scenario:'protected_cross',demand:'main',duration_s:108,
          decision_s,reward:'queue_sum'},algorithm:{name:'ppo'},training:{policy_seeds:[11],traffic_seeds:[11],episodes:20000},
          validation:{traffic_seeds:[21]},evaluation:{traffic_seeds:[31,32]}};
      const training=Array.from({length:20000},(_,i)=>({episode:i+1,traffic_seed:11,
        vehicle_time_loss_s:120+index*15+10*Math.sin(i/230)+5*Math.sin(i/16),arrived:10+index}));
      const final=[31,32].map(traffic_seed=>{
        const common={scheduled:15,inserted:14,arrived:10,routes_sha256:'a'.repeat(64)};
        return {...common,traffic_seed,checkpoint:learner.checkpoint,vehicle_time_loss_s:120+index*15,
          baselines:{fixed:{...common,vehicle_time_loss_s:130},queue:{...common,vehicle_time_loss_s:115}}};
      });
      return {recording:{available:true},availableEpisodes:[1,1024,19992],source:'variant-'+index,name:decision_s+' seconds',index,learner,config,final,training};
    });
    renderComparison(document.querySelector('#view'),runs,()=>{});
  });
  assert.match(await page.innerText('.cmp-reading'),/2 of 2/);
  await inspect(page,'paired');
  const labelWidth=await page.locator('.cmp-outcomes tbody th').first().evaluate(el=>el.offsetWidth);
  assert.ok(labelWidth>=180,'The learner identity column should stay legible');
  if(await page.isVisible('[data-table-end]')){
    await page.press('[data-table-end]','Enter');
    await page.waitForFunction(()=>document.querySelector('.cmp-outcomes').parentElement.scrollLeft>0);
  }
  await page.selectOption('[data-cmp-ref]','queue');
  await page.selectOption('[data-cmp-draw]','32');
  const exportData=await downloadText(page,'[data-csv]');
  assert.equal(exportData.trim().split(/\r?\n/).length,3);
  assert.match(exportData,/"evaluation","32"/);
  assert.match(exportData,/"veh·s","120","Queue","115","5"/);
  assert.match(exportData,/"Matched"/);
  await page.selectOption('[data-cmp-draw]','all');
  await page.press('[data-section=curves]','Enter');
  await page.press('[data-line="1"]','Enter');
  assert.match(await page.innerText('.cr-reading'),/1 visible of 2/);
  await page.press('[data-line="1"]','Enter');
  await page.press('[data-action=latest]','Enter');
  assert.match(await page.innerText('.cr-reading'),/19,901–20,000/);
  await page.selectOption('.cr-smooth','10');
  await page.selectOption('.cr-linked','arrived');
  await page.press('.cr-plot','Home');
  await page.keyboard.press('PageUp');
  assert.equal(await page.getAttribute('.cr-plot','aria-valuenow'),'19911');
  await page.keyboard.press('End');
  await page.keyboard.press('Enter');
  assert.match(await page.innerText('.cr-pinned'),/20000/);
  await page.evaluate(()=>document.addEventListener('curveepisode',e=>window.requested=e.detail,{once:true}));
  await page.locator('[data-recorded]').first().press('Enter');
  assert.deepEqual(await page.evaluate(()=>window.requested),{index:0,episode:19992});
  await page.press('.cr-summary summary','Enter');
  await page.waitForSelector('.cr-endpoints');
  assert.match(await page.innerText('.cr-summary'),/Episode 20,000/);
  await page.evaluate(()=>document.querySelector('.cr-card').scrollIntoView());
  await inspect(page,'history');
  await page.setViewportSize({width:360,height:960});
  await page.evaluate(()=>document.querySelector('.cr-card').scrollIntoView());
  await inspect(page,'phone-history',360);
  const [download]=await Promise.all([page.waitForEvent('download'),page.click('[data-action=csv]')]);
  const csv=await require('node:fs/promises').readFile(await download.path(),'utf8');
  const records=csv.split(/\r?\n/).slice(1);
  assert.equal(records.length,400);
  assert.ok(records[99].includes(String(120+10*Math.sin(19999/230)+5*Math.sin(19999/16))));
  await page.evaluate(()=>document.documentElement.style.fontSize='200%');
  await inspect(page,'large-history',640);
  await page.evaluate(()=>document.documentElement.style.fontSize='');
  await page.press('[data-action=first]','Enter');
  assert.match(await page.innerText('.cr-reading'),/1–100/);
  await page.press('[data-phase=validation]','Enter');
  await page.press('[data-action=recover]','Enter');
  assert.equal(await page.getAttribute('[data-phase=training]','aria-pressed'),'true');
  await page.press('[data-section=trade]','Enter');
  await page.waitForSelector('.cmp-plot svg');
  await page.selectOption('[data-trade-y]','inserted');
  await page.press('[data-trade-mark="0"]','ArrowRight');
  await page.waitForSelector('[data-trade-mark="1"]:focus');
  await page.locator('[data-trade-seed]').first().press('Enter');
  assert.notEqual(await page.inputValue('[data-cmp-draw]'),'all');
  await page.press('[data-trade-reset]','Enter');
  await page.press('[data-section=config]','Enter');
  assert.ok(await page.evaluate(()=>document.activeElement.closest('.cmp-config')!==null));
  await page.evaluate(()=>{
    runs[0].final[0].routes_sha256='f'.repeat(64);
    renderComparison(document.querySelector('#view'),runs,()=>{});
  });
  assert.match(await page.innerText('.cmp-block'),/Scheduled routes differ/);
  await page.evaluate(()=>{
    delete runs[0].final[0].routes_sha256;
    renderComparison(document.querySelector('#view'),runs,()=>{});
  });
  assert.match(await page.innerText('.cmp-notes'),/provisional/);
  assert.match(await downloadText(page,'[data-csv]'),/"Unverified"/);
  await page.evaluate(()=>{
    runs[0].final.pop();
    renderComparison(document.querySelector('#view'),runs,()=>{});
  });
  await page.press('.cmp-block [data-show-coverage]','Enter');
  assert.equal(await page.locator('.cmp-reading').count(),0);
  assert.equal(await page.locator('.cmp-evidence[open]').count(),1);
  await inspect(page,'phone-coverage',360);
  await page.evaluate(()=>{
    const six=Array.from({length:6},(_,i)=>{
      const run=structuredClone(runs[1]);
      run.name='Learner '+i;
      run.learner.seed=i;
      run.config.training.policy_seeds=[0,1,2,3,4,5];
      run.training=[];
      run.final.forEach((row,j)=>row.vehicle_time_loss_s=10*i+2*j);
      return run;
    });
    renderComparison(document.querySelector('#view'),six,()=>{});
  });
  assert.match(await page.innerText('.cmp-range'),/Mean 26.00/);
  assert.equal(await page.locator('.cmp-outcomes tbody tr').count(),6);
});

test('Signal keyboard navigation, source links, notebook search and a missing recording',async t=>{
  const page=await harness(t);
  await page.evaluate(()=>{
    const decisions=Array.from({length:24},(_,i)=>({episode:1,step:i+1,action:1,time_s:i*9,duration_s:9,
      traffic_seed:11,executed:[[3,['Gr']],[3,['yr']],[3,['rr']]],reward:-12,recalculated:-12,
      measurements:{previous_queues:[1,2],queues:[2,1]}}));
    const approaches=['N','E','S','W','NW'].map((name,i)=>({name,endpoint_m:[[0,1],[1,0],[0,-1],[-1,0],[-1,1]][i]}));
    const approachLanes=approaches.map(({name})=>({name,count:3}));
    for(const d of decisions){
      d.measurements={previous_queues:Array(15).fill(1),queues:Array(15).fill(2),duration_seconds:9};
      d.observation=[...d.measurements.previous_queues,0,6,0,1,1];
      d.inputs=[...d.observation];
    }
    window.inspectedRun={decisions,approaches,approachLanes,
      config:{environment:{kind:'junction'}},input_name:'raw',stages:['Gr','rG']};
    renderInspector(document.querySelector('#view'),inspectedRun,0);
  });
  await page.locator('[data-player=scrub]').press('ArrowRight');
  await page.locator('[data-player=play]').press('Enter');
  await page.waitForSelector('[aria-label="Pause recorded signals"]');
  await page.locator('[data-player=play]').press('Enter');
  await page.press('[data-ji=d0]','End');
  await page.waitForSelector('[data-ji=d23]:focus');
  assert.match(await page.innerText('.ji-legend'),/Focus a decision tile or signal interval/);
  await page.press('[data-ji=p0]','ArrowRight');
  await page.waitForSelector('[data-ji=p1]:focus');
  assert.match(await page.innerText('.ji-selection'),/Amber/);
  await page.press('[data-arm="4"]','Enter');
  assert.equal(await page.locator('.ji-lanes tbody tr').count(),3);
  await page.press('[data-key=lanes] summary','Enter');
  assert.equal(await page.locator('[data-key=lanes] tbody tr').count(),15);
  await page.press('[data-layer=inputs]','Enter');
  assert.match(await page.innerText('[data-key=inputs]'),/20 raw values/);
  await page.press('[data-layer=metrics]','Enter');
  assert.match(await page.innerText('[data-key=metrics]'),/previous_queues/);
  await page.press('[data-layer=overview]','Enter');
  await page.setViewportSize({width:360,height:960});
  await page.evaluate(()=>document.querySelector('.ji-steps').scrollIntoView());
  await inspect(page,'phone-signal',360);
  assert.ok(await page.locator('[data-ji=d23]').evaluate(el=>{
    const {left,right}=el.getBoundingClientRect();
    return left>=0&&right<=innerWidth;
  }));
  // Distinguish a reconstructed vector from recorded values and an unavailable native check.
  await page.evaluate(()=>{
    const decisions=inspectedRun.decisions.map(d=>({...d,inputs:[...Array(15).fill(1/6),1,0,6/45,0,0,1,1],
      recalculated:null,reward:-30/9}));
    renderInspector(document.querySelector('#view'),{...inspectedRun,decisions,input_name:'traffic_v1',
      stage_names:['North','South'],reward:'queue_pln'},0);
  });
  await page.press('[data-layer=inputs]','Enter');
  assert.match(await page.innerText('[data-key=inputs]'),/22 policy inputs.*reconstruct/);
  assert.match(await page.innerText('[data-key=inputs]'),/One-hot by stage ID/);
  assert.match(await page.innerText('.ji-recorded'),/cannot verify the recorded score/);
  await page.press('[data-reward-inputs]','Enter');
  await page.waitForSelector('[data-key=metrics] summary:focus');
  await page.evaluate(()=>{
    const terms=[
      {name:'queue_pln',weight:0.5,measurements:['queues','duration_seconds'],parameters:{},
        equation:'Negative ending queue divided by decision duration'},
      {name:'delta_queue_pln',weight:0.5,measurements:['queues','previous_queues','duration_seconds'],parameters:{},
        equation:'Ending queue improvement divided by decision duration'}
    ];
    const decisions=inspectedRun.decisions.map(d=>({...d,reward:-2.5,recalculated:-2.5}));
    renderInspector(document.querySelector('#view'),{...inspectedRun,decisions,reward:'weighted',
      rewardCombination:{terms,aggregation:'Sum of weighted scores.',scaling:'No rescaling.'}},0);
  });
  await page.press('[data-key=reward] summary','Enter');
  assert.match(await page.innerText('[data-key=reward]'),/0.5 × queue_pln/);
  assert.match(await page.innerText('.ji-scores'),/Match/);
  await page.evaluate(()=>document.querySelector('.ji-bars').scrollIntoView());
  await inspect(page,'phone-weighted',360);
  assert.equal(await page.locator('.ji-bars>div').count(),15);
  assert.ok(await page.locator('.ji-bars').evaluate(el=>el.scrollWidth<=el.clientWidth));
  await page.evaluate(()=>{
    renderInspector(document.querySelector('#view'),{},0);
    document.querySelector('#view button').click();
  });
  assert.equal(await page.evaluate(()=>window.resultsOpened),true);
  await page.evaluate(async()=>{
    const citation={citationId:'A',algorithm:'ppo',learnerSeed:11,episode:1,trafficSeed:101,
      sourceHint:'a'.repeat(64),job:{variant:1,jobId:'f'.repeat(32)},
      step:5,interval:0,intervalStartSeconds:36,intervalDurationSeconds:3,requestedStage:7,decisionStartSeconds:36,greenStage:6,
      manifestSha256:'a'.repeat(64),recordingSha256:'b'.repeat(64),artifactSha256:'c'.repeat(64)};
    const entry={status:'open',question:'Why did the green change?',author:'Reviewer',createdAt:0,
      hypothesis:'The prior stage was still active.',intendedTest:'Inspect the switch.',uncertainty:'One decision.',
      citations:[citation],claims:[{kind:'observed',role:'contrary',citationIds:['A'],text:'Stage 6 was green.'}]};
    const note={schemaVersion:1,noteId:'1234567890',entries:[{...entry,entryId:'first',predecessor:null},
      {...entry,entryId:'second',predecessor:'first',uncertainty:'Correction. One episode.'}],locations:{A:0},checks:{A:'verified'}};
    window.fetch=async path=>({ok:true,json:async()=>path==='/research/list'?
      {notes:[{...entry,noteId:note.noteId}],investigations:[]}:note});
    location.hash='#notebook';
    await Research.show();
  });
  await page.fill('#rnSearch','unrelated');
  assert.equal(await page.locator('[data-note]:visible').count(),0);
  await page.fill('#rnSearch','GREEN');
  assert.equal(await page.locator('[data-note]:visible').count(),1);
  await page.evaluate(async()=>{location.hash='#notebook/note/1234567890';await Research.show()});
  await page.press('[data-source-ref]','Enter');
  await page.waitForSelector('.rn-source:focus');
  assert.match(await page.innerText('.rn-source:focus'),/36–39 s · Decision 5/);
  const note=JSON.parse(await downloadText(page,'#rnExport'));
  assert.match(await page.locator('.rn-source').first().innerText(),/Source a{12} · Variant 1 · Job f{12}/);
  assert.equal(note.checksReceivedAt,await page.getAttribute('.rn-fine time','datetime'));
  assert.equal(new Date(note.checksReceivedAt).toISOString(),note.checksReceivedAt);
  assert.equal(note.format,'junctionrl.workbench.note');
  assert.equal(note.entries.length,2);
  assert.equal(note.entries[1].predecessor,note.entries[0].entryId);
  assert.deepEqual(note.entries[1].claims[0].citationIds,[note.entries[1].citations[0].citationId]);
  assert.equal(note.entries[0].citations[0].artifactSha256,'c'.repeat(64));
  assert.equal(note.entries[1].citations[0].interval,0);
  assert.equal(note.checks.A,'verified');
  assert.ok(!('locations' in note));
  await inspect(page,'note',1280);
  await inspect(page,'phone-note',360);
  for(const state of ['missing','ambiguous','changed']){
    await page.evaluate(async state=>{
      const good=window.fetch;
      window.fetch=async path=>{
        const value=structuredClone(await (await good(path)).json());
        if(value.checks)value.checks.A=state;
        return {ok:true,json:async()=>value};
      };
      await Research.show();
      window.fetch=good;
    },state);
    assert.ok(await page.isDisabled('#planNote'));
    await page.press('[data-source-ref]','Enter');
    await page.waitForSelector('[data-citation-unavailable]:focus');
    assert.ok(await page.isDisabled('[data-evidence]'));
    const updated=JSON.parse(await downloadText(page,'#rnExport'));
    assert.equal(updated.checks.A,state);
    assert.equal(updated.checksReceivedAt,await page.getAttribute('.rn-fine time','datetime'));
    assert.ok(Date.parse(updated.checksReceivedAt)>Date.parse(note.checksReceivedAt));
  }
  await page.evaluate(async()=>{
    const good=window.fetch;
    window.fetch=()=>Promise.reject(Error('fixture unavailable'));
    await Research.show();
    window.fetch=good;
  });
  await page.press('#rnRetry','Enter');
  await page.waitForSelector('#planNote:enabled');
});

async function downloadText(page,selector){
  const [download]=await Promise.all([page.waitForEvent('download'),page.click(selector)]);
  return require('node:fs/promises').readFile(await download.path(),'utf8');
}

test('1500 episodes keep raw extremes, selection and gaps through smoothing and export',async t=>{
  const page=await harness(t);
  await page.setViewportSize({width:380,height:860});
  const initial=await page.evaluate(()=>{
    const training=Array.from({length:1500},(_,i)=>({episode:i+1,traffic_seed:101,
      vehicle_time_loss_s:i===942?8888:i===800?null:(i%20)+10,arrived:10}));
    window.openings=[];
    document.addEventListener('curveepisode',event=>openings.push(event.detail));
    const run={source:'synthetic',name:'One learner',index:0,learner:{algorithm:'ppo',seed:11},
      recording:{available:true},availableEpisodes:training.map(r=>r.episode),
      config:{environment:{duration_s:3600,reward:'queue_sum'},validation:{traffic_seeds:[23]}},
      training,validation:[5,750,1500].map(episode=>({episode,traffic_seed:23,
        checkpoint:'after-'+episode,vehicle_time_loss_s:episode+10}))};
    const start=performance.now();
    renderCurves(document.querySelector('#view'),[run]);
    return {ms:performance.now()-start,peak:training.reduce((a,b)=>b.vehicle_time_loss_s>a.vehicle_time_loss_s?b:a).episode};
  });
  assert.equal(initial.peak,943);
  assert.match(await page.innerText('.cr-notes'),/801/);
  const pathData=await page.getAttribute('.cr-plot path[stroke-linejoin]','d');
  assert.equal(pathData.split('M').length,3);
  assert.match(await page.innerText('.cr-caption'),/extrema/);
  const change=await page.evaluate(()=>{
    const start=performance.now(),smooth=document.querySelector('.cr-smooth');
    smooth.value='10';smooth.dispatchEvent(new Event('change',{bubbles:true}));
    return performance.now()-start;
  });
  t.diagnostic('Synthetic fixture only, synchronous render '+initial.ms.toFixed(1)+' ms, smoothing '+change.toFixed(1)+' ms');
  await page.press('.cr-spread summary','Enter');
  await page.waitForSelector('.cr-range');
  assert.match(await page.innerText('.cr-range'),/1,499|1499/);
  await page.press('[data-action=in]','Enter');
  assert.match(await page.innerText('.cr-reading'),/750 of 1,499/);
  await page.press('[data-action=reset]','Enter');
  await page.press('.cr-range-picker summary','Enter');
  async function range(first,last) {
    await page.fill('[data-cr-start]',String(first));
    await page.fill('[data-cr-end]',String(last));
    await page.press('[data-cr-end]','Enter');
  }
  await range(750,749);
  assert.equal(await page.getAttribute('[data-cr-end]','aria-invalid'),'true');
  for(const [episode,expected] of [[1,'10'],[750,'19'],[initial.peak,'8,888'],[1500,'29']]){
    await range(Math.min(episode,1499),Math.min(episode+30,1500));
    await page.press('.cr-plot',episode===1500?'End':'Home');
    await page.press('.cr-plot','Enter');
    assert.equal(await page.getAttribute('.cr-plot','aria-valuenow'),String(episode));
    assert.ok((await page.innerText('.cr-pinned')).includes(expected+' (mean '));
    const query=await page.evaluate(()=>{
      const chart=document.querySelector('.cr-card'),params=new URLSearchParams();
      chart.writeView(params);
      chart.restoreView(params);
      return Object.fromEntries(params);
    });
    assert.equal(query.point,String(episode));
    await page.press('[data-cr-episode="0"]','Enter');
    assert.deepEqual(await page.evaluate(()=>openings.at(-1)),{index:0,episode});
    assert.ok((await page.innerText('.cr-pinned')).includes(expected+' (mean '));
    const csv=await downloadText(page,'[data-action=csv]');
    const row=csv.split(/\r?\n/).slice(1).map(line=>line.split(',')).find(cells=>+cells[4]===episode);
    assert.equal(+row[10],Number(expected.replace(',','')));
    assert.equal(+row[16],episode);
    if(episode===943)assert.equal(+row[11],(8888+23+24+25+26+27+28+29+10+11)/10);
  }
  await range(799,803);
  await page.press('.cr-plot','Home');
  await page.press('.cr-plot','ArrowRight');
  await page.press('.cr-plot','ArrowRight');
  assert.equal(await page.getAttribute('.cr-plot','aria-valuenow'),'802');
  assert.match(await page.getAttribute('.cr-plot','aria-valuetext'),/11 .*raw 11/);
  await page.press('[data-phase=validation]','Enter');
  await page.press('.cr-plot','End');
  await page.press('.cr-plot','Enter');
  assert.match(await page.innerText('.cr-pinned'),/1,510/);
  const checkpointCSV=await downloadText(page,'[data-action=csv]');
  assert.match(checkpointCSV,/"validation",1500,"23","after-1500","vehicle_time_loss_s","Time loss \(veh·s\)"/);
  await page.press('[data-phase=training]','Enter');
  await page.selectOption('.cr-smooth','1');
  await page.press('.cr-plot','End');
  await page.press('.cr-plot','Enter');
  assert.match(await page.innerText('.cr-pinned'),/Training episode 1500/);
  assert.doesNotMatch(await page.innerText('.cr-pinned'),/\(mean /);
});

test('Investigation reports withhold undefined and unmatched differences',async t=>{
  const page=await harness(t);
  await page.evaluate(()=>{
    window.Planner={num:String};
    const config={algorithm:{name:'ppo'},environment:{scenario:'five_leg',decision_s:9},
      training:{traffic_seeds:[101],policy_seeds:[11,12]},validation:{traffic_seeds:[23]},evaluation:{traffic_seeds:[24]}};
    const plan={question:'How long until green?',reviewer:'Reviewer',metric:'response',
      definition:{variants:[{config},{config:{...config,environment:{...config.environment,decision_s:6}}}]},
      request:{base:{config,revision:1},evidence:[]},workload:{workers:1,variants:2,learners:4,episodes:4,seconds:432,recordingBytes:2000}};
    window.renderReport=(findings,matched=2)=>{
      const summary={metric:'response',unit:'seconds',definition:'Time from request to green',reference:'9 s',
        coverage:{expected:2,verified:2,matched,complete:matched===2},limitations:[],citations:[],findings};
      const root=document.querySelector('#view');
      ResearchReview.detail({root,active:()=>true},{plan,status:'completed',mode:'run',history:[],report:{summary}});
    };
    renderReport({description:'At least one learner had no served request.',inconclusive:true,learners:[11,12],differences:[],meanDifference:null});
  });
  assert.equal(await page.locator('.rr-difference').count(),0);
  assert.match(await page.innerText('.rr'),/no served request/);
  const measurements={description:'Paired difference',learners:[11,12],differences:[-2,1],meanDifference:-0.5,learnerMeans:[[4,5],[2,6]]};
  await page.evaluate(values=>renderReport(values,1),measurements);
  assert.equal(await page.locator('.rr-difference').count(),0);
  for(const learners of [[11,11],[12,11],[11,99]]){
    await page.evaluate(values=>renderReport(values),{...measurements,learners});
    assert.equal(await page.locator('.rr-difference').count(),0);
    assert.match(await page.innerText('.rr'),/Learner differences are incomplete or unmatched/);
    assert.doesNotMatch(await page.innerText('.rr'),/Paired difference/);
  }
  await page.evaluate(values=>renderReport(values),measurements);
  assert.equal(await page.locator('.rr-difference').count(),2);
  assert.match(await page.innerText('.rr'),/Baseline 4 · Alternative 2/);
  assert.match(await page.innerText('.rr'),/-0.5/);
  await inspect(page,'report',360);
});

// Optional read-only replay from a completed training checkpoint. No model loads.
if(process.env.GUI_ANALYSIS_STATE) test('Checkpoint observations match chart pins and CSV',async t=>{
  const state=JSON.parse(await require('node:fs/promises').readFile(process.env.GUI_ANALYSIS_STATE,'utf8'));
  assert.equal(state.completed_episodes,1500);
  assert.equal(state.episodes.length,1500);
  const training=state.episodes.map((row,i)=>{
    assert.equal(row.episode,i+1);
    assert.ok(Number.isFinite(row.traffic_metrics.vehicle_time_loss_s));
    return {episode:row.episode,traffic_seed:row.traffic_seed,...row.traffic_metrics};
  });
  const loss=n=>training[n-1].vehicle_time_loss_s;
  const interior=training.slice(1,-1);
  const extreme=interior.reduce((a,b)=>loss(a.episode)>=loss(b.episode)?a:b).episode;
  const page=await harness(t);
  await page.evaluate(training=>{
    renderCurves(document.querySelector('#view'),[{name:'Saved learner',index:0,training}]);
  },training);
  await page.selectOption('.cr-smooth','10');
  await page.press('.cr-range-picker summary','Enter');
  const format=v=>v.toLocaleString('en-US',{maximumFractionDigits:3});
  for(const episode of [1,750,extreme,1500]){
    const window=training.slice(Math.max(0,episode-10),episode);
    const mean=window.reduce((sum,row)=>sum+row.vehicle_time_loss_s,0)/window.length;
    await page.fill('[data-cr-start]',String(Math.min(episode,1499)));
    await page.fill('[data-cr-end]',String(Math.min(episode+20,1500)));
    await page.press('[data-cr-end]','Enter');
    await page.press('.cr-plot',episode===1500?'End':'Home');
    await page.press('.cr-plot','Enter');
    const text=await page.innerText('.cr-pinned');
    assert.ok(text.includes(format(loss(episode))+' (mean '+format(mean)+')'),text);
    const csv=await downloadText(page,'[data-action=csv]');
    const values=csv.split(/\r?\n/).slice(1).map(line=>line.split(',')).find(row=>+row[4]===episode);
    assert.equal(+values[10],loss(episode));
    assert.equal(+values[11],mean);
    assert.equal(+values[16],episode);
    t.diagnostic('Episode '+episode+' raw '+loss(episode)+' and trailing mean '+mean+' verified');
  }
});
