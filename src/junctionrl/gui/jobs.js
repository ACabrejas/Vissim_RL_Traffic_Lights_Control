'use strict';
// Local monitor. The server owns execution and persists all state beyond this page.
window.Jobs=(()=>{
  const stages=['train','validate-checkpoints','evaluate','report'];
  const title={train:'Training',resume:'Resuming', 'validate-checkpoints':'Checkpoints',evaluate:'Evaluation',report:'Report',analysis:'Investigation report'};
  const running=s=>['queued','running','cancelling'].includes(s);
  const label=s=>s?String(s).slice(0,1).toUpperCase()+String(s).slice(1):'Unknown';
  const short=id=>String(id||'').slice(0,12);
  const stamp=v=>Number.isFinite(Date.parse(v))?new Date(v).toLocaleString():'—';
  const badge=s=>'<span class="job-badge" data-state="'+esc(s)+'">'+esc(label(s))+'</span>';
  const field=(key,v)=>'<div><small>'+esc(key)+'</small><b>'+esc(v)+'</b></div>';
  async function request(path,data){
    const response=await fetch(path,data===undefined?{cache:'no-store',signal:AbortSignal.timeout(10000)}:{
      method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)
    });
    const body=await response.json();
    if(!response.ok||(body.error&&path!=='/study/inspect')){
      const error=Error(body.error||'Request failed.');
      if(path==='/submit'&&response.status===409){
        error.conflict=true;
        if(/^[a-f0-9]{32}$/.test(body.jobId))error.existing=body.jobId;
      }
      throw error;
    }
    return body;
  }
  function modal(id,heading,body,cta,submit){
    const d=document.createElement('dialog');
    d.id=id;d.className='job-modal';d.setAttribute('aria-labelledby','jobHeading');
    d.innerHTML=`<header><small>${submit?'LOCAL EXECUTION':'SAVED EVIDENCE · READ ONLY'}</small><h2 id="jobHeading">${esc(heading)}</h2></header>
      <div class="job-body" tabindex="0" role="region" aria-labelledby="jobHeading">${body}</div>
      <footer><div role="alert" class="job-error"></div><div class="job-actions">
      <button id="dismissRun" autofocus>Back</button>
      ${submit?`<button class="primary" id="${id==='jobConfirm'?'confirmRun':'confirmJobAction'}" disabled>${esc(cta)}</button>`:''}</div></footer>`;
    document.body.append(d);
    const cancel=d.querySelector('#dismissRun'),accept=d.querySelector('.primary');
    const disconnect=()=>d.close();
    const error=message=>{
      const notice=d.querySelector('.job-error');
      notice.textContent=message;
      if(notice.scrollHeight>notice.clientHeight)notice.tabIndex=0;
      else notice.removeAttribute('tabindex');
      if(document.activeElement===cancel)cancel.scrollIntoView({block:'nearest'});
    };
    window.addEventListener('popstate',disconnect);
    d.onclose=()=>{window.removeEventListener('popstate',disconnect);d.remove()};
    cancel.onclick=disconnect;
    if(accept)accept.onclick=async()=>{
      if(accept.disabled)return;
      accept.disabled=true;cancel.disabled=true;d.oncancel=e=>e.preventDefault();
      try{
        await submit();
        d.close();
      }catch(e){
        error(e.message);
        cancel.disabled=false;d.oncancel=null;cancel.focus();
      }
    };
    d.showModal();
    return {dialog:d,body:d.querySelector('.job-body'),accept,error};
  }
  const showCount=value=>Number.isSafeInteger(value)&&value>=0 ? value.toLocaleString() : '—';
  const showMeasure=value=>Number.isFinite(value)?Number(value.toPrecision(6)).toLocaleString(undefined,{maximumFractionDigits:6}):'—';
  function reviewExposure(item,variant,index,plan){
    const training=item.training, learning=item.learning, saves=item.checkpoints;
    const recording=variant?.config?.training?.recording;
    const allowance=recording?(recording.byte_limit==null?'No explicit cap':
      showCount(recording.byte_limit)+' B per learner'):'Off';
    const rows=[
      ['Requested episodes per learner',training?.requested_episodes_per_learner],
      ['Projected completed episodes per learner',training?.completed_episodes_per_learner],
      ['Configured batch size',learning?.configured_batch_size],
      ['Effective batch size',learning?.effective_batch_size],
      ['Rollout decisions',learning?.rollout_decisions],
      ['Retained saves per learner',saves?.count_per_learner],
      ['Checkpoint validation runs',item.validation?.retained_checkpoints?.episodes],
      ['Final validation runs',item.validation?.final?.episodes],
      ['Held-out evaluations incl. baselines',item.evaluation?.total?.episodes]
    ];
    const warnings=Array.isArray(item.warnings)?item.warnings:[];
    return '<details'+(index===0?' open':'')+'><summary>'+esc(variant?.label||'Variant')+' · slot '+(index+1)+' · training, evaluation and storage</summary>'+
      '<div class="job-fields">'+rows.map(([name,value])=>field(name,showCount(value))).join('')+
      field('Recording',allowance)+'</div>'+
      (recording?'<p>Record every '+(recording.every_episodes===1?'episode':esc(showCount(recording.every_episodes))+' episodes')+'. The recording cap excludes models, logs, reports and temporary storage.</p>':'')+
      warnings.map(w=>'<p class="job-warning">'+esc(w)+'</p>').join('')+Planner.reviewedControls(plan,index)+'</details>';
  }
  async function prepare(doc,result,name,valid,workers=1,draft=null){
    if(document.getElementById('jobConfirm'))return;
    let plan;
    const {dialog,body,accept,error}=modal('jobConfirm','Run this study locally?',
      '<p role="status">Checking the local environment and preparing YAML…</p>','Confirm and run',async()=>{
        if(!valid())throw Error('The draft changed. Return to review and check it again.');
        let job;
        try{job=await request('/submit',{jobId:plan.jobId,definition:doc,workers})}
        catch(e){
          if(e.conflict&&!e.existing&&/draft|newer revision/i.test(e.message)){
            const drafts=document.createElement('button');
            drafts.textContent='Open Studies';
            drafts.onclick=()=>{dialog.close();Workbench.studies()};
            accept.before(drafts);
            throw Error('Saved draft changed or unavailable. No job started. Reopen the saved revision and check your changes.');
          }
          if(e.conflict&&!e.existing)throw e;
          const submitted=e.existing||plan.jobId;
          if(dialog.open){
            const check=document.createElement('button');
            check.id='checkSubmission';
            check.textContent='Check job '+short(submitted);
            check.onclick=()=>{dialog.close();Workbench.jobs(submitted)};
            accept.before(check);
          }
          throw Error(e.message+' Check job '+submitted+' in Execution before submitting again.');
        }
        if(job.id!==plan.jobId)throw Error('Unexpected job ID. Check '+plan.jobId+' in Execution before continuing.');
        if(dialog.open)Workbench.jobs(plan.jobId);
      });
    try{
      plan=await request('/prepare',{definition:doc,workers,...(draft?{draft}:{})});
      if(!dialog.open)return;
      if(!valid()||plan.definitionId!==doc.definitionId||plan.workers!==workers||
         !Array.isArray(plan.yaml)||plan.yaml.length!==doc.variants.length)
        throw Error('The prepared settings differ from this review. Reopen the draft.');
      const exposure=Array.isArray(plan.exposure)?plan.exposure:[];
      body.innerHTML=`<div class="job-row"><b>${esc(name)}</b><span class="job-badge">Local CPU</span></div>
        <div class="job-fields">${field('Variants',plan.yaml.length)}${field('Learner runs',doc.variants.reduce((n,v)=>n+v.config.training.policy_seeds.length,0))}
        ${field('Requested worker limit',workers)}${field('Effective workers · first variant',plan.effectiveLearnerWorkers??'Unavailable')}</div>
        <p>This adds a job to the local queue. Keep the server running. You can close this tab and return to Execution. The server checks free space for output and temporary files. Total disk use and elapsed time are unknown.</p>
        ${exposure.map((item,i)=>reviewExposure(item,doc.variants[i],i,plan)).join('')}
        <small>New output directory</small><code class="job-path">${esc(plan.output)}</code>
        <details><summary>Settings to approve · ${esc(short(doc.definitionId))}</summary>Definition ID<code class="job-path">${esc(doc.definitionId)}</code>Job ID<code class="job-path">${esc(plan.jobId)}</code>JunctionRL ${esc(doc.packageVersion)}</details>
        ${result.warnings.map(w=>'<p class="job-warning">'+esc(w.message)+'</p>').join('')}
        <h3>Validated configurations</h3>
        ${plan.yaml.map((yaml,i)=>'<details><summary>'+esc(doc.variants[i].label)+' · YAML</summary><pre tabindex="0">'+esc(yaml)+'</pre></details>').join('')}`;
      if(plan.ready===true&&plan.jobId)accept.disabled=false;
      else {
        const reason=plan.reason||'Local execution is unavailable.';
        const help=/space|storage|disk/i.test(reason)?
          'Check free space on both the output and temporary drives.':'Go back to review the study after correcting the issue.';
        error(reason.replace(/[.]?$/,'.')+' '+help);
      }
    }catch(e){body.textContent='Unable to prepare this study.';error(e.message)}
  }
  function serviceEvidence(rows){
    if(!Array.isArray(rows)||!rows.length)return '';
    const fields=[['Scheduled','scheduled'],['Admitted','inserted'],['Arrived','arrived'],
      ['Never admitted','not_inserted'],['Admitted, no arrival','inserted_without_arrival']];
    const header=fields.map(([label])=>'<th scope="col">'+esc(label)+'</th>').join('');
    const data=rows.flatMap(draw=>['policies','baselines'].flatMap(group=>
      Object.entries(draw[group]??{}).map(([key,row])=>
        '<tr><th scope="row">'+esc(group==='policies'?'Learner '+key:key+' reference')+
          ' · seed '+esc(draw.trafficSeed)+'</th>'+fields.map(([,field])=>
          '<td>'+esc(showCount(row[field]))+'</td>').join('')+'</tr>'))).join('');
    return '<details><summary>Held-out traffic service by draw</summary>'+
      '<p>Compare admitted and arrived vehicles alongside queue and delay. Delay can look lower when fewer vehicles entered.</p>'+
      '<div class="job-table-scroll" tabindex="0" aria-label="Traffic service table">'+
      '<table class="job-learning"><thead><tr><th scope="col">Controller · traffic draw</th>'+header+
      '</tr></thead><tbody>'+data+'</tbody></table></div></details>';
  }
  function validationEvidence(variant){
    const validation=variant.checkpointValidation;
    if(!validation)return 'Checkpoint validation details unavailable';
    if(validation.status==='verified')return 'Checkpoint validation verified · '+showCount(validation.rows)+' rows';
    return 'Checkpoint validation '+validation.status+' · '+(validation.reason||'Details unavailable');
  }
  const evaluationMetrics=[['Mean queue (vehicles)','mean_queue_vehicles'],
    ['Time loss (vehicle-s)','vehicle_time_loss_s'],['Admitted (vehicles)','inserted'],['Arrived (vehicles)','arrived']];
  function controllerResults(draw,render){
    return ['policies','baselines'].flatMap(group=>Object.entries(draw[group]??{}).map(([id,row])=>
      render(group==='policies'?'Learner '+id:Planner.referenceName(id)+' reference',row))).join('');
  }
  function cleanEvaluationTable(rows){
    if(!Array.isArray(rows)||!rows.length)return '';
    return `<details><summary>Clean controller results by draw</summary><div class="job-table-scroll" tabindex="0" aria-label="Clean controller results table">
      <table class="job-learning"><thead><tr><th scope="col">Controller · traffic draw</th>
      ${evaluationMetrics.map(([label])=>`<th scope="col">${esc(label)}</th>`).join('')}</tr></thead><tbody>
      ${rows.map(draw=>controllerResults(draw,(name,row)=>`<tr><th scope="row">${esc(name)} · seed ${esc(draw.trafficSeed)}</th>
        ${evaluationMetrics.map(([,key])=>`<td>${esc(showMeasure(row[key]))}</td>`).join('')}</tr>`)).join('')}</tbody></table></div></details>`;
  }
  function dropoutEvaluationTable(rows){
    if(!Array.isArray(rows)||!rows.length)return '';
    return `<details open><summary>Matched detector-dropout comparison</summary>
      <p>Differences are dropout minus clean. Times are relative to episode start, with the end second excluded.</p>
      ${rows.map(draw=>`<div class="job-table-scroll" tabindex="0" aria-label="Dropout results for traffic seed ${esc(draw.traffic_seed)}">
        <table class="job-learning"><caption>Traffic seed ${esc(draw.traffic_seed)} · dropout ${esc(draw.interval_s?.join('–'))} s</caption>
        <thead><tr><th scope="col">Controller</th><th scope="col">Metric</th><th scope="col">Clean</th>
        <th scope="col">Dropout</th><th scope="col">Difference</th></tr></thead><tbody>
        ${controllerResults(draw,(name,row)=>evaluationMetrics.map(([label,key])=>`<tr><th scope="row">${esc(name)}</th>
          <td>${esc(label)}</td>${['clean','dropout','dropout_minus_clean'].map(condition=>
            `<td>${esc(showMeasure(row[condition]?.[key]))}</td>`).join('')}</tr>`).join(''))}</tbody></table></div>`).join('')}</details>`;
  }
  function evaluationEvidence(variant){
    const protocol=variant.evaluationProtocol??{};
    const windows=(variant.trafficAccounting??[]).flatMap(row=>row.benchmark?[row.benchmark]:[]);
    if(!protocol.reference_controllers&&!protocol.detector_dropout&&!windows.length)return '';
    const prefix='variant-'+variant.variant+'/';
    const paths=variant.citations?.map(item=>item.path)??[];
    const indexed=paths.some(path=>path.startsWith(prefix));
    const download=(name,type,label)=>indexed&&!paths.includes(prefix+name)?
      '<span>'+esc(name)+' unavailable in the verified report.</span>':
      '<button type="button" data-export-variant="'+esc(variant.variant)+'" data-mime="'+type+'">'+label+'</button>';
    const exports=variant.checkpointValidation?.status==='invalid'?
      '<p class="job-warning">Comparison downloads are unavailable because checkpoint validation failed.</p>':
      `<div class="job-evaluation-export">
        ${download('comparison.csv','text/csv','Download comparison data (CSV)')}
        ${download('comparison.svg','image/svg+xml','Download comparison figure (SVG)')}
        <small role="status"></small></div>`;
    return `${Planner.evaluationProtocol({...protocol,benchmark:windows.length?{evaluation:windows}:undefined})}
      ${cleanEvaluationTable(variant.trafficAccounting)}
      ${protocol.detector_dropout&&!variant.dropoutComparison?.length?
        '<p class="job-warning">Matched dropout results are unavailable for this variant.</p>':dropoutEvaluationTable(variant.dropoutComparison)}
      ${exports}`;
  }
  async function downloadComparison(job,button){
    const status=button.parentElement.querySelector('[role="status"]');
    const buttons=button.parentElement.querySelectorAll('button');
    const restore=document.activeElement===button;
    for(const item of buttons)item.disabled=true;
    status.textContent='Checking verified comparison evidence…';
    try{
      const variant=Number(button.dataset.exportVariant), mediaType=button.dataset.mime;
      const {files,attemptId,definitionId}=await request('/study/artifacts',{jobId:job.id,variant});
      if(attemptId!==job.attemptId||definitionId!==job.definitionId)
        throw Error('The job definition or attempt changed. Refresh Execution and inspect again.');
      const file=files.find(item=>item.mediaType.split(';')[0]===mediaType);
      const name=mediaType==='text/csv'?'comparison.csv':'comparison.svg';
      if(file?.name!==name||typeof file.text!=='string'||!file.text.trim())
        throw Error(name+' is missing or empty in the verified report.');
      if(!button.isConnected)return;
      const url=URL.createObjectURL(new Blob([file.text],{type:mediaType}));
      const link=document.createElement('a');
      link.href=url;link.download=name;link.click();
      setTimeout(()=>URL.revokeObjectURL(url),0);
      status.textContent='Comparison download prepared.';
    }catch(error){status.textContent='Download unavailable. '+error.message+' Check the report files and reopen the snapshot.'}
    finally{
      for(const item of buttons)item.disabled=false;
      if(restore&&button.isConnected&&document.activeElement===document.body)button.focus({preventScroll:true});
    }
  }
  function renderStudy(body,job,{plan,results,error}){
    const variants=plan?.definition.variants;
    const workload=plan?.workload;
    const recordings=variants?.map(v=>v.config.training.recording)??[];
    const enabled=recordings.filter(Boolean);
    const uncapped=enabled.filter(r=>r.byte_limit==null);
    const cap=!enabled.length?'Off':uncapped.length===recordings.length?'Enabled, no explicit cap':
      uncapped.length||enabled.length!==recordings.length?'Mixed · see each variant':
      workload.recordingBytes==null?'See each variant':showCount(workload.recordingBytes)+' B total';
    const {training,validation,evaluation}=variants?.[0].config??{};
    const json=data=>'<pre tabindex="0">'+esc(JSON.stringify(data,null,2))+'</pre>';
    body.innerHTML=`<div class="job-row"><b>Job ${esc(short(job.id))} · Attempt ${esc(job.attempt)}</b>${badge(results?.state||job.state)}</div>
      ${plan?`${plan.question?`<p>${esc(plan.question)}</p>`:''}
      <div class="job-fields">${field('Target',plan.target)}${field('Variants',variants.length)}
        ${field('Learner runs',workload.learners)}${field('Metrics',plan.metrics.length)}</div>
      <small>Study ID · approved plan</small><code class="job-path">${esc(plan.studyId)}</code>
      <details><summary>Variants, ordered seeds and workload</summary>
        ${variants.map(({config},i)=>`<p><b>V${i+1} · ${esc(config.algorithm.name)}</b> · ${esc(config.environment.kind)} · ${esc(config.training.episodes)} episodes</p>
          <p>Recording · ${!recordings[i]?'Off':recordings[i].byte_limit==null?'Enabled, no explicit cap':
            esc(showCount(recordings[i].byte_limit))+' B per learner'}</p>
          <small>${i?'Changed from V1 · '+esc(plan.changes[i-1].fields.join(', ')||'None'):'Baseline'}</small>`).join('')}
        <div class="job-fields">${field('Learners',training.policy_seeds.join(', '))}
          ${field('Training traffic',training.traffic_seeds.join(', '))}
          ${field('Validation traffic',validation.traffic_seeds.join(', '))}
          ${field('Held-out traffic',evaluation.traffic_seeds.join(', '))}</div>
        <div class="job-fields">${field('Workers',workload.workers)}${field('Total episodes',workload.episodes)}
          ${field('Simulated seconds',workload.seconds)}${field('Recording limit',cap)}</div>
        <small>${esc(workload.assumptions)}</small>
        ${plan.warnings.map(w=>`<p class="job-warning">V${esc(w.variant)} · ${esc(w.message)}</p>`).join('')}
        <p>Job · ${esc(job.id)}<br>Attempt · ${esc(job.attemptId)}</p>
        ${variants.map((v,i)=>{
          const controls=Planner.reviewedControls(plan,i);
          return controls?`<details><summary>${esc(v.label)} · Scientific settings</summary>${controls}</details>`:'';
        }).join('')}
        <details><summary>Full approved plan · JSON</summary>${json(plan)}</details>
      </details>`:`<p>Job · ${esc(job.id)}<br>Attempt · ${esc(job.attemptId)}</p>
        <small>Reviewed Workbench definition</small><code class="job-path">${esc(job.definitionId)}</code>`}
      ${error?'<p class="job-warning">'+esc(error)+'</p>':''}
      <h3>Held-out results</h3>
      <section class="study-results"><p>Results and comparison downloads unavailable. Check the report files and reopen this snapshot after reporting.</p></section>`;
    if(!results)return;
    const section=body.querySelector('.study-results');
    const expected=variants?.length??job.total;
    const complete=results.complete===true&&results.variants.length===expected&&results.variants.every(v=>v.verified===true);
    const comparable=new Set(results.variants.filter(v=>
      v.verified===true&&v.checkpointValidation?.status!=='invalid').map(v=>v.variant));
    const finished=job.state==='completed'&&results.variants.length===expected&&results.variants.every(v=>v.verified===true);
    const validationLimited=results.variants.some(v=>v.checkpointValidation?.status==='invalid');
    const pairs=finished&&(complete||validationLimited)?
      results.comparisons.filter(p=>comparable.has(p.left)&&comparable.has(p.right)):[];
    const metrics=plan?.metrics??Object.keys(results.units??{});
    section.innerHTML=`<div class="job-row">
        ${metrics.length?`<select aria-label="Held-out metric">${metrics.map(m=>`<option value="${esc(m)}">${esc(m)}</option>`).join('')}</select>`:''}
        <span class="job-badge">${complete?'Verified':'Partial or limited'}</span></div>
      <div class="study-values" aria-live="polite"></div>
      ${results.variants.some(v=>!v.verified)?'<p class="job-warning">Excluded variants have no verified comparison downloads. Check their report files and reopen this snapshot.</p>':''}
      <ul>${(results.limitations??[]).map(text=>'<li>'+esc(text)+'</li>').join('')}</ul>
      ${results.variants.filter(v=>v.verified).map(v=>`<details><summary>V${esc(v.variant)} · Evidence and learner means</summary>
        <p>Attempt · ${esc(v.attemptId)}</p>
        <p>${esc(validationEvidence(v))}</p>
        ${Array.isArray(v.training)?'<p>Training exposure by learner</p><ul>'+v.training.map(t=>
          '<li>Seed '+esc(t.policySeed)+' · '+esc(showCount(t.episodes))+' episodes · '+esc(showCount(t.decisions))+
          ' decisions · '+esc(t.checkpoint)+'</li>').join('')+'</ul>':''}
        ${serviceEvidence(v.trafficAccounting)}
        ${evaluationEvidence(v)}
        ${v.citations.map(c=>`<code class="job-path">${esc(c.path)}<br><small>SHA-256 · ${esc(c.sha256)}</small></code>`).join('')}
        ${json({policySeeds:v.policySeeds,metrics:v.metrics})}</details>`).join('')}`;
    for(const button of section.querySelectorAll('[data-export-variant]'))
      button.onclick=()=>downloadComparison(job,button);
    const select=section.querySelector('select');
    function display(){
      const key=select.value;
      const value=n=>Number.isFinite(n)?Number(n.toPrecision(6)):'—';
      const cells=m=>`<td>${value(m.mean)}</td><td>${value(m.min)} to ${value(m.max)}</td>`;
      section.querySelector('.study-values').innerHTML=`<table>
        <caption>Unit · ${esc(results.units[key])} &nbsp; Coverage · learners × held-out draws</caption>
        <thead><tr><th>Variant</th><th>Coverage</th><th>Mean</th><th>Range</th></tr></thead>
        <tbody>${results.variants.map(v=>`<tr><th scope="row">V${esc(v.variant)}</th>${v.verified?
          `<td>${esc(v.coverage.verified)} / ${esc(v.coverage.expected)}</td>${cells(v.metrics[key])}`:
          `<td colspan="3">Excluded · ${esc(v.exclusion)}</td>`}</tr>`).join('')}</tbody>
        ${pairs.length?`<tbody><tr><th colspan="4">Paired differences · right minus left</th></tr>
          ${pairs.map(p=>`<tr><th scope="row" colspan="2">V${esc(p.right)} − V${esc(p.left)}</th>${cells(p.differences[key])}</tr>`).join('')}</tbody>`:''}
        </table>`;
    }
    if(select){select.onchange=display;display()}
  }
  function learnerProgress(job,quiet){
    const bar=(count,target,kind,seed)=>Number.isSafeInteger(count)&&count>=0&&Number.isSafeInteger(target)&&target>0?
      '<progress aria-label="'+kind+' episodes for seed '+esc(seed)+'" value="'+Math.min(count,target)+'" max="'+target+'"></progress>':'';

    const info=job.progressInfo;
    if(!info||info.attemptId!==job.attemptId||info.variant!==job.variant||
       info.stage!==job.stage||!Array.isArray(info.learners)||!info.learners.length){
      if(job.state==='queued')return '<p>The approved attempt is queued. Learner observations appear after training starts.</p>';
      return '<p>'+esc(job.progress||'No learner progress is available for this variant.')+'</p>'+quiet;
    }
    const active=['train','resume'].includes(job.stage)&&['running','cancelling'].includes(job.state);
    return quiet+'<p class="job-key">Bars show completed episodes against the requested target. Recovery uses the saved checkpoint. A partial episode may replay.</p>'+
      '<table class="job-learning"><thead><tr><th scope="col">Learner</th><th scope="col">Recent activity</th>'+
      '<th scope="col">Last saved checkpoint</th></tr></thead><tbody>'+
      info.learners.map(row=>{
        const live=active&&row.liveStatus==='observed'?row.live:null;
        const saved=row.committed;
        const rate=live?.attemptDecisionsPerSecond;
        const activity=live
          ? '<strong>'+showCount(live.completedEpisodes)+' complete</strong>'+
            bar(live.completedEpisodes,row.requestedEpisodes,'Observed',row.policySeed)+
            (live.currentEpisode!=null?'Episode '+showCount(live.currentEpisode)+' · '+showCount(live.currentEpisodeDecisions)+' decisions<br>':'')+
            '<small>'+showCount(live.decisions)+' total decisions'+
            (Number.isFinite(rate)?' · '+showMeasure(rate)+'/s':'')+'<br>'+esc(stamp(live.updatedAt))+'</small>'
          : active?'No recent observation':job.state==='queued'?'Queued':'Inactive';
        return '<tr><th scope="row">Seed '+esc(row.policySeed)+'<br><small>Target '+showCount(row.requestedEpisodes)+
          ' episodes</small></th><td><b class="job-column">Recent activity</b>'+activity+'</td><td><b class="job-column">Last saved checkpoint</b>'+(saved?
            '<strong>'+showCount(saved.episodes)+' complete</strong>'+bar(saved.episodes,row.requestedEpisodes,'Saved',row.policySeed)+
            showCount(saved.decisions)+' decisions'+
            (saved.partialEpisodeDecisions?'<br><small>'+showCount(saved.partialEpisodeDecisions)+' in partial episode</small>':'')+
            (saved.learnerResumeCount?'<br><small>Resumed '+showCount(saved.learnerResumeCount)+' times · '+showCount(saved.discardedDecisionsOnResume)+' discarded decisions</small>':''):
            'Unavailable')+'</td></tr>';
      }).join('')+'</tbody></table>';
  }
  function failureDetail(job,stderr){
    if(job.state!=='failed')return null;
    const cap=job.recordingLimit;
    if(cap&&Number.isSafeInteger(cap.policySeed)&&Number.isSafeInteger(cap.totalCapBytes)&&
       Number.isSafeInteger(cap.requiredBytes)&&cap.totalCapBytes>0&&cap.requiredBytes>cap.totalCapBytes){
      const next=job.studyId?'Use study copy-without-cap to draft a linked study.':'Create a separate draft with a feasible allowance.';
      return {blocked:true,text:'Recording blocked for learner '+cap.policySeed+' · '+
        showCount(cap.requiredBytes)+' B required at failure, '+showCount(cap.totalCapBytes)+' B approved. '+
        next+' Review and approve the new configuration before launch.'};
    }
    if(typeof stderr!=='string')return null;
    const sections=stderr.split(/^\[[^\]\r\n]+\] Attempt (\d+) \/ variant (\d+) \/ ([^\r\n]+)\r?$/m);
    if(sections.length<5)return null;
    const [attempt,variant,stage,tail]=sections.slice(-4);
    if(Number(attempt)!==job.attempt||Number(variant)!==job.variant||stage!==job.stage)return null;
    if(tail.includes('Dataset byte limit reached before writing the episode')){
      return {blocked:true,text:'This attempt reached its explicit recording cap. A saved checkpoint, where available, remains on disk. An unchanged recovery can hit the same cap. Review a new copy of the saved study with a feasible recording allowance. Keep the original job and evidence.'};
    }
    const error=tail.split(/\r?\n/).reverse().find(line=>/^junctionrl: error: /.test(line));
    if(error)return {blocked:false,text:error.replace(/^junctionrl: error: /,'').slice(0,300)};
    return null;
  }
  function show(requested){
    let selected=requested;
    const view=document.querySelector('#view');
    document.querySelector('#toolbar').innerHTML=`<div class="wb-head"><div><h1>Execution</h1>
      <p>Local jobs continue when you close this tab. Keep the server running.</p></div>
      <div class="wb-tools"><button id="jobsRefresh">Refresh</button></div></div>`;
    window.Batch?.historyButton(document.querySelector('#toolbar .wb-tools'));
    view.innerHTML=`<section class="job-workspace">
      <div class="job-connection" role="status"></div>
      <div class="job-layout"><section class="box job-sidebar"><h2>Local jobs</h2><p id="jobCounts" class="sub"></p>
        <label class="job-search">Find a job<input type="search" id="jobSearch" placeholder="ID, state or question"></label>
        <small id="jobMatches" role="status"></small>
        <div id="jobList" role="group" aria-label="Recorded local jobs">Reading jobs…</div></section>
      <div class="job-detail" hidden>
        <section class="box">
          <div class="job-row"><h2 id="jobTitle" tabindex="-1"></h2><div id="jobStatus" role="status"></div></div>
          <p id="jobIdentity"></p>
          <div class="job-fields" id="jobMetrics"></div>
          <ol id="jobSteps" aria-label="Stages for this variant"></ol>
          <div class="job-row"><p id="jobMessage"></p><small id="jobChecked"></small></div>

          <div id="jobHelp" class="job-warning" hidden>
            <p id="jobFailure"></p>
            <div class="job-actions"><button id="jobErrors">View error log</button>
              <button id="jobDrafts">Open Studies</button>
              <button id="jobSettings">Local resource settings</button></div>
          </div>
          <div role="alert" class="job-error" id="jobResultError"></div>
          <div class="job-actions"><button hidden id="jobResults" class="primary">Open results</button>
            <button hidden id="jobStudy">Inspect study</button>
            <button hidden id="jobInvestigation">View investigation</button>
            <button hidden id="jobRecover" class="primary">Recover</button>
            <button hidden id="jobCancel">Cancel job</button></div>
          <section class="job-progress"><h3>Learner progress</h3><div class="job-table-scroll" id="jobLearners" tabindex="0" aria-label="Learner progress"></div></section>
          <details><summary>Job IDs, timestamps and exit code</summary><dl id="jobMeta"></dl></details>
        </section>
        <section class="box job-logbox">
          <div class="job-row"><h2>Process logs</h2><div class="job-actions">
            <button data-stream="stdout" aria-pressed="true">Output</button>
            <button data-stream="stderr" aria-pressed="false">Errors</button><button id="jobPause" aria-pressed="false">Pause log</button></div></div>
          <small>Logs can span attempts. Match the attempt and variant in the log header. Scroll to the end to follow updates.</small>
          <pre id="jobLog" tabindex="0" aria-label="Recent job log"></pre>
        </section>
      </div>
      <section class="box" id="jobEmpty" hidden><h2>No local jobs yet</h2>
        <p>Open a study, review the variants and choose Run locally.</p>
        <button id="jobStudies">Saved studies →</button></section>
      </div></section>`;
    const node=view.firstElementChild,el=s=>node.querySelector(s);
    let paused=false,watch;
    let timer,sequence=0,stream='stdout',logs={},job,activeId=null,failedAttempt=null,fresh=false;
    const active=()=>node.isConnected;
    const notice=message=>{
      if(el('.job-connection').textContent!==message)el('.job-connection').textContent=message;
    };
    function invalidate(message){
      watch=null;
      fresh=false;
      notice(message);
      for(const b of node.querySelectorAll('#jobCancel,#jobRecover,#jobResults,#jobStudy,#jobInvestigation'))b.disabled=true;
    }
    el('#jobStudies').onclick=el('#jobDrafts').onclick=()=>Workbench.studies();
    el('#jobSettings').onclick=()=>Workbench.settings();
    el('#jobErrors').onclick=()=>{
      el('[data-stream="stderr"]').click();
      el('#jobLog').focus();
    };
    function pauseLog(value){
      paused=value;
      el('#jobPause').setAttribute('aria-pressed',String(value));
      el('#jobPause').textContent=value?'Resume log':'Pause log';
    }
    el('#jobPause').onclick=()=>{pauseLog(!paused);drawLog()};
    function drawLog(){
      if(paused)return;
      const pre=el('#jobLog'),atEnd=pre.scrollHeight-pre.scrollTop-pre.clientHeight<15;
      const text=logs[stream]||'No '+(stream==='stderr'?'error':'standard')+' output yet.';
      if(pre.textContent!==text)pre.textContent=text;
      if(atEnd)pre.scrollTop=pre.scrollHeight;
      for(const b of node.querySelectorAll('[data-stream]'))b.setAttribute('aria-pressed',b.dataset.stream===stream);
    }
    for(const b of node.querySelectorAll('[data-stream]'))b.onclick=()=>{stream=b.dataset.stream;pauseLog(false);drawLog();el('#jobLog').scrollTop=el('#jobLog').scrollHeight};
    function filter(){
      const query=el('#jobSearch').value.trim().toLowerCase();
      const buttons=el('#jobList').children;
      let count=0;
      for(const b of buttons){
        b.hidden=!b.dataset.search.includes(query);
        if(!b.hidden)count++;
      }
      const message=query?count+(count===1?' matching job':' matching jobs')+' · selection unchanged':'';
      if(el('#jobMatches').textContent!==message)el('#jobMatches').textContent=message;
    }
    el('#jobSearch').oninput=filter;
    function list(rows){
      const host=el('#jobList');
      if(!rows.length){host.textContent='No saved jobs';filter();return}
      const focused=host.contains(document.activeElement)?document.activeElement:null;
      // Keep focused buttons in place when a poll updates their state.
      const buttons=new Map(Array.from(host.children,b=>[b.dataset.jobId,b]));
      if(!buttons.size)host.replaceChildren();
      rows.forEach((j,i)=>{
        const b=buttons.get(j.id)||document.createElement('button');
        buttons.delete(j.id);
        b.dataset.jobId=j.id;
        b.dataset.search=[j.id,j.definitionId,j.attemptId,j.studyId,j.state,j.investigation?.question].join(' ').toLowerCase();
        b.setAttribute('aria-pressed',String(j.id===selected));
        replaceMarkup(b,`<span class="job-row"><b>${esc(short(j.id))}</b>${badge(j.state)}</span>
          ${j.investigation?.question?'<span class="job-question">'+esc(j.investigation.question)+'</span>':''}
          <small>${esc(title[j.stage]||label(j.stage))} · Variant ${esc(j.variant)} / ${esc(j.total)}</small>
          <small>${j.studyId?'External study · ':''}${esc(stamp(j.createdAt))}</small>`);
        b.onclick=()=>{
          if(selected!==j.id){
            invalidate('Loading selected job…');
            el('.job-detail').hidden=true;
            selected=requested=j.id;
            rememberJob(selected);
          }
          refresh();
        };
        if(host.children[i]!==b)host.insertBefore(b,host.children[i]||null);
      });
      for(const b of buttons.values())b.remove();
      filter();
      if(focused&&document.activeElement!==focused)
        (focused.isConnected&&!focused.hidden?focused:el('#jobSearch')).focus({preventScroll:true});
    }
    function rememberJob(id){
      if(!id)return;
      const url=new URL(location.href);
      if(url.searchParams.get('monitor')===id)return;
      url.searchParams.set('monitor',id);
      history.replaceState(history.state,'',url);
    }
    function replaceMarkup(node,html){
      if(node.innerHTML!==html)node.innerHTML=html;
    }
    function observation(j){
      if(j.state!=='running'||!['train','resume'].includes(j.stage)){watch=null;return ''}
      const info=j.progressInfo;
      const rows=Array.isArray(info?.learners)&&info.attemptId===j.attemptId&&info.variant===j.variant&&info.stage===j.stage?info.learners??[]:[];
      const key=[j.id,j.attemptId,j.variant,j.stage].join('/');
      const now=performance.now();
      if(watch?.key!==key)watch={key,since:now,counts:new Map()};
      let observed=false;
      for(const row of rows){
        if(row.liveStatus!=='observed'||!row.live)continue;
        observed=true;
        if(watch.counts.get(row.policySeed)!==row.live.decisions){
          watch.counts.set(row.policySeed,row.live.decisions);
          watch.since=now;
        }
      }
      if(now-watch.since>=30000)return '<p class="job-warning">Possible stall · No new learner decisions observed for 30 seconds or more. Check the output and error logs. Startup and saving can also take time.</p>';
      return observed?'':'<p class="job-key">Waiting for activity. Only observations from the last 10 seconds appear here.</p>';
    }
    function draw(j){
      job=j;
      const state=j.state;
      el('#jobTitle').textContent='Job '+short(j.id);
      el('#jobIdentity').textContent=[j.investigation?.question,j.studyId?'Study '+short(j.studyId):'',j.definitionId?'Definition '+short(j.definitionId):''].filter(Boolean).join(' · ');
      if(el('#jobStatus').textContent!==label(state))el('#jobStatus').innerHTML=badge(state);
      replaceMarkup(el('#jobMetrics'),field('Variant',j.variant+' / '+j.total)+field('Current stage',title[j.stage]||label(j.stage))+
        field('Attempt',j.attempt??'—')+field('Worker limit',j.workers??1));
      replaceMarkup(el('#jobLearners'),learnerProgress(j,observation(j)));
      const steps=j.investigation?[...stages,'analysis']:stages;
      const pos=steps.indexOf(j.stage==='resume'?'train':j.stage);
      replaceMarkup(el('#jobSteps'),steps.map((key,i)=>{
        const done=state==='completed'||pos>i;
        const atStage=pos===i;
        const marker=atStage&&['failed','interrupted','cancelled'].includes(state)?'halted':atStage?'now':'';
        return '<li '+(atStage&&!done?'aria-current="step" ':'')+'class="'+(done?'done':marker)+'">'+(done?'✓ ':i+1+' · ')+title[key]+
          (atStage&&marker==='halted'?' · '+label(state):'')+'</li>';
      }).join(''));
      const retry=['failed','cancelled','interrupted'].includes(state);
      const failure=failureDetail(j,failedAttempt===j.attemptId?logs.stderr:null);
      const hint=j.studyId&&retry&&!failure?.blocked?'Use study recover in the CLI or Python with the approved study ID and current attempt.':'';
      const explanations={
        train:'Learners are practising on training traffic.',resume:'Training continues from saved work.',
        'validate-checkpoints':'Comparing saved models on validation traffic.',
        evaluate:'Testing controllers on held-out traffic.',report:'Writing the results report.',
        analysis:'Preparing the investigation report.'
      };
      const message=state==='running'&&j.message==='Running '+j.stage+'.'?explanations[j.stage]||j.message:j.message;
      el('#jobMessage').textContent=[message,hint].filter(Boolean).join(' · ');
      el('#jobCancel').hidden=!['queued','running'].includes(state);
      for(const b of node.querySelectorAll('#jobCancel,#jobResults,#jobStudy,#jobInvestigation'))b.disabled=!fresh;
      el('#jobStudy').hidden=!(j.studyId||j.reviewedEvaluation===true);
      el('#jobRecover').hidden=!!j.studyId||!retry;
      el('#jobHelp').hidden=!retry&&state!=='unreadable';
      const disk=/no space left|disk (?:full|space)|free space|storage limit/i.test([failure?.text,j.message].join(' '));
      const next=failure?.blocked?'Recovery is blocked for this attempt.':
        state==='unreadable'?'Check the job files before relying on this history.':
        disk?'Free space on the output and temporary drives. Check local resource settings before recovery.':
        state==='cancelled'?'Saved files remain available. Recovery may repeat work since the last checkpoint.':
        /checkpoint/i.test(failure?.text||j.message)&&state==='failed'?'Check the saved model and its metadata before recovery. Keep the original files. If the checkpoint is invalid, review a separate draft in Studies.':
        state==='failed'&&j.stage==='report'?'The report is incomplete. Check the error log before retrying the reporting stage. Existing results may cover only part of this job.':
        'Check the error log and local resources before recovery. To change settings, review a separate draft in Studies.';
      el('#jobFailure').textContent=[failure?.text,next].filter(Boolean).join(' ');
      el('#jobRecover').disabled=!fresh||Boolean(failure?.blocked)||(state==='failed'&&failedAttempt!==j.attemptId);
      el('#jobResults').hidden=!j.results?.length;
      el('#jobResults').textContent=state==='completed'?'Open results':'Open partial results';
      el('#jobInvestigation').hidden=!window.Research||!j.investigation;
      el('#jobInvestigation').textContent=state==='completed'?'View investigation report':'View investigation';
      const metadata=[['Job ID',j.id],['Attempt ID',j.attemptId],['Definition',j.definitionId],['Created',stamp(j.createdAt)],['Stage updated',stamp(j.updatedAt)],
        ...(j.queuedAt?[['Queued at',stamp(j.queuedAt)]]:[]),
        ...(j.studyId?[['Study ID',j.studyId],['Attempt history',j.attempts?.join(', ')]]:[]),
        ...(j.investigation?[
          ['Question',j.investigation.question],
          ['Attempt history',j.attempts?.join(', ')],
          ...(j.missingVariants?.length?[['Unfinished variants',j.missingVariants.join(', ')]]:[])
        ]:[]),
        ['Exit code',j.exitCode],['Available results',j.results?.join(', ')]].map(([key,value])=>'<dt>'+key+'</dt><dd>'+esc(value??'—')+'</dd>').join('');
      replaceMarkup(el('#jobMeta'),metadata);
      el('.job-detail').hidden=false;
    }
    async function refresh(){
      clearTimeout(timer);
      if(!active())return;
      const ticket=++sequence;
      let busy=true;
      try{
        const rows=await request('/jobs');
        if(ticket!==sequence||!active())return;
        busy=rows.some(r=>running(r.state));
        const queued=rows.filter(r=>r.state==='queued').length;
        const activeJobs=rows.filter(r=>['running','cancelling'].includes(r.state)).length;
        el('#jobCounts').textContent=queued+' queued · '+activeJobs+' active · '+(rows.length-queued-activeJobs)+' inactive';
        if(!rows.some(j=>j.id===selected)){
          if(requested||selected){
            list(rows);
            el('.job-detail').hidden=true;
            invalidate('The linked job is unavailable. Check the workspace or select another job.');
            return;
          }
          selected=rows[0]?.id;
        }
        rememberJob(selected);
        list(rows);
        el('#jobEmpty').hidden=!!selected;
        if(selected!==activeId){
          el('.job-detail').hidden=true;job=null;logs={};stream='stdout';activeId=selected;failedAttempt=null;
          pauseLog(false);watch=null;
          el('#jobLog').textContent='';
          el('#jobChecked').textContent='';
          el('#jobResultError').textContent='';
        }
        if(!selected){notice('');return}
        const id=encodeURIComponent(selected);
        const status=await request('/jobs/'+id);
        if(ticket!==sequence||!active())return;
        if(status.id!==selected)throw Error('The returned job differs from the selection.');
        if(!job||job.attemptId!==status.attemptId||job.state!==status.state){
          if(!job||job.attemptId!==status.attemptId||status.state==='failed'){
            pauseLog(false);
            logs={};
            el('#jobLog').textContent='';
          }
          fresh=false;
          draw(status);
        }
        const tail=await request('/logs/'+id);
        if(ticket!==sequence||!active())return;
        logs=tail;
        if(status.state==='failed'&&failedAttempt!==status.attemptId){
          stream='stderr';
          failedAttempt=status.attemptId;
        }
        fresh=true;
        draw(status);notice('');
        el('#jobChecked').textContent='Checked '+new Date().toLocaleTimeString();
        drawLog();
      }catch(e){
        if(ticket===sequence&&active()){
          el('#jobChecked').textContent='Updates paused · last known data';
          invalidate('Refresh unavailable. Displayed data may be stale. Check the local server and choose Refresh. '+e.message);
          if(!el('#jobList').children.length)el('#jobList').textContent='Job list unavailable.';
        }
      }finally{
        if(ticket===sequence&&active())timer=setTimeout(refresh,busy?2000:10000);
      }
    }
    function confirmAction(key){
      const j=job,stop=key==='cancel';
      if(!j||j.id!==selected||el(stop?'#jobCancel':'#jobRecover').disabled||document.getElementById('jobAction'))return;
      const {id:jobId,attemptId}=j;
      const matches=row=>row?.id===jobId&&row.attemptId===attemptId&&row.definitionId===j.definitionId&&
        row.variant===j.variant&&row.stage===j.stage&&row.workers===j.workers&&
        (stop?['queued','running'].includes(row.state):row.state===j.state&&!row.studyId);
      const current=()=>active()&&fresh&&selected===jobId&&matches(job);
      if(!attemptId){notice('Attempt ID unavailable. Refresh the job before continuing.');return}
      const actionText=stop ?
        (j.state==='queued'?'Cancel the approved queued attempt. If it starts before cancellation, uncommitted progress may be lost.':
          'Request a stop. Progress since the last durable checkpoint may be lost. Existing files stay on disk.') :
        'Queue another local attempt with the reviewed configuration and worker limit. Training can replay work since the last durable checkpoint. A failed later stage is retried directly.';
      const {accept,dialog}=modal('jobAction',stop?'Cancel this job?':'Recover this job?',
        `<p>Job ${esc(short(j.id))} · Variant ${esc(j.variant)} · ${esc(title[j.stage]||label(j.stage))}</p>
         <p>Attempt ${esc(j.attempt)} <code>${esc(attemptId)}</code></p>
         <p>Definition <code>${esc(j.definitionId||'Unavailable')}</code> · Worker limit ${esc(j.workers??1)}</p>
         <p class="job-warning">${actionText}</p>`,
        stop?'Confirm cancellation':'Start recovery',async()=>{
          try{
            if(!current())
              throw Error('The job or attempt has changed.');
            const latest=await request('/jobs/'+encodeURIComponent(jobId));
            if(!current()||!matches(latest))
              throw Error('The job or attempt has changed.');
            if(!stop&&latest.state==='failed'){
              if(failureDetail(latest,null)?.blocked)throw Error('The current attempt is blocked by its recording cap.');
              const latestLogs=await request('/logs/'+encodeURIComponent(jobId));
              if(failureDetail(latest,latestLogs.stderr)?.blocked)throw Error('An unchanged recovery would reuse the exhausted recording cap.');
            }
            if(!current())throw Error('The job selection has changed.');
            invalidate('Checking the outcome of this request…');
            clearTimeout(timer);
            ++sequence;
            await request('/'+key,{jobId,attemptId});
          }catch(error){
            throw Error(error.message+' Return to the monitor and check the current attempt before trying again.');
          }finally{
            if(active())refresh();
          }
        });
      accept.classList.toggle('job-danger',stop);
      dialog.addEventListener('close',()=>{
        if(active()&&document.activeElement===document.body)el('#jobTitle').focus();
      });
      accept.disabled=false;
    }
    el('#jobStudy').onclick=async()=>{
      if(!fresh||!(job?.studyId||job?.reviewedEvaluation===true)||job.id!==selected||document.getElementById('studyDetails'))return;
      const j=job;
      const {dialog,body,error}=modal('studyDetails','Study snapshot','<p role="status">Checking local evidence…</p>');
      try{
        const data=await request('/study/inspect',{jobId:j.id});
        if(!dialog.open)return;
        const planMatches=j.studyId?data.plan?.studyId===j.studyId&&data.plan?.definition?.definitionId===j.definitionId:
          data.plan===null;
        const resultsMatch=!data.results||((data.results.studyId??null)===(j.studyId??null)&&
          data.results.jobId===j.id&&data.results.attemptId===j.attemptId&&
          (!Object.hasOwn(data.results,'definitionId')||data.results.definitionId===j.definitionId));
        if(!active()||!fresh||selected!==j.id||job?.attemptId!==j.attemptId||!planMatches||!resultsMatch)
          throw Error('The job, definition or attempt differs. Refresh Execution and inspect again.');
        renderStudy(body,j,data);
      }catch(e){body.textContent='Study snapshot unavailable.';error(e.message)}
    };
    el('#jobInvestigation').onclick=()=>{
      if(fresh&&job?.id===selected&&job.investigation)Research.forJob(selected);
    };
    el('#jobCancel').onclick=()=>confirmAction('cancel');
    el('#jobRecover').onclick=()=>confirmAction('recover');
    let opening=false;
    el('#jobResults').onclick=async()=>{
      if(opening||!fresh||!job?.results?.length||job.id!==selected)return;
      const {id:jobId,attemptId,definitionId}=job;
      opening=true;
      el('#jobResultError').textContent='';
      try{
        const latest=await request('/jobs/'+encodeURIComponent(jobId));
        if(!active()||selected!==jobId)return;
        if(!fresh||latest.id!==jobId||latest.attemptId!==attemptId||job?.attemptId!==attemptId||
           latest.definitionId!==definitionId||!latest.results?.length)
          throw Error('The job or available results changed.');
        // Workbench.start loads the scoped library with one /results request.
        location.assign('/?job='+encodeURIComponent(jobId)+'#library');
      }catch(error){
        if(active()&&selected===jobId){
          el('#jobResultError').textContent='Cannot open results. '+error.message+' Refresh and check the attempt.';
          invalidate('Check the selected job before continuing.');
        }
      }finally{opening=false}
    };
    document.querySelector('#jobsRefresh').onclick=refresh;
    refresh();
  }
  return {prepare,show};
})();
