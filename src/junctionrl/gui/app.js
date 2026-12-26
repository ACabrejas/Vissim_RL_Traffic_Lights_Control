'use strict';
const $ = selector => document.querySelector(selector);
function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}
function help(text){
  return '<button type="button" class="helpBtn" aria-pressed="false" aria-label="'+esc(text)+'" data-tip="'+esc(text)+'">?</button>';
}
const hint=$('#hint'), view=$('#view');
function showTip(target){
  clearTimeout(hideTimer);
  visibleTip=target;
  if(!target){hint.hidden=true;return}
  hint.textContent=target.dataset.tip;
  hint.hidden=false;
  const rect=target.getBoundingClientRect();
  hint.style.left=Math.max(8,Math.min(innerWidth-hint.offsetWidth-8,rect.left-12))+'px';
  hint.style.top=Math.max(8,rect.bottom+hint.offsetHeight+10<innerHeight?rect.bottom+7:Math.max(8,rect.top-hint.offsetHeight-7))+'px';
}
let pinnedHelp=null,hideTimer,visibleTip;
function releaseHelp(){
  pinnedHelp?.setAttribute('aria-pressed','false');pinnedHelp=null;showTip(null);
}
for(const event of ['pointerover','focusin'])document.addEventListener(event,e=>{
  if(pinnedHelp&&!pinnedHelp.isConnected)releaseHelp();
  if(hint.contains(e.target)){clearTimeout(hideTimer);return}
  if(!pinnedHelp){
    const target=e.target.closest('[data-tip]');
    if(target||event==='focusin')showTip(target);
  }
});
document.addEventListener('click',e=>{
  if(hint.contains(e.target))return;
  const next=e.target.closest('.helpBtn');
  const same=next===pinnedHelp;
  releaseHelp();
  if(next&&!same){pinnedHelp=next;next.setAttribute('aria-pressed','true');showTip(next)}
  else if(!next)showTip(e.target.closest('[data-tip]'));
});
for(const event of ['pointerout','focusout'])document.addEventListener(event,e=>{
  if(pinnedHelp||(!e.target.closest?.('[data-tip]')&&!hint.contains(e.target)))return;
  clearTimeout(hideTimer);
  hideTimer=setTimeout(()=>{if(!pinnedHelp&&!hint.matches(':hover'))showTip(null)},180);
},true);
for(const event of ['scroll','resize'])window.addEventListener(event,()=>{
  const trigger=pinnedHelp||visibleTip;
  if(!trigger||event==='scroll'&&hint.matches(':hover'))return;
  if(!trigger.isConnected||trigger.getBoundingClientRect().bottom<0||trigger.getBoundingClientRect().top>innerHeight)releaseHelp();
  else showTip(trigger);
},true);
document.addEventListener('keydown',e=>{if(e.key==='Escape')releaseHelp()});
const metrics={vehicle_time_loss_s:'In-network time loss (veh·s)',mean_queue_vehicles:'Mean queue (veh)',
  arrived:'Completed trips (veh)',inserted:'Admitted vehicles (veh)'};
