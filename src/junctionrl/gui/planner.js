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
  const referenceNames={fixed:'Fixed',queue:'Queue',webster:'Webster',
    detector_actuated:'Detector-actuated',max_pressure:'Max-pressure'};
  const inputName=id=>id==='traffic_v1'?'Scaled traffic and stage indicators (traffic_v1)':id==='raw'?'Raw observation (raw)':id;
  const rewardName=id=>id==='queue_sum'?'Negative accumulated queue (queue_sum)':id==='queue_squared'?'Negative accumulated squared queues (queue_squared)':id?.replaceAll('_',' ');
  const referenceName=id=>referenceNames[id]??id;
  const dropoutFields={lane_id:'Incoming queue lane',seed:'Fault seed',start_s:'Window start (s)',
    end_s:'Window end (s)',duration_s:'Dropout duration (s)'};
  const dropoutHelp={
    lane_id:'The SUMO ID of the lane whose queue reading will be set to zero during the fault.',
    seed:'Chooses a repeatable start time inside the window. Keep it the same when comparing controllers.',
    start_s:'Earliest time the fault can begin, in seconds from the start of the episode.',
    end_s:'Latest time the fault can end, in seconds from the start of the episode.',
    duration_s:'How long the faulty reading lasts. It must fit inside the window.'
  };
  function evaluationFields(api){
    const catalogue=api.caps.evaluationControls;
    if(!catalogue)return '';
    const {evaluation,environment}=api.config;
    const selected=evaluation.reference_controllers??{};
    const preset=catalogue.benchmark?.config;
    const sameBenchmark=preset?.environment.scenario===environment.scenario;
    const defaults=sameBenchmark?preset.evaluation.reference_controllers??{}:{};
    const references=Object.entries(catalogue.referenceControllers??{}).map(([id,info])=>{
      const available=Object.hasOwn(selected,id)||Object.hasOwn(defaults,id)||info.defaults||api.restoreEvaluation('reference:'+id);
      return `<label><input type="checkbox" data-reference="${esc(id)}" data-field="evaluation.reference_controllers.${esc(id)}" ${Object.hasOwn(selected,id)?'checked':''}
        ${available?'':'disabled'}> ${esc(info.label??referenceName(id))}
        <small>${esc(available?info.description:'Select the benchmark preset for its reviewed geometry and settings.')}</small></label>`;
    }).join('');
    const fault=evaluation.detector_dropout;
    const lanes=api.caps.scenarios[environment.scenario]?.incoming_lanes;
    const controls=fault?`<div class="d-pair">${Object.entries(dropoutFields).map(([key,label])=>
      `<div><label for="dropout-${key}">${esc(label)}</label> ${help(dropoutHelp[key])}
        ${key==='lane_id'&&lanes?.length?`<select id="dropout-lane_id" data-dropout="lane_id" data-field="evaluation.detector_dropout.lane_id">
          <option value="">Choose a lane…</option>
          ${[...new Set([...lanes,...(fault.lane_id?[fault.lane_id]:[])])].map(lane=>`<option ${lane===fault.lane_id?'selected':''} value="${esc(lane)}">${esc(lane)}</option>`).join('')}</select>`:
        `<input id="dropout-${key}" data-dropout="${key}" data-field="evaluation.detector_dropout.${key}"
        ${key==='lane_id'?'type="text"':'type="number" step="1" min="'+(['duration_s','end_s'].includes(key)?1:0)+'"'}
        value="${esc(fault[key])}">`}</div>`).join('')}</div>`:'';
    return `<div class="d-block box"><h2>Held-out evaluation ${help('Tests the finished controller on traffic it did not train on. The clean run and the sensor fault run use the same saved controller and traffic.')}</h2>
      <fieldset class="d-evaluation-options" data-field="evaluation.reference_controllers" tabindex="-1">
        <legend>Reference controllers</legend><p class="sub">Fixed and Queue are included in every evaluation. Additional references require vehicle-only traffic, one-second decisions in every variant and a finite maximum green.</p>${references}
      </fieldset>
      <fieldset data-field="evaluation.detector_dropout" tabindex="-1"><legend>Observation stress test</legend>
        <label><input type="checkbox" id="detectorDropout" ${fault?'checked':''}> ${esc(catalogue.detectorDropout?.label??'Detector dropout')}</label>
        <p class="sub">${esc(catalogue.detectorDropout?.description??'Replay a seeded dropout of one incoming-lane queue observation, paired with a clean evaluation.')}</p>
        ${controls}${fault?'<p class="sub">Times start at zero. The window includes the start and excludes the end. The seed determines where the dropout begins inside the window. The affected queue observation receives 0.</p>':''}
      </fieldset><div id="d-evaluation-preview" aria-live="polite"></div></div>`;
  }
  function bindEvaluation(container,api,rerender){
    const catalogue=api.caps.evaluationControls;
    if(!catalogue)return;
    for(const input of container.querySelectorAll('[data-reference]')){
      const id=input.dataset.reference;
      input.onchange=()=>{
        const current=api.config.evaluation.reference_controllers??{};
        const next={...current};
        if(input.checked){
          const preset=catalogue.benchmark?.config;
          const defaults=preset?.environment.scenario===api.config.environment.scenario?
            preset.evaluation.reference_controllers?.[id]:undefined;
          next[id]=api.restoreEvaluation('reference:'+id)??defaults??catalogue.referenceControllers[id].defaults;
        }else{
          api.keepEvaluation('reference:'+id,current[id]);
          delete next[id];
        }
        api.change('evaluation.reference_controllers',Object.keys(next).length?next:undefined);
      };
    }
    const toggle=container.querySelector('#detectorDropout');
    toggle.onchange=()=>{
      const previous=api.config.evaluation.detector_dropout;
      if(previous)api.keepEvaluation('dropout',previous);
      const preset=catalogue.benchmark?.config;
      const settings=preset?.environment.scenario===api.config.environment.scenario?preset.evaluation.detector_dropout:undefined;
      const end=api.config.environment.duration_s;
      api.change('evaluation.detector_dropout',toggle.checked?api.restoreEvaluation('dropout')??settings??{
        lane_id:'',seed:1,start_s:0,end_s:end,duration_s:Math.min(end,api.config.environment.decision_s??3),fallback:0
      }:undefined);
      rerender('#detectorDropout');
    };
    for(const input of container.querySelectorAll('[data-dropout]')){
      input.oninput=()=>api.change(input.dataset.field,input.type!=='number'?input.value:
        Number.isFinite(input.valueAsNumber)?input.valueAsNumber:null);
    }
  }
  function fields(container,api){
    const d=api.draft, config=d.config, training=config.training, rec=training.recording;
    const field=(path,label,list=false,desc='',min=1)=>{
      const raw=path==='workers'?d.workers:path==='training.recording.every_episodes'&&!Object.hasOwn(rec,'every_episodes')?1:at(config,path);
      return `<div><label for="plan-${path}">${esc(label)}</label>
        ${desc?`<p class="d-field-hint" id="hint-${path}">${esc(desc)}</p>`:''}
        <input id="plan-${path}" data-field="${path}" ${list?'type="text"':'type="number" min="'+min+'" step="1"'}
        ${desc?`aria-describedby="hint-${path}${list?' d-seed-format':''}"`:''}
        value="${esc(list?raw.join(', '):raw??'')}" ${path.endsWith('.byte_limit')?'placeholder="No explicit limit"':''}></div>`;
    };
    const benchmark=api.caps.evaluationControls?.benchmark?.config;
    const onBenchmark=config.environment.scenario===benchmark?.environment.scenario;
    const demandOptions=onBenchmark?['tempe_observed']:api.caps.demands.filter(v=>v!==benchmark?.environment.demand);
    const choices={'environment.reward':api.caps.rewards,'environment.demand':demandOptions,'algorithm.inputs':api.caps.inputs};
    const {path,values}=d.comparison,base=path?at(config,path):null;
    const options=choices[path];
    container.innerHTML=`<nav class="d-jump" aria-label="Study settings">
      <button data-edit="comparison.path">Alternatives</button>
      <button data-edit="training.policy_seeds">Seeds</button>
      ${api.caps.evaluationControls?'<button data-edit="evaluation.reference_controllers">Evaluation</button>':''}
      <button data-edit="training.episodes">Budget</button>
      <button data-edit="training.recording.profile">Recording</button>
      <button data-edit="workers">Workers</button>
    </nav><div class="d-block box">
      <div class="head"><h2>Compare one factor ${help('Try different values for one setting. The rest of the draft stays the same, including the traffic and learner seeds.')}</h2>
      <span class="tag" id="variantCount"></span></div>
      <p class="sub">Leave alternatives empty for a single study. Changing the setting clears its alternatives.</p>
      <div class="d-pair">
        <div><label for="factor">Setting to compare</label> ${help('Pick the one setting you want to change between runs.')}
          <select id="factor" data-field="comparison.path">${Object.entries(factors).filter(([k])=>!onBenchmark||k!=='environment.demand'||k===path).map(([k,v])=>'<option value="'+k+'" '+(path===k?'selected':'')+'>'+v+'</option>').join('')}</select></div>
        <div><b>Baseline</b><div class="d-static">${esc(value(base))}</div></div>
      </div>
      ${options?`<fieldset class="d-options" data-field="comparison.values" tabindex="-1"><legend>Alternatives</legend>${[...new Set([...options,...values])].filter(v=>v!==base||values.includes(v)).map(v=>`<label><input type="checkbox" value="${esc(v)}" ${values.includes(v)?'checked':''}> ${esc(v)}${v===base?' (now the baseline)':''}</label>`).join('')}</fieldset>`:
        `<div class="d-alt"><label for="alternatives">Alternative values for ${esc(factors[path]??'selected setting')}</label>
          <p class="d-field-hint" id="hint-alternatives">Enter up to five different whole numbers separated by commas. Each value adds a variant with the same seeds.</p>
          <input data-field="comparison.values" id="alternatives" aria-describedby="hint-alternatives" placeholder="${path==='environment.decision_s'?'e.g. 6, 12':'Enter values'}" value="${esc(values.join(', '))}"></div>`}
      <div id="matrix"></div>
      </div>
      <div class="d-block box"><h2>Learners and traffic ${help('Learner seeds start separate training runs. Traffic seeds pick repeatable arrival schedules. Use different traffic seeds for training, validation and final testing.')}</h2>
      <p id="d-seed-format" class="sub">A seed is a repeatable starting value. For example, learner seed 11 starts one learner. Use distinct whole numbers of 0 or more separated by commas. Training, validation and held-out traffic must use different numbers. Each variant shares the same seeds in the same order.</p>
      <div class="d-pair">
        ${field('training.policy_seeds','Learner seeds',true,'Enter one seed per independently trained learner. Use more than one to see how sensitive training is to the starting choices.')}
        ${field('training.traffic_seeds','Training traffic',true,'Arrival schedules the learner trains on, in order. The list starts over if you run more episodes than you have seeds.')}
        ${field('validation.traffic_seeds','Validation traffic',true,'Separate arrival schedules for checking saved checkpoints as training progresses.')}
        ${field('evaluation.traffic_seeds','Held-out traffic',true,'Fresh arrival schedules for comparing the finished learner and reference controllers. Keep them out of training and validation.')}
      </div></div>
      ${evaluationFields(api)}
      <div class="d-block box"><h2>Budget & recording</h2>
      <div class="d-pair">
        ${field('training.episodes','Episodes per learner',false,'How many episodes each learner should train on. Training can finish slightly later to complete the current group of decisions.')}
        ${field('training.checkpoint_every_episodes','Save every (episodes)',false,'How often to save the learner. Each save waits for the current group of training decisions to finish.')}
        <div><label for="profile">Recording detail</label> ${help('Off skips decision recordings. Minimal saves actions and signals. Research adds measurements for the Inspector. Diagnostic saves more detail and takes more space.')}
          <select data-field="training.recording.profile" id="profile">${['off','minimal','research','diagnostic'].map(v=>'<option '+((rec?(rec.profile??'research'):'off')===v?'selected':'')+'>'+v+'</option>').join('')}</select></div>
        ${rec?field('training.recording.every_episodes','Record every (episodes)',false,'Use 1 to record every episode, or 5 to record every fifth episode. Inspector needs the research profile and native observations.')+field('training.recording.byte_limit','Recording cap per learner (bytes)',false,'An optional cap for decision recordings. Training stops if a recording would exceed it. Enter at least 65,536 bytes or leave blank for free-space protection only.',65536):''}
      </div></div>
      <div class="d-block box"><h2>Local execution</h2>
      <div class="d-pair">${field('workers','Worker limit',false,'Maximum number of learners to run at once on this computer. Each variant finishes before the next starts. Start with 1 if memory is tight.')}
      <div><b>Deployment target</b><div class="d-static">Local CPU</div></div></div>
      <div class="d-actions d-pad"><button class="primary" id="studyNext">Review study →</button><span class="sub">Check the plan before launch. Proposals are optional.</span></div></div>`;
    container.querySelector('#studyNext').onclick=api.requestReview;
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
    container.querySelectorAll('input[data-field]:not([data-dropout],[data-reference])').forEach(input=>input.oninput=()=>{
      const key=input.dataset.field;
      const v=input.type==='number'?
        input.value===''&&key.endsWith('.byte_limit')&&!input.validity.badInput?undefined:
          Number.isFinite(input.valueAsNumber)?input.valueAsNumber:null:
        input.value.trim()===''?[]:input.value.split(',').map(s=>/^\s*-?\d+\s*$/.test(s)?Number(s):s.trim());
      api.change(key,v);
    });
    bindEvaluation(container,api,selector=>{
      fields(container,api);
      container.querySelector(selector).focus({preventScroll:true});
    });
  }
  function matrix(d,variants,summary,result={}){
    const timing=variants.length>1&&d.comparison.path==='environment.decision_s';
    const duration=n=>Number.isFinite(n)?num(n)+' s':'Unavailable';
    function clocks(i){
      if(!timing)return '';
      const discount=result.exposure?.[i]?.discount;
      const half=discount?.half_life_status==='infinite'?'No decay':discount?.half_life_status==='instant'?'Immediate':duration(discount?.half_life_s_at_full_hold);
      return '<td>'+half+'</td><td>'+duration(result.referenceControls?.[i]?.requestSeconds)+'</td>';
    }
    if(!summary)return '<p class="sub d-pad">Resolve the highlighted settings to calculate this comparison.</p>';
    const path=d.comparison.path;
    const peak=Math.max(...summary.rows.map(row=>row.steps));
    const showBars=variants.length>1&&summary.rows.every(row=>Number.isFinite(row.steps))&&new Set(summary.rows.map(row=>row.steps)).size>1;
    return `<div class="scroll" role="region" aria-label="Variant comparison" tabindex="0"><table class="results d-table d-wide"><thead><tr><th>Variant</th><th>${esc(factors[path])}</th><th>Decisions / ep.</th><th>Runs</th><th>Training (s)</th>${timing?'<th>Discount half-life</th><th>Reference interval</th>':''}</tr></thead>
    <tbody>${variants.map((v,i)=>{
      const r=summary.rows[i];
      return `<tr><td>${esc(v.label)}</td><td><span class="${i?'d-changed':''}">${esc(value(at(v.config,path)))}</span></td><td>${showBars?'<span class="d-meter" aria-hidden="true"><i style="width:'+100*r.steps/peak+'%"></i></span>':''}${num(r.steps)}</td><td>${num(r.runs)}</td><td>${num(r.seconds)}</td>${clocks(i)}</tr>`;
    }).join('')}</tbody></table></div>
    <p class="sub d-pad">Shared across variants · ${esc(d.config.environment.scenario)} · ${esc(d.config.algorithm.name.toUpperCase())} · matched seeds${path==='environment.demand'?'':' · '+esc(value(d.config.environment.demand))+' demand'}</p>
    ${variants.length>1&&path==='environment.decision_s'?'<p class="d-callout">Shorter intervals give the learner more action requests in the same simulated time. Discount half-life is the simulated time until a future reward has half its weight, assuming full decision intervals. Reference controllers also receive requests at the interval shown. Timing constraints can delay a switch.</p>':''}`;
  }
  function status(result,{showErrors=true}={}){
    const count=result.errors.length;
    const issue=(row,kind)=>`<button type="button" class="d-issue ${kind}" data-fix="${esc(row.path)}">${esc(row.message)}<small>Go to setting ↗</small></button>`;
    return `<div class="d-state ${count?'d-bad':''}">${count?count+(count===1?' setting needs':' settings need')+' attention before running.':result.warnings.length?'Settings are valid. Review these notes.':'✓ Settings are valid'}</div>
      ${showErrors?result.errors.map(row=>issue(row,'')).join(''):''}
      ${result.warnings.map(row=>issue(row,'d-warn')).join('')}`;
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
      <tbody>${diff.map(r=>'<tr><td>'+esc(r.path)+'</td><td>'+esc(value(r.before))+'</td><td><span class="d-changed">'+esc(value(r.after))+'</span></td></tr>').join('')}</tbody></table></div>`:'<p class="sub d-pad">The baseline matches the starting settings.</p>';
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
      ${ready?`<p class="sub">${variants.length>1?'Identical ordered seeds across '+variants.length+' variants':'Explicit seeds · Order preserved'}</p>
      <dl class="port-shared">${Portable.fields.map(([path,label])=>`<div><dt>${esc(label)}</dt><dd>${list(Portable.at(variants[0].config,path))}</dd></div>`).join('')}</dl>
      <div class="scroll" tabindex="0" role="region" aria-label="Seed lists by variant">
        <table id="seedMatrix" class="results d-table"><thead><tr><th scope="col">Seed group</th>${variants.map(v=>'<th scope="col">'+esc(v.label)+'</th>').join('')}</tr></thead>
        <tbody>${Portable.fields.map(([path,label])=>'<tr><th scope="row">'+label+'</th>'+variants.map(v=>'<td>'+list(Portable.at(v.config,path))+'</td>').join('')+'</tr>').join('')}</tbody></table>
      </div>`:''}
      <div class="port-pref"><b>Execution preferences</b> <span>Worker limit ${esc(d.workers)} · Local CPU</span></div>
      <p class="sub d-pad">Export definition creates <b>junctionrl-definition.json</b> for Home → Import definition. It includes validated settings and ordered seeds. Opening it creates a separate draft with one worker. It does not start training.</p>
      ${definitionImport(true)}
    </section>`;
  }
  function definitionImport(canExport=false){
    return `<div class="d-actions d-pad">${canExport?'<button id="exportDefinition" disabled>Export definition</button>':''}<button id="checkDefinition">Check definition file</button></div>
      ${canExport?'<p id="definitionExportStatus" role="status"></p>':''}
      <p id="definitionStatus" role="status"></p>
      <button id="restoreDefinition" hidden>Open as new draft</button>`;
  }

  function displayReward(env,name){
    return env?.interval_reward?'Time-linked '+env.interval_reward.objective:rewardName(name);
  }
  function reviewedControls(plan,i){
    const inputs=plan.observationControls?.[i],reward=plan.rewardControls?.[i],reference=plan.referenceControls?.[i];
    if(!inputs&&!reward&&!reference)return '';
    const profile=inputs?.profile, weighted=reward?.combination, timing=reference?.signalTiming;
    const words=value=>typeof value==='string'?value.replaceAll('_',' '):'Unavailable';
    const seconds=value=>Number.isFinite(value)?num(value)+' s':'Unavailable';
    const omitted=profile?.fields?['queues','stage','green_age','clearance_remaining','target_stage','remaining_time'].filter(name=>!profile.fields.includes(name)):[];
    const fields=profile?.fields?.map(name=>words(name)+' ('+words(profile.units?.[name])+')').join(' → ');
    const rows=[
      ...(inputs?[['Observation encoding',profile?'Custom '+inputs.encoding:inputName(inputs.encoding)]]:[]),
      ...(profile?[['Fields in order',fields],['Omitted fields',omitted.map(words).join(', ')||'None'],['History',num(profile.history)+' frames, '+words(profile.frameOrder)],
        ['Frame width',num(profile.frameWidth)],['Effective stacked width',num(profile.observationWidth)],
        ['Reset padding',words(profile.resetPadding)]]:[]),
      ...(reward?[['Reward',weighted?'Weighted combination':displayReward(plan.variants?.[i]?.config?.environment,reward.name)]]:[]),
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
      ${reference?.note?`<p class="sub">${esc(reference.note)}${reference.queueFallsBackToFixed?' The queue reference can fall back to the fixed reference.':''}</p>`:''}
      ${evaluationProtocol(reference)}</div>`;
  }

  const readable=key=>key.replace(/([a-z])([A-Z])/g,'$1 $2').replaceAll('_',' ');
  function inspectedSettings(settings){
    if(!settings||typeof settings!=='object')return '';
    return Object.entries(settings).map(([key,setting])=>{
      if(setting&&typeof setting==='object')
        return `<details class="d-evaluation-detail"><summary>${esc(readable(key))}</summary><pre tabindex="0">${esc(JSON.stringify(setting,null,2))}</pre></details>`;
      return line(readable(key),setting===null?'Unavailable':String(setting));
    }).join('');
  }
  function benchmarkSource(benchmark){
    const source=Object.values(benchmark).find(rows=>Array.isArray(rows)&&rows.length)?.[0];
    if(!source)return inspectedSettings(benchmark);
    const {source_url,source_revision,source_license,source_trace_count,...rest}=source;
    const hashes=Object.fromEntries(Object.entries(rest).filter(([key])=>key.endsWith('_sha256')));
    return `<div class="d-evaluation-source">
      ${line('Source',source_url)}${line('Pinned revision',source_revision)}${line('Licence',source_license)}
      ${line('Observed demand traces',source_trace_count)}
      <p class="sub">The windows come from one observed demand trace. Route seed labels identify windows in this recipe.</p>
      <ul>${Object.entries(benchmark).flatMap(([role,rows])=>rows.map(row=>`<li>${esc(role)} · route ${esc(row.route_seed)} ·
        ${esc(row.source_begin_s)}–${esc(row.source_end_s)} s in the source clock · ${esc(row.scheduled)} scheduled vehicles</li>`)).join('')}</ul>
      <details class="d-evaluation-detail"><summary>Source asset hashes</summary>${inspectedSettings(hashes)}</details></div>`;
  }
  function evaluationProtocol(protocol){
    if(!protocol)return '';
    const {evaluationReferences=protocol.reference_controllers,detectorDropout=protocol.detector_dropout,benchmark}=protocol;
    if(!evaluationReferences&&!detectorDropout&&!benchmark)return '';
    const references=evaluationReferences??{};
    const ids=[...new Set(['fixed','queue',...Object.keys(references)])];
    const condition=id=>!detectorDropout?'':['queue','max_pressure'].includes(id)?' · clean and dropout':' · clean only';
    return `<section class="d-evaluation-protocol"><h3>Evaluation protocol</h3>
      <p class="sub">${detectorDropout?'Clean and detector dropout use matched traffic draws and the same learner checkpoints.':'Clean held-out evaluation.'}</p>
      ${benchmark?`<details class="d-evaluation-detail" open><summary>Benchmark source and traffic coverage</summary>
        ${benchmarkSource(benchmark)}</details>`:''}
      <div class="d-evaluation-references">${ids.map(id=>{
        const name=esc(referenceName(id)+' reference'+condition(id));
        const settings=inspectedSettings(references[id]);
        return settings?`<details class="d-evaluation-detail"><summary>${name}</summary>${settings}</details>`:
          `<p class="d-evaluation-reference">${name}</p>`;
      }).join('')}</div>
      ${detectorDropout?`<details class="d-evaluation-detail" open><summary>Detector dropout settings</summary>
        <p class="sub">The affected observation is the incoming-lane halting count used by the learner, Queue and any selected Max-pressure reference. Fixed, Webster and Detector-actuated are evaluated in the clean condition.</p>
        <p class="sub">The window limits where the outage can fall. Each route has one outage lasting ${num(detectorDropout.duration_s)} s. Only requests at or after its start and strictly before its end receive the replacement reading.</p>
        ${protocol.detectorIntervals?.length?`<ul>${protocol.detectorIntervals.slice(0,20).map(row=>
          `<li>Route ${num(row.traffic_seed)} · outage starts at ${num(row.start_s)} s · restored at ${num(row.end_s)} s</li>`).join('')}</ul>
          ${protocol.detectorIntervals.length>20?'<p>Showing the first 20 routes.</p>':''}`:''}
        ${inspectedSettings(detectorDropout)}</details>`:''}</section>`;
  }
  function evaluationPreview(plan){
    if(plan.errors.length)return '<p class="sub">Resolve the highlighted settings to preview evaluation.</p>';
    if(!plan.referenceControls)return '<p class="sub">Effective evaluation preview unavailable.</p>';
    return plan.referenceControls.map((protocol,i)=>{
      const content=evaluationProtocol(protocol);
      return !content?'':plan.referenceControls.length===1?content:
        `<details class="d-evaluation-detail" ${i===0?'open':''}><summary>${esc(plan.variants[i].label)}</summary>${content}</details>`;
    }).join('');
  }

  function exposureSummary(result){
    const {exposure,variants}=result;
    if(!Array.isArray(exposure)||!exposure.length)return '';
    const nullable=(value,unit='')=>Number.isFinite(value)?num(value)+unit:'Unavailable';
    return '<section class="box d-block"><h2>What the study will run</h2><p class="sub">Estimates for a fresh run. Resuming after an interruption can add work.</p>'+
      exposure.map((e,i)=>{
        const {episode,training,learning,checkpoints,validation,evaluation,reward,discount}=e;
        const end=checkpoints.boundaries?.at(-1);
        const half=discount.half_life_status==='infinite'?'No decay':discount.half_life_status==='instant'?'Immediate':nullable(discount.half_life_s_at_full_hold,' s');
        const fields=[
          ['Seconds per decision',nullable(episode.decision_s,' s')],['Final decision length',nullable(episode.final_hold_s,' s')],
          ['Decisions collected between updates',nullable(learning.rollout_decisions)],['Batch size (requested / used)',nullable(learning.configured_batch_size)+' / '+nullable(learning.effective_batch_size)],
          ['Decisions before training starts',nullable(learning.exploration_warmup_decisions)],['Times training is called',nullable(learning.training_calls_per_learner)],
          ['New / reused arrival schedules per learner',nullable(training.distinct_requested_traffic_seeds_per_learner)+' / '+nullable(training.repeated_requested_episodes_per_learner)],
          ['Extra decisions to finish training',nullable(training.overshoot_decisions_per_learner)],
          ['Checkpoint count per learner',nullable(checkpoints.count_per_learner)],
          ['Final save · episodes + partial decisions',end?num(end.completed_episodes)+' + '+num(end.partial_episode_decisions):'Unavailable'],
          ['Validation · checkpoint / final',nullable(validation.retained_checkpoints.episodes)+' / '+nullable(validation.final.episodes)],
          ['Held-out · learners / references',nullable(evaluation.learned.episodes)+' / '+nullable(evaluation.total.episodes-evaluation.learned.episodes)],
          ['Reward units',reward.decision_reward_units?.replaceAll('_',' ')||'Unavailable'],
          ['Effective inputs',result.observationControls?.[i]?.profile?'Custom raw profile':inputName(variants[i]?.config.algorithm.inputs||'raw')],
          ['Gamma per full hold',nullable(discount.gamma_per_decision)],['Discount half-life',half]
        ];
        const checkpointsText=checkpoints.boundaries?.map(row=>num(row.completed_episodes)+' ep'+
          (row.partial_episode_decisions?' + '+num(row.partial_episode_decisions)+' decisions':'')).join(' · ');
        return `<details class="d-pad d-exposure" ${i===0?'open':''}><summary>${esc(variants[i]?.label||'Variant '+(i+1))} · ${esc(learning.zero_training_calls_possible?'No learner training calls':'Effective settings')}</summary>
          <div class="d-pair">${fields.map(([label,value])=>line(label,value)).join('')}</div>
          ${checkpointsText?`<p class="sub">Save boundaries · ${esc(checkpointsText)}${checkpoints.omitted_boundaries_per_learner?' · '+num(checkpoints.omitted_boundaries_per_learner)+' intermediate boundaries omitted from this preview':''}</p>`:''}
          <p class="sub">${esc(reward.decision_reward_aggregation||'Reward formula unavailable in preview.')}</p>${reviewedControls(result,i)}</details>`;
      }).join('')+'</section>';
  }
  function recap(d,config){
    const {environment:env,algorithm:algo,training,evaluation}=config;
    const demand=typeof env.demand==='object'?'Custom demand':env.demand??'balanced';
    const reward=env.reward_combination?'Weighted reward':displayReward(env,env.reward??'queue_sum');
    const count=(n,label)=>num(n)+' '+label+(n===1?'':'s');
    const row=(label,description,path)=>`<div><dt>${esc(label)}</dt><dd>${esc(description)}</dd>
      <dd><button type="button" data-edit="${path}" aria-label="Edit ${esc(label)}">Edit</button></dd></div>`;
    return `<dl class="d-recap">
      ${row('Junction',env.scenario+' · '+demand,'environment.scenario')}
      ${row('Decision clock',num(env.duration_s)+' s per episode · every '+num(env.decision_s??3)+' s','environment.decision_s')}
      ${row('Controller',algo.name.toUpperCase()+' · '+(env.observation_profile?'Custom inputs':inputName(algo.inputs??'raw')),'algorithm.name')}
      ${row('Reward',reward,env.interval_reward?'environment.interval_reward.objective':'environment.reward')}
      ${row('Alternatives',d.comparison.values.length?factors[d.comparison.path]+' · '+d.comparison.values.join(', '):'Baseline only','comparison.path')}
      ${row('Replication',count(training.policy_seeds.length,'learner seed')+' · '+count(evaluation.traffic_seeds.length,'held-out traffic seed'),'training.policy_seeds')}
      ${row('Training',count(training.episodes,'episode')+' requested per learner · save every '+num(training.checkpoint_every_episodes),'training.episodes')}
      ${row('Recording',training.recording?(training.recording.profile??'research')+' · '+((training.recording.every_episodes??1)===1?'every episode':'every '+num(training.recording.every_episodes)+' episodes'):'Off','training.recording.profile')}
    </dl>`;
  }
  function review(d,source,result){
    const {summary:s,variants}=result;
    return `<div class="box d-block"><div class="head"><h2>Study review</h2><span class="tag">Before launch</span></div>
      <p class="sub" id="reviewDraftLabel">Revision ${d.revision} · ${esc(d.name)}</p>
      ${s&&window.Portable?`<div class="d-share"><button type="button" id="jumpPortable">Share or import study definition</button>
        <p class="sub">Home → Import definition opens <b>junctionrl-definition.json</b>. Use the other downloads for planning or deployment.</p></div>`:''}
      ${s?recap(d,variants[0].config):''}
      ${matrix(d,variants,s,result)}
      </div>
      ${exposureSummary(result)}
      ${s?`<section class="box d-block"><h2>Execution capacity</h2><div class="d-pair">
        ${line('Requested learner worker ceiling',num(d.workers))}
        ${line('Effective learner concurrency',num(result.effectiveWorkers))}
        ${line('Volume reserve',result.storage?.ready===true?'Headroom check passed':result.storage?.ready===false?'Insufficient or unavailable':'Check at local review')}
        ${line('Admission to queue','After explicit approval')}</div><p class="sub">Headroom is sampled. Queueing does not guarantee future free space or reserve disk capacity.</p></section>`:''}
      <div class="box d-block"><h2>${source.template?'Demonstration settings':'Source run'} → baseline</h2>
      <p class="sub">${source.template?'The demonstration is the local starting point for comparison.':'The selected run provides the original settings.'} The baseline is your draft before alternatives are applied.</p>${changes(Study.diff(source.config,d.config))}</div>
      ${s?`<div class="box d-block"><h2>Planned learner runs ${help('One entry per variant and learner. A scheduler may group several learners in one job. The monitor shows actual execution state.')}</h2>
      <div class="scroll"><table class="results d-table d-wide"><thead><tr><th>Variant</th><th>Learner seed</th><th>Episodes</th><th>Decisions</th><th>Training (s)</th><th>State</th></tr></thead><tbody>
      ${s.jobs.map(j=>`<tr><td>${esc(j.variant)}</td><td>${num(j.seed)}</td><td>${num(j.episodes)}</td><td>${num(j.decisions)}</td><td>${num(j.seconds)}</td><td>Planned</td></tr>`).join('')}</tbody></table></div>
      <details class="d-pad"><summary>How the estimate is calculated</summary>
      <p>${num(s.episodes)} ${s.sharedExposure?'completed training episodes, plus any partial final rollout':'requested training episodes'}, ${num(s.validationEpisodes)} checkpoint validation draws and ${num(s.finalValidationEpisodes)} final validation draws. Held-out evaluation covers ${num(s.evaluationEpisodes)} learner and ${num(s.referenceEpisodes)} reference runs.</p></details></div>
      <details class="box d-block"><summary>Resolved package configurations</summary><pre>${esc(JSON.stringify(variants,null,2))}</pre></details>`:''}
      ${window.Portable?portablePanel(d,result):''}`;
  }
  function report(d,r,caps,source){
    const s=r.summary;
    const c=r.variants[0].config;
    const parts=[s.seconds,s.validationSeconds,s.finalValidationSeconds,s.evaluationSeconds,s.referenceSeconds];
    const total=parts.every(Number.isFinite)?parts.reduce((a,b)=>a+b,0):null;
    return ['JunctionRL study review',d.name+' · revision '+d.revision,source.template?'Local reference · demonstration settings':'Source '+d.source,'Package '+caps.version,
    'Plan snapshot. Local CPU learner worker limit '+d.workers,
    ...(source.template?[]:['Source learner '+source.learner.algorithm.toUpperCase()+' · seed '+source.learner.seed+' · '+source.learner.checkpoint]),
    '', 'Baseline settings',c.environment.scenario+' · '+value(c.environment.demand)+' demand · '+c.environment.duration_s+' s per episode',
    c.algorithm.name.toUpperCase()+' · '+(c.environment.observation_profile?'Custom raw profile':inputName(c.algorithm.inputs))+' · '+displayReward(c.environment,c.environment.reward)+' reward',
    'Learner seeds '+c.training.policy_seeds.join(', '),
    'Training traffic '+c.training.traffic_seeds.join(', '),
    'Validation traffic '+c.validation.traffic_seeds.join(', '),
    'Held-out traffic '+c.evaluation.traffic_seeds.join(', '),
    '', source.template?'Demonstration settings to baseline':'Source to baseline', ...Study.diff(source.config,d.config).map(c=>c.path+'  '+value(c.before)+' → '+value(c.after)),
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
  return {fields,matrix,status,workload,changes,review,reviewedControls,evaluationPreview,evaluationProtocol,referenceName,report,num,definitionImport};
})();
