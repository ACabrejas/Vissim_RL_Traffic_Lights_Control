'use strict';
window.Designer=(()=>{
  const pages=['Scenario','Controller','Study','Proposal'];
  const sessions=new Map();
  const clone=structuredClone;
  let session,run,active=false,review=false,epoch=0,timer;
  const current=()=>session.entries.find(e=>e.draft.id===session.id);
  const key=s=>'junctionrl:studio:1:'+s.source;
  function sourceConfig(){
    const config=clone(run.config);
    config.algorithm.inputs??='raw';
    return config;
  }
  const post=async(url,data)=>{
    const r=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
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
          e.recovery={draft:clone(e.draft),origin:e.origin};
        }catch{}
        const snapshot=e.recovery||e.undo;
        if(!snapshot)continue;
        entries.push({draft:snapshot.draft,origin:snapshot.origin,dirty:true,
          partial:e.draft.revision!==snapshot.draft.revision,token:e.token,savedAt:e.savedAt});
      }
      sessionStorage.setItem(key(s),JSON.stringify({id:s.id,page:s.page,entries}));
    }catch{s.notice='Browser recovery unavailable. Save your draft locally.'}
  }
  function attach(sourceRun){
    run=sourceRun;
    if(!run.config.environment)return;
    if(sessions.has(run.source)){
      session=sessions.get(run.source);
      const requested=location.hash.split('/')[1];
      if(requested&&session.entries.some(e=>e.draft.id===requested))session.id=requested;
      else if(!requested)return;
      else{sessions.delete(run.source);attach(sourceRun);return}
      return;
    }
    const s={source:run.source,entries:[],page:0,id:null,notice:'',caps:null};
    session=s;
    sessions.set(run.source,s);
    const starter=newDraft('Study 1');
    const requested=location.hash.split('/')[1];
    let recovery=null;
    try{recovery=JSON.parse(sessionStorage.getItem(key(s)))}catch{}
    s.ready=Promise.all([fetch('/capabilities').then(r=>r.json()),fetch('/drafts/'+run.source).then(r=>r.json())])
      .then(([caps,library])=>{
        s.caps=caps;
        let bad=library.skipped;
        for(const item of [...(recovery?.entries||[]),...library.items]){
          try{
            const d=Study.checkDraft(item.draft);
            if(d.source!==sourceRun.source||s.entries.some(e=>e.draft.id===d.id))continue;
            if(item.partial)s.notice='Recovered the last complete settings. An unfinished field was skipped.';
            s.entries.push({draft:d,dirty:!!item.dirty,origin:item.origin,token:item.token,savedAt:item.savedAt,
              recovery:{draft:clone(d),origin:item.origin}});
          }catch{bad++}
        }
        if(bad)s.notice=bad+' unreadable local draft(s) skipped. Your run is unchanged.';
        if(!s.entries.length)s.entries.push({draft:starter,dirty:true,recovery:{draft:clone(starter)}});
        s.id=s.entries.find(e=>e.draft.id===(requested||recovery?.id))?.draft.id||s.entries[0].draft.id;
        if(requested&&requested!==s.id)s.notice='The linked draft is unavailable. Showing another draft for this source.';
        s.page=pages[recovery?.page]?recovery.page:0;
      }).catch(()=>{s.error='Could not read the designer catalogue or draft library. Reload the local studio.'});
  }
  function add(d,origin=null){
    session.entries.unshift({draft:d,dirty:true,origin});
    session.id=d.id;
    session.page=0;
    remember();
  }
  async function fork(){
    const s=session;
    await s.ready;
    if(s!==session||s.error)return;
    const e=current();
    if(e.draft.revision>1||e.savedAt||session.entries.length>1||e.draft.name!=='Study 1')
      add(newDraft('Study '+(session.entries.length+1)));
    session.page=0;
    go(2);
    $('#draftName')?.select();
  }
  function leave(){active=false;epoch++;clearTimeout(timer)}
  async function render(container,k){
    const n=++epoch;
    active=true;review=k===3;
    if(!session.caps){container.textContent='Opening local drafts…';await session.ready}
    if(n!==epoch||!active)return;
    if(session.error){container.textContent=session.error;return}
    draw();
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
    history.replaceState(null,'','#'+(review?'review':'designer')+'/'+d.id);
    $('#view').innerHTML=`<div id="studio">
    <div class="d-toolbar">
      <div class="d-title">
        <select id="library" aria-label="Open local draft">${session.entries.map((ent,i)=>`<option value="${i}" ${ent===e?'selected':''}>${esc(ent.draft.name)}${ent.dirty?' *':''}</option>`).join('')}</select>
        <div><input id="draftName" aria-label="Draft name" data-field="name" maxlength="100" value="${esc(d.name)}"><small id="d-saved"></small></div>
      </div>
      <div class="d-actions">
        <button id="undoDraft">Undo</button><button id="duplicate">Duplicate</button>
        <button id="saveDraft" class="primary">Save draft</button>
        <details class="d-tools"><summary>More ▾</summary><div>
          <button id="importDraft">Import draft</button><button id="exportDraft">Export draft</button><button id="resetDraft">Reset to source</button>
        </div></details>
      </div>
    </div>
    <p id="d-message" role="status"></p><button id="miniBudget">Study budget ↓</button>
    <div class="d-layout"><div class="d-main">
      ${review?'':`<nav class="d-pages" aria-label="Designer sections">${pages.map((t,i)=>`<button data-page="${i}" ${i===session.page?'aria-current="page"':''}><span>${i+1}</span>${t}</button>`).join('')}</nav>`}
      <div id="d-panel"></div></div>
      <aside id="d-aside" class="box"></aside>
    </div></div>`;
    if(session.notice){notify(session.notice);session.notice=''}
    savedLabel();
    $('#library').onchange=ev=>{
      session.id=session.entries[+ev.target.value].draft.id;
      remember();draw();
    };
    $('#draftName').oninput=ev=>{
      mutate(()=>d.name=ev.target.value,'name');
      $('#library').selectedOptions[0].textContent=d.name+' *';
    };
    $('#saveDraft').onclick=save;
    $('#duplicate').onclick=()=>{
      const next={...clone(d),id:crypto.randomUUID(),revision:1,name:d.name.slice(0,94)+' copy'};
      add(next);go(2);
    };
    $('#undoDraft').onclick=()=>{
      const revision=d.revision+1;
      Object.assign(e,e.undo,{dirty:true,undo:null});
      e.draft.revision=revision;
      remember();draw();
    };
    $('#resetDraft').onclick=()=>{
      mutate(()=>{Object.assign(d,{config:sourceConfig(),comparison:{path:'environment.decision_s',values:[]},workers:1});e.origin=null},'reset');
      draw();notify('Restored source settings. Undo is available.');
    };
    $('#exportDraft').onclick=async()=>{
      $('.d-tools').open=false;
      const snapshot=clone(d),result=await validate(snapshot);
      try{
        if(result.errors.length)throw Error('Resolve the settings before exporting. Save draft keeps unfinished work locally.');
        download('draft',snapshot);
        notify('Draft exported.');
      }catch(err){notify(err.message)}
    };
    $('#importDraft').onclick=()=>{
      $('.d-tools').open=false;
      pickFile(async data=>{
        const imported=Study.checkDraft(data);
        if(imported.source!==run.source)throw Error('This draft belongs to a different source run or checkpoint.');
        const result=await validate(imported);
        if(!active||e!==current())return;
        if(result.errors.length)throw Error('Cannot import draft. '+result.errors[0].message);
        const copy={...imported,id:crypto.randomUUID()};
        add(copy);go(2);notify('Imported as an independent draft.');
      });
    };
    document.querySelectorAll('[data-page]').forEach(b=>b.onclick=()=>page(+b.dataset.page));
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
    const api={draft:d,config:d.config,run,caps:session.caps,update,change:(k,v)=>update({[k]:v})};
    const panel=$('#d-panel');
    if(!review)[renderScenario,renderController,Planner.fields,proposalPage][session.page](panel,api);
    if(!review&&session.page===1&&d.config.algorithm.device&&d.config.algorithm.device!=='cpu'){
      const note=document.createElement('div');
      note.className='box d-block';
      note.innerHTML='<h2>Local execution requires CPU</h2><p>Current device: '+esc(d.config.algorithm.device)+'. Changing device updates the study definition.</p><button id="useCPU">Use CPU in this draft</button>';
      panel.prepend(note);
      note.querySelector('button').onclick=()=>{update({'algorithm.device':'cpu'});draw()};
    }
    schedule(0);
  }
  function page(i){
    session.page=i;remember();
    if(review)go(2);else draw();
  }
  function mutate(fn,field){
    const e=current(),time=Date.now();
    if(!e.undo||e.lastField!==field||time-e.lastTime>700||!e.dirty)
      e.undo={draft:clone(e.draft),origin:e.origin};
    e.lastField=field;e.lastTime=time;
    fn(); e.draft.revision++;e.dirty=true;
    $('#library').selectedOptions[0].textContent=e.draft.name+' *';
    if(e.origin)e.origin={...e.origin,modified:true};
    remember();savedLabel();notify('');
    if($('#proposalPreview')&&field==='name')proposalPage($('#d-panel'),{draft:e.draft});
    schedule(130);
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
        $('#library').selectedOptions[0].textContent=e.draft.name+(e.dirty?' *':'');
        notify('Saved locally. Source run unchanged.');
      }
    }catch(err){if(active&&current()===e)notify(err.message)}
    finally{e.saving=false;if(active&&current()===e)savedLabel()}
  }
  async function validate(d){
    const result={errors:[],warnings:[],variants:[],summary:null};
    try{
      Study.checkDraft(d);
      const variants=Study.variants(d);
      const rows=await post('/validate',{configs:variants.map(v=>v.config)});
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
        result.summary=Study.summary(result.variants);
        if(result.summary.recordingBytes>100000000000)
          result.errors.push({path:'training.recording.byte_limit',message:'Combined recording allowances exceed the 100 GB recording limit.'});
      }
    }catch(err){
      let path=err.path||'draft';
      if(d.comparison.values.length&&path===d.comparison.path&&d.comparison.values.some(v=>typeof v==='string')&&['environment.decision_s','environment.duration_s','training.episodes'].includes(path))path='comparison.values';
      result.errors.push({path,message:err.message});
    }
    return result;
  }
  function section(path){
    if(/^(training|comparison|validation|evaluation|workers)/.test(path))return 2;
    if(/^(algorithm|environment\.(reward|interval_reward))/.test(path))return 1;
    return 0;
  }
  function control(path){
    return [...document.querySelectorAll('[data-field]')].find(el=>el.dataset.field===path);
  }
  function route(path){
    page(section(path));
    const el=control(path)||control(path.startsWith('algorithm')?'algorithm.name':'environment.scenario');
    if(el){
      const details=el.closest('details');if(details)details.open=true;
      el.focus({preventScroll:true});el.scrollIntoView({block:'center'});
    }
  }
  function schedule(ms){
    const n=++epoch;
    clearTimeout(timer);
    const aside=$('#d-aside');
    if(!aside)return;
    aside.innerHTML='<p class="sub" role="status">Checking the draft…</p>';
    if(review)$('#d-panel').innerHTML='<div class="box">Resolving the study…</div>';
    timer=setTimeout(async()=>{
      const d=current().draft;
      const result=await validate(clone(d));
      if(!active||epoch!==n)return;
      if(review)$('#d-panel').innerHTML=Planner.review(d,run,result);
      if($('#miniBudget')){
        const mini=$('#miniBudget');
        mini.textContent=result.errors.length?'Check settings ↓':Planner.num(result.summary.runs)+' learner runs · '+Planner.num(result.summary.seconds)+' training s ↓';
        mini.onclick=()=>$('#d-aside').scrollIntoView({block:'start'});
      }
      if($('#matrix')){
        $('#variantCount').textContent=(d.comparison.values.length+1)+' variant'+(d.comparison.values.length?'s':'');
        $('#matrix').innerHTML=Planner.matrix(d,result.variants,result.summary);
      }
      for(const table of document.querySelectorAll('#studio .d-wide')){
        const labels=[...table.querySelectorAll('th')].map(th=>th.textContent);
        for(const row of table.tBodies[0].rows)
          Array.from(row.cells).forEach((cell,i)=>cell.dataset.label=labels[i]);
      }
      document.querySelectorAll('.d-error').forEach(el=>el.remove());
      document.querySelectorAll('[data-field][aria-invalid]').forEach(el=>{el.removeAttribute('aria-invalid');el.removeAttribute('aria-errormessage')});
      result.errors.forEach(issue=>{
        const field=control(issue.path);
        if(!field)return;
        const id='d-error-'+document.querySelectorAll('.d-error').length;
        field.setAttribute('aria-errormessage',id);
        field.setAttribute('aria-invalid','true');
        field.insertAdjacentHTML('afterend','<small class="d-error" id="'+id+'">'+esc(issue.message)+'</small>');
      });
      const disabled=result.errors.length?'disabled':'';
      const origin=current().origin;
      aside.innerHTML=`<div class="head"><h2>Study budget</h2>${help('The totals assume complete scheduled episodes. Simulated seconds do not predict elapsed runtime. Local jobs run serially after confirmation.')}</div>
        <div aria-live="polite">${Planner.status(result)}</div>
        ${Planner.workload(result.summary)}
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
      if(review){
        if(window.Portable)bindPortable(d,result,n);
        $('#backDesigner').onclick=()=>go(2);
        $('#resolved').onclick=()=>exportReview(false);
        $('#summary').onclick=()=>exportReview(true);
      }else $('#reviewDraft').onclick=()=>{go(3);window.scrollTo(0,0)};
    },ms);
  }
  function bindPortable(d,result,renderEpoch){
    const owner=current(),caps=session.caps,source=run.source;
    const ready=()=>active&&review&&renderEpoch===epoch&&owner===current();
    const status=$('#definitionStatus'),restore=$('#restoreDefinition'),save=$('#exportDefinition'),badge=$('#definitionId');
    let sequence=0;
    function show(message,error=false){
      status.classList.toggle('port-error',error);
      status.textContent=message;
    }
    const local=result.errors.length?Promise.resolve(null):Portable.define(d,result.variants,caps.version)
      .then(doc=>{
        if(!ready())return null;
        badge.textContent='ID '+doc.definitionId.slice(0,12);
        badge.title=doc.definitionId;
        if($('#runLocal')){
          $('#runLocal').disabled=false;
          $('#runLocal').onclick=()=>{if(ready())Jobs.prepare(doc,result,d.name,ready)};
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
        if(ready()){badge.textContent='Export unavailable';show(error.message,true)}
        return null;
      });
    $('#checkDefinition').onclick=()=>{
      restore.hidden=true;
      restore.onclick=null;
      const request=++sequence;
      const live=()=>ready()&&request===sequence;
      show('');
      pickFile(async data=>{
        if(!live())return;
        show('Checking the package version, configurations and all four seed lists…');
        const draft=await Portable.open(data,source,caps.version,validate);
        const existing=await local;
        if(!live())return;
        const delta=existing?Portable.difference(existing,data):'';
        const message=!existing?'Valid definition. Current draft unavailable for comparison.':
          delta?'Different study. First change in '+delta+'.':'Matched. All configurations and ordered seeds agree.';
        show(message+' Opening creates a separate draft with one worker. This run becomes its local reference.');
        restore.hidden=false;
        restore.onclick=()=>{
          if(!live())return;
          add(draft);
          session.page=2;
          session.notice='Opened a separate draft. Review the local reference and execution preferences before saving.';
          go(2);
        };
      },err=>{if(live())show(err.message,true)});
    };
  }
  async function exportReview(asText){
    const e=current(),d=clone(e.draft);
    const result=await validate(d);
    if(!active||!review||e!==current()||d.revision!==e.draft.revision)return;
    if(result.errors.length){schedule(0);return}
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
    else download('plan',{schema:1,...metadata,variants:result.variants,workload:result.summary,warnings:result.warnings});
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
        await callback(JSON.parse((await file.text()).replace(/^\uFEFF/,'')));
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
          info.textContent=el.textContent.replace(/ ↗$/,'');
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
