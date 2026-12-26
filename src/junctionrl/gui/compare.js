'use strict';

// Keep the evidence checks independent of the DOM so the same guards cover exports.
const Comparison = (() => {
  const palette=['#007b70','#3e64b2','#bd6513','#8456aa','#b54560','#477890'];
  const metrics={
    vehicle_time_loss_s:{name:'Time loss',unit:'veh·s',lower:true},
    mean_queue_vehicles:{name:'Mean queue',unit:'veh',lower:true},
    vehicle_wait_s:{name:'Waiting time',unit:'veh·s',lower:true},
    arrived:{name:'Arrivals',unit:'veh',lower:false},
    inserted:{name:'Admissions',unit:'veh',lower:false}
  };
  const unique=items=>[...new Set(items)];
  const validSeed=n=>Number.isSafeInteger(n)&&n>=0;
  const sorted=items=>unique(items.filter(validSeed)).sort((a,b)=>a-b);
  const mean=values=>values.length&&values.every(Number.isFinite)?values.reduce((a,b)=>a+b,0)/values.length:null;
  const number=(v,digits=2)=>Number.isFinite(v)?v.toLocaleString('en-US',{maximumFractionDigits:digits,minimumFractionDigits:digits}):'—';
  const display=v=>v===undefined?'Not set':Array.isArray(v)?v.join(', '):typeof v==='object'?JSON.stringify(v):String(v);
  const metricValue=(row,key)=>Number.isFinite(row?.[key])&&row[key]>=0?row[key]:null;
  function serviceGap(row, initial, final) {
    const a=row?.[initial],b=row?.[final];
    return validSeed(a)&&validSeed(b)&&a>=b?a-b:null;
  }
  const flat=(obj,prefix='',out=new Map())=>{
    if(obj&&typeof obj==='object'&&!Array.isArray(obj)&&Object.keys(obj).length){
      for(const key of Object.keys(obj).sort())flat(obj[key],prefix?prefix+'.'+key:key,out);
    }else out.set(prefix,obj);
    return out;
  };
  // Canonicalize object keys without sorting ordered arrays such as training draws.
  const signature=obj=>JSON.stringify(obj,(_,v)=>v&&typeof v==='object'&&!Array.isArray(v)
    ?Object.fromEntries(Object.keys(v).sort().map(k=>[k,v[k]])):v);
  function differences(runs){
    const configs=runs.map(r=>flat(r.config||{}));
    return unique(configs.flatMap(c=>[...c.keys()])).map(path=>({path,values:configs.map(c=>c.get(path))}))
      .filter(row=>unique(row.values.map(v=>JSON.stringify(v))).length>1);
  }
  function labels(runs){
    const names=runs.map(r=>String(r.learner?.algorithm||'Unknown').toUpperCase()+' · '+(r.learner?.seed??'?'));
    const qualified=names.map((label,i)=>names.indexOf(label)===names.lastIndexOf(label)
      ?label:label+' · '+(runs[i].name||runs[i].source?.slice(0,8)||'run'));
    return qualified.map((name,i)=>qualified.indexOf(name)===qualified.lastIndexOf(name)?name:name+' ('+(i+1)+')');
  }
  function evidence(run,name){
    const supplied=run.config?.evaluation?.traffic_seeds;
    const expected=Array.isArray(supplied)?sorted(supplied):[];
    const actual=run.final?.length?run.final:Array.isArray(run.partialFinal)?run.partialFinal:[];
    const rows=new Map(),issues=[];
    const checkpoint=run.learner?.checkpoint;
    const declared=run.config?.training?.policy_seeds;
    if(!Array.isArray(declared)||!declared.includes(run.learner?.seed)||!declared.every(validSeed)||
       unique(declared).length!==declared.length||run.config?.algorithm?.name!==run.learner?.algorithm)
      issues.push('Learner identity does not match the manifest.');
    if(!expected.length||expected.length!==supplied.length)issues.push('Missing or duplicate planned traffic seeds.');
    if(!checkpoint)issues.push('The final checkpoint is unknown.');
    const pending=new Set(expected);
    for(const r of actual){
      if(!r||!validSeed(r.traffic_seed)){issues.push('Invalid traffic seed in evaluation.');continue}
      if(!pending.delete(r.traffic_seed)){
        rows.delete(r.traffic_seed);
        issues.push('Unexpected or repeated traffic seed '+r.traffic_seed+'.');continue;
      }
      if(!checkpoint||r.checkpoint!==checkpoint){
        issues.push('Stale evaluation at traffic seed '+r.traffic_seed+'.');continue;
      }
      rows.set(r.traffic_seed,r);
    }
    if(rows.size!==expected.length||!actual.length)
      issues.push(rows.size+' of '+expected.length+' held-out draws verified.');
    if(pending.size)issues.push('Missing traffic draw '+[...pending].slice(0,8).join(', ')+'. Inspect the evaluation files.');
    const splits=['training','validation'].map(k=>run.config?.[k]?.traffic_seeds);
    if(splits.some(s=>!Array.isArray(s)||!s.length||!s.every(validSeed)))issues.push('The training or validation traffic split cannot be verified.');
    if(splits.every(Array.isArray)&&splits[0].some(n=>splits[1].includes(n)))issues.push('Training and validation traffic overlap.');
    const prior=new Set(splits.flatMap(s=>Array.isArray(s)?s:[]));
    if(expected.some(seed=>prior.has(seed)))issues.push('Held-out traffic was also used for training or validation.');
    const diagnostics=(run.errors||[]).filter(e=>/^(Final evaluation|Run manifest|Training):/.test(e));
    return {run,name,expected,rows,issues:unique([...issues,...diagnostics])};
  }
  function assess(runs){
    const names=labels(runs);
    const groups=runs.map((r,i)=>evidence(r,names[i]));
    const seeds=sorted(groups.flatMap(g=>g.expected));
    const blocks=groups.flatMap(g=>g.issues.map(msg=>g.name+' · '+msg));
    const cautions=[];
    const environments=runs.map(r=>r.config?.environment||{});
    const differs=values=>unique(values.map(signature)).length>1;
    if(groups.length<2)blocks.push('Select at least two runs.');
    if(groups.some(g=>!validSeed(g.run.learner?.seed)))blocks.push('A learner seed is unknown.');
    const identities=runs.filter(r=>r.source).map(r=>signature([r.source,r.learner?.seed]));
    if(unique(identities).length<identities.length)blocks.push('Duplicate copies of the same learner were selected.');
    if(environments.some(e=>!e.scenario||!e.demand||!Number.isFinite(e.duration_s)||e.duration_s<=0))
      blocks.push('Scenario, demand or episode duration is missing.');
    for(const [key,label] of [['kind','Environment type'],['scenario','Junction geometry'],['demand','Demand'],
      ['duration_s','Episode horizon'],['stage_indices','Stage set'],['composition','Fleet composition'],['pedestrians','Pedestrian demand']]){
      if(differs(environments.map(e=>e[key])))blocks.push(label+' differs across runs.');
    }
    if(differs(groups.map(g=>g.expected)))blocks.push('Held-out seed sets differ. No partial overlap is averaged.');
    if(differs(environments.map(e=>e.decision_s??3)))cautions.push('Decision intervals differ. Fixed and Queue can change stages at different times. Each row uses its own interval’s reference, even on identical routes.');
    if(differs(environments.map(e=>[e.reward??'queue_sum',e.reward_parameters,e.interval_reward])))
      cautions.push('Reward definitions differ. Compare traffic outcomes instead of training returns.');
    if(differs(runs.map(r=>r.learner?.episodes)))cautions.push('Completed training episode counts differ.');
    if(differs(runs.map(r=>r.config?.training?.traffic_seeds)))cautions.push('Training traffic differs across runs.');
    if(differs(runs.map(r=>r.config?.validation?.traffic_seeds)))cautions.push('Validation traffic differs across runs.');
    if(groups.some(g=>g.run.learner?.episodes<g.run.config?.training?.episodes))
      cautions.push('At least one learner has incomplete committed training against its planned exposure.');
    // Same seed numbers alone are insufficient if the scheduled movements differ in count.
    const badSchedule=seeds.filter(seed=>{
      const rows=groups.map(g=>g.rows.get(seed));
      if(rows.some(r=>!r))return false;
      return rows.some(r=>!validSeed(r.scheduled)||r.scheduled!==rows[0].scheduled);
    });
    if(badSchedule.length)blocks.push('Scheduled vehicle counts are missing or differ for traffic seed '+badSchedule.slice(0,8).join(', ')+'.');
    const unverified=[],mismatch=[];
    for(const seed of seeds){
      const routes=groups.flatMap(g=>{
        const row=g.rows.get(seed);
        return [row,row?.baselines?.fixed,row?.baselines?.queue].map(r=>r?.routes_sha256);
      });
      if(routes.includes(undefined))unverified.push(seed);
      const known=routes.filter(r=>r!==undefined);
      if(new Set(known).size>1||known.some(r=>typeof r!=='string'||!/^[0-9a-f]{64}$/.test(r)))mismatch.push(seed);
    }
    if(mismatch.length)blocks.push('Scheduled routes differ or have an invalid digest for traffic seed '+mismatch.slice(0,8).join(', ')+'.');
    if(unverified.length)cautions.push('Route digests are missing for traffic seed '+unverified.slice(0,8).join(', ')+'. Matching seeds and counts alone cannot verify identical journeys.');
    const learners=sorted(runs.map(r=>r.learner?.seed));
    // Config letters are local to this selection. Only the learner seed list is ignored.
    const arms=new Map();
    for(const [index,g] of groups.entries()){
      const config=g.run.config||{};
      const key=signature({...config,training:{...config.training,policy_seeds:undefined}});
      if(!arms.has(key))arms.set(key,{id:String.fromCharCode(65+arms.size),indices:[],seeds:new Set()});
      const arm=arms.get(key);
      arm.indices.push(index);
      g.configId=arm.id;
      if(validSeed(g.run.learner?.seed))arm.seeds.add(g.run.learner.seed);
    }
    const configurations=[...arms.values()].map(arm=>({...arm,seeds:sorted([...arm.seeds])}));
    const counts=configurations.map(arm=>arm.seeds.length);
    if(configurations.some(arm=>arm.indices.length!==arm.seeds.length))
      cautions.push('Repeated learner seeds within a configuration are not independent replications. Its spread is withheld.');
    const low=Math.min(...counts),high=Math.max(...counts);
    const replication=counts.length?(low===high?String(low):low+'–'+high):'0';
    return {groups,seeds,learners,configurations,blocks:unique(blocks),cautions,replication,unverified,paired:!blocks.length};
  }
  function reference(model,key){
    if(key==='fixed'||key==='queue')return {name:key==='fixed'?'Fixed':'Queue',value:(_,row)=>row.baselines?.[key]};
    const group=model.groups[Number(key)];
    if(!group)throw Error('Unknown comparison reference.');
    return {name:group.name,value:(_,row)=>group.rows.get(row.traffic_seed)};
  }
  function aggregate(model,metric,ref,seed=null){
    const selected=seed===null?model.seeds:[seed];
    const base=reference(model,ref);
    return model.groups.map(g=>{
      const rows=selected.map(k=>g.rows.get(k));
      const actual=rows.map(r=>metricValue(r,metric));
      const references=rows.map(r=>{
        const b=r&&base.value(g,r);
        return b&&r.scheduled===b.scheduled?b:null;
      });
      const controls=references.map(b=>metricValue(b,metric));
      const count=rows.filter((_,i)=>actual[i]!==null&&controls[i]!==null).length;
      const complete=count===selected.length&&count>0&&model.paired;
      const raw=model.paired||seed!==null;
      const result=raw?mean(actual):null;
      const baseline=complete?mean(controls):null;
      return {
        group:g, actual:result, baseline, delta:complete?mean(actual.map((v,i)=>v-controls[i])):null,
        pairs:model.paired?count:0, expected:selected.length,
        arrived:raw?mean(rows.map(r=>metricValue(r,'arrived'))):null,
        inserted:raw?mean(rows.map(r=>metricValue(r,'inserted'))):null,
        scheduled:raw?mean(rows.map(r=>metricValue(r,'scheduled'))):null,
        notInserted:raw?mean(rows.map(r=>serviceGap(r,'scheduled','inserted'))):null,
        unfinished:raw?mean(rows.map(r=>serviceGap(r,'inserted','arrived'))):null,
        teleports:raw?mean(rows.map(r=>metricValue(r,'teleports'))):null,
        collisions:raw?mean(rows.map(r=>metricValue(r,'colliding_vehicles'))):null,
        referenceService:model.paired?['arrived','inserted','scheduled'].map(key=>
          mean(references.map(r=>metricValue(r,key)))):[]
      };
    });
  }
  // Equal weight per learner after averaging identical held-out draws within that learner.
  // This range describes observed learner means. It is not a confidence interval.
  function spread(model,rows){
    if(!model.paired||!model.seeds.length)return [];
    const summaries=[];
    for(const arm of model.configurations){
      if(arm.seeds.length<2||arm.seeds.length!==arm.indices.length)continue;
      const members=arm.indices.map(i=>rows[i]);
      if(members.some(r=>!r||r.expected!==model.seeds.length||r.pairs!==r.expected||!Number.isFinite(r.actual)))continue;
      const episodes=members.map(r=>r.group.run.learner.episodes);
      if(!episodes.every(n=>Number.isSafeInteger(n)&&n>0&&n===episodes[0]))continue;
      const values=members.map(r=>r.actual);
      summaries.push({id:arm.id,seeds:arm.seeds,draws:model.seeds.length,mean:mean(values),
        min:Math.min(...values),max:Math.max(...values)});
    }
    return summaries;
  }
  // One sample per learner and held-out traffic draw. Never infer replication from point count.
  function tradePoints(model,xKey,yKey,seed=null){
    if(!model.paired||!Object.hasOwn(metrics,xKey)||!Object.hasOwn(metrics,yKey)||xKey===yKey||
       seed!==null&&!model.seeds.includes(seed))return null;
    const seeds=seed===null?model.seeds:[seed];
    const count=seeds.length*model.groups.length;
    if(count>1200)return {count,limited:true};
    const points=new Map();
    let missing=0;
    model.groups.forEach((g,i)=>{
      for(const traffic of seeds){
        const row=g.rows.get(traffic);
        const x=metricValue(row,xKey),y=metricValue(row,yKey);
        if(x===null||y===null){missing++;continue}
        const key=x+','+y;
        if(!points.has(key))points.set(key,{x,y,observations:[]});
        points.get(key).observations.push({index:i,traffic});
      }
    });
    return {count,missing,points:[...points.values()]};
  }
  function axis(values,steps,integral=false){
    const min=Math.min(...values),max=Math.max(...values);
    const pad=(max-min)*.08 || Math.max(1,max*.1);
    const lo=Math.max(0,min-pad),hi=max+pad;
    const target=(hi-lo)/steps;
    const power=10**Math.floor(Math.log10(target));
    let step=([1,2,2.5,3,4,5,6,8,10].find(v=>v*power>=target)||10)*power;
    if(integral)step=Math.ceil(step);
    const first=Math.floor(lo/step)*step;
    const count=Math.max(1,Math.ceil((hi-first)/step));
    const ticks=Array.from({length:count+1},(_,i)=>first+i*step);
    return {ticks,fraction:v=>(v-first)/(count*step)};
  }
  function quote(v){
    let s=String(v??'');
    if(typeof v==='string'&&/^[\s]*[=+@-]/.test(s))s="'"+s;
    return '"'+s.replaceAll('"','""')+'"';
  }
  // Compare only outcomes on exactly the selected draws. These are checks, not causal diagnoses.
  function findings(model,metric,ref,seed=null){
    if(!model.paired)return [];
    const flags=[];
    const rows=aggregate(model,metric,ref,seed);
    const fixed=aggregate(model,metric,'fixed',seed),queue=aggregate(model,metric,'queue',seed);
    const admissions=aggregate(model,'inserted',ref,seed);
    const label=n=>n>0?'+'+number(n):number(n);
    const reversed=(x,y)=>Number.isFinite(x)&&Number.isFinite(y)&&x*y<0;
    rows.forEach(({group,delta},i)=>{
      if(reversed(fixed[i].delta,queue[i].delta))
        flags.push({index:i,kind:'Reference reversal',text:group.name+' · '+metrics[metric].name+' changes direction against Fixed ('+label(fixed[i].delta)+') and Queue ('+label(queue[i].delta)+' '+metrics[metric].unit+'). Check both references.'});
      const admitted=admissions[i];
      if(metrics[metric].lower&&Number.isFinite(delta)&&delta<0&&Number.isFinite(admitted.delta)&&admitted.delta<0)
        flags.push({index:i,kind:'Admission gap',text:group.name+' · Lower '+metrics[metric].name.toLowerCase()+' with fewer admissions ('+number(admitted.actual)+' vs '+number(admitted.baseline)+'). Check arrived, admitted and due counts.'});
    });
    if(seed===null)for(const arm of model.configurations){
      if(arm.indices.length<3||arm.seeds.length!==arm.indices.length||ref!=='queue'&&ref!=='fixed')continue;
      const values=arm.indices.map(i=>rows[i].delta);
      if(!values.every(Number.isFinite)||new Set(arm.indices.map(i=>rows[i].group.run.learner.episodes)).size!==1)continue;
      const overall=mean(values);
      values.forEach((_,j)=>{
        const i=arm.indices[j];
        if(reversed(overall,mean(values.filter((_,k)=>k!==j))))
          flags.push({index:i,kind:'Seed sensitivity',text:'Config '+arm.id+' · Excluding learner '+rows[i].group.run.learner.seed+' reverses the mean difference. Inspect individual learners.'});
      });
    }
    return flags;
  }

  function csv(model,metric,ref,seed=null){
    const base=reference(model,ref);
    const flags=findings(model,metric,ref,seed);
    const scope=seed===null?'Mean across '+model.seeds.length+' draws':'Draw '+seed;
    const messages=[...model.cautions];
    if(model.configurations.some(a=>a.seeds.length===1))messages.push('One learner seed in at least one configuration. Training variability is unknown.');
    const rows=[['run','source_id','algorithm','learner_seed','checkpoint','phase','traffic_seed','scenario','demand',
      'horizon_s','decision_s','metric','unit','learner','reference','reference_value','learner_minus_reference',
      'arrived','inserted','scheduled','status','cautions','source_file','selection_config','reference_source_id','reference_learner_seed','fixed_value','queue_value','finding_scope','routes_sha256','route_check',
      'not_inserted','inserted_without_arrival','teleports','colliding_vehicles','reference_scheduled','reference_inserted','reference_arrived']];
    for(const k of seed===null?model.seeds:[seed]){
      for(const row of aggregate(model,metric,ref,k)){
        const r=row.group.run,env=r.config?.environment||{};
        const groupIndex=model.groups.indexOf(row.group);
        const scoped=flags.filter(f=>f.index===groupIndex).map(f=>scope+' · '+f.kind+' · '+f.text);
        const draw=row.group.rows.get(k);
        const verified=key=>draw&&draw.scheduled===draw.baselines?.[key]?.scheduled?metricValue(draw.baselines[key],metric):null;
        const control=model.paired&&draw?base.value(row.group,draw):null;
        const status=model.blocks.length?model.blocks.join(' | '):row.pairs?'Paired':'Missing outcome or matching reference';
        rows.push([r.name,r.source,r.learner?.algorithm,r.learner?.seed,r.learner?.checkpoint,'evaluation',k,
          env.scenario,display(env.demand),env.duration_s,env.decision_s??3,metric,metrics[metric].unit,row.actual,
          base.name,row.baseline,row.delta,row.arrived,row.inserted,row.scheduled,status,[...messages,...scoped].join(' | '),'evaluation.json',row.group.configId,
          model.groups[Number(ref)]?.run.source,model.groups[Number(ref)]?.run.learner.seed,verified('fixed'),verified('queue'),scoped.length?scope:'',
          draw?.routes_sha256,!model.paired?'Pairing unavailable':model.unverified.includes(k)?'Unverified':'Matched',
          row.notInserted,row.unfinished,row.teleports,row.collisions,control?.scheduled,control?.inserted,control?.arrived]);
      }
    }
    return rows.map(row=>row.map(quote).join(',')).join('\r\n')+'\r\n';
  }
  return {findings,tradePoints,axis,assess,aggregate,differences,spread,csv,metrics,reference,palette,number,display};
})();
if(typeof module!=='undefined')module.exports=Comparison;

