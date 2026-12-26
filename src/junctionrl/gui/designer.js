'use strict';
window.Designer=(()=>{
  const pages=['Scenario','Controller','Study','Proposal'];
  const sessions=new Map();
  const clone=structuredClone;
  const presetNames={demo:'Demonstration',research:'Research example',tempe_i744:'Tempe i744 · public benchmark'};
  let session,run,active=false,review=false,epoch=0,timer,validationRequest;
  const current=()=>session.entries.find(e=>e.draft.id===session.id);
  const key=s=>'junctionrl:studio:1:'+s.source;
  function sourceConfig(){
    const config=clone(run.config);
    config.algorithm.inputs??='raw';
    return config;
  }
  const post=async(url,data,{optional=false,signal}={})=>{
    const r=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data),signal});
    if(optional&&r.status===404)return null;
    const body=await r.json();
    if(!r.ok)throw Error(body.error||'Local request failed.');
    return body;
  };
  function newDraft(name){
    return {schema:1,id:crypto.randomUUID(),source:run.source,name,revision:1,config:sourceConfig(),
      workers:1,comparison:{path:'environment.decision_s',values:[]}};
  }
  function remember(s=session){
    try{
      const entries=[];
      for(const e of s.entries.filter(e=>e.dirty)){
        // Transient text like "11, " must never discard a valid recovery point.
        try{
          Study.checkDraft(e.draft);
          if(e.checked?.fingerprint===fingerprint(e.draft)&&!e.checked.result.errors.length)
            e.recovery={draft:clone(e.draft),origin:e.origin};
        }catch{}
        const snapshot=e.recovery||e.undo;
        if(!snapshot)continue;
        entries.push({draft:snapshot.draft,origin:snapshot.origin,dirty:true,preset:e.preset,
          partial:e.draft.revision!==snapshot.draft.revision,token:e.token,savedAt:e.savedAt,recording:e.recording});
      }
      sessionStorage.setItem(key(s),JSON.stringify({id:s.id,page:s.page,entries}));
    }catch{s.notice='Browser recovery unavailable. Save your draft locally.'}
  }
  function attach(sourceRun){
    run=sourceRun;
    if(!run.config.environment)return;
    if(sessions.has(run.source)){
      session=sessions.get(run.source);
      return;
    }
    const s={source:run.source,entries:[],page:0,id:null,notice:'',caps:null};
    session=s;
    sessions.set(run.source,s);
    const starter=newDraft('Study 1');
    let recovery=null;
    try{recovery=JSON.parse(sessionStorage.getItem(key(s)))}catch{}
    s.ready=Promise.all([fetch('/capabilities').then(r=>r.json()),draftLibrary(run.source),
      fetch('/presets').then(r=>r.ok?r.json():{}).catch(()=>({}))])
      .then(([caps,library,presets])=>{
        s.caps=caps; s.presets=presets;
        loadEntries(s,[...(recovery?.entries||[]),...library.items],library.skipped);
        if(!s.entries.length)s.entries.push({draft:starter,dirty:true,recovery:{draft:clone(starter)}});
        s.id=s.entries.find(e=>e.draft.id===recovery?.id)?.draft.id||s.entries[0].draft.id;
        s.page=pages[recovery?.page]?recovery.page:0;
      }).catch(()=>{s.error='Could not read the designer catalogue or draft library. Reload the local studio.'});
  }
  async function draftLibrary(source){
    const response=await fetch('/drafts/'+encodeURIComponent(source));
    if(!response.ok)throw Error('Could not read the local drafts.');
    return response.json();
  }
  function loadEntries(owner,items,bad=0){
    for(const item of items){
      try{
        const d=Study.checkDraft(item.draft);
        if(d.source!==owner.source||owner.entries.some(entry=>entry.draft.id===d.id))continue;
        if(item.partial)owner.notice='Recovered the last complete settings. An unfinished field was skipped.';
        owner.entries.push({draft:d,dirty:!!item.dirty,origin:item.origin,token:item.token,savedAt:item.savedAt,recording:item.recording,preset:item.preset,
          recovery:{draft:clone(d),origin:item.origin}});
      }catch{bad++}
    }
    if(bad)owner.notice=bad+' unreadable local drafts were skipped. Check the workspace for the original draft.';
  }
  function add(d,origin=null){
    session.entries.unshift({draft:d,dirty:true,origin,recovery:{draft:clone(d),origin}});
    session.id=d.id;
    session.page=0;
    remember();
  }
  async function fork(){
    const s=session,n=++epoch;
    await s.ready;
    if(s!==session||n!==epoch)return;
    if(s.error){go(2);return}
    const e=current();
    if(e.draft.revision>1||e.savedAt||session.entries.length>1||e.draft.name!=='Study 1')
      add(newDraft('Study '+(session.entries.length+1)));
    session.page=0;
    goToDraft(2,'#draftName');
    $('#draftName')?.select();
  }
  function leave(){
    active=false;epoch++;clearTimeout(timer);
    validationRequest?.abort();
  }
  async function render(container,k){
    const n=++epoch;
    const owner=session;
    active=true;review=k===3;
    const live=()=>n===epoch&&active&&owner===session;
    const [segment,requested,...extra]=location.hash.slice(1).split('/');
    const suffix=segment===(review?'review':'designer')?requested:undefined;
    const direct=segment===(review?'review':'designer')&&requested!==undefined;
    if(!owner.caps){
      container.innerHTML='<p role="status">Opening local drafts…</p>';
      await owner.ready;
    }
    if(!live())return;
    if(owner.error){openProblem(container,'Draft library unavailable',owner.error);return}
    if(direct){
      if(!extra.length&&review&&suffix==='import'&&window.Portable){
        openImport(container,owner,live);
        return;
      }
      if(!extra.length&&!review&&['new-demo','new-research'].includes(suffix)){
        const preset=suffix.slice(4);
        if(!createPreset(preset)){
          openProblem(container,'Preset unavailable','Open Studies and choose another starting point.');
          return;
        }
        draw();
        $('#designer-title').focus();
        return;
      }
      if(extra.length||!/^[0-9a-f-]{36}$/.test(suffix)){
        openProblem(container,'Draft unavailable','Use the original study link or find the draft in Studies.');
        return;
      }
      if(!owner.entries.some(entry=>entry.draft.id===suffix)){
        try{
          const library=await draftLibrary(owner.source);
          if(!live())return;
          loadEntries(owner,library.items,library.skipped);
        }catch(err){
          if(live())openProblem(container,'Draft library unavailable',err.message+' Retry by reloading this link.');
          return;
        }
      }
      if(!owner.entries.some(entry=>entry.draft.id===suffix)){
        openProblem(container,'Draft unavailable','Check that you opened the original workspace and source run, then find the draft in Studies.');
        return;
      }
      owner.id=suffix;
    }
    draw();
  }
  function openProblem(container,title,message){
    container.innerHTML=`<section class="box d-route"><h2 id="designer-title" tabindex="-1">${esc(title)}</h2>
      <p>${esc(message)}</p><a class="action" href="#studies">Open Studies</a></section>`;
    $('#designer-title').focus();
  }
  function openImport(container,owner,live){
    container.innerHTML=`<section class="box d-route" aria-labelledby="designer-title">
      <h2 id="designer-title" tabindex="-1">Import a study definition</h2>
      <p>Choose a JunctionRL definition JSON file exported with package ${esc(owner.caps.version)}. Review its check result before opening a separate editable draft.</p>
      ${Planner.definitionImport()}
      </section>`;
    $('#designer-title').focus();
    bindDefinitionImport({source:owner.source,version:owner.caps.version,local:Promise.resolve(null),live});
  }
  function notify(message){
    if($('#d-message'))$('#d-message').textContent=message;
  }
  function savedLabel(){
    const e=current();
    const saved=e.savedAt?'Saved '+new Date(e.savedAt).toLocaleString(undefined,{month:'short',day:'numeric',hour:'2-digit',minute:'2-digit'}):'';
    $('#d-saved').textContent=[e.dirty?'Unsaved':'',saved,'Rev '+e.draft.revision,'Package '+session.caps.version].filter(Boolean).join(' · ');
    $('#undoDraft').disabled=!e.undo;
    $('#saveDraft').disabled=!!e.saving||!e.dirty;
  }
  function draw(){
    const e=current(),d=e.draft;
    remember();
    history.replaceState(history.state,'','#'+(review?'review':'designer')+'/'+d.id);
    const preset=e.preset&&session.presets[e.preset];
    $('#view').innerHTML=`<div id="studio">
    <h1 class="d-title-heading" id="designer-title" tabindex="-1">${review?'Review & jobs':'Experiment Designer'}</h1>
    ${preset&&!review?`<details class="d-preset-note" ${matchMedia('(min-width: 761px)').matches?'open':''}><summary>${esc(presetNames[e.preset]??e.preset)} · original preset</summary>
      <p>${esc(preset.description)} Check Study budget for current totals after edits.</p>
      <ul>${(preset.assumptions||[]).map(assumption=>'<li>'+esc(assumption)+'</li>').join('')}</ul></details>`:''}
    <div class="d-toolbar">
      <div class="d-title">
        <div><label for="library">Open local draft</label>
          <select id="library">${session.entries.map((ent,i)=>`<option value="${i}" ${ent===e?'selected':''}>${esc(ent.draft.name)}${ent.dirty?' (unsaved)':''}</option>`).join('')}</select></div>
        <div><label for="draftName">Draft name</label><input id="draftName" data-field="name" aria-describedby="d-saved" maxlength="100" value="${esc(d.name)}"><small id="d-saved"></small></div>
      </div>
      <div class="d-actions">
        <button id="undoDraft">Undo</button><button id="duplicate">Duplicate</button>
        <button id="saveDraft" class="primary">Save draft</button>
        ${Object.keys(session.presets||{}).length?'<button id="openPresets">New from preset…</button>':''}
        <details class="d-tools"><summary>More ▾</summary><div>
          <button id="importDraft">Import draft</button><button id="exportDraft">Export draft</button><button id="resetDraft">Reset to source</button>
        </div></details>
      </div>
    </div>
    <p id="d-message" role="status"></p>
    <section id="d-validation" class="d-validation" aria-labelledby="d-validation-title" tabindex="-1" hidden>
      <h3 id="d-validation-title">Settings to resolve</h3><ul></ul></section>
    <button id="miniBudget">Study budget ↓</button>
    <div class="d-layout"><div class="d-main">
      ${review?'':`<nav class="d-pages" aria-label="Designer sections">${pages.map((t,i)=>`<button data-page="${i}" ${i===session.page?'aria-current="step"':''}>${i===3?'Proposal (optional)':`<span aria-hidden="true">${i+1}</span>${t}`}</button>`).join('')}</nav>`}
      <div id="d-panel" role="region" aria-label="${review?'Study review':pages[session.page]+' settings'}" tabindex="-1"></div></div>
      <aside id="d-aside" class="box" aria-label="Study budget" tabindex="-1"></aside>
    </div></div>`;
    const sectionTabs=document.querySelector('.d-pages');
    if(sectionTabs)document.querySelector('.d-layout').before(sectionTabs);
    bindPreset();
    if(session.notice){notify(session.notice);session.notice=''}
    savedLabel();
    $('#library').onchange=ev=>{
      session.id=session.entries[+ev.target.value].draft.id;
      remember();draw();
      $('#library').focus({preventScroll:true});
    };
    $('#draftName').oninput=ev=>{
      mutate(()=>d.name=ev.target.value,'name');
      $('#library').selectedOptions[0].textContent=d.name+' (unsaved)';
    };
    $('#saveDraft').onclick=save;
    $('#duplicate').onclick=()=>{
      const next={...clone(d),id:crypto.randomUUID(),revision:1,name:d.name.slice(0,94)+' copy'};
      add(next);goToDraft(2,'#draftName');
    };
    $('#undoDraft').onclick=()=>{
      const revision=d.revision+1;
      Object.assign(e,e.undo,{dirty:true,undo:null});
      e.draft.revision=revision;
      remember();draw();
      ($('#undoDraft').disabled?$('#draftName'):$('#undoDraft')).focus({preventScroll:true});
    };
    $('#resetDraft').onclick=()=>{
      if(!window.confirm('Replace this draft with the source settings? Undo is available.'))return;
      mutate(()=>{Object.assign(d,{config:sourceConfig(),comparison:{path:'environment.decision_s',values:[]},workers:1});e.origin=null},'reset');
      draw();notify('Restored source settings. Undo is available.');
      $('#undoDraft').focus({preventScroll:true});
    };
    $('#exportDraft').onclick=async()=>{
      $('.d-tools').open=false;
      $('.d-tools summary').focus({preventScroll:true});
      const snapshot=clone(d),result=await validate(snapshot);
      if(!active||current()!==e||snapshot.revision!==d.revision)return;
      try{
        if(result.errors.length){showIssues(result,{focus:true});return}
        download('draft',snapshot);
        notify('Draft exported.');
      }catch(err){notify(err.message)}
    };
    $('#importDraft').onclick=()=>{
      $('.d-tools').open=false;
      $('.d-tools summary').focus({preventScroll:true});
      pickFile(async data=>{
        const imported=Study.checkDraft(data);
        if(imported.source!==run.source)throw Error('This draft belongs to a different source run or checkpoint.');
        const result=await validate(imported);
        if(!active||e!==current())return;
        if(result.errors.length)throw Error('Cannot import draft. '+result.errors[0].message);
        const copy={...imported,id:crypto.randomUUID()};
        add(copy);goToDraft(2,'#draftName');notify('Imported as an independent draft.');
      });
    };
    document.querySelectorAll('[data-page]').forEach(b=>b.onclick=()=>page(+b.dataset.page,true));
    const update=changes=>{
      mutate(()=>{
        for(const [path,value] of Object.entries(changes)){
          const parts=path.split('.'),field=parts.pop();
          const root=['workers','comparison'].includes(path.split('.')[0])?d:d.config;
          const parent=parts.reduce((o,k)=>o[k],root);
          if(value===undefined)delete parent[field];else parent[field]=clone(value);
        }
      },Object.keys(changes).join('|'));
    };
    const api={draft:d,config:d.config,run,caps:session.caps,update,requestReview,change:(k,v)=>update({[k]:v}),
      getRecording:()=>e.recording,
      keepRecording:settings=>{e.recording=clone(settings);remember()},
      restoreEvaluation:field=>e.evaluationSettings?.get(d.config.environment.scenario)?.get(field),
      keepEvaluation:(field,settings)=>{
        e.evaluationSettings??=new Map();
        const name=d.config.environment.scenario;
        if(!e.evaluationSettings.has(name))e.evaluationSettings.set(name,new Map());
        e.evaluationSettings.get(name).set(field,clone(settings));
      }};
    if(d.config.training.recording)e.recording=clone(d.config.training.recording);
    const panel=$('#d-panel');
    if(!review)[renderScenario,renderController,Planner.fields,proposalPage][session.page](panel,api);
    if(!review&&session.page===1&&d.config.algorithm.device&&d.config.algorithm.device!=='cpu'){
      const note=document.createElement('div');
      note.className='box d-block';
      note.innerHTML='<h2>Local execution requires CPU</h2><p>Current device: '+esc(d.config.algorithm.device)+'. Changing device updates the study definition.</p><button id="useCPU" data-field="algorithm.device">Use CPU in this draft</button>';
      panel.prepend(note);
      note.querySelector('button').onclick=()=>{
        update({'algorithm.device':'cpu'});draw();
        control('algorithm.name')?.focus();
      };
    }
    if(e.lastCheck?.stamp===fingerprint(d))showIssues(e.lastCheck.result);
    schedule(0);
  }
  function goToDraft(k,target='#designer-title'){
    const base=k===3?'review':'designer';
    if(location.hash.slice(1).split('/')[0]===base)
      history.replaceState(history.state,'','#'+base+'/'+current().draft.id);
    go(k);
    $(target)?.focus();
  }
  function page(i,focus=false){
    session.page=i;remember();
    if(review)go(2);else draw();
    if(focus)$('#d-panel').focus();
  }
  function mutate(fn,field){
    const e=current(),time=Date.now();
    if(!e.undo||e.lastField!==field||time-e.lastTime>700||!e.dirty)
      e.undo={draft:clone(e.draft),origin:e.origin};
    e.lastField=field;e.lastTime=time;
    fn(); e.draft.revision++;e.dirty=true;
    $('#library').selectedOptions[0].textContent=e.draft.name+' (unsaved)';
    if(e.origin)e.origin={...e.origin,modified:true};
    remember();savedLabel();notify('');
    if($('#proposalPreview')&&field==='name')proposalPage($('#d-panel'),{draft:e.draft});
    if(field==='name'){
      const label=$('#reviewDraftLabel');
      if(label)label.textContent='Revision '+e.draft.revision+' · '+e.draft.name;
    }
    schedule(230);
  }
  async function save(){
    const owner=session,e=current(),d=clone(e.draft);
    try{
      Study.checkDraft(d);
      e.saving=true;savedLabel();
      const entry=await post('/drafts',{draft:d,token:e.token,origin:e.origin});
      e.token=entry.token;e.savedAt=entry.savedAt;
      e.dirty=e.draft.revision!==d.revision;
      remember(owner);
      if(active&&current()===e){
        $('#library').selectedOptions[0].textContent=e.draft.name+(e.dirty?' (unsaved)':'');
        notify('Saved locally. Source run unchanged.');
      }
    }catch(err){
      if(active&&current()===e){
        if(err.path)showIssues({errors:[err]},{focus:true});
        else notify(err.message);
      }
    }finally{
      e.saving=false;
      if(active&&current()===e){
        savedLabel();
        if(document.activeElement===document.body)
          ($('#saveDraft').disabled?$('#draftName'):$('#saveDraft')).focus({preventScroll:true});
      }
    }
  }
  async function validate(d,signal){
    const result={errors:[],warnings:[],variants:[],summary:null};
    try{
      Study.checkDraft(d);
      const variants=Study.variants(d);
      const rows=await post('/validate',{configs:variants.map(v=>v.config)},{signal});
      rows.forEach((r,i)=>{
        for(const key of ['errors','warnings']){
          for(const issue of r[key]){
            const path=i&&issue.path===d.comparison.path?'comparison.values':issue.path;
            if(i&&rows[0][key].some(b=>b.message===issue.message&&b.path===issue.path))continue;
            const message=(i?variants[i].label+' · ':'')+issue.message;
            if(!result[key].some(e=>e.message===message))result[key].push({message,path});
          }
        }
      });
      if(!result.errors.length){
        result.variants=variants.map((v,i)=>({...v,config:rows[i].config}));
        window.Portable?.checkSeeds(d.config,result.variants);
        for(const [i,v] of result.variants.entries()){
          if(result.variants.slice(0,i).some(prev=>Study.diff(prev.config,v.config).length===0))
            throw Object.assign(Error('Two variants resolve to the same settings. Choose another alternative.'),{path:'comparison.values'});
        }
        if(result.variants.some(v=>v.config.algorithm.device!=='cpu')){
          result.localReason='Choose CPU in Controller to prepare local execution.';
          result.localReasonPath='algorithm.device';
        }else{
          try{
            const plan=await post('/study/preview',{schemaVersion:1,target:'local',
              configs:result.variants.map(v=>v.config),metrics:['mean_queue_vehicles'],workers:d.workers},{optional:true,signal});
            if(plan){
              if(plan.workload?.workers!==d.workers||!Array.isArray(plan.exposure)||
                 plan.exposure.length!==result.variants.length||
                 result.variants.some((v,i)=>Study.diff(v.config,plan.definition?.variants?.[i]?.config).length))
                throw Error('The shared preview disagrees with the resolved configuration.');
              result.exposure=plan.exposure;
              result.observationControls=plan.observationControls;
              result.rewardControls=plan.rewardControls;
              result.referenceControls=plan.referenceControls;
              result.storage=plan.storage;
              result.effectiveWorkers=plan.workload.effectiveLearnerWorkers??1;
              const reasons=Array.isArray(plan.reasons)?plan.reasons:[];
              if(plan.locallyRunnable!==true)result.localReason=reasons.join(' ')||'Local execution is unavailable.';
              if(plan.storage?.ready===false)result.localReason=plan.storage.reason||'Local storage check failed.';
              for(const [i,variant] of plan.exposure.entries()){
                for(const warning of variant.warning_details??(variant.warnings||[]).map(message=>({message,path:'training.episodes'}))){
                  const message=(i?result.variants[i].label+' · ':'')+warning.message;
                  if(!result.warnings.some(issue=>issue.message===message))result.warnings.push({message,path:warning.path});
                }
              }
              for(const warning of plan.warnings||[]){
                if(!warning.path||!warning.message)continue;
                const index=warning.variant-1;
                const message=(index>0?result.variants[index]?.label+' · ':'')+warning.message;
                if(!result.warnings.some(issue=>issue.message===message))result.warnings.push({message,path:warning.path});
              }
            }else{
              result.warnings.push({path:'training.episodes',message:'The planned episode count is shown. The number the learner will actually run is unavailable. Check the launch review before starting.'});
            }
          }catch(error){
            result.localReason=error.message;
          }
        }
        result.summary=Study.summary(result.variants,result.exposure);
        if(result.summary.explicitRecordingBytes>100000000000)
          result.errors.push({path:'training.recording.byte_limit',message:'The recording limits across all learners add up to more than 100 GB. Lower the per-learner recording limit or remove an explicit limit.'});
      }
    }catch(err){
      let path=err.path||'draft';
      if(d.comparison.values.length&&path===d.comparison.path&&d.comparison.values.some(v=>typeof v==='string')&&['environment.decision_s','environment.duration_s','training.episodes'].includes(path))path='comparison.values';
      result.errors.push({path,message:err.message});
    }
    return result;
  }
  function bindPreset(){
    const trigger=$('#openPresets');
    if(!trigger)return;
    trigger.onclick=()=>{
      const choices=Object.entries(session.presets).filter(([,p])=>p.config?.environment?.kind==='junction');
      if(!choices.length){notify('No compatible presets are available.');return}
      const dialog=document.createElement('dialog');
      dialog.className='d-presets';
      dialog.setAttribute('aria-labelledby','d-preset-title');
      dialog.innerHTML=`<h2 tabindex="-1" id="d-preset-title">Start from a preset</h2><p>Creates a separate editable draft. Your current draft stays available.</p>
        ${choices.map(([key,p],i)=>`<section><h3>${esc(p.label??presetNames[key]??key)}</h3>
          <p>${esc(p.description)}</p>
          <ul>${(p.assumptions||[]).map(a=>'<li>'+esc(a)+'</li>').join('')}</ul>
          <button type="button" data-preset="${i}" aria-label="Create editable draft from ${esc(p.label??presetNames[key]??key)}">Create editable draft</button></section>`).join('')}
        <form method="dialog"><button>Close</button></form>`;
      dialog.addEventListener('close',()=>dialog.remove(),{once:true});
      dialog.querySelectorAll('[data-preset]').forEach(button=>button.onclick=()=>{
        const [key]=choices[Number(button.dataset.preset)];
        dialog.close();
        if(createPreset(key))goToDraft(2,'#draftName');
      });
      $('#studio').append(dialog);
      dialog.showModal();
      $('#d-preset-title').focus();
    };
  }
  function createPreset(key){
    const preset=session.presets[key];
    if(preset?.config?.environment?.kind!=='junction')return false;
    const draft=newDraft(preset.label??presetNames[key]??key);
    draft.config=clone(preset.config);
    add(draft);
    current().preset=key;
    remember();
    return true;
  }
  const fingerprint=d=>JSON.stringify([d.name,d.config,d.comparison,d.workers]);
  function section(path){
    if(/^(training|comparison|validation|evaluation|workers)/.test(path))return 2;
    if(/^(algorithm|environment\.(reward|interval_reward))/.test(path))return 1;
    return 0;
  }
  function control(path){
    const elements=[...document.querySelectorAll('#studio [data-field]')];
    return elements.find(el=>el.dataset.field===path)||
      elements.find(el=>path.startsWith(el.dataset.field+'.')&&el.dataset.field.startsWith('evaluation.'));
  }
  function route(path){
    if(review||!control(path))page(section(path));
    const field=control(path)||$('#d-panel');
    for(let parent=field.parentElement;parent;parent=parent.parentElement)
      if(parent.tagName==='DETAILS')parent.open=true;
    field.focus({preventScroll:true});
    field.scrollIntoView({block:'center'});
  }
  function showIssues(result,{focus=false}={}){
    const summary=$('#d-validation'),list=summary.querySelector('ul');
    const errorsByField=new Map();
    for(const issue of result.errors){
      const field=control(issue.path);
      if(field){
        if(!errorsByField.has(field))errorsByField.set(field,new Set());
        errorsByField.get(field).add(issue.message);
      }
    }
    for(const field of document.querySelectorAll('#studio [data-validation-error]')){
      const id=field.dataset.validationError;
      document.getElementById(id)?.remove();
      const description=(field.getAttribute('aria-describedby')||'').split(/\s+/).filter(part=>part&&part!==id);
      if(description.length)field.setAttribute('aria-describedby',description.join(' '));
      else field.removeAttribute('aria-describedby');
      field.removeAttribute('aria-invalid');
      delete field.dataset.validationError;
    }
    for(const [field,messages] of errorsByField){
      const id='d-error-'+field.dataset.field.replaceAll('.','-');
      const hint=field.getAttribute('aria-describedby');
      field.dataset.validationError=id;
      field.setAttribute('aria-describedby',hint?hint+' '+id:id);
      field.setAttribute('aria-invalid','true');
      field.insertAdjacentHTML('afterend',`<p class="d-error" id="${esc(id)}">${[...messages].map(esc).join(' ')}</p>`);
    }
    const items=result.errors.map(issue=>`<li><button type="button" data-fix="${esc(issue.path)}">${esc(issue.message)}</button></li>`).join('');
    if(list.innerHTML!==items){
      const previous=document.activeElement?.dataset.fix;
      list.innerHTML=items;
      for(const button of list.querySelectorAll('[data-fix]')){
        button.onclick=()=>route(button.dataset.fix);
        if(button.dataset.fix===previous)button.focus({preventScroll:true});
      }
    }
    summary.hidden=!result.errors.length;
    if(focus&&!summary.hidden){
      notify('');
      summary.focus();
    }
  }
  function requestReview(){
    notify('Checking settings before opening Review…');
    schedule(0,{openReview:true});
  }
  function schedule(ms,{openReview=false}={}){
    const n=++epoch;
    clearTimeout(timer);
    validationRequest?.abort();
    const controller=new AbortController();
    validationRequest=controller;
    const aside=$('#d-aside');
    if(!aside)return;
    const entry=current();
    const pendingText='Checking settings…';
    if(!aside.firstElementChild)aside.innerHTML='<div class="head"><h2>Study budget</h2></div><div class="d-state">'+pendingText+'</div>'+Planner.workload(entry.lastSummary);
    else{
      const status=aside.querySelector('.d-state');
      if(status){
        status.classList.add('d-pending');
        status.textContent='Checking settings… Previous estimate shown.';
      }
      for(const button of aside.querySelectorAll('#runLocal,#deployPlan,#batchReview,#resolved,#summary'))button.disabled=true;
    }
    if(review&&$('#exportDefinition'))$('#exportDefinition').disabled=true;
    if(review&&!$('#d-panel').firstElementChild)$('#d-panel').innerHTML='<div class="box">Checking the study…</div>';
    timer=setTimeout(async()=>{
      const d=entry.draft;
      const snapshot=clone(d),stamp=fingerprint(snapshot);
      const result=entry.checked?.fingerprint===stamp?entry.checked.result:await validate(snapshot,controller.signal);
      if(!active||epoch!==n||entry!==current()||stamp!==fingerprint(entry.draft))return;
      entry.lastCheck={stamp,result};
      const focused=document.activeElement;
      const focusId=focused?.id;
      const oldAsideScroll=aside.scrollTop;
      const panel=$('#d-panel');
      const existingReview=!!panel.querySelector('#reviewDraftLabel');
      const disclosures=new Set([...panel.querySelectorAll('details[open]')].map(el=>el.querySelector('summary')?.textContent));
      if(!result.errors.length){
        if(!result.localReason)entry.checked={fingerprint:stamp,result};
        entry.lastSummary=result.summary;
        remember();
      }
      if(openReview&&!result.errors.length){
        goToDraft(3);
        return;
      }
      if(review){
        panel.innerHTML=Planner.review(d,run,result);
        if(existingReview)
          for(const el of panel.querySelectorAll('details'))el.open=disclosures.has(el.querySelector('summary')?.textContent);
      }
      if($('#miniBudget')){
        const mini=$('#miniBudget');
        mini.textContent=result.errors.length?'Check settings ↓':Planner.num(result.summary.runs)+(result.summary.runs===1?' learner run · ':' learner runs · ')+Planner.num(result.summary.seconds)+' training s ↓';
        mini.onclick=()=>{
          const target=result.errors.length?$('#d-validation'):$('#d-aside');
          target.focus();
          target.scrollIntoView({block:'start'});
        };
      }
      if($('#matrix')){
        $('#variantCount').textContent=(d.comparison.values.length+1)+' variant'+(d.comparison.values.length?'s':'');
        $('#matrix').innerHTML=Planner.matrix(d,result.variants,result.summary,result);
      }
      if($('#d-evaluation-preview'))$('#d-evaluation-preview').innerHTML=Planner.evaluationPreview(result);
      for(const table of document.querySelectorAll('#studio .d-wide')){
        const labels=[...table.querySelectorAll('th')].map(th=>th.textContent);
        for(const row of table.tBodies[0].rows)
          Array.from(row.cells).forEach((cell,i)=>cell.dataset.label=labels[i]);
      }
      showIssues(result,{focus:openReview});
      const disabled=result.errors.length?'disabled':'';
      const origin=current().origin;
      aside.innerHTML=`<div class="head"><h2>Study budget</h2>${help('This is how much traffic the simulator will run. The time on your clock and the disk space used depend on your computer and recording settings.')}</div>
        ${Planner.status(result,{showErrors:false})}
        ${result.errors.length&&entry.lastSummary?'<p class="sub d-pad">Estimate from the last valid settings.</p>':''}
        ${Planner.workload(result.summary||entry.lastSummary)}
        ${result.localReason?`<div class="d-callout"><p>Local launch unavailable. ${esc(result.localReason)}</p>
          ${result.localReasonPath?`<button type="button" id="fixLocalReason" data-fix="${esc(result.localReasonPath)}">Review controller device</button>`:
            '<button type="button" id="recheckLocal">Recheck local readiness</button>'}</div>`:''}
        ${origin?`<div class="foot"><b>Proposal · ${esc(origin.author)}</b><p class="sub">${esc(origin.reason)}</p><small>${origin.modified?'Edited since acceptance':'Accepted into draft'}</small></div>`:''}
        <div class="d-buttons">${review?`${window.Jobs?'<button class="primary" id="runLocal" disabled>Run locally…</button>':''}${window.Deploy?'<button id="deployPlan" disabled>Export deployment plan</button>':''}<button id="resolved" ${disabled}>Export resolved plan</button><button id="summary" ${disabled}>Download review</button><button id="backDesigner">Edit draft</button>`:
        '<button class="primary" id="reviewDraft">Review & jobs →</button>'}</div>`;
      if (window.Research && /^[a-f0-9]{64}$/.test(origin?.investigationId)) {
        const link=document.createElement('button');
        link.id='draftInvestigation';
        link.textContent='View investigation';
        link.onclick=()=>Workbench.notebook('detail/'+origin.investigationId);
        aside.querySelector('.d-buttons').append(link);
      }
      aside.querySelectorAll('[data-fix]').forEach(el=>el.onclick=()=>route(el.dataset.fix));
      if($('#recheckLocal'))$('#recheckLocal').onclick=()=>schedule(0);
      if(review){
        if(window.Portable)bindPortable(d,result,n);
        $('#backDesigner').onclick=()=>goToDraft(2);
        $('#resolved').onclick=()=>exportReview(false);
        $('#summary').onclick=()=>exportReview(true);
      }else $('#reviewDraft').onclick=requestReview;
      aside.scrollTop=oldAsideScroll;
      if(!openReview&&focusId&&focused&&!focused.isConnected){
        const replacement=document.getElementById(focusId);
        (replacement||aside).focus({preventScroll:true});
      }
    },ms);
  }
  function bindPortable(d,result,renderEpoch){
    const owner=current(),caps=session.caps,source=run.source;
    const ready=()=>active&&review&&renderEpoch===epoch&&owner===current();
    const status=$('#definitionExportStatus'),save=$('#exportDefinition'),badge=$('#definitionId');
    const local=result.errors.length?Promise.resolve(null):Portable.define(d,result.variants,caps.version)
      .then(doc=>{
        if(!ready())return null;
        badge.textContent='ID '+doc.definitionId.slice(0,12);
        badge.title=doc.definitionId;
        if($('#runLocal')){
          $('#runLocal').disabled=!!result.localReason;
          $('#runLocal').onclick=()=>{if(ready())Jobs.prepare(doc,result,d.name||'Untitled study',ready,d.workers)};
        }
        if($('#deployPlan')){
          window.Batch?.reviewButton($('#deployPlan'),doc,ready);
          $('#deployPlan').disabled=false;
          $('#deployPlan').onclick=()=>{if(ready())Deploy.show(doc)};
        }
        save.disabled=false;
        save.onclick=()=>download('definition',doc);
        return doc;
      }).catch(error=>{
        if(ready()){
          badge.textContent='Export unavailable';
          status.classList.add('port-error');
          status.textContent=error.message;
        }
        return null;
      });
    bindDefinitionImport({source,version:caps.version,local,live:ready});
  }
  function bindDefinitionImport({source,version,local,live}){
    const status=$('#definitionStatus'),restore=$('#restoreDefinition');
    let sequence=0;
    function show(message,error=false){
      status.classList.toggle('port-error',error);
      status.textContent=message;
    }
    $('#checkDefinition').onclick=()=>{
      restore.hidden=true;
      restore.onclick=null;
      const request=++sequence;
      const pending=()=>live()&&request===sequence;
      show('');
      pickFile(async data=>{
        if(!pending())return;
        show('Checking the package version, configurations and all four seed lists…');
        const draft=await Portable.open(data,source,version,validate);
        const existing=await local;
        if(!pending())return;
        const delta=existing?Portable.difference(existing,data):'';
        const message=!existing?'Valid definition. All configurations and ordered seeds were checked.':
          delta?'Different study. First change in '+delta+'.':'Matched. All configurations and ordered seeds agree.';
        show(message+' Opening creates a separate draft with one worker. This run becomes its local reference.');
        restore.hidden=false;
        restore.onclick=()=>{
          if(!pending())return;
          add(draft);
          session.page=2;
          session.notice='Opened a separate draft. Review the local reference and execution preferences before saving.';
          goToDraft(2,'#draftName');
        };
      },err=>{if(pending())show(err.message,true)});
    };
  }
  async function exportReview(asText){
    const e=current(),d=clone(e.draft);
    const result=await validate(d);
    if(!active||!review||e!==current()||d.revision!==e.draft.revision)return;
    if(result.errors.length){showIssues(result,{focus:true});return}
    const metadata={draft:d,sourceRun:{learner:run.learner,startedAt:run.started_at},packageVersion:session.caps.version,origin:e.origin||null,execution:'planning-only'};
    let identityLine='';
    if(window.Portable){
      try{
        metadata.definitionId=await Portable.identity(result.variants,session.caps.version);
        identityLine='\nDefinition ID '+metadata.definitionId;
      }catch{
        identityLine='\nDefinition ID unavailable on this device.';
      }
      if(!active||!review||e!==current()||d.revision!==e.draft.revision)return;
    }
    if(asText)download('review',Planner.report(d,result,session.caps,run)+identityLine+(e.origin?'\nProposal · '+e.origin.author+' · '+e.origin.reason:''),true);
    else download('plan',{schema:1,...metadata,variants:result.variants,workload:result.summary,exposure:result.exposure,
      referenceControls:result.referenceControls,warnings:result.warnings});
  }
  function download(name,data,plain=false){
    const url=URL.createObjectURL(new Blob([plain?data:JSON.stringify(data,null,name==='draft'||name==='definition'?0:2)],{type:plain?'text/plain':'application/json'}));
    const a=document.createElement('a');
    a.href=url;a.download='junctionrl-'+name+(plain?'.txt':'.json');a.click();
    setTimeout(()=>URL.revokeObjectURL(url),5000);
  }
  function pickFile(callback,onError=err=>notify(err.message)){
    const owner=current();
    const input=document.createElement('input');
    input.type='file';input.accept='.json,application/json';
    input.onchange=async()=>{
      try{
        if(!active||owner!==current())return;
        const file=input.files[0];if(!file)return;
        if(file.size>262144)throw Error('Choose a JSON file under 256 KiB.');
        let data;
        try{data=JSON.parse((await file.text()).replace(/^\uFEFF/,''))}
        catch(error){if(error instanceof SyntaxError)throw Error('This file is not valid JSON. Export a fresh file or correct its JSON and try again.');throw error}
        await callback(data);
      }catch(err){onError(err)}
    };
    input.click();
  }
  function proposalPage(panel,api){
    const d=api.draft;
    let previewId=0;
    const alternatives=[6,9,12,3,18,27,36].filter(v=>v!==d.config.environment.decision_s&&
      !(d.comparison.path==='environment.decision_s'&&d.comparison.values.includes(v)));
    const sample={schema:1,draftId:d.id,revision:d.revision,author:'Example researcher',
      reason:'Compare decision frequency at a fixed episode duration.',changes:{'environment.decision_s':alternatives[0]}};
    panel.innerHTML=`<div class="box d-block"><div class="head"><h2>Review a proposal</h2><span class="tag">Local rehearsal</span></div>
      <p class="sub">Load a JSON proposal or try a sample for this revision. Accepting changes edits the draft only.</p>
      <div class="d-actions d-pad"><button id="sample">Try sample</button><button id="loadProposal">Import proposal</button><button id="template">Download template</button></div>
      <details class="d-pad"><summary>Proposal format · revision ${d.revision}</summary><pre>${esc(JSON.stringify(sample,null,2))}</pre></details>
      <div id="proposalPreview" aria-live="polite"></div></div>`;
    if(window.Research){
      panel.insertAdjacentHTML('afterbegin',`<div class="box d-block"><div class="head"><h2>Offline comparison helper</h2>
        <button id="openNotebook">Open Notebook →</button></div>
        <p class="sub">Save your study before choosing it in Notebook. Open a note to plan a comparison or review an existing investigation.</p></div>`);
      $('#openNotebook').onclick=()=>Workbench.notebook();
    }
    $('#template').onclick=()=>download('proposal',sample);
    $('#sample').onclick=()=>preview(sample);
    $('#loadProposal').onclick=()=>pickFile(preview);
    async function preview(p){
      const id=++previewId;
      const target=$('#proposalPreview');
      target.textContent='Checking proposed settings…';
      try{
        const next=Study.proposal(d,p);
        const [before,after]=await Promise.all([validate(d),validate(next)]);
        if(id!==previewId||!target.isConnected||next.revision!==d.revision+1)return;
        const delta=(k)=>Planner.num(before.summary?.[k])+' → '+Planner.num(after.summary?.[k]);
        target.innerHTML=`<div class="d-proposed"><h3>${esc(p.author)}</h3><p>${esc(p.reason)}</p>
          ${Planner.changes(Study.diff(d.config,next.config))}
          <p class="d-callout">Scheduled training decisions · ${delta('decisions')}<br>Simulated training seconds · ${delta('seconds')}<br>Recording caps (bytes) · ${delta('recordingBytes')}</p>
          ${Planner.status(after)}
          <div class="d-actions d-pad"><button class="primary" id="acceptProposal" ${after.errors.length?'disabled':''}>Accept into draft</button><button id="rejectProposal">Reject</button></div></div>`;
        target.querySelectorAll('[data-fix]').forEach(el=>{
          const info=document.createElement('p');
          info.className=el.className;
          el.querySelector('small')?.remove();
          info.textContent=el.textContent;
          el.replaceWith(info);
        });
        if(after.errors.length)target.querySelector('.d-bad').textContent='Correct the proposal and import it again.';
        $('#rejectProposal').onclick=()=>target.textContent='Rejected. The draft is unchanged.';
        $('#acceptProposal').onclick=()=>{
          if(d.revision!==p.revision||after.errors.length)return;
          mutate(()=>{d.config=next.config},'proposal');
          current().origin={author:p.author,reason:p.reason,revision:p.revision};
          remember();draw();notify('Accepted into draft. Review the changes or use Undo.');
        };
      }catch(err){target.textContent='Proposal refused. '+err.message}
    }
  }
  document.addEventListener('click',e=>{
    const menu=document.querySelector('.d-tools[open]');
    if(menu&&!menu.contains(e.target))menu.open=false;
  });
  document.addEventListener('keydown',e=>{
    const menu=document.querySelector('.d-tools[open]');
    if(menu&&e.key==='Escape'){menu.open=false;menu.querySelector('summary').focus()}
  });
  return {attach,fork,leave,render};
})();
