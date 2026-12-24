'use strict';
// Local monitor. The server owns execution and persists all state beyond this page.
window.Jobs=(()=>{
  let selected=null;
  const stages=['train','validate-checkpoints','evaluate','report'];
  const title={train:'Training',resume:'Resuming', 'validate-checkpoints':'Checkpoints',evaluate:'Evaluation',report:'Report',analysis:'Investigation report'};
  const running=s=>['queued','running','cancelling'].includes(s);
  const label=s=>s?String(s).slice(0,1).toUpperCase()+String(s).slice(1):'Unknown';
  const short=id=>String(id||'').slice(0,12);
  const stamp=v=>Number.isFinite(Date.parse(v))?new Date(v).toLocaleString():'—';
  const badge=s=>'<span class="job-badge" data-state="'+esc(s)+'">'+esc(label(s))+'</span>';
  const field=(key,v)=>'<div><small>'+esc(key)+'</small><b>'+esc(v)+'</b></div>';
  async function request(path,data){
    const response=await fetch(path,data===undefined?{cache:'no-store'}:{
      method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)
    });
    const body=await response.json();
    if(!response.ok||(body.error&&!(path==='/study/inspect'&&body.plan)))throw Error(body.error||'Request failed.');
    return body;
  }
  function modal(id,heading,body,cta,submit){
    const d=document.createElement('dialog');
    d.id=id;d.className='job-modal';d.setAttribute('aria-labelledby','jobHeading');
    d.innerHTML=`<header><small>${submit?'LOCAL EXECUTION':'EXTERNAL STUDY · READ ONLY'}</small><h2 id="jobHeading">${esc(heading)}</h2></header>
      <div class="job-body">${body}</div>
      <footer><div role="alert" class="job-error"></div><div class="job-actions">
      <button id="dismissRun" autofocus>Back</button>
      ${submit?`<button class="primary" id="${id==='jobConfirm'?'confirmRun':'confirmJobAction'}" disabled>${esc(cta)}</button>`:''}</div></footer>`;
    document.body.append(d);
    const cancel=d.querySelector('#dismissRun'),accept=d.querySelector('.primary');
    const disconnect=()=>d.close();
    const error=message=>{d.querySelector('.job-error').textContent=message};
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
        cancel.disabled=false;d.oncancel=null;
      }
    };
    d.showModal();
    return {dialog:d,body:d.querySelector('.job-body'),accept,error};
  }
  async function prepare(doc,result,name,valid){
    if(document.getElementById('jobConfirm'))return;
    let plan;
    const {dialog,body,accept,error}=modal('jobConfirm','Run this study locally?',
      '<p role="status">Checking the local environment and preparing YAML…</p>','Confirm and run',async()=>{
        if(!valid())throw Error('The draft changed. Return to review and check it again.');
        let job;
        try{job=await request('/submit',{jobId:plan.jobId,definition:doc})}
        catch(e){throw Error(e.message+' Check Jobs before submitting again.')}
        selected=job.id||plan.jobId;
        if(dialog.open)Workbench.jobs();
      });
    try{
      plan=await request('/prepare',{definition:doc});
      if(!dialog.open)return;
      if(!valid()||plan.definitionId!==doc.definitionId||!Array.isArray(plan.yaml)||plan.yaml.length!==doc.variants.length)
        throw Error('The prepared settings differ from this review. Reopen the draft.');
      const s=result.summary;
      body.innerHTML=`<div class="job-row"><b>${esc(name)}</b><span class="job-badge">CPU · serial</span></div>
        <div class="job-fields">${field('Variants',plan.yaml.length)}${field('Learner runs',Planner.num(s.runs))}
        ${field('Episodes',Planner.num(s.episodes))}${field('Training time',Planner.num(s.seconds)+' sim s')}</div>
        <p>Each variant trains, checks saved policies, evaluates held-out traffic and writes a report. Closing this tab leaves the job running. Check disk space before starting.</p>
        <small>New output directory</small><code class="job-path">${esc(plan.output)}</code>
        <small>Definition · ${esc(short(doc.definitionId))} · JunctionRL ${esc(doc.packageVersion)}</small>
        ${result.warnings.map(w=>'<p class="job-warning">'+esc(w.message)+'</p>').join('')}
        <h3>Validated configurations</h3>
        ${plan.yaml.map((yaml,i)=>'<details><summary>'+esc(doc.variants[i].label)+' · YAML</summary><pre tabindex="0">'+esc(yaml)+'</pre></details>').join('')}`;
      if(plan.ready===true&&plan.jobId)accept.disabled=false;
      else error(plan.reason||'Local execution is unavailable.');
    }catch(e){body.textContent='Unable to prepare this study.';error(e.message)}
  }
  function renderStudy(body,job,{plan,results,error}){
    const variants=plan.definition.variants;
    const workload=plan.workload;
    const {training,validation,evaluation}=variants[0].config;
    const json=data=>'<pre tabindex="0">'+esc(JSON.stringify(data,null,2))+'</pre>';
    body.innerHTML=`<div class="job-row"><b>Job ${esc(short(job.id))} · Attempt ${esc(job.attempt)}</b>${badge(results?.state||job.state)}</div>
      ${plan.question?`<p>${esc(plan.question)}</p>`:''}
      <div class="job-fields">${field('Target',plan.target)}${field('Variants',variants.length)}
        ${field('Learner runs',workload.learners)}${field('Metrics',plan.metrics.length)}</div>
      <small>Study ID · approved plan</small><code class="job-path">${esc(plan.studyId)}</code>
      <details><summary>Variants, ordered seeds and workload</summary>
        ${variants.map(({config},i)=>`<p><b>V${i+1} · ${esc(config.algorithm.name)}</b> · ${esc(config.environment.kind)} · ${esc(config.training.episodes)} episodes</p>
          <small>${i?'Changed from V1 · '+esc(plan.changes[i-1].fields.join(', ')||'None'):'Baseline'}</small>`).join('')}
        <div class="job-fields">${field('Learners',training.policy_seeds.join(', '))}
          ${field('Training traffic',training.traffic_seeds.join(', '))}
          ${field('Validation traffic',validation.traffic_seeds.join(', '))}
          ${field('Held-out traffic',evaluation.traffic_seeds.join(', '))}</div>
        <div class="job-fields">${field('Workers',workload.workers)}${field('Total episodes',workload.episodes)}
          ${field('Simulated seconds',workload.seconds)}${field('Recording cap (bytes)',workload.recordingBytes)}</div>
        <small>${esc(workload.assumptions)}</small>
        ${plan.warnings.map(w=>`<p class="job-warning">V${esc(w.variant)} · ${esc(w.message)}</p>`).join('')}
        <p>Job · ${esc(job.id)}<br>Attempt · ${esc(job.attemptId)}</p>
        <details><summary>Full approved plan · JSON</summary>${json(plan)}</details>
      </details>
      ${error?'<p class="job-warning">'+esc(error)+'</p>':''}
      <h3>Held-out results</h3>
      <section class="study-results"><p>Results unavailable. Reopen this snapshot after the job reports.</p></section>`;
    if(!results)return;
    const section=body.querySelector('.study-results');
    const complete=results.complete===true&&results.variants.length===variants.length&&results.variants.every(v=>v.verified===true);
    const pairs=complete?results.comparisons:[];
    section.innerHTML=`<div class="job-row">
        <select aria-label="Held-out metric">${plan.metrics.map(m=>`<option value="${esc(m)}">${esc(m)}</option>`).join('')}</select>
        <span class="job-badge">${complete?'Verified':'Incomplete'}</span></div>
      <div class="study-values" aria-live="polite"></div>
      <ul>${results.limitations.map(text=>'<li>'+esc(text)+'</li>').join('')}</ul>
      ${results.variants.filter(v=>v.verified).map(v=>`<details><summary>V${esc(v.variant)} · Evidence and learner means</summary>
        <p>Attempt · ${esc(v.attemptId)}</p>
        ${v.citations.map(c=>`<code class="job-path">${esc(c.path)}<br><small>SHA-256 · ${esc(c.sha256)}</small></code>`).join('')}
        ${json({policySeeds:v.policySeeds,metrics:v.metrics})}</details>`).join('')}`;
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
    select.onchange=display;
    display();
  }
  function show(requested){
    if(requested)selected=requested;
    const view=document.querySelector('#view');
    document.querySelector('#toolbar').innerHTML=`<div class="wb-head"><div><h1>Local jobs</h1>
      <p>Runs continue when this tab closes. Reopen a job here to check its status.</p></div>
      <div class="wb-tools"><button id="jobsRefresh">Refresh</button></div></div>`;
    window.Batch?.historyButton(document.querySelector('#toolbar .wb-tools'));
    view.innerHTML=`<section class="job-workspace">
      <div class="job-connection" role="status"></div>
      <div class="job-layout"><section class="box job-sidebar"><h2>Job history</h2>
        <div id="jobList" aria-label="Recorded local jobs">Reading jobs…</div></section>
      <div class="job-detail" hidden>
        <section class="box">
          <div class="job-row"><h2 id="jobTitle"></h2><div id="jobStatus" role="status"></div></div>
          <div class="job-fields" id="jobMetrics"></div>
          <ol id="jobSteps"></ol>
          <p id="jobMessage"></p>
          <div role="alert" class="job-error" id="jobResultError"></div>
          <div class="job-actions"><button hidden id="jobResults" class="primary">Open results</button>
            <button hidden id="jobStudy">Inspect study</button>
            <button hidden id="jobInvestigation">View investigation</button>
            <button hidden id="jobRecover" class="primary">Recover</button>
            <button hidden id="jobCancel">Cancel job</button></div>
          <details><summary>Execution details</summary><dl id="jobMeta"></dl></details>
        </section>
        <section class="box job-logbox">
          <div class="job-row"><h2>Process logs</h2><div class="job-actions">
            <button data-stream="stdout" aria-pressed="true">Output</button>
            <button data-stream="stderr" aria-pressed="false">Errors</button></div></div>
          <small>Latest output · Follow by scrolling to the end</small>
          <pre id="jobLog" tabindex="0" aria-label="Recent job log"></pre>
        </section>
      </div>
      <section class="box" id="jobEmpty" hidden><h2>No local jobs yet</h2>
        <p>Open a study, review the variants and choose Run locally.</p>
        <button id="jobStudies">Saved studies →</button></section>
      </div></section>`;
    const node=view.firstElementChild,el=s=>node.querySelector(s);
    let timer,sequence=0,stream='stdout',logs={},job,known='',activeId=null;
    const active=()=>node.isConnected;
    const notice=message=>{el('.job-connection').textContent=message};
    el('#jobStudies').onclick=()=>document.querySelector('[data-nav="studies"]')?.click();
    function drawLog(){
      const pre=el('#jobLog'),atEnd=pre.scrollHeight-pre.scrollTop-pre.clientHeight<15;
      const text=logs[stream]||'No '+(stream==='stderr'?'error':'standard')+' output yet.';
      if(pre.textContent!==text)pre.textContent=text;
      if(atEnd)pre.scrollTop=pre.scrollHeight;
      for(const b of node.querySelectorAll('[data-stream]'))b.setAttribute('aria-pressed',b.dataset.stream===stream);
    }
    for(const b of node.querySelectorAll('[data-stream]'))b.onclick=()=>{stream=b.dataset.stream;drawLog();el('#jobLog').scrollTop=el('#jobLog').scrollHeight};
    function list(rows){
      const rendered=rows.map(j=>`<button data-job-id="${esc(j.id)}" aria-pressed="${j.id===selected}">
        <span class="job-row"><b>${esc(short(j.id))}</b>${badge(j.state)}</span>
        <small>${esc(title[j.stage]||label(j.stage))} · Variant ${esc(j.variant)} / ${esc(j.total)}</small>
        <small>${j.studyId?'External study · ':''}${esc(stamp(j.createdAt))}</small></button>`).join('')||'<p class="sub">No saved jobs</p>';
      if(rendered===known)return;
      const focused=document.activeElement?.dataset.jobId;
      known=rendered;el('#jobList').innerHTML=rendered;
      for(const b of node.querySelectorAll('[data-job-id]')){
        if(b.dataset.jobId===focused)b.focus({preventScroll:true});
        b.onclick=()=>{
          selected=b.dataset.jobId;
          if(requested){
            requested=selected;
            const url=new URL(location.href);
            url.searchParams.set('monitor',requested);
            history.replaceState(null,'',url);
          }
          refresh();
        };
      }
    }
    function draw(j){
      job=j;
      const state=j.state;
      el('#jobTitle').textContent='Job '+short(j.id);
      if(el('#jobStatus').textContent!==label(state))el('#jobStatus').innerHTML=badge(state);
      el('#jobMetrics').innerHTML=field('Variant',j.variant+' / '+j.total)+field('Current stage',title[j.stage]||label(j.stage))+
        field('Attempt',j.attempt)+field('Updated',stamp(j.updatedAt));
      const steps=j.investigation?[...stages,'analysis']:stages;
      const pos=steps.indexOf(j.stage==='resume'?'train':j.stage);
      el('#jobSteps').innerHTML=steps.map((key,i)=>{
        const done=state==='completed'||pos>i;
        return '<li class="'+(done?'done':pos===i?'now':'')+'">'+(done?'✓ ':i+1+' · ')+title[key]+'</li>';
      }).join('');
      const retry=['failed','cancelled','interrupted'].includes(state);
      const hint=j.studyId&&retry?'Use study recover in the CLI or Python with the approved study ID and current attempt.':'';
      el('#jobMessage').textContent=[j.progress,j.message,hint].filter(Boolean).join(' · ');
      el('#jobCancel').hidden=!['queued','running'].includes(state);
      el('#jobStudy').hidden=!j.studyId;
      el('#jobRecover').hidden=!!j.studyId||!retry;
      el('#jobResults').hidden=!j.results?.length;
      el('#jobInvestigation').hidden=!window.Research||!j.investigation;
      el('#jobInvestigation').textContent=state==='completed'?'View investigation report':'View investigation';
      el('#jobMeta').innerHTML=[['Job ID',j.id],['Attempt ID',j.attemptId],['Definition',j.definitionId],['Created',stamp(j.createdAt)],
        ...(j.studyId?[['Study ID',j.studyId],['Attempt history',j.attempts?.join(', ')]]:[]),
        ...(j.investigation?[
          ['Question',j.investigation.question],
          ['Attempt history',j.attempts?.join(', ')],
          ...(j.missingVariants?.length?[['Unfinished variants',j.missingVariants.join(', ')]]:[])
        ]:[]),
        ['Exit code',j.exitCode],['Available results',j.results?.join(', ')]].map(([key,value])=>'<dt>'+key+'</dt><dd>'+esc(value??'—')+'</dd>').join('');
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
        if(!rows.some(j=>j.id===selected)){
          if(requested){
            list(rows);
            el('.job-detail').hidden=true;
            notice('The linked job is unavailable. Check the workspace or select another job.');
            return;
          }
          selected=rows[0]?.id;
        }
        list(rows);
        el('#jobEmpty').hidden=!!selected;
        if(selected!==activeId){
          el('.job-detail').hidden=true;job=null;logs={};stream='stdout';activeId=selected;
          el('#jobLog').textContent='';
          el('#jobResultError').textContent='';
        }
        if(!selected){notice('');return}
        const id=encodeURIComponent(selected);
        const status=await request('/jobs/'+id);
        if(ticket!==sequence||!active())return;
        draw(status);notice('');
        const tail=await request('/logs/'+id);
        if(ticket!==sequence||!active())return;
        logs=tail;drawLog();
      }catch(e){
        if(ticket===sequence&&active())notice('Refresh unavailable. Displayed data may be stale. '+e.message);
      }finally{
        if(ticket===sequence&&active())timer=setTimeout(refresh,busy?2000:10000);
      }
    }
    function confirmAction(key){
      const j=job,stop=key==='cancel';
      if(!j||j.id!==selected||document.getElementById('jobAction'))return;
      const {id:jobId,attemptId}=j;
      if(!attemptId){notice('Attempt ID unavailable. Refresh the job before continuing.');return}
      const {accept}=modal('jobAction',stop?'Cancel this job?':'Recover this job?',
        `<p>Job ${esc(short(j.id))} · Variant ${esc(j.variant)} · ${esc(title[j.stage]||label(j.stage))}</p>
         <p>Attempt ${esc(j.attempt)} <code>${esc(attemptId)}</code></p>
         <p>${stop?'This stops the local process. Progress since the last saved checkpoint may be lost. Existing files stay on disk.':'This starts another local CPU attempt using the saved configuration. Training uses the available checkpoint. A failed later stage is retried directly.'}</p>`,
        stop?'Confirm cancellation':'Start recovery',async()=>{
          try{
            if(!active()||jobId!==selected||attemptId!==job?.attemptId||
               (stop?!['queued','running'].includes(job?.state):j.state!==job?.state))
              throw Error('The job or attempt has changed.');
            await request('/'+key,{jobId,attemptId});
          }catch(error){
            throw Error(error.message+' Return to the monitor and check the current attempt before trying again.');
          }finally{
            if(active())refresh();
          }
        });
      accept.classList.toggle('job-danger',stop);
      accept.disabled=false;
    }
    el('#jobStudy').onclick=async()=>{
      if(!job?.studyId||job.id!==selected||document.getElementById('studyDetails'))return;
      const j=job;
      const {dialog,body,error}=modal('studyDetails','Study snapshot','<p role="status">Checking local evidence…</p>');
      try{
        const data=await request('/study/inspect',{jobId:j.id});
        if(!dialog.open)return;
        if(!active()||selected!==j.id||job?.attemptId!==j.attemptId||
           data.plan?.studyId!==j.studyId||data.plan?.definition?.definitionId!==j.definitionId||
           (data.results&&(data.results.studyId!==j.studyId||data.results.jobId!==j.id||data.results.attemptId!==j.attemptId)))
          throw Error('The job, definition or attempt differs. Refresh Local jobs and inspect again.');
        renderStudy(body,j,data);
      }catch(e){body.textContent='Study snapshot unavailable.';error(e.message)}
    };
    el('#jobInvestigation').onclick=()=>{
      if(job?.id===selected&&job.investigation)Research.forJob(selected);
    };
    el('#jobCancel').onclick=()=>confirmAction('cancel');
    el('#jobRecover').onclick=()=>confirmAction('recover');
    el('#jobResults').onclick=async e=>{
      if(!job||job.id!==selected)return;
      const {id:jobId,attemptId}=job;
      const b=e.currentTarget;b.disabled=true;
      const current=()=>active()&&selected===jobId&&job?.attemptId===attemptId;
      el('#jobResultError').textContent='';
      try{
        const result=await request('/results',{jobId});
        if(!current())return;
        if(!Array.isArray(result.indices)||!result.indices.length||result.indices.some(i=>!Number.isSafeInteger(i)||i<0))
          throw Error('No readable learner rows returned. Check the result directories.');
        history.replaceState(null,'','/?job='+encodeURIComponent(jobId)+'#library');
        location.reload();
      }catch(error){
        if(current())el('#jobResultError').textContent='Cannot open results. '+error.message;
      }finally{b.disabled=false}
    };
    document.querySelector('#jobsRefresh').onclick=refresh;
    refresh();
  }
  return {prepare,show};
})();
