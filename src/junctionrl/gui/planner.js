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
    const field=(path,label,list=false,desc='',min=1)=>{
      const raw=path==='workers'?d.workers:at(config,path);
      return `<label>${esc(label)}<input data-field="${path}" ${list?'type="text"':'type="number" min="'+min+'" step="1"'} value="${esc(list?raw.join(', '):raw??'')}">${desc?'<small>'+esc(desc)+'</small>':''}</label>`;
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
        ${rec?field('training.recording.every_episodes','Record every (episodes)',false,'One records every completed episode.')+field('training.recording.byte_limit','Recording cap per learner (bytes)',false,'Optional. Leave blank to use free-space protection alone. An explicit cap can stop the run.',65536):''}
      </div></div>
      <div class="d-block box"><h2>Execution preferences ${help('This local estimate stays outside the portable experiment. Changing workers leaves the scientific definition ID and seeds unchanged. The local approval includes this worker count.')}</h2>
      <div class="d-pair">${field('workers','Worker limit',false,'CPU learners within each variant can run concurrently. Variants run in order.')}
      <div><b>Deployment target</b><div class="d-static">Local CPU</div></div></div></div>`;
    container.querySelector('#factor').onchange=e=>{
      api.change('comparison',{path:e.target.value,values:[]});
      fields(container,api);
      container.querySelector('#factor').focus({preventScroll:true});
    };
    const profile=container.querySelector('#profile');
    profile.onchange=()=>{
      const previous=config.training.recording;
      if(previous)api.keepRecording(previous);
      api.change('training.recording',profile.value==='off'?undefined:{every_episodes:1,
        ...(previous||api.getRecording()),profile:profile.value});
      fields(container,api);
      container.querySelector('#profile').focus({preventScroll:true});
    };
    container.querySelectorAll('.d-options input').forEach(input=>input.onchange=()=>{
      api.change('comparison.values',[...container.querySelectorAll('.d-options input:checked')].map(el=>el.value));
    });
    container.querySelectorAll('input[data-field]').forEach(input=>input.oninput=()=>{
      const key=input.dataset.field;
      const v=input.type==='number'?
        input.value===''&&key.endsWith('.byte_limit')&&!input.validity.badInput?undefined:
          Number.isFinite(input.valueAsNumber)?input.valueAsNumber:null:
        input.value.trim()===''?[]:input.value.split(',').map(s=>/^\s*-?\d+\s*$/.test(s)?Number(s):s.trim());
      api.change(key,v);
    });
  }
  function matrix(d,variants,summary){
    if(!summary)return '<p class="sub d-pad">Resolve the highlighted settings to calculate this comparison.</p>';
    const path=d.comparison.path;
    const peak=Math.max(...summary.rows.map(row=>row.steps));
    const showBars=variants.length>1&&summary.rows.every(row=>Number.isFinite(row.steps))&&new Set(summary.rows.map(row=>row.steps)).size>1;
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
  function recording(s){
    if(s.uncappedRecording)return s.explicitRecordingBytes?'Uncapped and '+bytes(s.explicitRecordingBytes)+' in explicit limits':'Enabled · no explicit cap';
    return s.recordingBytes?bytes(s.recordingBytes)+' explicit limit':'Disabled';
  }
  function workload(s){
    if(!s)return '<p class="sub d-pad">Workload pending valid settings.</p>';
    const parts=[['Training',s.seconds],['Checkpoint validation',s.validationSeconds],['Final validation',s.finalValidationSeconds],['Held-out learners',s.evaluationSeconds],['Held-out references',s.referenceSeconds]];
    const total=parts.every(([,n])=>Number.isFinite(n))?parts.reduce((a,p)=>a+p[1],0):null;
    return `<div class="d-totals">${cell(num(s.runs),s.runs===1?'Learner run':'Learner runs')}${cell(num(s.episodes),s.sharedExposure?'Completed episodes forecast':'Requested training episodes')}</div>
    <div class="d-large">${num(s.seconds)} s</div><small>Simulated training time</small>
    ${total?`<div class="d-stack" aria-hidden="true">${parts.map(([,v])=>'<i style="width:'+100*v/total+'%"></i>').join('')}</div>`:''}
    ${parts.map(([n,v],i)=>'<div class="d-line"><span><i class="dot d-color-'+i+'"></i>'+n+'</span><b>'+num(v)+' s</b></div>').join('')}
    ${line('Total simulated',num(total)+' s')}
    <div class="foot">${line('Recording',recording(s))}${line('Total disk / wall time','Unknown')}</div>
    <p class="sub d-pad">Launch checks free space on output and temporary volumes. Recording limits exclude other outputs.</p>`;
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
      <div class="port-pref"><b>Execution preferences</b> <span>Worker limit ${esc(d.workers)} · Local CPU</span></div>
      <div class="d-actions"><button id="exportDefinition" disabled>Export definition</button><button id="checkDefinition">Check definition file</button></div>
      <p class="sub d-pad">Transfer settings with Export definition. To import, check the file and open a new draft. Workers stay local. Format v1 is for planning only. A sweep would generate new seeds.</p>
      <div id="definitionStatus" role="status"></div>
      <button id="restoreDefinition" hidden>Open as new draft</button>
    </section>`;
  }

  function reviewedControls(plan,i){
    const inputs=plan.observationControls?.[i],reward=plan.rewardControls?.[i],reference=plan.referenceControls?.[i];
    if(!inputs&&!reward&&!reference)return '';
    const profile=inputs?.profile, weighted=reward?.combination, timing=reference?.signalTiming;
    const words=value=>typeof value==='string'?value.replaceAll('_',' '):'Unavailable';
    const seconds=value=>Number.isFinite(value)?num(value)+' s':'Unavailable';
    const fields=profile?.fields?.map(name=>words(name)+' ('+words(profile.units?.[name])+')').join(' → ');
    const rows=[
      ...(inputs?[['Observation encoding',profile?'Custom '+inputs.encoding:inputs.encoding]]:[]),
      ...(profile?[['Fields in order',fields],['History',num(profile.history)+' frames, '+words(profile.frameOrder)],
        ['Frame width',num(profile.frameWidth)],['Effective stacked width',num(profile.observationWidth)],
        ['Reset padding',words(profile.resetPadding)]]:[]),
      ...(reward?[['Reward',weighted?'Weighted combination':words(reward.name)]]:[]),
      ...(reference?[['Fixed-reference green threshold',seconds(reference.fixedGreenSeconds)],
        ['Reference request interval',seconds(reference.requestSeconds)]]:[]),
      ...(timing?[['Minimum green',seconds(timing.minimum_green_s)],['Maximum green',
        timing.maximum_green_s===null?'No forced maximum':seconds(timing.maximum_green_s)],
        ['Amber',seconds(timing.amber_s)],['All red',seconds(timing.all_red_s)]]:[])
    ];
    return `<div class="d-reviewed-controls"><h3>Reviewed scientific settings</h3>
      <div class="d-pair">${rows.map(([label,value])=>line(label,value??'Unavailable')).join('')}</div>
      ${weighted?`<p class="sub">${esc(weighted.aggregation)} ${esc(weighted.scaling)}</p><ul>
        ${weighted.terms.map(term=>`<li><b>${esc(term.weight)} × ${esc(words(term.name))}</b> · ${esc(term.equation)}
          ${Object.keys(term.parameters??{}).length?' · '+esc(JSON.stringify(term.parameters)):''}</li>`).join('')}</ul>`:''}
      ${reference?.note?`<p class="sub">${esc(reference.note)}${reference.queueFallsBackToFixed?' The queue reference can fall back to the fixed reference.':''}</p>`:''}</div>`;
  }

  function exposureSummary(result){
    const {exposure,variants}=result;
    if(!Array.isArray(exposure)||!exposure.length)return '';
    const nullable=(value,unit='')=>Number.isFinite(value)?num(value)+unit:'Unavailable';
    return '<section class="box d-block"><h2>Effective experiment exposure</h2><p class="sub">Package preview for a fresh uninterrupted run. Actual continuation and elapsed time depend on execution.</p>'+
      exposure.map((e,i)=>{
        const {episode,training,learning,checkpoints,validation,evaluation,reward,discount}=e;
        const end=checkpoints.boundaries?.at(-1);
        const half=discount.half_life_status==='infinite'?'No decay':discount.half_life_status==='instant'?'Immediate':nullable(discount.half_life_s_at_full_hold,' s');
        const fields=[
          ['Decision hold',nullable(episode.decision_s,' s')],['Last hold',nullable(episode.final_hold_s,' s')],
          ['Rollout size',nullable(learning.rollout_decisions)],['Batch · configured / effective',nullable(learning.configured_batch_size)+' / '+nullable(learning.effective_batch_size)],
          ['Warm-up decisions',nullable(learning.exploration_warmup_decisions)],['Learner training calls',nullable(learning.training_calls_per_learner)],
          ['Distinct / repeated requested traffic episodes',nullable(training.distinct_requested_traffic_seeds_per_learner)+' / '+nullable(training.repeated_requested_episodes_per_learner)],
          ['Overshoot decisions per learner',nullable(training.overshoot_decisions_per_learner)],
          ['Checkpoint count per learner',nullable(checkpoints.count_per_learner)],
          ['Final save · episodes + partial decisions',end?num(end.completed_episodes)+' + '+num(end.partial_episode_decisions):'Unavailable'],
          ['Validation · checkpoint / final',nullable(validation.retained_checkpoints.episodes)+' / '+nullable(validation.final.episodes)],
          ['Held-out · learners / references',nullable(evaluation.learned.episodes)+' / '+nullable(evaluation.total.episodes-evaluation.learned.episodes)],
          ['Reward units',reward.decision_reward_units?.replaceAll('_',' ')||'Unavailable'],
          ['Effective inputs',result.observationControls?.[i]?.profile?'Custom raw profile':variants[i]?.config.algorithm.inputs||'raw'],
          ['Gamma per full hold',nullable(discount.gamma_per_decision)],['Discount half-life',half]
        ];
        const checkpointsText=checkpoints.boundaries?.map(row=>num(row.completed_episodes)+' ep'+
          (row.partial_episode_decisions?' + '+num(row.partial_episode_decisions)+' decisions':'')).join(' · ');
        return `<details class="d-pad d-exposure"><summary>${esc(variants[i]?.label||'Variant '+(i+1))} · ${esc(learning.zero_training_calls_possible?'No learner training calls':'Show effective settings')}</summary>
          <div class="d-pair">${fields.map(([label,value])=>line(label,value)).join('')}</div>
          ${checkpointsText?`<p class="sub">Save boundaries · ${esc(checkpointsText)}${checkpoints.omitted_boundaries_per_learner?' · '+num(checkpoints.omitted_boundaries_per_learner)+' intermediate boundaries omitted from this preview':''}</p>`:''}
          <p class="sub">${esc(reward.decision_reward_aggregation||'Reward formula unavailable in preview.')}</p>${reviewedControls(result,i)}</details>`;
      }).join('')+'</section>';
  }
  function review(d,source,result){
    const {summary:s,variants}=result;
    return `<div class="box d-block"><div class="head"><h2>Study review</h2><span class="tag">Before launch</span></div>
      <p class="sub" id="reviewDraftLabel">Revision ${d.revision} · ${esc(d.name)}</p>
      ${matrix(d,variants,s)}
      </div>
      ${window.Portable?portablePanel(d,result):''}
      ${s?`<section class="box d-block"><h2>Execution capacity</h2><div class="d-pair">
        ${line('Requested learner worker ceiling',num(d.workers))}
        ${line('Effective learner concurrency',num(result.effectiveWorkers))}
        ${line('Volume reserve',result.storage?.ready===true?'Headroom check passed':result.storage?.ready===false?'Insufficient or unavailable':'Check at local review')}
        ${line('Admission to queue','After explicit approval')}</div><p class="sub">Headroom is sampled. Queueing does not guarantee future free space or reserve disk capacity.</p></section>`:''}
      ${exposureSummary(result)}
      <div class="box d-block"><h2>Source → baseline</h2>${changes(Study.diff(source.config,d.config))}</div>
      ${s?`<div class="box d-block"><h2>Planned learner runs ${help('One entry per variant and learner. A scheduler may group several learners in one job. The monitor shows actual execution state.')}</h2>
      <div class="scroll"><table class="results d-table d-wide"><thead><tr><th>Variant</th><th>Learner seed</th><th>Episodes</th><th>Decisions</th><th>Training (s)</th><th>State</th></tr></thead><tbody>
      ${s.jobs.map(j=>`<tr><td>${esc(j.variant)}</td><td>${num(j.seed)}</td><td>${num(j.episodes)}</td><td>${num(j.decisions)}</td><td>${num(j.seconds)}</td><td>Planned</td></tr>`).join('')}</tbody></table></div>
      <details class="d-pad"><summary>How the estimate is calculated</summary>
      <p>${num(s.episodes)} ${s.sharedExposure?'completed training episodes, plus any partial final rollout':'requested training episodes'}, ${num(s.validationEpisodes)} checkpoint validation draws and ${num(s.finalValidationEpisodes)} final validation draws. Held-out evaluation covers ${num(s.evaluationEpisodes)} learner and ${num(s.referenceEpisodes)} fixed or queue reference draws.</p></details></div>
      <details class="box d-block"><summary>Resolved package configurations</summary><pre>${esc(JSON.stringify(variants,null,2))}</pre></details>`:''}`;
  }
  function report(d,r,caps,source){
    const s=r.summary;
    const c=r.variants[0].config;
    const parts=[s.seconds,s.validationSeconds,s.finalValidationSeconds,s.evaluationSeconds,s.referenceSeconds];
    const total=parts.every(Number.isFinite)?parts.reduce((a,b)=>a+b,0):null;
    return ['JunctionRL study review',d.name+' · revision '+d.revision,'Source '+d.source,'Package '+caps.version,
    'Plan snapshot. Local CPU learner worker limit '+d.workers,
    'Source learner '+source.learner.algorithm.toUpperCase()+' · seed '+source.learner.seed+' · '+source.learner.checkpoint,
    '', 'Baseline settings',c.environment.scenario+' · '+value(c.environment.demand)+' demand · '+c.environment.duration_s+' s per episode',
    c.algorithm.name.toUpperCase()+' · '+c.algorithm.inputs+' inputs · '+c.environment.reward+' reward',
    'Learner seeds '+c.training.policy_seeds.join(', '),
    'Training traffic '+c.training.traffic_seeds.join(', '),
    'Validation traffic '+c.validation.traffic_seeds.join(', '),
    'Held-out traffic '+c.evaluation.traffic_seeds.join(', '),
    '', 'Source to baseline', ...Study.diff(source.config,d.config).map(c=>c.path+'  '+value(c.before)+' → '+value(c.after)),
    '', 'Workload',num(s.runs)+' learner runs · '+num(s.episodes)+' training episodes · '+num(s.seconds)+' simulated training seconds',
    num(s.validationSeconds)+' checkpoint validation seconds · '+num(s.finalValidationSeconds)+' final validation seconds',
    num(s.evaluationSeconds)+' held-out learner seconds · '+num(s.referenceSeconds)+' held-out reference seconds',
    num(total)+' simulated seconds in all phases · '+num(s.decisions)+' effective training decisions',
    'Recording allowance: '+recording(s)+'. Total disk and wall time unknown.',
    s.sharedExposure?'Exposure assumes fresh uninterrupted training and includes any full rollout across the target boundary.':
      'Shared exposure preview unavailable. These counts show requested training and nominal checkpoint boundaries.',
    '', 'Variants',...r.variants.map((v,i)=>v.label+' · '+d.comparison.path+' = '+value(at(v.config,d.comparison.path))+' · '+s.rows[i].steps+' decisions per episode'),
    ...(r.variants.length>1&&d.comparison.path==='environment.decision_s'?['Changing frequency changes decision exposure. Review rollouts, batch size and discounting.']:[]),
    '', 'Planned learner runs',...s.jobs.map(j=>j.variant+' · learner '+j.seed+' · '+j.episodes+' episodes · '+j.seconds+' s'),
    '',...r.warnings.map(w=>'Note · '+w.message)].join('\n');
  }
  return {fields,matrix,status,workload,changes,review,reviewedControls,report,num};
})();