const tabs=['Overview','Training decisions'];
if(window.Designer)tabs.push('Designer','Review & jobs');
const format=n=>Number.isFinite(n)?n.toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2}):'—';
const unique=values=>[...new Set(values)];
const mean=values=>values.reduce((a,b)=>a+b,0)/values.length;
const title=s=>s?.replaceAll('_',' ').replace(/^./,c=>c.toUpperCase());
let run,names,index,selected,metric='vehicle_time_loss_s',draw='all';
async function openRun(i){
  const ticket=window.Workbench?.beginRun(i);
  try{return await readRun(i,ticket)}
  catch(error){
    if(i!==index||window.Workbench?.obsolete(ticket))return;
    throw error;
  }
}
async function readRun(i,ticket){
  index=i;
  const response=await fetch(window.Workbench?.isStarter(i)?'/starter':(window.Workbench?.isPaged(i)?'/series/':'/data/')+i);
  if(i!==index||window.Workbench?.obsolete(ticket))return;
  if(!response.ok)throw Error('Cannot read the run. Check the manifest and recording format.');
  const loaded=await response.json();
  if(i!==index||window.Workbench?.obsolete(ticket))return;
  if(window.Workbench){
    loaded.index=i;
    await Workbench.prepareRun(i,loaded);
  }
  if(i!==index||window.Workbench?.obsolete(ticket))return;
  run=loaded;
  selected=run.validation.at(-1)?.episode;
  window.Designer?.attach(run);
  const query=new URLSearchParams(location.search);
  draw=query.get('draw')||'all';
  if(query.has('checkpoint')&&run.validation.some(row=>String(row.episode)===query.get('checkpoint')))selected=Number(query.get('checkpoint'));
  if(Object.hasOwn(metrics,query.get('validationMetric')))metric=query.get('validationMetric');
  const l=run.learner, env=run.config.environment;
  $('#toolbar').classList.toggle('starter',!!run.template);
  $('#toolbar').innerHTML=`<div class="head"><div><h1>${esc(title(env?.scenario)||'Run unavailable')} ${l.algorithm?'<span class="tag">'+esc(l.algorithm.toUpperCase())+' · Seed '+esc(l.seed)+'</span>':''}</h1>
  <div class="meta">${[names[i],title(typeof env?.demand==='string'?env.demand:'Custom demand'),env&&env.duration_s+' s per episode',env&&(env.decision_s??3)+' s decisions',run.started_at?.slice(0,10)].filter(Boolean).map(s=>'<span>'+esc(s)+'</span>').join('')}</div></div>
  <div class="flex">${names.filter((_,k)=>!window.Workbench?.isStarter(k)).length>1&&!run.template?'<select id="runs" aria-label="Open run">'+names.map((name,k)=>window.Workbench?.isStarter(k)?'':'<option value="'+k+'" '+(i===k?'selected':'')+'>'+esc(name)+'</option>').join('')+'</select>':''}
  ${run.report?'<a class="action" target="_blank" rel="noopener" href="/report/'+i+'">'+(run.learnerCount>1?'Shared report':'Source report')+' ↗</a>':''}
  ${window.Designer&&env?'<button class="action" id="fork">Fork run</button>':''}
  <button class="action primary" id="inspect" ${run.template?'hidden':''}>${run.recording?.paged?'Inspect training recording':run.decisions.length?'Inspect '+run.decisions.length+' training decisions':'Recording status'} →</button></div></div>
  <nav class="tabs" aria-label="Run and study">${tabs.map((t,k)=>'<button>'+t+'</button>').join('')}</nav>`;
  if($('#fork'))$('#fork').onclick=()=>Designer.fork();
  $('#inspect').onclick=()=>go(1);
  if($('#runs'))$('#runs').onchange=e=>{
    if(window.Workbench)return Workbench.open(+e.target.value);
    history.replaceState(null,'','#overview');
    openRun(+e.target.value).catch(failed);
  };
  document.querySelectorAll('.tabs button').forEach((b,k)=>b.onclick=()=>go(k));
  $('#alerts').innerHTML=run.errors.length?'<div class="notice"><strong>Check source evidence</strong><p>'+run.errors.map(esc).join('<br>')+'</p>Check the original run files before interpreting incomplete results. <button id="other-run">Choose another run</button></div>':'';
  if($('#other-run'))$('#other-run').onclick=()=>Workbench.results();
  const destination=location.hash.slice(1).split('/')[0];
  const k=['overview','decisions','designer','review'].indexOf(destination);
  go(k>0&&k<tabs.length?k:0);
  return true;
}
function go(k){
  window.Workbench?.onTab(k);
  if(window.Designer&&!window.Workbench&&k<2)history.replaceState(null,'',k?'#decisions':'#overview');
  document.querySelectorAll('.tabs button').forEach((b,j)=>k===j?b.setAttribute('aria-current','page'):b.removeAttribute('aria-current'));
  window.Designer?.leave();
  $('#toolbar').classList.toggle('in-design',k>1);
  view.replaceChildren();
  if(!run.config.environment){view.textContent='Choose a catalogue junction run with a readable manifest.';return}
  if(k===0)overview();
  if(k===1){
    const wanted=new URLSearchParams(location.search).get('episode');
    if(run.recording?.inspectionReason){
      view.innerHTML='<div class="box">'+esc(run.recording.inspectionReason)+' Saved results remain available in Overview.</div>';
    }else if(window.Workbench&&wanted&&!run.availableEpisodes?.includes(+wanted)){
      view.innerHTML='<div class="box">No committed recording for episode '+esc(wanted)+'. Open Overview for the available measurements.</div>';
    }else if(window.Workbench&&run.recording?.paged)Workbench.pageInspector(run);
    else if(run.decisions.length && (!run.selectedEpisode || run.decisions.some(d=>d.episode===run.selectedEpisode)))renderInspector(view,run,index);
    else view.innerHTML='<div class="box">Recorded decisions are unavailable. Check the learner’s research recording. Saved scores remain available in Overview.</div>';
    if(!view.querySelector('button')&&view.querySelector('.box')){
      const back=document.createElement('button');
      back.textContent='Open Overview';back.onclick=()=>go(0);
      view.querySelector('.box').append(' ',back);
    }
    delete run.selectedEpisode;
  }
  if(k>1)Designer.render(view,k);
}
function validation(){
  const groups=new Map();
  for(const row of run.validation){
    const group=groups.get(row.episode)||{episode:row.episode,total:0,count:0,checkpoint:row.checkpoint};
    group.total+=row[metric];group.count++;
    groups.set(row.episode,group);
  }
  return [...groups.values()].map(g=>({...g,value:g.total/g.count}));
}
function chart(rows){
  const data=run.training;
  if(!data.length)return '<p>Training history unavailable.</p>';
  if(window.Workbench&&data.length>180&&typeof window.renderCurves==='function')
    return '<div id="wb-long-chart"></div>';
  const top=Math.max(1,...data.map(r=>r[metric]),...rows.map(r=>r.value));
  const unit=10**Math.floor(Math.log10(top/4)), step=Math.ceil(top/4/unit)*unit;
  const x=e=>58+(e-1)*570/Math.max(1,data.at(-1).episode-1), y=v=>196-172*v/(4*step);
  const line=data.map(r=>x(r.episode)+','+y(r[metric])).join(' ');
  function point(r,v,valid){
    const tip=(valid?'Validation':'Training')+' · Episode '+r.episode+' · '+format(v)+' '+metrics[metric];
    return `<g class="point" tabindex="0" role="button" aria-label="${tip}" data-tip="${tip}" data-${valid?'check':'episode'}="${r.episode}" transform="translate(${x(r.episode)} ${y(v)})">
    <circle r="11" fill="transparent"/>${valid?'<rect transform="rotate(45)" x="-6" y="-6" width="12" height="12" fill="#cc7508" stroke="white" stroke-width="2"/>':'<circle r="5" fill="#008775" stroke="white" stroke-width="2"/>'}</g>`;
  }
  return `<div class="chartWrap"><svg class="chart" viewBox="0 0 660 236" aria-label="Training and validation by episode">
  <defs><linearGradient id="fade" x2="0" y2="1"><stop stop-color="#16b799" stop-opacity=".22"/><stop offset="1" stop-color="#16b799" stop-opacity=".02"/></linearGradient></defs>
  ${Array.from({length:5},(_,i)=>`<path d="M58 ${y(i*step)}H638" stroke="#dee7ed"/><text x="43" y="${y(i*step)+4}" text-anchor="end">${+(i*step).toFixed(3)}</text>`).join('')}
  ${selected?`<path d="M${x(selected)} 15V196" stroke="#cb7814" stroke-dasharray="4 4"/>`:''}
  <polygon fill="url(#fade)" points="58,196 ${line} ${x(data.at(-1).episode)},196"/>
  <polyline fill="none" stroke="#008775" stroke-width="3" stroke-linejoin="round" points="${line}"/>
  <polyline fill="none" stroke="#ce7b11" stroke-width="2" stroke-dasharray="5 4" points="${rows.map(r=>x(r.episode)+','+y(r.value)).join(' ')}"/>
  ${data.map(r=>point(r,r[metric],false)+(r.episode%Math.ceil(data.length/10)?'':`<text x="${x(r.episode)}" text-anchor="middle" y="220">${r.episode}</text>`)).join('')}
  ${rows.map(r=>point(r,r.value,true)).join('')}</svg></div>`;
}
function overview(){
  if(run.template){
    view.innerHTML='<section class="box"><h2>Starter study</h2><p>This configuration has no training results yet. Review the scenario, controller and seed lists in Designer.</p><button id="startStudy" class="primary">Open Designer →</button></section>';
    $('#startStudy').onclick=()=>go(2);return;
  }
  if(window.Workbench&&location.hash==='#overview'){
    const url=new URL(location.href);
    if(selected!=null)url.searchParams.set('checkpoint',selected);
    url.searchParams.set('validationMetric',metric);
    if(draw!=='all')url.searchParams.set('draw',draw);
    history.replaceState(history.state,'',url);
  }
  const rows=validation(), current=rows.find(r=>r.episode===selected);
  const training=run.training.find(r=>r.episode===selected)||run.training.at(-1);
  const selectedValidation=run.validation.filter(r=>r.episode===selected);
  const max=rows.reduce((largest,r)=>Math.max(r.value,largest),1);
  const ix=rows.indexOf(current);
  const visible=rows.length>20?rows.slice(Math.max(ix-4,0),ix+5):rows;
  view.innerHTML=`<div class="grid"><div class="box"><div class="head"><h2>Episode history ${help('Training points use each episode’s traffic. Validation uses the same reserved traffic across snapshots. Select a training point to read its recording.')}</h2>
  <select id="metric" aria-label="Chart metric">${Object.entries(metrics).map(([v,t])=>'<option value="'+v+'">'+t+'</option>').join('')}</select></div>
  <div class="legend"><span>Training · ${run.training.length} episodes</span><span>Validation</span></div>
  ${chart(rows)}<p class="sub" style="text-align:center">Training episode</p></div>
  <div class="box"><div class="head" id="validationHead"><h2>Validation checkpoints ${help('Each row is the mean over validation traffic seeds. Choosing a checkpoint leaves the final evaluation unchanged.')}</h2></div>
  <p class="sub">Traffic seed${unique(run.validation.map(r=>r.traffic_seed)).length===1?'':'s'} ${esc(unique(run.validation.map(r=>r.traffic_seed)).join(', ')||'unavailable')} · ${metrics[metric]}</p>
  ${rows.length>20?'<label class="wb-checkpoints">Jump to checkpoint <select id="jumpCheck">'+rows.map(r=>'<option value="'+r.episode+'" '+(selected===r.episode?'selected':'')+'>Episode '+r.episode+'</option>').join('')+'</select></label>':''}
  <div style="margin-top:17px">${visible.map(r=>`<button class="pick" data-check="${r.episode}" aria-pressed="${selected===r.episode}">Episode ${r.episode}<i><b style="width:${100*r.value/max}%"></b></i>${format(r.value)}</button>`).join('')}</div>
  ${current?`<div class="foot"><small>Snapshot · ${esc(current.checkpoint)}</small>
  ${(run.availableEpisodes?.includes(selected)||run.decisions.some(r=>r.episode===selected))?`<button data-episode="${selected}">Inspect training episode ${selected} →</button>`:'<p>No recording for this episode.</p>'}</div>
  <details><summary>Service by validation draw</summary>
  ${selectedValidation.map(r=>'<p>Seed '+esc(r.traffic_seed)+' · '+serviceCaption(r)+'</p>').join('')}</details>`:'<p>Validation results unavailable.</p>'}</div></div>
  <section class="box">
    <h2>Training evidence</h2>
    <p>${run.training.length} committed episodes of ${esc(run.config?.training?.episodes??'unknown')} planned ·
       ${count(run.learner.decisions)} committed decisions · one learner shown
       ${Number.isSafeInteger(run.learner.optimizer_updates)?' · '+count(run.learner.optimizer_updates)+' optimiser updates':''}.</p>
    ${training?'<p>Episode '+esc(training.episode)+' · traffic seed '+esc(training.traffic_seed)+' · '+serviceCaption(training)+'</p>':''}
    <p class="sub">Check learning updates, independent learner seeds and held-out coverage before drawing conclusions.</p>
  </section>
  <div class="box" id="final"></div>`;
  if($('#wb-long-chart')){
    const wrap=$('#wb-long-chart').parentElement;
    wrap.querySelector('.legend')?.remove();
    wrap.querySelector('p.sub')?.remove();
    wrap.className='wb-long';
    wrap.querySelector('.head').remove();
    window.renderCurves($('#wb-long-chart'),[{...run,name:names[index],index}]);
    const control=$('#wb-long-chart .cr-metric');
    if(control&&[...control.options].some(o=>o.value===metric)){
      control.value=metric;control.dispatchEvent(new Event('change'));
    }
    Workbench.bindComparisonURL($('#wb-long-chart'),true);
    const metricSelect=document.createElement('select');
    metricSelect.id='metric';metricSelect.setAttribute('aria-label','Validation metric');
    metricSelect.innerHTML=Object.entries(metrics).map(([v,t])=>'<option value="'+v+'">'+t+'</option>').join('');
    $('#validationHead').append(metricSelect);
  }
  if($('#jumpCheck'))$('#jumpCheck').onchange=e=>{selected=+e.target.value;overview();$('#jumpCheck').focus()};
  $('#metric').value=metric;
  $('#metric').onchange=e=>{metric=e.target.value;overview();$('#metric').focus()};
  view.querySelectorAll('[data-check],[data-episode]').forEach(el=>{
    el.onclick=()=>{
      if(el.dataset.check){selected=+el.dataset.check;overview();$('.pick[aria-pressed=true]').focus({preventScroll:true})}
      else{run.selectedEpisode=+el.dataset.episode;go(1)}
    };
    if(el.tagName==='g')el.onkeydown=e=>{if(['Enter',' '].includes(e.key)){e.preventDefault();el.onclick()}};
  });
  finalPanel();
  const p=run.provenance||{},runtime=p.runtime||{};
  const fields=[['Recorded start',run.started_at],['Source revision',p.source_revision],['Schema',p.schema_version],
    ['Python',runtime.python],['Platform',runtime.platform],['SUMO backend',runtime.sumo_backend],
    ...Object.entries(runtime.packages||{}),['Evidence ID',run.source],['Checkpoint',run.learner.checkpoint]];
  view.insertAdjacentHTML('beforeend','<details class="box provenance"><summary>Recorded software and source</summary><p>Values from the saved manifest. The evidence ID identifies this source and checkpoint.</p><dl>'+
    fields.map(([k,v])=>'<dt>'+esc(k)+'</dt><dd>'+esc(v==null?'Unknown':typeof v==='object'?JSON.stringify(v):v)+'</dd>').join('')+'</dl></details>');
}
const count = n => Number.isFinite(n) ? n.toLocaleString('en-US',{maximumFractionDigits:2}) : '—';
function serviceCounts(row) {
  const {scheduled,inserted,arrived}=row;
  const valid=[scheduled,inserted,arrived].every(Number.isSafeInteger)&&
    0<=arrived&&arrived<=inserted&&inserted<=scheduled;
  return valid ? {scheduled,inserted,arrived,notInserted:scheduled-inserted,unfinished:inserted-arrived,
    admission:scheduled?100*inserted/scheduled:null,completion:scheduled?100*arrived/scheduled:null} : {};
}
function serviceCaption(row) {
  const m=serviceCounts(row);
  return count(m.scheduled)+' scheduled · '+count(m.inserted)+' admitted · '+count(m.arrived)+' completed · '+
    count(m.notInserted)+' never admitted · '+count(m.unfinished)+' admitted without arrival';
}
function saveDraw(){
  const url=new URL(location.href);
  if(draw==='all')url.searchParams.delete('draw');else url.searchParams.set('draw',draw);
  history.replaceState(history.state,'',url);
}
function finalPanel(){
  const parent=$('#final');
  if(run.partialFinal?.length){
    parent.innerHTML='<h2>Final evaluation · incomplete</h2><p>Individual draws verified from evaluation.json. Coverage is incomplete.</p>'+
      run.partialFinal.map(r=>'<p>Traffic '+esc(r.traffic_seed)+' · '+format(r.vehicle_time_loss_s)+' veh·s in-network loss · '+serviceCaption(r)+'</p>').join('');
    return;
  }
  if(!run.final.length){parent.innerHTML='<h2>Final evaluation</h2>Held-out results unavailable.';return}
  const data=run.final.filter(r=>draw==='all'||String(r.traffic_seed)===draw);
  if(!data.length){
    parent.innerHTML='<h2>Held-out draw unavailable</h2><p>Seed '+esc(draw)+' is missing from this run. Check the evaluation file or choose the verified draws.</p><button id="resetDraw">Show available draws</button>';
    $('#resetDraw').onclick=()=>{draw='all';saveDraw();finalPanel();$('#draw')?.focus()};
    return;
  }
  const routesChecked=data.every(r=>r.routes_sha256&&['fixed','queue'].every(k=>r.routes_sha256===r.baselines[k].routes_sha256));
  const rows=[null,'fixed','queue'].map(key=>{
    const evidence=data.map(r=>({traffic_seed:r.traffic_seed,...(key?r.baselines[key]:r)}));
    const values=(source,k)=>source.every(r=>Number.isFinite(r[k]))?mean(source.map(r=>r[k])):null;
    const counts=evidence.map(serviceCounts);
    return {name:key?title(key):run.learner.algorithm.toUpperCase(),loss:values(evidence,'vehicle_time_loss_s'),
      queue:values(evidence,'mean_queue_vehicles'),teleports:values(evidence,'teleports'),
      collisions:values(evidence,'colliding_vehicles'),
      service:['scheduled','inserted','arrived','notInserted','unfinished'].map(k=>values(counts,k)),
      admission:values(counts,'admission'),completion:values(counts,'completion'),evidence};
  });
  const max=Math.max(...rows.map(r=>r.loss),1);
  parent.innerHTML=`<div class="head"><div><h2>Final evaluation ${help('The difference subtracts each baseline from the learner on the same traffic seed. Check service counts alongside time loss.')}</h2>
  <p class="sub">Held-out traffic · ${esc(run.learner.checkpoint)} · ${draw==='all'?'Mean per draw · '+data.length+' draws':'Single traffic draw'} · one learner</p></div>
  <div class="flex"><select id="draw" aria-label="Evaluation traffic"><option value="all">All ${run.final.length} traffic seeds</option>${run.final.map(r=>'<option value="'+esc(r.traffic_seed)+'">Seed '+esc(r.traffic_seed)+'</option>').join('')}</select>
  <button id="exportService">Export ${draw==='all'?'all draws':'seed '+esc(draw)} ↓</button></div></div>
  <p class="sub">${routesChecked?'Recorded route digests match across controllers.':'Some route digests are missing. The table shows descriptive outcomes and withholds differences.'} Lower recorded loss can reflect fewer admissions. ${draw==='all'?'Each draw has equal weight for this learner.':'These values describe one traffic draw for this learner.'}</p>
  <p class="sub service-pan">Scroll each table sideways for all measures. With a keyboard, focus the table and use the arrow keys.</p>
  <div class="scroll result-service-scroll" tabindex="0" role="region" aria-label="Held-out outcomes and service"><table class="results"><thead><tr>
    <th>Controller</th><th>In-network loss (veh·s)</th><th>Learner − baseline</th><th>Mean queue (veh)</th>
    <th>Scheduled</th><th>Admitted</th><th>Completed</th>
  </tr></thead><tbody>
  ${rows.map((r,i)=>`<tr><th scope="row">${esc(r.name)}</th><td><span class="bar"><b style="width:${100*r.loss/max}%"></b></span>${format(r.loss)}</td>
    <td>${i&&routesChecked?(rows[0].loss>r.loss?'+':'')+format(rows[0].loss-r.loss):'—'}</td><td>${format(r.queue)}</td>
    ${r.service.slice(0,3).map(n=>'<td>'+count(n)+'</td>').join('')}</tr>`).join('')}</tbody></table></div>
  <h3>Unfinished trips and safety</h3>
  <p class="sub">Admission and completion use all scheduled trips as the denominator. ${draw==='all'?'Each percentage is the mean of the individual draw percentages. Each draw counts equally.':''}</p>
  <div class="scroll result-service-scroll" tabindex="0" role="region" aria-label="Unfinished trips and safety"><table class="results"><thead><tr>
    <th>Controller</th><th>Never admitted</th><th>Admitted without arrival</th><th>Admission / completion (%)</th>
    <th>Teleports</th><th>Colliding vehicles</th>
  </tr></thead><tbody>
  ${rows.map(r=>`<tr><th scope="row">${esc(r.name)}</th>${r.service.slice(3).map(n=>'<td>'+count(n)+'</td>').join('')}<td>${count(r.admission)} / ${count(r.completion)}</td><td>${count(r.teleports)}</td><td>${count(r.collisions)}</td></tr>`).join('')}</tbody></table></div>
  <details><summary>Signal service by traffic draw</summary>
    ${rows.flatMap(r=>r.evidence.map(e=>{
      const s=e.signal_service;
      const phases=s?.seconds_by_phase;
      return '<p><strong>'+esc(r.name)+' · seed '+esc(e.traffic_seed)+'</strong> · '+
        (phases&&typeof phases==='object'&&!Array.isArray(phases)
          ? count(s.observed_seconds)+' s observed · '+count(s.forced_changes)+' forced changes · '+
            Object.entries(phases).map(([k,v])=>esc(k.replaceAll('_',' '))+' '+count(v)+' s').join(' · ')
          : 'Signal service unavailable in this artifact.')+'</p>';
    })).join('')}
  </details>`;
  $('#draw').value=draw;
  $('#draw').onchange=e=>{draw=e.target.value;saveDraw();finalPanel();$('#draw').focus()};
  $('#exportService').onclick=()=>{
    const artifact={format:'junctionrl.workbench.held-out',version:1,source:run.source,phase:'evaluation',
      learner:run.learner,config:run.config,routesVerified:routesChecked,draws:data};
    const url=URL.createObjectURL(new Blob([JSON.stringify(artifact,null,2)],{type:'application/json'}));
    const link=document.createElement('a');
    link.href=url;
    link.download='junctionrl-held-out.json';
    link.click();
    setTimeout(()=>URL.revokeObjectURL(url),1000);
  };
}
function failed(e){
  $('#toolbar').replaceChildren();$('#alerts').replaceChildren();
  view.innerHTML='<section class="box" role="alert"><h2>Cannot open this view</h2><p>'+esc(e.message)+'</p><p>Check that the local server is still running with the same workspace, then retry.</p><button id="retryView">Retry</button></section>';
  $('#retryView').onclick=()=>location.reload();
}
if(window.Workbench)Workbench.start();
else fetch('/runs').then(r=>r.json()).then(data=>{names=data;return openRun(0)}).catch(failed);
