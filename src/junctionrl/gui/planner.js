'use strict';
window.Planner=(()=>{
  const factors={
    'environment.decision_s':'Decision interval (s)',
    'environment.duration_s':'Episode duration (s)',
    'training.episodes':'Training episodes',
    'environment.reward':'Reward',
    'environment.demand':'Demand',
    'algorithm.inputs':'Input encoding'
  };
  const num=n=>Number.isFinite(n)?n.toLocaleString('en-US'):'—';
  const value=v=>v===undefined?'Unset':typeof v==='object'?JSON.stringify(v):String(v);
  const at=(obj,path)=>path.split('.').reduce((o,k)=>o?.[k],obj)??({
    'environment.decision_s':3,'environment.reward':'queue_sum','environment.demand':'balanced','algorithm.inputs':'traffic_v1'
  })[path];
  const bytes=n=>n>=1e9?num(n/1e9)+' GB':n>=1e6?num(n/1e6)+' MB':num(n)+' B';
  const cell=(label,note)=>'<div><strong>'+esc(label)+'</strong><small>'+esc(note)+'</small></div>';
  const line=(label,amount)=>'<div class="d-line"><span>'+esc(label)+'</span><b>'+esc(amount)+'</b></div>';
  function fields(container,api){
    const d=api.draft, config=d.config, training=config.training, rec=training.recording;
    const field=(path,label,list=false,desc='')=>{
      const raw=path==='workers'?d.workers:at(config,path);
      return `<label>${esc(label)}<input data-field="${path}" ${list?'type="text"':'type="number" min="1" step="1"'} value="${esc(list?raw.join(', '):raw)}">${desc?'<small>'+esc(desc)+'</small>':''}</label>`;
    };
    const choices={'environment.reward':api.caps.rewards,'environment.demand':api.caps.demands,'algorithm.inputs':api.caps.inputs};
    const {path,values}=d.comparison,base=path?at(config,path):null;
    const options=choices[path];
    container.innerHTML=`<div class="d-block box">
      <div class="head"><h2>Compare one factor ${help('Each alternative changes exactly one setting from the baseline draft. All learner and traffic seeds stay paired.')}</h2>
      <span class="tag" id="variantCount"></span></div>
      <div class="d-pair">
        <label>Variable<select id="factor" data-field="comparison.path">${Object.entries(factors).map(([k,v])=>'<option value="'+k+'" '+(path===k?'selected':'')+'>'+v+'</option>').join('')}</select></label>
        <div><b>Baseline</b><div class="d-static">${esc(value(base))}</div></div>
      </div>
      ${options?`<fieldset class="d-options" data-field="comparison.values" tabindex="-1"><legend>Alternatives</legend>${options.filter(v=>v!==base).map(v=>`<label><input type="checkbox" value="${esc(v)}" ${values.includes(v)?'checked':''}> ${esc(v)}</label>`).join('')}</fieldset>`:
        `<label class="d-alt">Alternative values <small>Up to five, comma separated</small><input data-field="comparison.values" id="alternatives" placeholder="${path==='environment.decision_s'?'e.g. 6, 12':'Enter values'}" value="${esc(values.join(', '))}"></label>`}
      <div id="matrix"></div>
      </div>
      <div class="d-block box"><h2>Replication & traffic ${help('Learner seeds control independent policy training. Traffic draws must be disjoint across training, validation and final evaluation.')}</h2>
      <p class="sub">Use comma-separated integers. Each variant shares these seeds.</p>
      <div class="d-pair">
        ${field('training.policy_seeds','Learner seeds',true)}
        ${field('training.traffic_seeds','Training traffic',true)}
        ${field('validation.traffic_seeds','Validation traffic',true)}
        ${field('evaluation.traffic_seeds','Held-out traffic',true)}
      </div></div>
      <div class="d-block box"><h2>Budget & recording</h2>
      <div class="d-pair">
        ${field('training.episodes','Episodes per learner')}
        ${field('training.checkpoint_every_episodes','Save every (episodes)')}
        <label>Recording profile<select data-field="training.recording.profile" id="profile">${['off','minimal','research','diagnostic'].map(v=>'<option '+((rec?.profile||'off')===v?'selected':'')+'>'+v+'</option>').join('')}</select></label>
        ${rec?field('training.recording.every_episodes','Record every (episodes)')+field('training.recording.byte_limit','Recording cap per learner (bytes)'):''}
      </div></div>
      <div class="d-block box"><h2>Execution preferences ${help('This local estimate stays outside the portable experiment. Changing workers leaves its ID and seeds unchanged.')}</h2>
      <div class="d-pair">${field('workers','Worker limit',false,'Local execution runs one variant at a time.')}
      <div><b>Deployment target</b><div class="d-static">Local CPU · serial</div></div></div></div>`;
    container.querySelector('#factor').onchange=e=>{
      api.change('comparison',{path:e.target.value,values:[]});fields(container,api);
    };
    const profile=container.querySelector('#profile');
    profile.onchange=()=>{
      api.change('training.recording',profile.value==='off'?undefined:{every_episodes:1,byte_limit:1000000,...rec,profile:profile.value});
      fields(container,api);
    };
    container.querySelectorAll('.d-options input').forEach(input=>input.onchange=()=>{
      api.change('comparison.values',[...container.querySelectorAll('.d-options input:checked')].map(el=>el.value));
    });
    container.querySelectorAll('input[data-field]').forEach(input=>input.oninput=()=>{
      const key=input.dataset.field;
      const v=input.type==='number'?Number(input.value):input.value.trim()===''?[]:input.value.split(',').map(s=>/^\s*-?\d+\s*$/.test(s)?Number(s):s.trim());
      api.change(key,v);
    });
  }
  function matrix(d,variants,summary){
    if(!summary)return '<p class="sub d-pad">Resolve the highlighted settings to calculate this comparison.</p>';
    const path=d.comparison.path;
    const peak=Math.max(...summary.rows.map(row=>row.steps));
    const showBars=variants.length>1&&new Set(summary.rows.map(row=>row.steps)).size>1;
    return `<div class="scroll"><table class="results d-table d-wide" ><thead><tr><th>Variant</th><th>${esc(factors[path])}</th><th>Decisions / ep.</th><th>Runs</th><th>Training (s)</th></tr></thead>
    <tbody>${variants.map((v,i)=>{
      const r=summary.rows[i];
      return `<tr><td>${esc(v.label)}</td><td><span class="${i?'d-changed':''}">${esc(value(at(v.config,path)))}</span></td><td>${showBars?'<span class="d-meter" aria-hidden="true"><i style="width:'+100*r.steps/peak+'%"></i></span>':''}${num(r.steps)}</td><td>${num(r.runs)}</td><td>${num(r.seconds)}</td></tr>`;
    }).join('')}</tbody></table></div>
    <p class="sub d-pad">Shared across variants · ${esc(d.config.environment.scenario)} · ${esc(d.config.algorithm.name.toUpperCase())} · matched seeds${path==='environment.demand'?'':' · '+esc(value(d.config.environment.demand))+' demand'}</p>
    ${variants.length>1&&path==='environment.decision_s'?'<p class="d-callout">Shorter intervals give the learner more action requests in the same simulated time. Check rollout length, batch size and discounting before comparing policies. Timing constraints can delay a switch.</p>':''}`;
  }
  function status(result){
    const issues=result.errors.concat(result.warnings);
    return `<div class="d-state ${result.errors.length?'d-bad':''}">${result.errors.length?'Check settings':'✓  Package checks passed'}</div>
      ${issues.map((e,i)=>`<button class="d-issue ${i>=result.errors.length?'d-warn':''}" data-fix="${esc(e.path)}">${esc(e.message)} ↗</button>`).join('')}`;
  }
  function workload(s){
    if(!s)return '<p class="sub d-pad">Workload pending valid settings.</p>';
    const parts=[['Training',s.seconds],['Checkpoint validation',s.validationSeconds],['Final validation',s.finalValidationSeconds],['Held-out learners',s.evaluationSeconds],['Held-out references',s.referenceSeconds]];
    const total=parts.reduce((a,p)=>a+p[1],0);
    return `<div class="d-totals">${cell(num(s.runs),s.runs===1?'Learner run':'Learner runs')}${cell(num(s.episodes),'Training episodes')}</div>
    <div class="d-large">${num(s.seconds)} s</div><small>Simulated training time</small>
    <div class="d-stack" aria-hidden="true">${parts.map(([,v])=>'<i style="width:'+100*v/total+'%"></i>').join('')}</div>
    ${parts.map(([n,v],i)=>'<div class="d-line"><span><i class="dot d-color-'+i+'"></i>'+n+'</span><b>'+num(v)+' s</b></div>').join('')}
    ${line('Total simulated',num(total)+' s')}
    <div class="foot">${line('Recording caps',bytes(s.recordingBytes))}${line('Total disk / wall time','Unknown')}</div>
    <p class="sub d-pad">Check free disk space before launching. Model and temporary files add to the recording budget.</p>`;
  }
  function changes(diff){
    return diff.length?`<div class="scroll"><table class="results d-table d-diff"><thead><tr><th>Setting</th><th>Before</th><th>After</th></tr></thead>
      <tbody>${diff.map(r=>'<tr><td>'+esc(r.path)+'</td><td>'+esc(value(r.before))+'</td><td><span class="d-changed">'+esc(value(r.after))+'</span></td></tr>').join('')}</tbody></table></div>`:'<p class="sub d-pad">The baseline matches the source configuration.</p>';
  }
  function portablePanel(d,result){
    const ready=!result.errors.length&&result.summary, variants=result.variants;
    const list=values=>{
      if(values.length<=12)return esc(values.join(', '));
      return '<details><summary>'+esc(values.slice(0,3).join(', '))+' … '+num(values.length)+' seeds</summary><div class="port-list">'+esc(values.join(', '))+'</div></details>';
    };
    return `<section class="box d-block port-panel" aria-labelledby="port-title">
      <div class="head"><h2 id="port-title">Portable study ${help('The ID follows the validated configurations, ordered seeds and package version. It excludes draft names, source locations and workers. Check a definition on another machine before restoring it.')}</h2>
        <span class="tag" id="definitionId">${ready?'Checking ID…':'Resolve settings'}</span></div>
      ${ready?`<p class="sub">${variants.length>1?'Matched across '+variants.length+' variants':'Explicit seeds'} · Order preserved</p>
      <div class="scroll" tabindex="0" role="region" aria-label="Seed lists by variant">
        <table id="seedMatrix" class="results d-table"><thead><tr><th scope="col">Seed group</th>${variants.map(v=>'<th scope="col">'+esc(v.label)+'</th>').join('')}</tr></thead>
        <tbody>${Portable.fields.map(([path,label])=>'<tr><th scope="row">'+label+'</th>'+variants.map(v=>'<td>'+list(Portable.at(v.config,path))+'</td>').join('')+'</tr>').join('')}</tbody></table>
      </div>`:''}
      <div class="port-pref"><b>Execution preferences</b> <span>Worker limit ${esc(d.workers)} · Local CPU · serial</span></div>
      <div class="d-actions"><button id="exportDefinition" disabled>Export definition</button><button id="checkDefinition">Check definition file</button></div>
      <p class="sub d-pad">Transfer settings with Export definition. To import, check the file and open a new draft. Workers stay local. Format v1 is for planning only. A sweep would generate new seeds.</p>
      <div id="definitionStatus" role="status"></div>
      <button id="restoreDefinition" hidden>Open as new draft</button>
    </section>`;
  }
  function review(d,source,result){
    const {summary:s,variants}=result;
    return `<div class="box d-block"><div class="head"><h2>Study review</h2><span class="tag">Before launch</span></div>
      <p class="sub">Revision ${d.revision} · ${esc(d.name)}</p>
      ${matrix(d,variants,s)}
      </div>
      ${window.Portable?portablePanel(d,result):''}
      <div class="box d-block"><h2>Source → baseline</h2>${changes(Study.diff(source.config,d.config))}</div>
      ${s?`<div class="box d-block"><h2>Planned learner runs ${help('One entry per variant and learner. A scheduler may group several learners in one job. The monitor shows actual execution state.')}</h2>
      <div class="scroll"><table class="results d-table d-wide"><thead><tr><th>Variant</th><th>Learner seed</th><th>Episodes</th><th>Decisions</th><th>Training (s)</th><th>State</th></tr></thead><tbody>
      ${s.jobs.map(j=>`<tr><td>${esc(j.variant)}</td><td>${num(j.seed)}</td><td>${num(j.episodes)}</td><td>${num(j.decisions)}</td><td>${num(j.seconds)}</td><td>Planned</td></tr>`).join('')}</tbody></table></div>
      <details class="d-pad"><summary>How the estimate is calculated</summary>
      <p>${num(s.episodes)} training episodes, ${num(s.validationEpisodes)} checkpoint validation draws and ${num(s.finalValidationEpisodes)} final validation draws. Held-out evaluation covers ${num(s.evaluationEpisodes)} learner and ${num(s.referenceEpisodes)} fixed or queue reference draws. Multiply each count by the variant horizon. Rollout boundaries can delay checkpoints or extend training.</p></details></div>
      <details class="box d-block"><summary>Resolved package configurations</summary><pre>${esc(JSON.stringify(variants,null,2))}</pre></details>`:''}`;
  }
  function report(d,r,caps,source){
    const s=r.summary;
    const c=r.variants[0].config;
    const total=s.seconds+s.validationSeconds+s.finalValidationSeconds+s.evaluationSeconds+s.referenceSeconds;
    return ['JunctionRL study review',d.name+' · revision '+d.revision,'Source '+d.source,'Package '+caps.version,
    'Plan snapshot. Local jobs run serially. Worker limit '+d.workers,
    'Source learner '+source.learner.algorithm.toUpperCase()+' · seed '+source.learner.seed+' · '+source.learner.checkpoint,
    '', 'Baseline settings',c.environment.scenario+' · '+value(c.environment.demand)+' demand · '+c.environment.duration_s+' s per episode',
    c.algorithm.name.toUpperCase()+' · '+c.algorithm.inputs+' inputs · '+c.environment.reward+' reward',
    'Learner seeds '+c.training.policy_seeds.join(', '),
    'Training traffic '+c.training.traffic_seeds.join(', '),
    'Validation traffic '+c.validation.traffic_seeds.join(', '),
    'Held-out traffic '+c.evaluation.traffic_seeds.join(', '),
    '', 'Source to baseline', ...Study.diff(source.config,d.config).map(c=>c.path+'  '+value(c.before)+' → '+value(c.after)),
    '', 'Workload',s.runs+' learner runs · '+s.episodes+' training episodes · '+s.seconds+' simulated training seconds',
    s.validationSeconds+' checkpoint validation seconds · '+s.finalValidationSeconds+' final validation seconds',
    s.evaluationSeconds+' held-out learner seconds · '+s.referenceSeconds+' held-out reference seconds',
    total+' simulated seconds in all phases · '+s.decisions+' scheduled training decisions',
    'Recording allowance '+s.recordingBytes+' bytes. Total disk and wall time unknown.',
    'Estimates assume the requested episode and checkpoint boundaries. Rollouts can overrun them.',
    '', 'Variants',...r.variants.map((v,i)=>v.label+' · '+d.comparison.path+' = '+value(at(v.config,d.comparison.path))+' · '+s.rows[i].steps+' decisions per episode'),
    ...(r.variants.length>1&&d.comparison.path==='environment.decision_s'?['Changing frequency changes decision exposure. Review rollouts, batch size and discounting.']:[]),
    '', 'Planned learner runs',...s.jobs.map(j=>j.variant+' · learner '+j.seed+' · '+j.episodes+' episodes · '+j.seconds+' s'),
    '',...r.warnings.map(w=>'Note · '+w.message)].join('\n');
  }
  return {fields,matrix,status,workload,changes,review,report,num};
})();