if(typeof window!=='undefined')window.renderComparison=function renderComparison(container,runs,openRun){
  const {assess,aggregate,differences,spread,csv,metrics,reference,palette,number,display}=Comparison;
  const model=assess(runs),{groups,seeds,blocks,cautions,replication,paired}=model;
  const diff=differences(runs);
  const metricHelp={
    vehicle_time_loss_s:'Vehicle-seconds lost relative to ideal travel time. Check vehicle admissions and completions before interpreting a lower total.',
    mean_queue_vehicles:'Mean number of queued vehicles across the scored window.',
    vehicle_wait_s:'Vehicle-seconds of waiting during the scored window. Check the service counts alongside the total.',
    arrived:'Vehicles that completed their trips during the scored window.',
    inserted:'Vehicles that entered the network during the scored window.'
  };
  const option=(v,t)=>`<option value="${esc(v)}">${esc(t)}</option>`;
  const swatch=i=>`<i class="cmp-dot" aria-hidden="true" style="background:${palette[i%palette.length]}"></i>`;
  const configTag=g=>`<span class="cmp-id" data-tip="Config ${g.configId} · Same stored settings except the learner seed list">${g.configId}</span>`;
  const runLink=(g,i)=>`<button class="cmp-link" data-open="${i}" aria-description="Inspect final evaluation">${configTag(g)} ${swatch(i)}<span>${esc(g.name)}</span><span aria-hidden="true">↗</span></button>`;
  const List=items=>`<ul>${items.map(msg=>'<li>'+esc(msg)+'</li>').join('')}</ul>`;
  const drawCount=seeds.length;
  const overlap=groups.length?seeds.filter(s=>groups.every(g=>g.rows.has(s))).length:0;
  const coverageButton='<button type="button" class="cmp-link cmp-repair" data-show-coverage>Check affected evidence</button>';
  const inspection=groups.map((g,i)=>{
    const incomplete=g.expected.filter(seed=>!g.rows.has(seed));
    return `<tr><th scope="row">${runLink(g,i)}</th>
      <td>${esc(g.run.name)}</td><td>${esc(g.run.learner?.checkpoint||'Missing')}</td>
      <td>${g.rows.size} / ${g.expected.length}${incomplete.length?`<div class="cmp-gap">Missing seeds ${incomplete.slice(0,8).join(', ')}${incomplete.length>8?' and '+(incomplete.length-8)+' more':''}</div>`:''}</td>
      <td title="${esc(g.run.source)}"><code>${esc(g.run.source?.slice(0,12)||'Unavailable')}</code></td>
      <td>${g.run.report&&Number.isSafeInteger(g.run.index)?'<a href="/report/'+g.run.index+'" target="_blank" rel="noopener" aria-label="Source report for '+esc(g.name)+' (opens in new tab)">Report ↗</a>':'No saved report'}</td></tr>`;
  }).join('');
  container.innerHTML=`<div class="cmp">
    <nav class="cmp-links" aria-label="Comparison sections">
      <button data-show-coverage>Check sources</button>
      <button data-section="curves">Learning curves</button>
      ${paired?'<button data-section="trade">Trade-offs</button>':''}
      <button data-section="config">Settings · ${diff.length} changed</button>
    </nav>
    <section class="box cmp-summary">
      <div class="head"><div><h2>Held-out comparison ${help('Each row is one trained learner. A traffic seed specifies a demand draw. Repeating a draw with the same policy does not create another independent learner.')}</h2>
        <p class="sub">${groups.length} learners · ${model.configurations.length} configuration${model.configurations.length===1?'':'s'} · ${replication} learner seed${replication==='1'?'':'s'} per configuration · ${overlap} / ${drawCount} common traffic draws</p></div>
        <div class="cmp-actions"><span class="cmp-status ${paired&&!model.unverified.length?'':'cmp-warn'}">${!paired?'Pairing unavailable':model.unverified.length?'Seeds and counts only':'Matched routes'}</span>
        <button data-csv ${!seeds.length?'disabled':''}>Export CSV ↓</button></div>
      </div>
      <p class="cmp-guide">Held-out traffic tests the saved policy on separate demand draws. Choose an outcome and a reference, then check how many vehicles each controller served.</p>
      ${blocks.length?'<div class="cmp-block"><b>Showing individual draws only. Cross-run averages and differences are withheld.</b>'+List(blocks)+
        '<p>Check the affected runs below. For a paired comparison, select runs with the same held-out protocol and complete reports. If routes differ, use runs based on the same saved traffic inputs.</p>'+coverageButton+'</div>':''}
      <div class="cmp-notes"><div>
        <b>Descriptive only</b> · ${replication==='1'?'One distinct learner seed per configuration. Traffic draws do not measure training variability.':'No confidence interval or significance claim is inferred from these runs.'}
      </div>${cautions.length?List(cautions):''}${!blocks.length&&model.unverified.length?'<p>Open intact reports with route digests to verify matching routes. Treat the displayed differences as provisional.</p>'+coverageButton:''}</div>
      <div class="cmp-filters">
        <label>Traffic outcome<select data-cmp-metric>${Object.entries(metrics).map(([k,v])=>option(k,v.name+' ('+v.unit+')')).join('')}</select></label>
        <label>Reference<select data-cmp-ref ${paired?'':'disabled'}>${option('fixed','Fixed signal')}${option('queue','Queue controller')}${groups.map((g,i)=>option(i,g.name)).join('')}</select></label>
        <label>Held-out traffic<select data-cmp-draw ${seeds.length?'':'disabled'}>${paired?option('all','Mean · all '+seeds.length+' draws'):seeds.length?'':option('none','Unavailable')}${seeds.map(s=>option(s,'Traffic seed '+s)).join('')}</select></label>
      </div>
      <div class="cmp-announcement" role="status"></div>
      <div class="cmp-results"></div>
      <details class="cmp-evidence"><summary>Coverage & source reports</summary>
        <p class="sub">Each count is saved held-out draws verified against the manifest, out of draws planned. Open the learner to inspect its measurements. If evidence is missing, open the intact original run folder or finish the original job from Execution.</p>
        <div class="cmp-scroll" tabindex="0" role="region" aria-label="Source reports"><table class="cmp-table"><thead><tr><th>Config · learner seed</th><th>Folder</th><th>Checkpoint</th><th>Verified / planned</th><th>Source</th><th>Evidence</th></tr></thead><tbody>${inspection}</tbody></table></div>
      </details>
    </section>
    <div class="cmp-curves"></div>
    ${paired?`<details class="box cmp-trade"><summary>Held-out trade-offs <span>Explore two outcomes</span></summary>
      <div class="cmp-axes"><label>Horizontal axis<select data-trade-x></select></label>
        <label>Vertical axis<select data-trade-y></select></label>
        <button data-trade-reset>All traffic draws</button>
      </div>
      <p class="sub cmp-trade-count"></p>
      <div class="cmp-cloud"><div class="cmp-plot"></div><div class="cmp-selection"></div></div>
      <div class="cmp-key">${groups.map((g,i)=>'<span>'+swatch(i)+esc(g.name)+'</span>').join('')}</div>
      <p class="sub">Each observation is one learner on one held-out traffic draw. Draws from the same learner share a trained policy. Focus a point and use arrow keys to move through the positions. Axes fit the visible data.</p>
    </details>`:''}

    <section class="box cmp-config"><div class="head"><h2>Configuration differences</h2><span class="tag">${diff.length} changed settings</span></div>
    <p class="sub">Letters group identical stored settings except learner seed lists. Each letter applies only to this selection.</p>
    ${diff.length?`<p class="sub">Highlighted values differ from the first run. Scroll inside the table for additional columns.</p>
      <div class="cmp-scroll" tabindex="0" role="region" aria-label="Configuration differences"><table class="cmp-table"><thead><tr><th>Setting</th>${groups.map((g,i)=>'<th>'+configTag(g)+swatch(i)+esc(g.name)+'</th>').join('')}</tr></thead>
      <tbody>${diff.map(row=>`<tr><th scope="row">${esc(row.path)}</th>${row.values.map(v=>'<td><span class="'+(JSON.stringify(v)!==JSON.stringify(row.values[0])?'cmp-changed':'')+'">'+esc(display(v))+'</span></td>').join('')}</tr>`).join('')}</tbody></table></div>`:'<p class="sub">No setting differs between the selected manifests.</p>'}
    </section>
  </div>`;
  const el=q=>container.querySelector(q);
  function focusCoverage(){
    const section=el('.cmp-evidence');section.open=true;
    section.querySelector('summary').focus();
  }
  const bindCoverage=host=>host.querySelectorAll('[data-show-coverage]').forEach(button=>button.onclick=focusCoverage);
  bindCoverage(container);
  container.querySelectorAll('[data-section]').forEach(button=>button.onclick=()=>{
    const section=el('.cmp-'+button.dataset.section);
    if(section.matches('details'))section.open=true;
    const heading=section.querySelector('h2, summary')||section;
    if(!heading.matches('summary'))heading.tabIndex=-1;
    heading.focus({preventScroll:true});
    heading.scrollIntoView({block:'start'});
  });
  if(typeof window.renderCurves!=='function')el('[data-section=curves]').hidden=true;
  const chosen=()=>[el('[data-cmp-metric]').value,el('[data-cmp-ref]').value,
    el('[data-cmp-draw]').value==='all'?null:Number(el('[data-cmp-draw]').value)];
  function setupTrade(){
    const panel=el('.cmp-trade');
    if(!panel)return;
    const horizontal=el('[data-trade-x]'),vertical=el('[data-trade-y]');
    const plot=el('.cmp-plot'),info=el('.cmp-selection'),reset=el('[data-trade-reset]');
    const name=k=>metrics[k].name+' ('+metrics[k].unit+')';
    horizontal.innerHTML=vertical.innerHTML=Object.keys(metrics).map(k=>option(k,name(k))).join('');
    vertical.value='arrived';
    let selected=0;
    function filter(seed){
      const control=el('[data-cmp-draw]');
      control.value=seed===null?'all':String(seed);
      control.dispatchEvent(new Event('change',{bubbles:true}));
    }
    reset.onclick=()=>filter(null);
    function draw(){
      if(!panel.open)return;
      const seed=chosen()[2],x=horizontal.value,y=vertical.value;
      const data=Comparison.tradePoints(model,x,y,seed);
      const caption=el('.cmp-trade-count');
      reset.disabled=seed===null;
      plot.replaceChildren();info.replaceChildren();
      if(!data||data.limited||!data.points.length){
        caption.textContent=data?.limited?'Choose one held-out traffic draw to plot up to 1,200 observations.':'No complete observations for these outcomes. Choose a different outcome or check coverage.';
        const next=document.createElement('button');
        next.className='cmp-link cmp-repair';
        next.textContent=data?.limited?'Choose held-out traffic':'Check affected evidence';
        next.onclick=data?.limited?()=>el('[data-cmp-draw]').focus():focusCoverage;
        info.append(next);
        return;
      }
      const {count,missing,points}=data;
      const overlap=points.filter(p=>p.observations.length>1).length;
      caption.textContent=(seed===null?'All held-out draws':'Traffic seed '+seed)+' · '+(count-missing)+' observations at '+points.length+' positions'+
        (overlap?' · Numbered circles show exact overlaps':'')+(missing?' · '+missing+' missing outcomes excluded':'');
      const w=Math.max(240,plot.clientWidth),h=278;
      const left=59,right=w-30,top=34,bottom=h-47;
      const vehicles=k=>k==='arrived'||k==='inserted';
      const ax=Comparison.axis(points.map(p=>p.x),w<480?2:4,vehicles(x));
      const ay=Comparison.axis(points.map(p=>p.y),4,vehicles(y));
      const X=v=>left+ax.fraction(v)*(right-left),Y=v=>bottom-ay.fraction(v)*(bottom-top);
      const fmt=v=>v.toLocaleString('en-US',{maximumSignificantDigits:5,notation:v>=1e5?'compact':'standard'});
      const label=p=>p.observations.slice(0,3).map(o=>groups[o.index].name+' · traffic '+o.traffic).join(' / ')+
        (p.observations.length>3?' and '+(p.observations.length-3)+' more':'')+' · '+metrics[x].name+' '+fmt(p.x)+' '+metrics[x].unit+
        ' · '+metrics[y].name+' '+fmt(p.y)+' '+metrics[y].unit;
      plot.innerHTML=`<svg viewBox="0 0 ${w} ${h}" role="group" aria-label="${esc(name(y)+' versus '+name(x))}">
        <text x="4" y="14" class="cmp-axis">${esc(name(y))}</text>
        ${ay.ticks.map(t=>`<path d="M${left} ${Y(t)}H${right}"/><text text-anchor="end" x="${left-9}" y="${Y(t)+4}">${fmt(t)}</text>`).join('')}
        ${ax.ticks.map(t=>`<path d="M${X(t)} ${top}V${bottom}"/><text text-anchor="middle" x="${X(t)}" y="${bottom+18}">${fmt(t)}</text>`).join('')}
        <text class="cmp-axis" text-anchor="middle" x="${(left+right)/2}" y="${h-4}">${esc(name(x))}</text>
        ${points.map((p,i)=>{
          const n=p.observations.length;
          const radius=n===1?6:n<10?10:14;
          return `<g tabindex="-1" role="button" aria-label="${esc(label(p))}" data-tip="${esc(label(p))}" data-trade-mark="${i}" transform="translate(${X(p.x)} ${Y(p.y)})">
            <circle class="cmp-halo" r="${radius+4}"/><circle r="${radius}" stroke="white" stroke-width="1.5" fill="${n===1?palette[p.observations[0].index]:'#1c3b53'}"/>
            ${n>1?'<text y="3.5" text-anchor="middle">'+(n>99?'99+':n)+'</text>':''}</g>`;
        }).join('')}</svg>`;
      const marks=plot.querySelectorAll('[data-trade-mark]');
      function focus(i){
        selected=i;
        marks.forEach((m,k)=>{
          m.setAttribute('aria-pressed',k===i);m.setAttribute('tabindex',k===i?'0':'-1');
        });
        const p=points[i];
        info.innerHTML=`<strong>Selected position</strong>
          <div>${esc(name(x))}<b>${fmt(p.x)}</b></div><div>${esc(name(y))}<b>${fmt(p.y)}</b></div>
          <small>Filter by traffic seed</small>${p.observations.map(o=>`<button data-trade-seed="${o.traffic}" ${o.traffic===seed?'disabled':''}>${swatch(o.index)}${esc(groups[o.index].name)} · traffic ${o.traffic}</button>`).join('')}`;
        info.querySelectorAll('[data-trade-seed]').forEach(b=>b.onclick=()=>{
          filter(Number(b.dataset.tradeSeed));el('[data-cmp-draw]').focus();
        });
      }
      marks.forEach((mark,i)=>{
        mark.onclick=()=>focus(i);
        mark.onkeydown=e=>{
          const keys={ArrowLeft:i-1,ArrowUp:i-1,ArrowRight:i+1,ArrowDown:i+1,Home:0,End:marks.length-1,Enter:i,' ':i};
          if(!Object.hasOwn(keys,e.key))return;
          e.preventDefault();
          const next=Math.min(marks.length-1,Math.max(0,keys[e.key]));
          focus(next);marks[next].focus();
        };
      });
      focus(Math.min(selected,points.length-1));
    }
    function change(){
      selected=0;
      for(const item of horizontal.options)item.disabled=item.value===vertical.value;
      for(const item of vertical.options)item.disabled=item.value===horizontal.value;
      draw();
    }
    let observedWidth=0;
    const watch=new ResizeObserver(()=>{
      if(!panel.isConnected){watch.disconnect();return}
      if(panel.open&&observedWidth!==plot.clientWidth){observedWidth=plot.clientWidth;draw()}
    });
    panel.ontoggle=()=>{if(panel.open){watch.observe(plot);draw()}else watch.disconnect()};
    horizontal.onchange=vertical.onchange=change;
    el('[data-cmp-draw]').addEventListener('change',change);
    change();
  }

  const bindRunLinks=()=>container.querySelectorAll('[data-open]').forEach(button=>
    button.onclick=()=>{
      const draw=el('[data-cmp-draw]');
      openRun(groups[Number(button.dataset.open)].run.index,draw.disabled?'all':draw.value);
    });
  function render(){
    if(!seeds.length){
      el('.cmp-results').innerHTML='<p class="cmp-block">These manifests declare no held-out traffic. Open coverage to identify the selected runs and check their source reports.</p>'+coverageButton;
      bindCoverage(el('.cmp-results'));
      bindRunLinks();
      return;
    }
    const [metric,ref,seed]=chosen();
    const rows=aggregate(model,metric,ref,seed);
    const {name,unit,lower}=metrics[metric];
    const base=reference(model,ref);
    const summaries=seed===null?spread(model,rows):[];
    const ranges=summaries.length?`<div class="cmp-ranges">
      <strong>Across learner seeds · ${name.toLowerCase()} (${unit})</strong> ${help('Within each configuration, average the same traffic draws for each learner first. The range spans these learner means. Only complete pairs with distinct learner seeds and equal training episode counts qualify.')}
      ${summaries.map(s=>`<div class="cmp-range"><b>Config ${s.id}</b>
        <span>Learner seeds ${s.seeds.join(', ')} · ${s.draws} traffic draw${s.draws===1?'':'s'} each</span>
        <span>Mean <b>${number(s.mean)}</b></span><span>Observed range <b>${number(s.min)} – ${number(s.max)}</b></span></div>`).join('')}
    </div>`:'';
    const flags=Comparison.findings(model,metric,ref,seed);
    const advisory=flags.length?'<div class="cmp-advice">'+flags.map(f=>
      '<div><b>'+esc(f.kind)+'</b> '+esc(f.text)+' <button class="cmp-link" data-open="'+f.index+'">Inspect ↗</button></div>').join('')+'</div>':'';
    const maximum=Math.max(0,...rows.map(r=>Math.abs(r.delta??0)));
    const digits=metric==='arrived'||metric==='inserted'?(seed===null?2:0):2;
    const signed=v=>(v>0?'+':v<0?'−':'')+number(Math.abs(v),digits);
    const width=v=>maximum?Math.abs(v/maximum)*50:0;
    const bar=(v,i)=>v===null?'—':`<span class="cmp-track" aria-hidden="true"><i style="left:${v<0?50-width(v):50}%;width:${width(v)}%;background:${palette[i%palette.length]}"></i></span><b>${signed(v)}</b>`;
    const counts=values=>values.map(n=>number(n,seed===null?1:0)).join(' / ');
    const invalid=rows.some(r=>r.pairs!==r.expected);
    const notes=paired&&invalid?'<div class="cmp-block"><p>A learner value, matching reference or scheduled count is unavailable. Its difference is withheld. Try another outcome or draw, or open coverage to locate the source reports.</p>'+coverageButton+'</div>':'';
    const detail=paired&&seed===null&&seeds.length>1&&seeds.length<=50?
      '<details class="cmp-draws"><summary>Individual traffic draws · '+esc(name)+' ('+esc(unit)+')</summary>'+
      '<div class="cmp-scroll" tabindex="0" role="region" aria-label="Individual traffic draws"><table class="cmp-table"><thead><tr><th>Traffic seed</th>'+
      groups.map(g=>'<th>'+esc(g.name)+'</th>').join('')+'</tr></thead><tbody>'+
      seeds.map(n=>'<tr><th><button class="cmp-link" data-draw-id="'+n+'">'+n+' ↗</button></th>'+
        groups.map(g=>'<td>'+number(g.rows.get(n)?.[metric],digits)+'</td>').join('')+'</tr>').join('')+
      '</tbody></table></div></details>':'';
    const preference=lower?'Before treating a lower value as better, check equal time windows and comparable admissions and completions.':'Compare admissions and completions over equal time windows.';
    const meta=seed===null?'Mean of paired draws':'Traffic seed '+seed;
    el('.cmp-announcement').textContent=name+' · '+meta+' · '+rows.length+' learner rows.'+(invalid&&paired?' Some differences are withheld.':'');
    el('.cmp-results').innerHTML=`<div class="cmp-meta"><strong>${name} · ${unit} ${help(metricHelp[metric])}</strong><span>${meta} · ${preference}</span></div>
      ${paired?`<div class="cmp-reading">
        <strong>${rows.filter(r=>r.delta!==null).length} of ${rows.length} differences available</strong>
        <span>Learner minus ${esc(base.name)} · A negative value means ${lower?'less '+esc(name.toLowerCase()):'fewer '+esc(name.toLowerCase())}.</span>
      </div>`:''}
      <div class="cmp-scroll-guide" hidden>
        <span>More columns · Scroll across or use the arrow keys inside the table.</span>
        <button data-table-end>Service counts →</button>
      </div>
      <div class="cmp-scroll" tabindex="0" role="region" aria-label="Learner outcomes and service counts">
        <table class="cmp-table cmp-outcomes"><thead><tr>
          <th>Config · learner seed</th><th>Learner</th>
          ${paired?`<th>${esc(base.name)}</th><th>Δ from reference ${help('Each difference is learner minus reference on the same traffic draw. The all-draw view averages differences before rounding. The centre of the track is zero. Each chart scales to the largest absolute difference.')}</th><th>Pairs</th>`:''}
          <th>Learner completed / admitted / scheduled ${help('A low time loss can reflect fewer admissions. Check how many vehicles entered and arrived under each controller.')}</th>
          ${paired?'<th>Reference completed / admitted / scheduled</th>':''}
          <th>Learner never admitted / admitted without arrival</th><th>Learner teleports / colliding vehicles</th>
        </tr></thead><tbody>${rows.map((r,i)=>`<tr>
          <th scope="row">${runLink(r.group,i)}</th>
          <td data-title="Learner">${number(r.actual,digits)}</td>
          ${paired?`<td data-title="Reference">${number(r.baseline,digits)}</td>
            <td class="cmp-effect" data-title="Difference"><div>${bar(r.delta,i)}</div></td>
            <td data-title="Pairs">${r.pairs} / ${r.expected}</td>`:''}
          <td data-title="Learner completed / admitted / scheduled">${counts([r.arrived,r.inserted,r.scheduled])}</td>
          ${paired?'<td data-title="Reference completed / admitted / scheduled">'+counts(r.referenceService)+'</td>':''}
          <td data-title="Learner never admitted / admitted without arrival">${counts([r.notInserted,r.unfinished])}</td>
          <td data-title="Teleports / colliding vehicles">${counts([r.teleports,r.collisions])}</td></tr>`).join('')}</tbody></table>
      </div>${notes}${advisory}
      <p class="sub cmp-caption">${paired?'Δ = learner − reference. Interpret alongside service counts. ':''}CSV contains one row per selected traffic draw and learner.</p>${ranges}${detail}`;
    const guide=el('.cmp-scroll-guide'),scroll=guide.nextElementSibling;
    const jump=guide.querySelector('button');
    function updateGuide(){
      guide.hidden=scroll.scrollWidth<=scroll.clientWidth+1;
      const atEnd=scroll.scrollWidth-scroll.clientWidth-scroll.scrollLeft<=1;
      jump.textContent=atEnd?'← Learner values':'Service counts →';
      jump.onclick=()=>{scroll.scrollLeft=atEnd?0:scroll.scrollWidth};
    }
    scroll.onscroll=updateGuide;
    const resize=new ResizeObserver(()=>{
      if(scroll.isConnected)updateGuide();
      else resize.disconnect();
    });
    resize.observe(scroll);
    updateGuide();
    container.querySelectorAll('[data-draw-id]').forEach(button=>button.onclick=()=>{
      const select=el('[data-cmp-draw]');
      select.value=button.dataset.drawId;select.dispatchEvent(new Event('change',{bubbles:true}));select.focus();
    });
    bindRunLinks();
    bindCoverage(el('.cmp-results'));
  }
  container.querySelectorAll('.cmp-filters select').forEach(s=>s.onchange=render);
  el('[data-csv]').onclick=()=>{
    const selection=chosen();
    const url=URL.createObjectURL(new Blob(['\uFEFF',csv(model,...selection)],{type:'text/csv;charset=utf-8'}));
    const link=document.createElement('a');link.href=url;link.download='junctionrl-'+selection[0]+'-held-out.csv';link.click();
    setTimeout(()=>URL.revokeObjectURL(url),10000);
  };
  render();
  setupTrade();
  if(typeof window.renderCurves==='function')window.renderCurves(el('.cmp-curves'),runs);
};
