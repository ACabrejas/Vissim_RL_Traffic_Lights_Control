// Catalogue-driven views for the local designer. Stage selection is for inspection only.
'use strict';
(() => {
  const pretty = value => String(value).replaceAll('_',' ').replace(/^./,s=>s.toUpperCase());
  const fmt = n => Number.isFinite(n) ? n.toLocaleString('en-US',{maximumFractionDigits:3}) : '—';
  const option = (value,label,current) =>
    `<option value="${esc(value)}" ${value===current?'selected':''}>${esc(label)}</option>`;
  const select = (field,label,values,current,display=pretty,tip='') => {
    const options=values.includes(current)?values:[current,...values];
    return `<div class="vj-field"><label for="vj-${field}">${esc(label)}</label> ${tip?help(tip):''}
      <select id="vj-${field}" data-field="${field}">${options.map(v=>option(v,display(v),current)).join('')}</select></div>`;
  };
  function number(field,label,value,step='1',min=1,tip=''){
    return `<div class="vj-field"><label for="vj-${esc(field)}">${esc(label)}</label> ${tip?help(tip):''}
      <input type="number" step="${step}" ${min===null?'':'min="'+min+'"'} id="vj-${esc(field)}" data-field="${esc(field)}" value="${esc(value)}"></div>`;
  }
  const control = (root,key)=>root.querySelector('[data-field="'+key+'"]');
  const movement = pair => pair.replace('>',' → ');

  // Diagram in screen coordinates. Offset incoming and outgoing streams to their right.
  function schematic(layout,stage){
    if(!layout||!stage) return '<p>Choose a catalogue junction to view its stages.</p>';
    const arms = new Map(layout.approaches.map(arm=>{
      const [x,y]=arm.endpoint_m, length=Math.hypot(x,y);
      return [arm.name,(r,side=0)=>[
        +(160+(x*r+y*side)/length).toFixed(2), +(126+(-y*r+x*side)/length).toFixed(2)
      ]];
    }));
    const roads=[], markings=[], labels=[];
    for(const [name,p] of arms){
      const limit=name==='E'||name==='W'?132:103;
      roads.push(`<path d="M160 126L${p(limit)}" stroke="#31495d" stroke-width="46"/>`);
      markings.push(`<path d="M${p(39)}L${p(limit)}" stroke="#c1d0db" stroke-dasharray="7 5"/>
        <path d="M${p(40,-21)}L${p(40,-2)}" stroke="#d2dfe8" stroke-width="2.5"/>`);
      const [x,y]=p(limit+12);
      labels.push(`<text x="${x}" y="${y+4}" fill="#284355" font-weight="700" text-anchor="middle" font-size="12">${esc(name)}</text>`);
    }
    const paths=stage.movements.map(pair=>{
      const [src,dst]=pair.split('>');
      const a=arms.get(src), b=arms.get(dst);
      if(!a||!b)return '';
      const start=src==='E'||src==='W'?117:90, end=dst==='E'||dst==='W'?113:84;
      return `<path d="M${a(start,-11)} L${a(40,-11)} C${a(6,-11)} ${b(6,11)} ${b(40,11)} L${b(end,11)}" marker-end="url(#vj-turn)"><title>${esc(movement(pair))}</title></path>`;
    });
    return `<svg viewBox="0 0 320 252" aria-label="${esc(stage.name)}. ${esc(stage.movements.map(p=>p.replace('>',' to ')).join(', '))}" role="img">
      <defs><marker id="vj-turn" markerUnits="userSpaceOnUse" markerWidth="12" markerHeight="14" refX="8" refY="7" orient="auto"><path d="M1 2 L8 7 L1 12" fill="none" stroke="#72f2cd" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round"/></marker></defs>
      ${roads.join('')}<circle cx="160" cy="126" r="33" fill="#31495d"/>${markings.join('')}${labels.join('')}
      <g stroke="#72f2cd" fill="none" stroke-width="3.5" stroke-linecap="round">${paths.join('')}</g>
    </svg>`;
  }

  function ratesChart(layout,profile){
    if(!layout||!profile)return '';
    const rates=layout.approaches.map(({name})=>[name,profile[name]]);
    // Show only the demand bins exposed by the adapter.
    const available=rates.filter(([,seq])=>Array.isArray(seq)&&seq.length);
    if(!available.length)return '';
    const peak=Math.max(1,...available.map(([,seq])=>seq.reduce((m,n)=>Math.max(m,n),0)));
    return `<div class="vj-rates">${available.map(([name,seq])=>{
      const max=seq.reduce((m,n)=>Math.max(m,n),0);
      const description=name+' · '+seq.join(', ')+' vehicles per hour';
      return `<div tabindex="0" data-tip="${esc(description)}" aria-label="${esc(description)}"><b>${esc(name)}</b>
        <div class="vj-spark">${seq.slice(0,24).map(n=>`<i style="height:${100*n/peak}%"></i>`).join('')}</div>
        <span>${fmt(max)}</span></div>`;
    }).join('')}</div>${rates.some(([name])=>name==='NE')?'<small>NE receives 45% of the mean east and west rates.</small>':''}`;
  }

  function clock(env){
    const duration=env.duration_s, interval=env.decision_s??3;
    if(![duration,interval].every(n=>Number.isSafeInteger(n)&&n>0))
      return '<p class="vj-warning">Enter whole seconds above zero to preview the schedule.</p>';
    const count=Math.ceil(duration/interval), shown=Math.min(count,24);
    const span=Math.min(duration,shown*interval);
    const ticks=Array.from({length:shown},(_,i)=>`<span data-tip="Request ${i+1} · ${fmt(i*interval)} s" aria-label="Request ${i+1} at ${fmt(i*interval)} seconds" style="flex:${Math.min(interval,span-i*interval)}"></span>`).join('');
    return `<div class="vj-between"><strong>${fmt(count)} scheduled decisions</strong><small>${count>shown?'First '+shown+' shown':'One episode'}</small></div>
      <div class="vj-ruler" role="img" aria-label="Requests every ${fmt(interval)} s starting at zero">${ticks}</div>
      <div class="vj-between"><small>0 s</small><small>${fmt(span)} s</small></div>
      <p class="sub">A request can leave the active stage unchanged.${duration%interval?' The last request spans '+fmt(duration%interval)+' s.':''}</p>`;
  }

  window.renderScenario=(container,ctx)=>{
    const {caps}=ctx, env=structuredClone(ctx.config.environment);
    const {scenarios}=caps;
    const benchmark=caps.evaluationControls?.benchmark;
    const isBenchmark=benchmark?.config.environment.scenario===env.scenario;
    const hasSchematic=!isBenchmark||Array.isArray(scenarios[env.scenario]?.approaches);
    const regularScenarios=Object.keys(scenarios).filter(name=>name!==benchmark?.config.environment.scenario);
    const regularDemands=caps.demands.filter(name=>name!==benchmark?.config.environment.demand);
    const timing={...caps.timing,...env.signal_timing};
    const custom=typeof env.demand==='object', originalDemand=env.demand;
    container.innerHTML=`<div class="vj">
      <section class="box">
        <div class="vj-between"><h2>Junction &amp; demand</h2><span class="sub">${isBenchmark?'Pinned SUMO programme':'Catalogue schematic'}</span></div>
        <div class="vj-pair">
          ${isBenchmark?`<div data-field="environment.scenario" tabindex="-1"><b>${esc(benchmark.label)}</b><p class="sub">${esc(benchmark.description)}</p></div>
            <div data-field="environment.demand" tabindex="-1"><b>Observed demand</b><p class="sub">See Study for the source clock, route windows and traffic coverage.</p></div>`:
            select('environment.scenario','Junction',regularScenarios,env.scenario)+
            select('environment.demand','Demand profile',regularDemands,custom?'custom':env.demand??'balanced',pretty,'Hourly arrival rates vary through equal periods of the episode. The traffic seed determines individual arrivals.')}
        </div>
        <div ${hasSchematic?'class="vj-layout"':''}>${hasSchematic?'<div class="vj-diagram"></div>':''}<div>
          <div class="vj-between"><h3>Signal stages ${help(hasSchematic?'Select a stage to inspect its permitted movements. The controller can request any stage in the configured set. Previewing a stage does not change the draft.':'Select a stage to inspect its label in the pinned programme.')}</h3><small>Preview only</small></div>
          <div class="vj-stages" role="group" aria-label="Preview signal stage"></div>
          <div class="vj-description" aria-live="polite"></div>
          ${isBenchmark?'':`<div class="vj-demand"><div class="vj-between"><b>Incoming demand</b><small>Peak veh/h ${help('Each bar represents one period from left to right. The number is the peak hourly arrival rate for this approach. Focus or hover on a row for exact rates.')}</small></div>
            <div class="vj-rates-host"></div></div>`}
        </div></div>
      </section>
      <section class="box">
        <div class="vj-between"><h2>Decision clock</h2><small>Simulated time</small></div>
        <div class="vj-pair">${number('environment.duration_s','Episode length (s)',env.duration_s)}
        ${number('environment.decision_s','Decision interval (s)',env.decision_s??3,'1',1,'Time between requests. Reducing the interval increases the number of learning decisions at the same traffic exposure.')}</div>
        <div class="vj-clock" aria-live="polite"></div>
        <div class="vj-limits"><b>${env.signal_timing?'Configured timing':'Default timing'} ${help('The junction environment enforces the minimum green, amber and all-red clearance. A maximum green can force a switch even when the controller requests the same stage.')}</b>
          ${[['Minimum green','minimum_green_s'],['Amber','amber_s'],['All red','all_red_s'],['Maximum green','maximum_green_s']].map(([label,key])=>`<span>${label} <b>${timing[key]===null?'Unlimited':fmt(timing[key])+' s'}</b></span>`).join('')}
        </div>
        ${env.fixed_green_s===undefined?'':`<p class="sub">Fixed reference requests a stage change after ${fmt(env.fixed_green_s)} s of green. Signal constraints still apply.</p>`}
      </section>
    </div>`;
    const find=q=>container.querySelector('.vj-'+q);
    const layout=()=>Object.hasOwn(scenarios,env.scenario)?scenarios[env.scenario]:null;
    const showRates=()=>find('rates-host').innerHTML=ratesChart(layout(),typeof env.demand==='object'?env.demand:caps.demand_rates[env.demand??'balanced']);
    function preview(i){
      const data=layout(),stage=data?.stages[i];
      if(hasSchematic)find('diagram').innerHTML=schematic(data,stage);
      find('description').innerHTML=stage?`<strong>${i} · ${esc(stage.name)}</strong><div>${(stage.movements??[]).map(pair=>'<span>'+esc(movement(pair))+'</span>').join('')}</div>`:'';
      find('stages').querySelectorAll('button').forEach(btn=>btn.setAttribute('aria-pressed',Number(btn.dataset.index)===i));
    }
    function rebuild(){
      const stages=layout()?.stages||[];
      const ids=Array.isArray(env.stage_indices)?env.stage_indices.filter(i=>Number.isInteger(i)&&stages[i]):stages.map((_,i)=>i);
      find('stages').innerHTML=ids.map(i=>`<button type="button" aria-label="Stage ${i} · ${esc(stages[i].name)}" data-index="${i}" data-tip="${esc(stages[i].name)}">${i}</button>`).join('');
      find('stages').querySelectorAll('button').forEach(btn=>btn.onclick=()=>preview(Number(btn.dataset.index)));
      preview(ids[0]);
      if(!isBenchmark)showRates();
    }
    if(!isBenchmark)control(container,'environment.scenario').onchange=e=>{
      env.scenario=e.target.value;
      const changes={'environment.scenario':env.scenario};
      if('stage_indices' in env){delete env.stage_indices; changes['environment.stage_indices']=undefined}
      ctx.update(changes); rebuild();
    };
    if(!isBenchmark)control(container,'environment.demand').onchange=e=>{
      env.demand=e.target.value==='custom'?originalDemand:e.target.value;
      ctx.change('environment.demand',env.demand);
      showRates();
    };
    for(const key of ['duration_s','decision_s']){
      control(container,'environment.'+key).oninput=e=>{
        env[key]=Number.isFinite(e.target.valueAsNumber)?e.target.valueAsNumber:null;
        const changes={['environment.'+key]:env[key]};
        if(key==='decision_s'&&env.interval_reward&&ctx.config.algorithm.parameters)
          changes['algorithm.parameters.gamma']=undefined;
        ctx.update(changes);
        find('clock').innerHTML=clock(env);
      };
    }
    find('clock').innerHTML=clock(env);
    rebuild();
  };

  const methodLabel=value=>String(value).replaceAll('_',' ').toUpperCase();
  const inputLabel=value=>value==='traffic_v1'?'Traffic v1 · encoded':value==='raw'?'Raw observation':pretty(value);
  const parameterLabels={
    gamma:'Discount per decision (gamma)',learning_rate:'Learning rate',n_steps:'Rollout decisions',batch_size:'Batch size',
    n_epochs:'Epochs per rollout',gae_lambda:'GAE lambda',clip_range:'Policy clipping range',
    clip_range_vf:'Value clipping range',normalize_advantage:'Normalize advantages',vf_coef:'Value loss coefficient',
    max_grad_norm:'Maximum gradient norm',target_kl:'Target KL divergence',gradient_steps:'Gradient steps',
    buffer_size:'Replay capacity',learning_starts:'Learning starts',train_freq:'Training frequency',
    atoms:'Atoms',v_min:'Minimum support',v_max:'Maximum support',ent_coef:'Entropy coefficient',
    tau:'Target blend',target_update_interval:'Target update interval'
  };
  const parameterHelp={
    gamma:'Weight of a reward one decision later, from 0 to 1. Its physical horizon changes with the decision interval.',
    learning_rate:'Optimizer step size. Enter a positive scalar or leave blank to use the provider default.',
    n_steps:'Decisions collected per learner before each rollout update. A rollout can cross an episode or checkpoint boundary.',
    batch_size:'Transitions in a minibatch. A single-environment PPO rollout can supply at most its rollout length.',
    n_epochs:'Passes over the rollout during each PPO training call.',
    gae_lambda:'Trace decay for generalized advantage estimation. Range 0 to 1.',
    clip_range:'PPO clips the policy probability ratio around 1 by this amount.',
    clip_range_vf:'Optional clipping around the previous value prediction. Its scale depends on the reward.',
    normalize_advantage:'Center and scale advantages in a minibatch before the PPO update.',
    vf_coef:'Weight of value prediction loss in the training objective.',
    ent_coef:'Weight of the entropy term in the training objective.',
    max_grad_norm:'Cap on the gradient vector norm before an optimizer step.',
    target_kl:'Optional threshold that can end PPO optimization early.',
    learning_starts:'Decision count before the first eligible replay update.',
    gradient_steps:'Number of optimization steps per replay training call. Some providers accept −1 for one step per collected transition.',
    train_freq:'Decisions collected between replay training calls.',
    buffer_size:'Maximum stored transitions in the replay buffer.',
  };
  const integerParams=new Set(['n_steps','batch_size','n_epochs','buffer_size','learning_starts','train_freq','gradient_steps','target_update_interval','atoms']);
  const booleanParams=new Set(['normalize_advantage','use_rms_prop']);
  function sourcePanel(run){
    if(run.recording?.inspectionReason)return '<p class="sub">'+esc(run.recording.inspectionReason)+'</p>';
    const rows=run.decisions||[];
    const d=rows.find(row=>row.constraints?.[0]?.feasible_stages?.includes(row.action)===false&&row.measurements?.queue_seconds>0)||rows[0];
    if(!d)return '<p class="sub">No source recording is available. The designer can still validate the draft.</p>';
    const obs=d.observation||[], input=d.inputs||[], lanes=obs.length-5;
    const chips=values=>values.map(n=>`<span class="${n?'vj-nonzero':''}" title="${esc(n)}">${fmt(n)}</span>`).join('');
    const row=(label,values)=>`<div class="vj-vector"><b>${esc(label)}</b><div>${values.length?chips(values):'Unavailable'}</div></div>`;
    const compatible=run.reward==='queue_sum'&&Number.isFinite(d.recalculated)&&Number.isFinite(d.measurements?.queue_seconds);
    return `<p class="sub">${esc(pretty(run.config.environment.scenario))} · Episode ${fmt(d.episode)} · Decision ${fmt(d.step)} · ${fmt(d.time_s)} s · Source values stay fixed while editing.</p>
      <div class="vj-features">
        ${row('Queue per lane',obs.slice(0,lanes))}
        ${row(run.input_name==='traffic_v1'?'Encoded queues':'Input queues',input.slice(0,lanes))}
      </div>
      <p class="sub">${run.input_name==='traffic_v1'?'Traffic v1 maps each queue q to q / (5 + q), replaces current and target stage IDs with separate one-hot vectors, scales the green and clearance clocks, and preserves the final state flag.':run.input_name==='raw'?'The raw input preserves the original queue counts.':'Input reconstruction unavailable for this encoding.'}</p>
      <details><summary>Full observation and reconstructed input</summary>
        <div class="vj-features">${row('Raw observation · '+obs.length+' values',obs)}
          ${row(input.length?'Network input · '+input.length+' values':'Network input',input)}</div>
      </details>
      <div class="vj-check">
        <div><small>Recorded · ${esc(run.reward)}</small><strong>${fmt(d.reward)}</strong></div>
        <div><small>Recalculated</small><strong>${fmt(d.recalculated)}</strong></div>
        <p>${compatible?'The queue accumulated '+fmt(d.measurements.queue_seconds)+' vehicle-seconds over '+fmt(d.duration_s)+' s. The reward is its negative.':'Reward reconstruction requires a supported source reward and measurements.'}</p>
      </div>`;
  }

  function parameters(algo,spec,linked){
    const values=algo.parameters||{}, defaults=spec?.defaults||{};
    const fields=[...new Set([...Object.keys(defaults),...Object.keys(values),...Object.keys(parameterHelp),...booleanParams])];
    return fields.filter(name=>spec?.parameters?.includes(name)||Object.hasOwn(defaults,name)).map(name=>{
      const value=Object.hasOwn(values,name)?values[name]:defaults[name];
      const path='algorithm.parameters.'+name;
      const label=parameterLabels[name]||pretty(name);
      if(name==='gamma'&&linked)return '<div class="vj-field"><b>Discount per decision (gamma)</b><p>Derived from the interval reward time constant and decision interval.</p></div>';
      const optional=!Object.hasOwn(defaults,name);
      const tip=(parameterHelp[name]||'Controller parameter '+name+'.')+(optional?' Unset uses the provider default.':' Package default '+fmt(defaults[name])+'.');
      if(booleanParams.has(name)||typeof value==='boolean')
        return select(path,label,['','true','false'],value==null?'':String(value),v=>v===''?'Provider default':pretty(v),tip);
      if(value!==undefined&&value!==null&&typeof value!=='number')return `<div class="vj-field"><b>${esc(label)}</b><code>${esc(JSON.stringify(value))}</code></div>`;
      return `<div>${number(path,label,value??'',integerParams.has(name)?'1':'any',null,tip)}
        <small>${esc(name)} · ${Object.hasOwn(values,name)?'Explicit value':optional?'Provider default':'Package default'}</small></div>`;
    }).join('');
  }

  window.renderController=(container,ctx)=>{
    const {caps,run}=ctx;
    const {algorithm:algo,environment:env}=structuredClone(ctx.config);
    const methods=Object.keys(caps.algorithms).filter(k=>caps.algorithms[k].kinds.includes('junction'));
    const spec=()=>Object.hasOwn(caps.algorithms,algo.name)?caps.algorithms[algo.name]:null;
    const find=q=>container.querySelector('.vj-'+q);
    container.innerHTML=`<div class="vj">
      <section class="box">
        <div class="vj-between"><h2>Learning controller</h2><small>Junction · Discrete actions</small></div>
        <div class="vj-pair">
          ${select('algorithm.name','Algorithm',methods,algo.name,methodLabel,'Changing methods replaces the current parameters with the selected method’s registered defaults. Device and input encoding stay the same.')}
          ${select('algorithm.inputs','Network input',caps.inputs,algo.inputs??'traffic_v1',v=>env.observation_profile?'Custom raw profile':inputLabel(v),'The encoder transforms observations before the policy sees them. Traffic measurements are still recorded separately.')}
        </div>
        <div class="vj-method"></div>
        <details class="vj-advanced"><summary>Advanced parameters</summary>
          <p class="sub">Changing algorithm resets its parameters. Blank optional fields use provider defaults.</p>
          <div class="vj-params"></div>
        </details>
        <div class="vj-reward">
          ${select('environment.reward','Reward',env.reward_combination?['weighted']:caps.rewards,env.reward??'queue_sum',v=>v==='weighted'?'Weighted combination':pretty(v),'Vehicle-compatible rewards with package defaults. Selecting a new reward replaces any reward-specific parameters and interval objective.')}
            <button type="button" class="vj-linkReward"></button>
          <div class="vj-formula"></div>
          <div class="vj-discount" aria-label="Discount interpretation"></div>
        </div>
      </section>
      <section class="box">
        <div class="vj-between"><h2>Source example ${help('These are saved training measurements and a reconstruction of the source learner’s input. New draft settings have no recorded outcomes.')}</h2>${run.template?'':'<span class="tag">Saved run</span>'}</div>
        ${sourcePanel(run)}
      </section>
    </div>`;
    function showMethod(){
      const info=spec();
      const features=info?[info.off_policy?'Off-policy':'On-policy',info.policy,info.masked?'Action masking':null,info.recurrent?'Recurrent':null].filter(Boolean):[];
      const junction=caps.scenarios[env.scenario];
      const laneCount=junction?.approach_lanes?.reduce((sum,arm)=>sum+arm.count,0);
      const stageCount=env.stage_indices?.length??junction?.stages?.length;
      const shape=!env.observation_profile&&laneCount&&stageCount?laneCount+5+(algo.inputs==='raw'?0:2*(stageCount-1)):null;
      find('method').innerHTML=`<div>${features.map(f=>'<span>'+esc(f)+'</span>').join('')}<span>Device · ${esc(algo.device??'cpu')}</span></div>
        <p class="sub">${env.observation_profile?'The policy receives selected raw fields with stacked history. Review &amp; jobs shows the effective order and width.':algo.inputs==='raw'?'Queue counts and signal variables pass through unchanged.':'Traffic v1 scales queues and clocks and uses one-hot stage indicators.'}</p>
        ${shape===null?'':`<div class="vj-features"><div><b>Raw observation · ${laneCount+5}</b><p>${laneCount} queue counts and five signal state values</p></div>
          <div><b>Policy input · ${shape}</b><p>${algo.inputs==='raw'?'Direct input':laneCount+' scaled queues, two '+stageCount+'-way stage encodings, two scaled clocks and one flag'}</p></div></div>`}`;
    }
    function showParameters(){
      const info=spec();
      const host=find('params');
      host.innerHTML=parameters(algo,info,!!env.interval_reward);
      host.querySelectorAll('[data-field]').forEach(input=>{
        const path=input.dataset.field,key=path.split('.').at(-1);
        input.oninput=()=>{
          const optional=!Object.hasOwn(info?.defaults||{},key);
          const value=input.tagName==='SELECT'?(input.value===''?undefined:input.value==='true'):
            input.value===''&&optional&&!input.validity.badInput?undefined:
            Number.isFinite(input.valueAsNumber)?input.valueAsNumber:null;
          algo.parameters??={};
          if(value===undefined)delete algo.parameters[key];else algo.parameters[key]=value;
          if(ctx.config.algorithm.parameters)ctx.change(path,value);
          else ctx.change('algorithm.parameters',structuredClone(algo.parameters));
          showDiscount();
        };
      });
    }
    function showDiscount(){
      const interval=env.decision_s??3,linked=env.interval_reward;
      const gamma=linked?
        (linked.discount_s>0&&interval>0?Math.exp(-interval/linked.discount_s):null):
        (algo.parameters?.gamma??spec()?.defaults?.gamma??0.99);
      const half=gamma===1?'No decay':gamma===0?'Immediate':gamma>0&&gamma<1&&interval>0?fmt(Math.log(0.5)/Math.log(gamma)*interval)+' s':'Unavailable';
      find('discount').innerHTML=`<div class="vj-features"><div><b>Between decisions</b><p>Gamma · ${Number.isFinite(gamma)?gamma.toLocaleString('en-US',{maximumSignificantDigits:7}):'—'} at ${fmt(interval)} s per full hold<br>Equivalent half-life · ${half}</p></div>
        <div><b>Within a decision</b><p>${linked?'Exponential reward weighting · '+fmt(linked.discount_s)+' s time constant. The learner gamma is linked.':'The reward formula defines aggregation. Learner gamma weights later decisions.'}</p></div></div>
        <p class="sub">The plotted episode return sums decision rewards without discounting.</p>`;
    }
    function showReward(){
      const name=env.reward??'queue_sum';
      const linked=env.interval_reward;
      find('linkReward').textContent=linked?'Use per-decision reward and gamma':'Use a physical-time linked reward';
      control(container,'environment.reward').disabled=!!linked||!!env.reward_combination;
      find('linkReward').hidden=!!env.reward_combination;
      const text=env.reward_combination?'Review & jobs shows the weighted terms, resolved parameters and equations.':linked?'Within each hold, weight one-second '+linked.objective+' samples exponentially from the first sample. Divide by scale × time constant.':
        name==='queue_pln'?'Negative ending queue divided by actual hold seconds (vehicles/s).':
        name==='delta_queue_pln'?'Ending queue improvement divided by actual hold seconds (vehicles/s).':
        caps.reward_descriptions[name]||'No formula available.';
      find('formula').innerHTML=`<small>${esc(name)} · ${linked||env.reward_parameters||env.reward_combination?'Configured settings':'Vehicle-compatible defaults'}</small><p>${esc(text)}</p>
        ${linked?`<div class="vj-pair">
          ${select('environment.interval_reward.objective','Within-hold objective',['queue','squared','total_squared','speed','loss'],linked.objective,pretty,'One-second measurements are weighted over the actual hold.')}
          ${number('environment.interval_reward.discount_s','Reward time constant (s)',linked.discount_s,'any',null,'A larger value decays more slowly and raises the linked per-decision discount.')}
          ${number('environment.interval_reward.scale','Reward scale divisor',linked.scale,'any',null,'Larger values reduce the magnitude of rewards.')}</div>`:''}`;
      const objective=control(container,'environment.interval_reward.objective');
      if(objective)objective.onchange=()=>{
        linked.objective=objective.value;
        ctx.change(objective.dataset.field,objective.value);
        const label=find('formula').querySelector('p');
        label.textContent='Within each hold, weight one-second '+linked.objective+' samples exponentially from the first sample. Divide by scale × time constant.';
      };
      for(const input of find('formula').querySelectorAll('input')){
        input.oninput=()=>{
          const path=input.dataset.field,field=path.split('.').at(-1);
          linked[field]=input.valueAsNumber;
          const changes={[path]:Number.isFinite(linked[field])?linked[field]:null};
          if(ctx.config.algorithm.parameters)changes['algorithm.parameters.gamma']=undefined;
          ctx.update(changes);
          showDiscount();
        };
      }
      showDiscount();
    }
    control(container,'algorithm.name').onchange=e=>{
      if(Object.keys(algo.parameters||{}).length&&!window.confirm('Change algorithm and replace the current controller parameters with the new defaults?')){
        e.target.value=algo.name;
        return;
      }
      algo.name=e.target.value;
      algo.parameters=structuredClone(spec()?.defaults||{});
      ctx.update({'algorithm.name':algo.name,'algorithm.parameters':structuredClone(algo.parameters)});
      showMethod();showParameters();showDiscount();
    };
    control(container,'algorithm.inputs').disabled=!!env.observation_profile;
    control(container,'algorithm.inputs').onchange=e=>{
      algo.inputs=e.target.value;
      ctx.change('algorithm.inputs',algo.inputs);
      showMethod();
    };
    control(container,'environment.reward').onchange=e=>{
      if((env.reward_parameters||env.interval_reward)&&!window.confirm('Change reward and remove the current reward-specific settings?')){
        e.target.value=env.reward;
        return;
      }
      const unlink=!!env.interval_reward;
      env.reward=e.target.value;
      delete env.reward_parameters;delete env.interval_reward;
      const changes={'environment.reward':env.reward,'environment.reward_parameters':undefined,'environment.interval_reward':undefined};
      if(unlink&&ctx.config.algorithm.parameters){
        changes['algorithm.parameters.gamma']=undefined;
        delete algo.parameters?.gamma;
      }
      ctx.update(changes);
      showParameters();showReward();
    };
    find('linkReward').onclick=()=>{
      const enabled=!!env.interval_reward;
      const message=enabled?'Turn off physical-time linking and use the configured base reward with provider gamma?':
        'Use an interval reward and derive gamma from simulated time? This sets the base reward to queue_sum and replaces custom reward settings.';
      if(!window.confirm(message))return;
      if(enabled)delete env.interval_reward;
      else{
        env.reward='queue_sum';
        delete env.reward_parameters;
        env.interval_reward={objective:'queue',discount_s:300,scale:1};
      }
      const changes={'environment.reward':env.reward,'environment.reward_parameters':env.reward_parameters,
        'environment.interval_reward':env.interval_reward};
      if(ctx.config.algorithm.parameters){
        changes['algorithm.parameters.gamma']=undefined;
        delete algo.parameters?.gamma;
      }
      control(container,'environment.reward').value=env.reward;
      ctx.update(changes);
      showParameters();showReward();
    };
    showMethod();showParameters();showReward();
  };
})();
