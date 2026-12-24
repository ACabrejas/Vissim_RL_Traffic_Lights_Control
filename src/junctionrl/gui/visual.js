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
    const {scenarios,timing}=caps;
    const custom=typeof env.demand==='object', originalDemand=env.demand;
    container.innerHTML=`<div class="vj">
      <section class="box">
        <div class="vj-between"><h2>Junction &amp; demand</h2><span class="sub">Catalogue schematic</span></div>
        <div class="vj-pair">
          ${select('environment.scenario','Junction',Object.keys(scenarios),env.scenario)}
          ${select('environment.demand','Demand profile',caps.demands,custom?'custom':env.demand??'balanced',pretty,'Hourly arrival rates vary through equal periods of the episode. The traffic seed determines individual arrivals.')}
        </div>
        <div class="vj-layout"><div class="vj-diagram"></div><div>
          <div class="vj-between"><h3>Signal stages ${help('Select a stage to inspect its permitted movements. The controller can request any stage in the configured set. Previewing a stage does not change the draft.')}</h3><small>Preview only</small></div>
          <div class="vj-stages" role="group" aria-label="Preview signal stage"></div>
          <div class="vj-description" aria-live="polite"></div>
          <div class="vj-demand"><div class="vj-between"><b>Incoming demand</b><small>Peak veh/h ${help('Each bar represents one period from left to right. The number is the peak hourly arrival rate for this approach. Focus or hover on a row for exact rates.')}</small></div>
            <div class="vj-rates-host"></div></div>
        </div></div>
      </section>
      <section class="box">
        <div class="vj-between"><h2>Decision clock</h2><small>Simulated time</small></div>
        <div class="vj-pair">${number('environment.duration_s','Episode length (s)',env.duration_s)}
        ${number('environment.decision_s','Decision interval (s)',env.decision_s??3,'1',1,'Time between requests. Reducing the interval increases the number of learning decisions at the same traffic exposure.')}</div>
        <div class="vj-clock" aria-live="polite"></div>
        <div class="vj-limits"><b>Fixed timing ${help('The junction environment enforces the minimum green, amber and all-red clearance. A maximum green can force a switch even when the controller requests the same stage.')}</b>
          ${[['Minimum green','minimum_green_s'],['Amber','amber_s'],['All red','all_red_s'],['Maximum green','maximum_green_s']].map(([label,key])=>`<span>${label} <b>${fmt(timing[key])} s</b></span>`).join('')}
        </div>
      </section>
    </div>`;
    const find=q=>container.querySelector('.vj-'+q);
    const layout=()=>Object.hasOwn(scenarios,env.scenario)?scenarios[env.scenario]:null;
    const showRates=()=>find('rates-host').innerHTML=ratesChart(layout(),typeof env.demand==='object'?env.demand:caps.demand_rates[env.demand??'balanced']);
    function preview(i){
      const data=layout(),stage=data?.stages[i];
      find('diagram').innerHTML=schematic(data,stage);
      find('description').innerHTML=stage?`<strong>${i} · ${esc(stage.name)}</strong><div>${stage.movements.map(pair=>'<span>'+esc(movement(pair))+'</span>').join('')}</div>`:'';
      find('stages').querySelectorAll('button').forEach(btn=>btn.setAttribute('aria-pressed',Number(btn.dataset.index)===i));
    }
    function rebuild(){
      const stages=layout()?.stages||[];
      const ids=Array.isArray(env.stage_indices)?env.stage_indices.filter(i=>Number.isInteger(i)&&stages[i]):stages.map((_,i)=>i);
      find('stages').innerHTML=ids.map(i=>`<button type="button" aria-label="Stage ${i} · ${esc(stages[i].name)}" data-index="${i}" data-tip="${esc(stages[i].name)}">${i}</button>`).join('');
      find('stages').querySelectorAll('button').forEach(btn=>btn.onclick=()=>preview(Number(btn.dataset.index)));
      preview(ids[0]);
      showRates();
    }
    control(container,'environment.scenario').onchange=e=>{
      env.scenario=e.target.value;
      const changes={'environment.scenario':env.scenario};
      if('stage_indices' in env){delete env.stage_indices; changes['environment.stage_indices']=undefined}
      ctx.update(changes); rebuild();
    };
    control(container,'environment.demand').onchange=e=>{
      env.demand=e.target.value==='custom'?originalDemand:e.target.value;
      ctx.change('environment.demand',env.demand);
      showRates();
    };
    for(const key of ['duration_s','decision_s']){
      control(container,'environment.'+key).oninput=e=>{
        env[key]=Number.isFinite(e.target.valueAsNumber)?e.target.valueAsNumber:0;
        ctx.change('environment.'+key,env[key]);
        find('clock').innerHTML=clock(env);
      };
    }
    find('clock').innerHTML=clock(env);
    rebuild();
  };

  const methodLabel=value=>String(value).replaceAll('_',' ').toUpperCase();
  const inputLabel=value=>value==='traffic_v1'?'Traffic v1 · encoded':value==='raw'?'Raw observation':pretty(value);
  const parameterLabels={
    gamma:'Discount factor',learning_rate:'Learning rate',n_steps:'Steps',batch_size:'Batch size',
    buffer_size:'Replay capacity',learning_starts:'Learning starts',train_freq:'Training frequency',
    atoms:'Atoms',v_min:'Minimum support',v_max:'Maximum support',ent_coef:'Entropy coefficient',
    tau:'Target blend',target_update_interval:'Target update interval'
  };
  function sourcePanel(run){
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
      <p class="sub">${run.input_name==='traffic_v1'?'Traffic v1 maps each queue q to q / (5 + q). It encodes stages separately and scales signal clocks.':run.input_name==='raw'?'The raw input preserves the original queue counts.':'Input reconstruction unavailable for this encoding.'}</p>
      <details><summary>Full observation and reconstructed input</summary>
        ${row('Observation',obs)}${row('Network input',input)}
      </details>
      <div class="vj-check">
        <div><small>Recorded · ${esc(run.reward)}</small><strong>${fmt(d.reward)}</strong></div>
        <div><small>Recalculated</small><strong>${fmt(d.recalculated)}</strong></div>
        <p>${compatible?'The queue accumulated '+fmt(d.measurements.queue_seconds)+' vehicle-seconds over '+fmt(d.duration_s)+' s. The reward is its negative.':'Reward reconstruction requires a supported source reward and measurements.'}</p>
      </div>`;
  }

  function parameters(algo,spec){
    const values=algo.parameters||{}, defaults=spec?.defaults||{};
    const fields=[...new Set([...Object.keys(defaults),...Object.keys(values),'learning_rate','gamma'])];
    return fields.filter(name=>spec?.parameters?.includes(name)||Object.hasOwn(defaults,name)).map(name=>{
      const value=Object.hasOwn(values,name)?values[name]:defaults[name];
      const path='algorithm.parameters.'+name;
      const label=parameterLabels[name]||pretty(name);
      if(typeof value==='boolean')return select(path,label,['true','false'],String(value));
      if(value!==undefined&&value!==null&&typeof value!=='number')return `<div class="vj-field"><b>${esc(label)}</b><code>${esc(JSON.stringify(value))}</code></div>`;
      const optional=!Object.hasOwn(defaults,name);
      return `<div>${number(path,label,value??'','any',null,name+(optional?' · Leave blank for the package default.':' · Default '+fmt(defaults[name])))}
        <small>${esc(name)}${optional?' · Optional':''}</small></div>`;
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
          ${select('algorithm.inputs','Network input',caps.inputs,algo.inputs??'traffic_v1',inputLabel,'The encoder transforms observations before the policy sees them. Traffic measurements are still recorded separately.')}
        </div>
        <div class="vj-method"></div>
        <details class="vj-advanced"><summary>Advanced parameters</summary>
          <p class="sub">Changing algorithm resets its parameters. Blank optional fields use provider defaults.</p>
          <div class="vj-params"></div>
        </details>
        <div class="vj-reward">
          ${select('environment.reward','Reward',caps.rewards,env.reward??'queue_sum',pretty,'Vehicle-compatible rewards with package defaults. Selecting a new reward replaces any reward-specific parameters and interval objective.')}
          <div class="vj-formula"></div>
        </div>
      </section>
      <section class="box">
        <div class="vj-between"><h2>Source example ${help('These are saved training measurements and a reconstruction of the source learner’s input. New draft settings have no recorded outcomes.')}</h2><span class="tag">Recorded run</span></div>
        ${sourcePanel(run)}
      </section>
    </div>`;
    function showMethod(){
      const info=spec();
      const features=info?[info.off_policy?'Off-policy':'On-policy',info.policy,info.masked?'Action masking':null,info.recurrent?'Recurrent':null].filter(Boolean):[];
      find('method').innerHTML=`<div>${features.map(f=>'<span>'+esc(f)+'</span>').join('')}<span>Device · ${esc(algo.device??'cpu')}</span></div>
        <p class="sub">${algo.inputs==='raw'?'Queue counts and signal variables pass through unchanged.':'Traffic v1 scales queues and clocks and uses one-hot stage indicators.'}</p>`;
    }
    function showParameters(){
      const info=spec();
      const host=find('params');
      host.innerHTML=parameters(algo,info);
      host.querySelectorAll('[data-field]').forEach(input=>{
        const path=input.dataset.field,key=path.split('.').at(-1);
        input.oninput=()=>{
          const optional=!Object.hasOwn(info?.defaults||{},key);
          const value=input.tagName==='SELECT'?input.value==='true':
            input.value===''&&optional&&!input.validity.badInput?undefined:
            Number.isFinite(input.valueAsNumber)?input.valueAsNumber:null;
          algo.parameters??={};
          if(value===undefined)delete algo.parameters[key];else algo.parameters[key]=value;
          if(ctx.config.algorithm.parameters)ctx.change(path,value);
          else ctx.change('algorithm.parameters',structuredClone(algo.parameters));
        };
      });
    }
    function showReward(){
      const name=env.reward??'queue_sum';
      const text=env.interval_reward?'Interval objective · '+env.interval_reward.objective:
        caps.reward_descriptions[name]||'No formula available.';
      find('formula').innerHTML=`<small>${esc(name)} · ${env.interval_reward||env.reward_parameters?'Configured settings':'Vehicle-compatible defaults'}</small><p>${esc(text)}</p>`;
    }
    control(container,'algorithm.name').onchange=e=>{
      algo.name=e.target.value;
      algo.parameters=structuredClone(spec()?.defaults||{});
      ctx.update({'algorithm.name':algo.name,'algorithm.parameters':structuredClone(algo.parameters)});
      showMethod();showParameters();
    };
    control(container,'algorithm.inputs').onchange=e=>{
      algo.inputs=e.target.value;
      ctx.change('algorithm.inputs',algo.inputs);
      showMethod();
    };
    control(container,'environment.reward').onchange=e=>{
      env.reward=e.target.value;
      delete env.reward_parameters;delete env.interval_reward;
      ctx.update({'environment.reward':env.reward,'environment.reward_parameters':undefined,'environment.interval_reward':undefined});
      showReward();
    };
    showMethod();showParameters();showReward();
  };
})();
