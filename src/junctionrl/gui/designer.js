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
    if(!r.ok)throw Object.assign(Error(body.error||'Local request failed.'),{status:r.status});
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
          // A valid plan is recoverable even when this machine cannot launch it.
          if(e.lastCheck?.stamp===fingerprint(e.draft)&&!e.lastCheck.result.errors.length)
            e.recovery={draft:clone(e.draft),origin:e.origin};
        }catch{}
        const snapshot=e.recovery||e.undo;
        if(!snapshot)continue;
        entries.push({draft:snapshot.draft,origin:snapshot.origin,dirty:true,preset:e.preset,pendingSave:e.pendingSave,
          partial:e.draft.revision!==snapshot.draft.revision,token:e.token,savedAt:e.savedAt,savedRevision:e.savedRevision,recording:e.recording});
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
    const response=await fetch('/drafts/'+encodeURIComponent(source),{cache:'no-store'});
    if(!response.ok)throw Error('Could not read the local drafts.');
    return response.json();
  }
  function loadEntries(owner,items,bad=0){
    for(const item of items){
      try{
        const d=Study.checkDraft(item.draft);
        if(d.source!==owner.source||owner.entries.some(entry=>entry.draft.id===d.id))continue;
        if(item.partial)owner.notice='Recovered the last complete settings. An unfinished field was skipped.';
        owner.entries.push({draft:d,dirty:!!item.dirty,origin:item.origin,token:item.token,savedAt:item.savedAt,
          pendingSave:item.pendingSave,savedRevision:item.dirty?item.savedRevision:d.revision,recording:item.recording,preset:item.preset,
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
      if(!extra.length&&!review&&['new-demo','new-research','new-tempe_i744'].includes(suffix)){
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
      const entry=owner.entries.find(e=>e.draft.id===suffix);
      // Studies and bookmarks identify a draft, not a particular saved revision.
      // Keep unsaved work attached to its original token until explicit comparison.
      if(!entry||entry.token&&!entry.pendingSave&&!entry.saving){
        container.innerHTML='<p role="status">Checking the saved revision…</p>';
        try{
          const library=await draftLibrary(owner.source);
          if(!live())return;
          const saved=library.items.find(item=>item.draft.id===suffix&&item.draft.source===owner.source);
          if(entry?.dirty){
            entry.conflict=saved?.token===entry.token?'':saved?
              'The workspace now has revision '+saved.draft.revision+' · '+saved.draft.name+'.':
              'The saved revision is unavailable. Duplicate to preserve your edits independently.';
          }else if(entry&&entry.token!==saved?.token){
            if(!saved){
              openProblem(container,'Draft unavailable','Open the original workspace and find the draft in Studies.');
              return;
            }
            Study.checkDraft(saved.draft);
            owner.entries.splice(owner.entries.indexOf(entry),1);
          }
          loadEntries(owner,library.items,library.skipped);
        }catch(err){
          if(!live())return;
          if(entry?.dirty)entry.conflict='Could not check the saved revision. Reconnect and compare again.';
          else{
            openProblem(container,'Draft library unavailable',err.message+' Retry by reloading this link.');
            return;
          }
        }
      }
      if(!owner.entries.some(entry=>entry.draft.id===suffix)){
        openProblem(container,'Draft unavailable','Open the original workspace and find the draft in Studies.');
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
      <p>Choose <b>junctionrl-definition.json</b> from Review &amp; jobs → Share or import study definition → Export definition, created with package ${esc(owner.caps.version)}. This checks the file before you open a separate editable draft. For a draft file, use Designer → More → Import draft.</p>
      ${Planner.definitionImport()}
      </section>`;
    $('#designer-title').focus();
    bindDefinitionImport({source:owner.source,version:owner.caps.version,local:Promise.resolve(null),live});
  }
  function notify(message){
    $('#draftComparison')?.remove();
    if($('#d-message'))$('#d-message').textContent=message;
  }
  const draftTitle=entry=>(entry.pendingSave&&!entry.saving?'Check save · ':entry.dirty?'Unsaved · ':'')+(entry.draft.name||'Untitled draft');
  function localReviewState(entry){
    const button=$('#runLocal');
    if(!button)return;
    button.disabled=button.dataset.available!=='true'||!!entry.saving||!!entry.pendingSave||!!entry.conflict;
    $('#runSaveStatus').textContent=entry.saving?'Wait for the draft save to finish.':
      entry.pendingSave||entry.conflict?'Compare with the saved draft above before starting local review.':'';
  }
  function savedLabel(){
    const e=current();
    const date=e.savedAt?new Date(e.savedAt).toLocaleString(undefined,{month:'short',day:'numeric',hour:'2-digit',minute:'2-digit'}):'';
    const status=e.pendingSave&&!e.saving?'Save outcome unknown':e.dirty?(e.savedAt?'Unsaved changes':'Unsaved draft'):'Saved locally';
    const saved=e.dirty&&date?(e.pendingSave&&!e.saving?'Last confirmed ':'Last saved ')+(e.savedRevision?'rev '+e.savedRevision+' · ':'')+date:date;
    const label=$('#d-saved');
    label.textContent=[status,'Rev '+e.draft.revision,saved,'Package '+session.caps.version].filter(Boolean).join(' · ');
    label.classList.toggle('d-dirty',e.dirty);
    const library=$('#library');
    library.title=draftTitle(e);
    library.selectedOptions[0].textContent=draftTitle(e);
    $('#undoDraft').disabled=!e.undo;
    $('#saveDraft').disabled=!!e.saving||!!e.pendingSave||!!e.conflict||!e.dirty;
    localReviewState(e);
    const check=$('#saveCheck');
    check.hidden=!(e.pendingSave||e.conflict)||!!e.saving;
    if(!check.hidden){
      if(e.conflict){
        $('#saveCheckTitle').textContent='Check the saved version';
        check.querySelector('p').textContent=e.conflict+' Your unsaved edits are still here. Compare before continuing.';
      }
      $('#compareDraft').onclick=()=>compareDraft(e);
      $('#saveDifference').replaceChildren();
    }
  }
  function draw(){
    const e=current(),d=e.draft;
    remember();
    history.replaceState(history.state,'','#'+(review?'review':'designer')+'/'+d.id);
    const preset=e.preset&&session.presets[e.preset];
    $('#view').innerHTML=`<div id="studio">
    <h1 class="d-title-heading" id="designer-title" tabindex="-1">${review?'Review & jobs':'Experiment Designer'}</h1>
    ${review?'<button type="button" class="wb-skip jump-review" data-skip-to=".d-buttons button:enabled">Skip to review actions</button>':''}
    ${preset&&!review?`<details class="d-preset-note"><summary>${esc(presetNames[e.preset]??e.preset)} · original preset</summary>
      <p>${esc(preset.description)} Check Study budget for current totals after edits.</p>
      <ul>${(preset.assumptions||[]).map(assumption=>'<li>'+esc(assumption)+'</li>').join('')}</ul></details>`:''}
    <div class="d-toolbar">
      <div class="d-title">
        <div><label for="library">Open local draft</label>
          <select id="library">${session.entries.map((ent,i)=>`<option value="${i}" ${ent===e?'selected':''}>${esc(draftTitle(ent))}</option>`).join('')}</select></div>
        <div><label for="draftName">Draft name</label><input id="draftName" data-field="name" aria-describedby="d-saved" maxlength="100" value="${esc(d.name)}"></div>
        <small id="d-saved"></small>
      </div>
      <div class="d-actions">
        <button id="undoDraft">Undo</button><button id="duplicate">Duplicate</button>
        <button id="saveDraft" class="primary">Save draft</button>
        ${Object.keys(session.presets||{}).length?'<button id="openPresets">New from preset…</button>':''}
        <details class="d-tools"><summary>More ▾</summary><div>
          <button id="importDraft">Import draft</button><button id="exportDraft">Export draft</button>
          <p class="sub">Draft files keep local settings. To share a definition for Home, open Review &amp; jobs.</p>
          <button id="resetDraft">${run.template?'Reset to demonstration':'Reset to source'}</button>
        </div></details>
      </div>
    </div>
    <p id="d-message" role="status"></p>
    <section class="box d-block" id="saveCheck" aria-labelledby="saveCheckTitle" hidden>
      <h2 id="saveCheckTitle">Save outcome unknown</h2>
      <p>The save was interrupted. Your edits are still here. Compare with the local workspace before saving again.</p>
      <button type="button" id="compareDraft">Compare with saved draft</button>
      <div role="status" id="saveDifference"></div>
    </section>
    <section id="d-validation" class="d-validation" aria-labelledby="d-validation-title" aria-describedby="d-error-list" tabindex="-1" hidden>
      <h3 id="d-validation-title">Settings to resolve</h3><p>Some checks run in sequence. After each correction, the remaining settings are checked again and more issues may appear.</p><ul id="d-error-list" aria-live="polite"></ul></section>
    <button id="miniBudget" disabled>Checking study budget…</button>
    <div class="d-layout"><div class="d-main">
      ${review?'':`<nav class="d-pages" aria-label="Designer sections">${pages.map((t,i)=>`<button data-page="${i}" ${i===session.page?'aria-current="step"':''}>${i===3?'Proposal (optional)':`<span aria-hidden="true">${i+1}</span>${t}`}</button>`).join('')}</nav>`}
      <div id="d-panel" role="region" aria-label="${review?'Study review':pages[session.page]+' settings'}" tabindex="-1"></div></div>
      <aside id="d-aside" class="box" aria-label="Study budget" tabindex="-1"></aside>
    </div></div>`;

    bindPreset();
    if(session.notice){notify(session.notice);session.notice=''}
    savedLabel();
    $('#library').onchange=async ev=>{
      const target=session.entries[+ev.target.value].draft.id;
      history.replaceState(history.state,'','#'+(review?'review':'designer')+'/'+target);
      await render($('#view'),review?3:2);
      if(active&&session.id===target)$('#library')?.focus({preventScroll:true});
    };
    $('#draftName').oninput=ev=>{
      mutate(()=>d.name=ev.target.value,'name');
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
      const reference=run.template?'demonstration settings':'source run settings';
      if(!window.confirm('Replace this draft with the '+reference+'? Undo is available.'))return;
      mutate(()=>{Object.assign(d,{config:sourceConfig(),comparison:{path:'environment.decision_s',values:[]},workers:1});e.origin=null},'reset');
      draw();notify('Restored '+reference+'. Undo is available.');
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
        if(data?.format==='junctionrl.workbench.definition')throw Error('This is a study definition. Use Home → Import definition to open it.');
        const imported=Study.checkDraft(data);
        if(imported.source!==run.source)throw Error('This draft belongs to a different local reference. To transfer studies between workspaces, use Review & jobs → Export definition.');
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
    if(!review){
      [renderScenario,renderController,Planner.fields,proposalPage][session.page](panel,api);
      const step=session.page;
      if(step<2){
        panel.insertAdjacentHTML('beforeend',`<div class="d-next"><span>${step===0?
          'Next, choose how the signals learn from traffic.':'Next, set traffic seeds, alternatives and recording.'}</span>
          <button type="button" class="primary">Continue to ${pages[step+1]} →</button></div>`);
        panel.querySelector('.d-next button').onclick=()=>page(step+1,true);
      }
    }
    panel.onclick=event=>{
      const edit=event.target.closest('[data-edit]');
      if(edit)route(edit.dataset.edit);
    };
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
    if(focus){
      $('#d-panel').focus({preventScroll:true});
      $('.d-pages').scrollIntoView({block:'start'});
    }
  }
  function mutate(fn,field){
    const e=current(),time=Date.now();
    if(!$('#d-validation').hidden)showIssues({errors:[]});
    if(!e.undo||e.lastField!==field||time-e.lastTime>700||!e.dirty)
      e.undo={draft:clone(e.draft),origin:e.origin};
    e.lastField=field;e.lastTime=time;
    fn(); e.draft.revision++;e.dirty=true;
    if(e.origin)e.origin={...e.origin,modified:true};
    remember();savedLabel();notify('');
    if($('#proposalPreview')&&field==='name')proposalPage($('#d-panel'),{draft:e.draft});
    if(field==='name'){
      const label=$('#reviewDraftLabel');
      if(label)label.textContent='Revision '+e.draft.revision+' · '+e.draft.name;
    }
    schedule(230);
  }
  function offerRefresh(entry,message){
    notify(message+' Refresh to open the saved version and keep your edits as an unsaved copy.');
    const button=document.createElement('button');
    button.id='refreshDraft';
    button.textContent='Refresh and keep a copy';
    $('#d-message').append(' ',button);
    button.onclick=async()=>{
      button.disabled=true;
      try{
        const library=await draftLibrary(entry.draft.source);
        if(!button.isConnected||!active||current()!==entry)return;
        const saved=library.items.find(item=>item.draft.id===entry.draft.id);
        if(!saved)throw Error('Saved draft unavailable. Duplicate your draft to preserve your edits.');
        const draft=Study.checkDraft(saved.draft);
        const copy={...clone(entry.draft),name:entry.draft.name.slice(0,94)+' copy',id:crypto.randomUUID(),revision:1};
        const owner=entry.origin;
        session.entries.splice(session.entries.indexOf(entry),1);
        loadEntries(session,[saved]);
        add(copy,owner);
        session.id=draft.id;
        goToDraft(2,'#draftName');
        notify('Refreshed the saved version. Your edits are in '+copy.name+' under Open local draft.');
      }catch(error){if(button.isConnected)notify(error.message)}
    };
  }
  async function compareDraft(entry){
    const button=$('#compareDraft'),result=$('#saveDifference');
    const live=()=>active&&button.isConnected&&current()===entry&&(entry.pendingSave||entry.conflict);
    button.disabled=true;
    result.textContent='Reading the saved draft…';
    try{
      const library=await draftLibrary(entry.draft.source);
      if(!live())return;
      const saved=library.items.find(item=>item.draft.id===entry.draft.id);
      if(!saved&&(library.skipped||entry.token))throw Error('Missing saved draft');
      const local={draft:entry.draft,origin:entry.origin??null};
      const disk=saved&&{draft:Study.checkDraft(saved.draft),origin:saved.origin??null};
      const diff=disk?Study.diff(disk,local):[];
      const same=disk&&!diff.length;
      const sent=disk&&entry.pendingSave&&!Study.diff(disk,entry.pendingSave).length;
      const previous=saved?.token===entry.token;
      const label=saved?'Saved revision '+disk.draft.revision+' · '+disk.draft.name+'. ':'No saved revision was found. ';
      if(same||sent||previous){
        if(saved){
          entry.token=saved.token;
          entry.savedAt=saved.savedAt;
          entry.savedRevision=disk.draft.revision;
        }
        entry.dirty=!same;
        delete entry.pendingSave;
        delete entry.conflict;
        remember();
        savedLabel();
        notify(label+(same?'Matches this draft. No further save is needed.':
          sent?'The interrupted save succeeded. Newer edits are still unsaved.':
          'Your edits are still local. Choose Save draft to try again.'));
      }else{
        offerRefresh(entry,label+'The saved version differs from your edits.');
      }
      const message=$('#d-message');
      if(diff.length){
        const detail=document.createElement('details');
        detail.open=true;
        detail.innerHTML='<summary>Saved settings → current edits</summary>'+Planner.changes(diff);
        message.after(detail);
        detail.id='draftComparison';
      }
      message.tabIndex=-1;
      message.focus();
    }catch{
      if(live())result.textContent='Could not verify the saved revision. Your edits are unchanged. Reconnect to the workspace and compare again.';
    }finally{
      button.disabled=false;
    }
  }
  async function save(){
    const owner=session,e=current(),d=clone(e.draft);
    try{
      Study.checkDraft(d);
      e.pendingSave={draft:d,origin:e.origin??null};
      e.recovery=e.pendingSave;
      e.saving=true;savedLabel();remember(owner);
      const entry=await post('/drafts',{draft:d,token:e.token,origin:e.origin});
      delete e.pendingSave;
      e.token=entry.token;e.savedAt=entry.savedAt;e.savedRevision=d.revision;
      e.dirty=e.draft.revision!==d.revision;
      remember(owner);
      if(active&&current()===e){
        notify(e.dirty?'Saved revision '+d.revision+'. Newer edits are still unsaved.':
          run.template?'Saved locally.':'Saved locally. Source run unchanged.');
      }
    }catch(err){
      if(e.pendingSave&&(!err.status||err.status>=500)){
        remember(owner);
        return;
      }
      delete e.pendingSave;
      remember(owner);
      if(active&&current()===e){
        if(err.status===409)offerRefresh(e,err.message);
        else if(err.path)showIssues({errors:[err]},{focus:true});
        else{
          const result=await validate(d);
          if(!active||current()!==e||e.draft.revision!==d.revision)return;
          if(result.errors.length)showIssues(result,{focus:true});
          else notify(err.message);
        }
      }
    }finally{
      e.saving=false;
      if(active&&current()===e){
        savedLabel();
        if(e.pendingSave&&document.activeElement===document.body)$('#compareDraft').focus();
        if(document.activeElement===document.body)
          ($('#saveDraft').disabled?$('#draftName'):$('#saveDraft')).focus({preventScroll:true});
      }
    }
  }
  // Preserve the adapter's scientific checks and direct ambiguous errors to the
  // actual editable value, including nested settings in older catalogues.
  function repair(issue,config){
    const {message}=issue;
    const env=config.environment;
    if(message.startsWith('reference_controllers requires')){
      const ids=Object.keys(config.evaluation.reference_controllers??{});
      const label=ids.map(Planner.referenceName).join(', ');
      if(ids.length>1&&message.includes('decision_s=1')&&env.decision_s!==1&&!env.pedestrians)
        return {path:'environment.decision_s',message:'Set the decision interval to 1 s to keep '+label+
          ', or uncheck these references under Study → Evaluation.'};
      const path=ids.length===1?'evaluation.reference_controllers.'+ids[0]:'evaluation.reference_controllers';
      const fix=message.includes('finite maximum')?'set a finite maximum green under Scenario → Signal timing':
        'use vehicle-only traffic with a 1 s decision interval in every variant';
      return {path,message:'Uncheck '+label+' under Study → Evaluation or '+fix+'.'};
    }
    if(message.startsWith('detector_actuated.gap_s'))
      return {path:'environment.signal_timing.maximum_green_s',message:'Set maximum green at least as high as the detector gap or uncheck Detector-actuated under Study → Evaluation.'};
    if(message.startsWith('observation_profile history'))
      return {path:'environment.observation_profile.history',message:'Enter a history length from 1 to 8 decisions.'};
    const term=message.match(/^environment[.]reward_combination term (\d+)[.] (.+)/);
    if(term){
      const index=Number(term[1])-1;
      const key=Object.keys(env.reward_combination?.terms[index]?.parameters??{}).find(k=>message.includes(k));
      const field=key?'parameters.'+key:message.includes('weight')?'weight':'name';
      const remedy=/unavailable/i.test(term[2])?' Choose a supported measurement such as queue_integral, or remove the term and keep at least two distinct measurements.':'';
      return {path:'environment.reward_combination.terms.'+index+'.'+field,message:'Term '+term[1]+' · '+term[2]+remedy};
    }
    if(message.includes('Demand-normalized reward combinations'))
      return {path:'environment.reward',message:'Choose a reward without demand normalization for the pinned benchmark.'};
    if(message.startsWith('environment.reward ')&&env.reward_parameters){
      const key=Object.keys(env.reward_parameters).find(k=>message.includes(k));
      if(key)return {path:'environment.reward_parameters.'+key,message};
    }
    if(message.includes('Request masks currently require vehicle-only'))
      return {path:'environment.pedestrians',message:'Set pedestrians to zero or choose a controller without action masking.'};
    if(issue.path==='environment.signal_timing'){
      const key=message.match(/maximum_green_s|minimum_green_s|amber_s|all_red_s/)?.[0];
      if(key)return {path:issue.path+'.'+key,message:key==='maximum_green_s'?'Set maximum green at least as high as minimum green, or leave it blank.':'Enter whole seconds within the indicated range.'};
    }
    const interval=message.match(/^interval_reward[.](discount_s|scale) must/);
    if(interval)return {path:'environment.interval_reward.'+interval[1],
      message:interval[1]==='scale'?'Enter a reward scale divisor greater than zero.':'Enter a reward time constant greater than zero.'};
    const fault=config.evaluation.detector_dropout;
    if(fault&&message.startsWith('detector_dropout')){
      const target=(field,text)=>({path:'evaluation.detector_dropout.'+field,message:text});
      if(message.includes('lane_id'))return target('lane_id','Choose an incoming queue lane for this junction or turn off detector dropout.');
      const missing=['seed','start_s','end_s','duration_s'].find(k=>!Number.isInteger(fault[k]));
      if(missing)return target(missing,'Enter a whole number for this setting.');
      if(message.includes('seed'))return target('seed','Enter a fault seed from 0 to 2,147,483,647.');
      if(message.includes('window')){
        const duration=config.environment.duration_s;
        if(fault.start_s<0||fault.start_s>=duration)return target('start_s','Start the window at or after zero and before the episode ends.');
        if(fault.end_s>duration||fault.end_s<=fault.start_s)return target('end_s','End the window after its start and no later than '+duration+' seconds.');
        return target('duration_s','Enter a duration between 1 and '+(fault.end_s-fault.start_s)+' seconds so the dropout fits inside the window.');
      }
      if(message.includes('boundary'))return target('duration_s','Cover a decision for every possible start. Increase the duration to a full decision interval or narrow the window.');
      return {path:'evaluation.detector_dropout',message:message+'. Turn off detector dropout to keep this configuration.'};
    }
    if(message.includes('byte_limit must be between'))
      return {path:'training.recording.byte_limit',message:'Enter a cap from 65,536 to 100,000,000,000 bytes or leave it blank.'};
    return issue;
  }
  async function validate(d,signal){
    const result={errors:[],warnings:[],variants:[],summary:null};
    try{
      Study.checkDraft(d);
      const variants=Study.variants(d);
      const validationWarnings=new Set();
      const rows=await post('/validate',{configs:variants.map(v=>v.config)},{signal});
      rows.forEach((r,i)=>{
        for(const key of ['errors','warnings']){
          for(const raw of r[key]){
            if(i&&rows[0][key].some(b=>b.message===raw.message&&b.path===raw.path))continue;
            if(key==='warnings')validationWarnings.add(JSON.stringify([i,raw.path,raw.message]));
            let issue=key==='errors'?repair(raw,variants[i].config):raw;
            if(key==='warnings'&&raw.path==='training.checkpoint_every_episodes'&&r.config){
              const {training,environment,algorithm}=r.config;
              const steps=algorithm.parameters.n_steps;
              const requests=Math.ceil(environment.duration_s/environment.decision_s);
              if(steps>0&&Number.isSafeInteger(requests)&&requests>0){
                const gcd=(a,b)=>b?gcd(b,a%b):a;
                const multiple=steps/gcd(requests,steps);
                const next=Math.ceil(training.checkpoint_every_episodes/multiple)*multiple;
                issue={...raw,message:raw.message+' Next aligned Save every setting for this variant: '+next+
                  (next>training.episodes?' episodes, beyond the requested training length.':' episodes.')};
              }
            }
            const path=i&&(key==='errors'||issue.path===d.comparison.path)?'comparison.values':issue.path;
            const message=(i?variants[i].label+' · ':'')+issue.message;
            if(!result[key].some(e=>e.message===message&&e.path===path))result[key].push({message,path});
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
              result.referenceControls=plan.referenceControls?.map((protocol,i)=>rows[i].detectorIntervals?
                {...protocol,detectorIntervals:rows[i].detectorIntervals}:protocol);
              result.storage=plan.storage;
              result.effectiveWorkers=plan.workload.effectiveLearnerWorkers??1;
              const reasons=Array.isArray(plan.reasons)?plan.reasons:[];
              if(plan.locallyRunnable!==true)result.localReason=reasons.join(' ')||'Local execution is unavailable.';
              if(plan.storage?.ready===false)result.localReason=plan.storage.reason||'Local storage check failed.';
              for(const [i,variant] of plan.exposure.entries()){
                for(const warning of variant.warning_details??(variant.warnings||[]).map(message=>({message,path:'training.episodes'}))){
                  let message=(i?result.variants[i].label+' · ':'')+warning.message;
                  if(warning.path==='training.traffic_seeds'){
                    const train=variant.training, count=train.configured_traffic_seeds;
                    const repeats=train.repeated_requested_episodes_per_learner;
                    if(count>0&&repeats>0){
                      const total=count+repeats;
                      message+=' The requested sequence cycles in order. '+Planner.num(repeats)+
                        (repeats===1?' episode reuses':' episodes reuse')+' a schedule.'+
                        (total%count===0?' Each schedule is used '+Planner.num(total/count)+' times.':'')+
                        ' Keep these settings for deliberate repeats.';
                    }
                  }
                  if(!result.warnings.some(issue=>issue.message===message))result.warnings.push({message,path:warning.path});
                }
              }
              for(const warning of plan.warnings||[]){
                if(!warning.path||!warning.message)continue;
                const index=warning.variant-1;
                const message=(index>0?result.variants[index]?.label+' · ':'')+warning.message;
                if(!validationWarnings.has(JSON.stringify([index,warning.path,warning.message]))&&
                   !result.warnings.some(issue=>issue.message===message))result.warnings.push({message,path:warning.path});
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
    if(/^(algorithm|environment\.(reward|interval_reward|observation_profile))/.test(path))return 1;
    return 0;
  }
  function control(path){
    const elements=[...document.querySelectorAll('#studio [data-field]')].filter(el=>!el.disabled);
    const exact=key=>elements.find(el=>el.dataset.field===key);
    if(exact(path))return exact(path);
    if(path==='algorithm.parameters.gamma'&&exact('environment.interval_reward.discount_s'))
      return exact('environment.interval_reward.discount_s');
    if(path.startsWith('environment.reward')||path==='environment.interval_reward')
      return exact('environment.reward')||$('.vj-linkReward:not([hidden])');
    if(path.startsWith('algorithm.parameters'))return $('.vj-advanced summary');
    if(path==='environment.observation_profile')return exact('algorithm.inputs');
    if(path==='training.recording')return exact('training.recording.profile');
    if(path.startsWith('environment.stage_indices'))return exact('environment.scenario');
    return elements.find(el=>path.startsWith(el.dataset.field+'.')&&el.dataset.field.startsWith('evaluation.'));
  }
  function route(path){
    if(review||!control(path))page(section(path));
    const field=control(path)||$('#d-panel');
    if(field.id==='d-panel'){
      notify('Check the source configuration for '+path+'. Use Undo to revert your last edit or choose another preset.');
    }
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
      const id='d-error-'+(field.dataset.field||field.className||'group').replaceAll('.','-');
      const hint=field.getAttribute('aria-describedby');
      field.dataset.validationError=id;
      field.setAttribute('aria-describedby',hint?hint+' '+id:id);
      field.setAttribute('aria-invalid','true');
      const anchor=field.dataset.reference?field.closest('label'):field;
      anchor.insertAdjacentHTML('afterend',`<p class="d-error" id="${esc(id)}">${[...messages].map(esc).join(' ')}</p>`);
    }
    const items=result.errors.map(issue=>{
      const field=control(issue.path);
      const label=field?.dataset.reference?Planner.referenceName(field.dataset.reference):
        field?.labels?.[0]?.textContent||issue.path.split('.').pop().replaceAll('_',' ');
      const location=issue.path==='name'?'Draft name':pages[section(issue.path)]+' · '+label;
      return `<li><button type="button" data-fix="${esc(issue.path)}"><strong>${esc(location)}</strong> ${esc(issue.message)}</button></li>`;
    }).join('');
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
    const pendingText=entry.lastSummary?'Checking settings… Previous estimate shown.':'Checking settings…';
    aside.setAttribute('aria-busy','true');
    const mini=$('#miniBudget');
    if(mini){
      mini.disabled=true;
      mini.textContent='Checking study budget…';
    }
    if(!aside.firstElementChild)aside.innerHTML='<div class="head"><h2>Study budget</h2></div><div class="d-state">'+pendingText+'</div>'+Planner.workload(entry.lastSummary);
    else{
      const status=aside.querySelector('.d-state');
      if(status){
        status.classList.add('d-pending');
        status.textContent=pendingText;
        aside.querySelectorAll('.d-issue,#jumpIssues').forEach(el=>el.hidden=true);
      }
      for(const button of aside.querySelectorAll('#runLocal,#deployPlan,#batchReview,#resolved,#summary'))button.disabled=true;
    }
    if(review){
      for(const el of document.querySelectorAll('#checkDefinition,#restoreDefinition,#exportDefinition'))el.disabled=true;
    }
    if(review&&!$('#d-panel').firstElementChild)$('#d-panel').innerHTML='<div class="box">Checking the study…</div>';
    timer=setTimeout(async()=>{
      const d=entry.draft;
      const snapshot=clone(d),stamp=fingerprint(snapshot);
      const result=entry.checked?.fingerprint===stamp?entry.checked.result:await validate(snapshot,controller.signal);
      if(!active||epoch!==n||entry!==current()||stamp!==fingerprint(entry.draft))return;
      entry.lastCheck={stamp,result};
      aside.removeAttribute('aria-busy');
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
        if($('#jumpPortable'))$('#jumpPortable').onclick=()=>{
          const target=$('#port-title');
          target.tabIndex=-1;
          target.focus();
          target.scrollIntoView({block:'start'});
        };
        if(existingReview)
          for(const el of panel.querySelectorAll('details'))el.open=disclosures.has(el.querySelector('summary')?.textContent);
      }
      if(mini){
        mini.disabled=false;
        mini.textContent=result.errors.length?'Check settings ↑':Planner.num(result.summary.runs)+(result.summary.runs===1?' learner run · ':' learner runs · ')+Planner.num(result.summary.seconds)+' s of training ↓';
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
        ${result.errors.length?'<button type="button" id="jumpIssues">Show settings to resolve ↑</button>':''}
        ${result.errors.length&&entry.lastSummary?'<p class="sub d-pad">Estimate from the last valid settings.</p>':''}
        ${Planner.workload(result.summary||entry.lastSummary)}
        ${result.localReason?`<div class="d-callout"><p>Local launch unavailable. ${esc(result.localReason)}</p>
          ${result.localReasonPath?`<button type="button" id="fixLocalReason" data-fix="${esc(result.localReasonPath)}">Review controller device</button>`:
            '<button type="button" id="recheckLocal">Recheck local readiness</button>'}</div>`:''}
        ${origin?`<div class="foot"><b>Proposal · ${esc(origin.author)}</b><p class="sub">${esc(origin.reason)}</p><small>${origin.modified?'Edited since acceptance':'Accepted into draft'}</small></div>`:''}
        <div class="d-buttons">${review?`${window.Jobs?'<button class="primary" id="runLocal" aria-describedby="runSaveStatus" disabled>Run locally…</button><small id="runSaveStatus" role="status"></small>':''}${window.Deploy?'<button id="deployPlan" disabled>Export deployment plan</button>':''}<button id="resolved" ${disabled}>Export resolved plan</button><button id="summary" ${disabled}>Download review</button><button id="backDesigner">Edit draft</button>`:
        '<button class="primary" id="reviewDraft">Review & jobs →</button>'}</div>`;
      if (window.Research && /^[a-f0-9]{64}$/.test(origin?.investigationId)) {
        const link=document.createElement('button');
        link.id='draftInvestigation';
        link.textContent='View investigation';
        link.onclick=()=>Workbench.notebook('detail/'+origin.investigationId);
        aside.querySelector('.d-buttons').append(link);
      }
      aside.querySelectorAll('[data-fix]').forEach(el=>el.onclick=()=>route(el.dataset.fix));
      if($('#jumpIssues'))$('#jumpIssues').onclick=()=>$('#d-validation').focus();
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
          $('#runLocal').dataset.available=String(!result.localReason);
          localReviewState(owner);
          $('#runLocal').onclick=()=>{
            const token=owner.token;
            const valid=()=>ready()&&!owner.pendingSave&&!owner.saving&&!owner.conflict&&owner.token===token;
            if(valid())Jobs.prepare(doc,result,d.name||'Untitled study',valid,d.workers,token?{id:d.id,token}:null);
          };
        }
        if($('#deployPlan')){
          window.Batch?.reviewButton($('#deployPlan'),doc,ready);
          $('#deployPlan').disabled=false;
          $('#deployPlan').onclick=()=>{if(ready())Deploy.show(doc,ready)};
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
        show(message+' Opening creates a separate draft with one worker.'+(run.template?'':' The selected run becomes its local reference.'));
        restore.hidden=false;
        restore.onclick=()=>{
          if(!pending())return;
          add(draft);
          session.page=2;
          session.notice='Opened a separate draft with one worker. '+(run.template?'Check your settings before saving.':'Review the selected run and execution preferences before saving.');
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
    const metadata={draft:d,sourceRun:run.template?null:{learner:run.learner,startedAt:run.started_at},packageVersion:session.caps.version,origin:e.origin||null,execution:'planning-only'};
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
    $('#loadProposal').onclick=()=>pickFile(preview,err=>{
      ++previewId;
      if(panel.isConnected)$('#proposalPreview').textContent='Proposal refused. '+err.message;
    });
    async function preview(p){
      const id=++previewId;
      if(!panel.isConnected||current().draft!==d)return;
      const target=$('#proposalPreview');
      target.textContent='Checking proposed settings…';
      try{
        const next=Study.proposal(d,p);
        const [before,after]=await Promise.all([validate(d),validate(next)]);
        if(id!==previewId||!target.isConnected||next.revision!==d.revision+1)return;
        const delta=(k)=>Planner.num(before.summary?.[k])+' → '+Planner.num(after.summary?.[k]);
        target.innerHTML=`<div class="d-proposed"><p class="sub">Target · ${esc(d.name)} · ${esc(d.id)} · revision ${d.revision}<br>Reference · ${esc(d.source)}</p><h3>${esc(p.author)}</h3><p>${esc(p.reason)}</p>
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
          if(!target.isConnected||id!==previewId||current().draft!==d||p.draftId!==d.id||
             d.revision!==p.revision||after.errors.length)return;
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
