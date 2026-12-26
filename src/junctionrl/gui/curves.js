/* Read-only learning curves. Every plotted value refers to a training episode
   or one validated checkpoint. Final evaluation stays in the paired table. */
'use strict';
(() => {
  const colors=['#007b70','#3e64b2','#bd6513','#8456aa','#b54560','#477890'];
  const dashes=['','9 4','3 4','11 4 2 4','5 3 2 3','15 5'];
  const metrics={
    vehicle_time_loss_s:'Time loss (veh·s)',
    mean_queue_vehicles:'Mean queue (veh)',
    vehicle_wait_s:'Waiting time (veh·s)',
    arrived:'Completed trips (veh)',
    inserted:'Admitted vehicles (veh)',
    return:'Undiscounted return (reward units)'
  };
  const finite=Number.isFinite;
  const number=n=>finite(n)?n.toLocaleString('en-US',{maximumFractionDigits:3}):'—';
  const canonical=v=>JSON.stringify(v,(_,value)=>value&&typeof value==='object'&&!Array.isArray(value)
    ?Object.fromEntries(Object.keys(value).sort().map(key=>[key,value[key]])):value);
  const different=values=>new Set(values.map(canonical)).size>1;
  const environment=run=>run.config?.environment||{};
  const seeds=run=>Array.isArray(run.config?.validation?.traffic_seeds)?[...run.config.validation.traffic_seeds].sort((a,b)=>a-b):[];
  const labelFor=run=>[String(run.learner?.algorithm||run.name||'Run').toUpperCase(),run.learner?.seed??'—'].join(' · ');
  function labels(runs){
    const names=runs.map(labelFor);
    const qualified=names.map((name,i)=>names.indexOf(name)===names.lastIndexOf(name)?name:
      name+' · '+(runs[i].name||runs[i].source?.slice(0,8)||'run'));
    return qualified.map((name,i)=>qualified.indexOf(name)===qualified.lastIndexOf(name)?name:name+' ('+(i+1)+')');
  }
  function guard(runs,phase){
    const env=runs.map(environment);
    const rewardMismatch=env.some(e=>!e.reward)||different(env.map(e=>[e.reward,e.reward_parameters||{},e.interval_reward||null]));
    const durationMismatch=env.some(e=>!finite(e.duration_s))||different(env.map(e=>e.duration_s));
    const intervalMismatch=different(env.map(e=>e.decision_s??3));
    const warnings=[];
    if(durationMismatch)warnings.push('Episode durations differ or are unknown. Totals have unequal exposure.');
    if(intervalMismatch)warnings.push('Decision intervals differ. Equal episode counts can represent different numbers of requests.');
    if(different(env.map(e=>[e.scenario,e.demand,e.composition,e.pedestrians,e.stage_indices])))
      warnings.push('Traffic or geometry differs. Treat the curves as separate contexts.');
    if(phase==='validation'&&different(runs.map(seeds)))
      warnings.push('Validation traffic seeds differ. Points use each run’s own draws.');
    if(phase==='training'&&different(runs.map(r=>r.config?.training?.traffic_seeds)))
      warnings.push('Training draws differ. Matching episode numbers do not imply matched traffic.');
    const routes=new Map();
    for(const run of runs)for(const row of run[phase]||[]){
      if(!row.routes_sha256)continue;
      if(routes.has(row.traffic_seed)&&routes.get(row.traffic_seed)!==row.routes_sha256){
        warnings.push('The scheduled routes differ on traffic seed '+row.traffic_seed+'. Inspect the curves separately.');
        return {warnings,returnAllowed:false};
      }
      routes.set(row.traffic_seed,row.routes_sha256);
    }
    if(phase==='training'&&rewardMismatch)warnings.push('Return is unavailable because reward definitions differ or are unknown.');
    return {warnings,returnAllowed:phase==='training'&&!rewardMismatch&&!durationMismatch&&!intervalMismatch};
  }

  // Invalid or duplicate draws cannot silently become part of a checkpoint mean.
  function series(run,phase,metric,smooth=1){
    const groups=new Map(), validation=phase==='validation', expected=validation?seeds(run):[];
    const validationSeeds=new Set(expected);
    const validPlan=expected.length>0&&validationSeeds.size===expected.length&&expected.every(n=>Number.isSafeInteger(n)&&n>=0);
    let bad=0;
    const gaps=[];
    const gap=(start,end=start)=>{
      if(gaps.length<4)gaps.push(start===end?number(start):number(start)+'–'+number(end));
    };
    for(const row of run[phase]||[]){
      if(!Number.isSafeInteger(row.episode)||row.episode<1){bad++;continue}
      if(!groups.has(row.episode))groups.set(row.episode,[]);
      groups.get(row.episode).push(row);
    }
    const points=[],byEpisode=new Map(),window=[];
    let next=0,broken=true;
    for(const [episode,rows] of [...groups].sort((a,b)=>a[0]-b[0])){
      const complete=validation
        ?validPlan&&expected.length===rows.length&&new Set(rows.map(r=>r.traffic_seed)).size===rows.length
          &&rows.every(r=>r.checkpoint&&r.checkpoint===rows[0].checkpoint&&validationSeeds.has(r.traffic_seed))
        :rows.length===1;
      if(!validation&&next&&next!==episode){gap(next,episode-1);broken=true;bad++}
      next=episode+1;
      if(!complete||rows.some(row=>!finite(row[metric])||(metric!=='return'&&row[metric]<0))){gap(episode);bad++;broken=true;continue}
      const raw=rows.reduce((sum,r)=>sum+r[metric],0)/rows.length;
      if(!finite(raw)){gap(episode);bad++;broken=true;continue}
      if(broken)window.length=0;
      window.push(raw);
      if(window.length>(validation?1:smooth))window.shift();
      const point={episode,raw,value:window.reduce((a,b)=>a+b,0)/window.length,count:window.length,
        draws:rows.length,seed:rows[0].traffic_seed,checkpoint:rows[0].checkpoint,broken,
        service:serviceMeans(rows)};
      points.push(point);byEpisode.set(episode,point);
      broken=false;
    }
    return {points,byEpisode,bad,gaps};
  }
  const serviceFields=['scheduled','inserted','arrived','not_inserted','inserted_without_arrival'];
  function serviceMeans(rows){
    const totals=[0,0,0,0,0];
    for(const {scheduled,inserted,arrived} of rows){
      if(![scheduled,inserted,arrived].every(Number.isSafeInteger)||
         arrived<0||inserted<arrived||scheduled<inserted)return [];
      [scheduled,inserted,arrived,scheduled-inserted,inserted-arrived].forEach((n,i)=>{totals[i]+=n});
    }
    return totals.map(total=>total/rows.length);
  }
  // Preserve local extrema and delimit gaps while bounding path size by chart width.
  function sample(points,columns){
    columns=Math.max(1,Math.floor(columns));
    if(points.length<=columns*4)return points;
    const result=[];
    for(let i=0;i<columns;i++){
      const left=Math.floor(points.length*i/columns),right=Math.floor(points.length*(i+1)/columns);
      let low=left,high=left;
      for(let j=left+1;j<right;j++){
        if(points[j].value<points[low].value)low=j;
        if(points[j].value>points[high].value)high=j;
      }
      let cursor=left;
      for(const j of [...new Set([left,low,high,right-1])].sort((a,b)=>a-b)){
        let broken=false;
        while(cursor<=j)broken=points[cursor++].broken||broken;
        result.push({...points[j],broken});
      }
    }
    return result;
  }
  function nearest(xs,target){
    let lo=0,hi=xs.length-1;
    while(lo<hi){const m=(lo+hi)>>1;if(xs[m]<target)lo=m+1;else hi=m}
    return lo>0&&Math.abs(xs[lo-1]-target)<Math.abs(xs[lo]-target)?lo-1:lo;
  }
  function overlaps(lines){
    const groups=[];
    for(const [index,line] of lines.entries()){
      if(line.length<2)continue;
      const match=groups.find(group=>{
        const other=lines[group[0]];
        return other.length===line.length&&line.every((point,j)=>point.episode===other[j].episode&&point.value===other[j].value&&point.broken===other[j].broken);
      });
      if(match)match.push(index);else groups.push([index]);
    }
    return groups.filter(g=>g.length>1);
  }
  function scale(series){
    let lo=Infinity,hi=-Infinity;
    for(const line of series)for(const p of line){lo=Math.min(lo,p.value);hi=Math.max(hi,p.value)}
    if(!finite(lo))return null;
    if(lo===hi){const pad=Math.max(1,Math.abs(lo)/10);lo-=pad;hi+=pad}
    const raw=(hi-lo)/4,power=10**Math.floor(Math.log10(raw));
    const step=([1,2,2.5,5,10].find(n=>n*power>=raw)||10)*power;
    lo=Math.floor(lo/step)*step;hi=Math.ceil(hi/step)*step;
    const ticks=Array.from({length:Math.round((hi-lo)/step)+1},(_,i)=>lo+i*step);
    return {lo,hi,ticks};
  }
  function spread(points){
    const values=points.map(p=>p.raw).filter(finite).sort((a,b)=>a-b);
    if(!values.length)return null;
    const q=f=>{
      const i=f*(values.length-1),lo=Math.floor(i);
      return values[lo]+(values[Math.ceil(i)]-values[lo])*(i-lo);
    };
    return {n:values.length,min:values[0],q1:q(.25),median:q(.5),q3:q(.75),max:values.at(-1)};
  }
  function episodeState(run,episode,hasPoint){
    if(!hasPoint)return 'No observation';
    if(run.recording?.inspectionReason||
       (run.recording?.profile&&run.recording.profile!=='research'))return 'Inspection unavailable';
    if(!run.recording?.available)return 'No recording';
    return run.availableEpisodes?.includes(episode)?'':'Episode not recorded';
  }
  function csvCell(v){
    if(typeof v==='number'&&finite(v))return String(v);
    const s=String(v??'');
    return '"'+(/^[\s\x00-\x1f]*[=+@-]/.test(s)?"'":'')+s.replaceAll('"','""')+'"';
  }
  const direction=k=>k==='return'||k==='arrived'||k==='inserted'
    ?'Higher values':'Check traffic service';
  // Restrict this observation to repeated exposure in one training history.
  // A better return with greater time loss says nothing about the cause.
  function rewardChecks(run){
    const notes=new Map(),last=new Map(),counts=new Map();
    if(!environment(run).reward)return notes;
    const rows=run.training||[];
    for(const r of rows)counts.set(r.episode,(counts.get(r.episode)||0)+1);
    for(const r of rows){
      if(counts.get(r.episode)!==1||!Number.isSafeInteger(r.traffic_seed)||!Number.isSafeInteger(r.episode)||
        ![r.return,r.vehicle_time_loss_s,r.scheduled,r.episode_decisions].every(finite))continue;
      const old=last.get(r.traffic_seed);
        if(old&&old.episode<r.episode&&old.scheduled===r.scheduled&&old.episode_decisions===r.episode_decisions&&
            old.routes_sha256===r.routes_sha256&&
          r.return>old.return&&r.vehicle_time_loss_s>old.vehicle_time_loss_s)
        notes.set(r.episode,'Episode '+r.episode+' vs '+old.episode+' on traffic '+r.traffic_seed+
          ' · Return improved ('+number(old.return)+' → '+number(r.return)+') while time loss rose ('+
          number(old.vehicle_time_loss_s)+' → '+number(r.vehicle_time_loss_s)+' veh·s). Check both raw values.');
      last.set(r.traffic_seed,r);
    }
    return notes;
  }
  if(typeof module!=='undefined')module.exports={rewardChecks,guard,series,sample,scale,nearest,labels,overlaps,spread,episodeState,csvCell};
  if(typeof window==='undefined')return;

  function shape(i,x,y,r=4){
    const args=`fill="${colors[i]}" stroke="#fff" stroke-width="1.5"`;
    if(i%3===1)return `<rect x="${x-r}" y="${y-r}" width="${r*2}" height="${r*2}" rx="1" ${args}/>`;
    if(i%3===2)return `<path d="M${x} ${y-r-1}l${r+1} ${r+1} -${r+1} ${r+1} -${r+1} -${r+1}Z" ${args}/>`;
    return `<circle cx="${x}" cy="${y}" r="${r}" ${args}/>`;
  }
  const swatch=i=>`<svg aria-hidden="true" width="28" height="14"><path d="M0 7H28" stroke="${colors[i]}" stroke-width="2.4" stroke-dasharray="${dashes[i]||'none'}"/>${shape(i,14,7)}</svg>`;
  const short=(v,n)=>String(v).length>n?String(v).slice(0,n-1)+'…':String(v);
  const text=(x,y,content,anchor='start',size=12,strong=false)=>`<text x="${x}" y="${y}" text-anchor="${anchor}" font-size="${size}" fill="${strong?'#17384b':'#50687b'}" font-weight="${strong?600:400}">${esc(content)}</text>`;
  const path=(points,x,y)=>points.map((p,i)=>(i===0||p.broken?'M':'L')+x(p.episode).toFixed(2)+' '+y(p.value).toFixed(2)).join('');
  function download(blob,name){
    const link=document.createElement('a'),url=URL.createObjectURL(blob);
    link.href=url;link.download=name;link.click();
    setTimeout(()=>URL.revokeObjectURL(url),30000);
  }
  async function saveFigure(svg,format,name){
    const blob=new Blob([svg],{type:'image/svg+xml;charset=utf-8'});
    if(format==='svg')return download(blob,name+'.svg');
    const url=URL.createObjectURL(blob);
    try{
      const img=new Image();img.src=url;
      await img.decode();
      const canvas=document.createElement('canvas');
      canvas.width=img.naturalWidth*2;canvas.height=img.naturalHeight*2;
      canvas.getContext('2d').drawImage(img,0,0,canvas.width,canvas.height);
      const png=await new Promise(resolve=>canvas.toBlob(resolve,'image/png'));
      if(!png)throw Error('PNG generation failed.');
      download(png,name+'.png');
    }finally{URL.revokeObjectURL(url)}
  }
  window.renderCurves=function(container,runs){
    if(!runs.length){container.textContent='Choose runs to inspect their curves.';return}
    const checks=runs.map(rewardChecks);
    const names=labels(runs),shown=new Set(runs.map((_,i)=>i));
    let phase='training',metric='vehicle_time_loss_s',linked='',smooth=1,pinned=null;
    let lines,companion,xs,view,notes,geometry,drag,cursor=0;
    container.innerHTML=`<section class="box cr-card" aria-label="Learning curves">
      <div class="cr-head">
        <h2>Learning curves ${help('Each line follows one learner. Training uses the policy as it learned. Validation scores a saved checkpoint. Hover or use the arrow keys to read a point. Select a point to open its evidence. Link a second metric to compare two outcomes on the same episode axis.')}</h2>
        <div class="cr-phase" role="group" aria-label="Measurement phase"><button data-phase="training">Training</button><button data-phase="validation">Validation</button></div>
        <div class="cr-tools">
          <select aria-label="Learning curve metric" class="cr-metric"></select>
          <select class="cr-linked" aria-label="Link a second metric"></select>
          <select class="cr-smooth" aria-label="Smoothing" title="Trailing mean of consecutive training episodes">
            <option value="1">Raw values</option><option value="3">3-episode mean</option><option value="10">10-episode mean</option><option value="50">50-episode mean</option>
          </select>
        </div>
      </div>
      <div class="cr-reading">
        <div role="status"></div>
        <button data-action="latest">Last 100 points</button>
        <button data-action="first">First 100 points</button>
        <button data-action="recover" hidden>Show training</button>
      </div>
      <div class="cr-legend" role="group" aria-label="Visible learners"></div>
      <div class="cr-notes" role="status"></div><div class="cr-overlap"></div>
      <div class="cr-plot" tabindex="0" role="slider" aria-label="Inspect episode" aria-valuemin="1" aria-valuemax="1" aria-valuenow="1"></div>
      <div class="cr-foot"><div class="cr-caption"></div>
        <div class="cr-controls">
          <button data-action="in" aria-label="Zoom in" title="Zoom in">+</button>
          <button data-action="reset" aria-label="Reset zoom">Reset</button>
          <button data-action="out" aria-label="Zoom out" title="Zoom out">−</button>
          <button data-action="full" aria-label="Fullscreen chart">Fullscreen</button>
          <button data-action="csv" aria-label="Export visible chart observations as CSV">CSV ↓</button>
          <button data-action="svg" aria-label="Export chart as SVG">SVG ↓</button>
          <button data-action="png" aria-label="Export chart as PNG">PNG ↓</button>
        </div>
      </div>
      <details class="cr-range-picker">
        <summary>Episode range</summary>
        <form class="cr-range-form" novalidate>
          <label>First episode <input type="number" min="1" step="1" required data-cr-start></label>
          <label>Last episode <input type="number" min="1" step="1" required data-cr-end></label>
          <button type="submit">Apply range</button>
          <button type="button" data-action="earlier" aria-disabled="true">Earlier episodes</button>
          <button type="button" data-action="later" aria-disabled="true">Later episodes</button>
        </form>
        <p class="cr-range-status" role="status"></p>
      </details>
      <section class="cr-pinned" hidden aria-label="Selected episode"></section>
      <div class="cr-jump"><button data-action="pin">Select episode</button><span class="cr-jump-tip"></span></div>
      <details class="cr-summary"><summary>Raw values at the start and end of this range</summary>
        <p>These are the first and last available observations for each learner. A change between endpoints alone cannot establish a trend.</p>
        <div></div>
      </details>
      <details class="cr-spread"><summary>Distribution across episodes</summary><div></div></details>
      <div class="cr-feedback" role="status"></div>
    </section>`;
    const card=container.firstElementChild,find=s=>card.querySelector(s),plot=find('.cr-plot');
    const action=key=>find('[data-action="'+key+'"]');
    const rangeForm=find('.cr-range-form'),rangeStart=find('[data-cr-start]'),rangeEnd=find('[data-cr-end]');
    const rangeStatus=find('.cr-range-status');
    let lastRange='';
    const available=()=>lines.map((_,i)=>i).filter(i=>shown.has(i)&&lines[i].points.length);
    const change=()=>card.dispatchEvent(new CustomEvent('curvechange',{bubbles:true}));
    const selected=()=>phase==='training'&&smooth>1;
    const displayed=()=>linked?[[metric,lines],[linked,companion]]:[[metric,lines]];
    const clipped=(line,start=xs[view[0]],end=xs[view[1]])=>line.points.filter(p=>p.episode>=start&&p.episode<=end);
    function domain(preserve){
      const start=preserve&&xs[view[0]],end=preserve&&xs[view[1]],at=preserve&&xs[cursor];
      const full=!preserve||view[0]===0&&view[1]===xs.length-1;
      xs=[...new Set(available().flatMap(i=>lines[i].points.map(p=>p.episode)))].sort((a,b)=>a-b);
      view=full?[0,xs.length-1]:[nearest(xs,start),nearest(xs,end)];
      if(view[0]===view[1])view=[0,xs.length-1];
      cursor=at?nearest(xs,at):view[0];
    }
    const checkMetric=(key,check)=>Object.hasOwn(metrics,key)&&(key!=='return'||check.returnAllowed);
    function refresh(preserve=false){
      const check=guard(runs,phase);
      if(!checkMetric(metric,check))metric='vehicle_time_loss_s';
      if(!checkMetric(linked,check)||metric===linked)linked='';
      const options=(selected,skip)=>Object.entries(metrics).filter(([k])=>k!==skip&&checkMetric(k,check))
        .map(([key,label])=>'<option value="'+key+'" '+(selected===key?'selected':'')+'>'+label+'</option>').join('');
      find('.cr-metric').innerHTML=options(metric);
      find('.cr-linked').innerHTML='<option value="">+ Link metric</option>'+options(linked,metric);
      find('.cr-smooth').hidden=phase==='validation';
      card.querySelectorAll('[data-phase]').forEach(el=>el.setAttribute('aria-pressed',el.dataset.phase===phase));
      lines=runs.map(run=>series(run,phase,metric,smooth));
      companion=linked?runs.map(run=>series(run,phase,linked,smooth)):null;
      if(!available().length)lines.forEach((l,i)=>{if(l.points.length)shown.add(i)});
      notes=[...check.warnings];
      if(phase==='training')checks.forEach((list,i)=>{
        if(list.size)notes.push(names[i]+' · Higher return with greater time loss on repeated traffic. Inspect episode '+[...list.keys()].slice(0,3).join(', ')+'.');
      });
      for(const [key,sets] of displayed()){
        const absent=[],partial=[];
        sets.forEach((l,i)=>{if(!l.points.length)absent.push(names[i]);else if(l.bad)partial.push(names[i]+(l.gaps.length?' (episode '+l.gaps.join(', ')+(l.bad>l.gaps.length?' and more':'')+')':''))});
        if(absent.length)notes.push('No usable '+phase+' '+metrics[key]+' values for '+absent.join(', ')+'.');
        if(partial.length)notes.push('Incomplete or duplicate '+metrics[key]+' records left gaps for '+partial.join(', ')+'.');
      }
      find('.cr-notes').textContent=notes.join(' ');
      domain(preserve);
      find('.cr-legend').innerHTML=names.map((n,i)=>`<button data-line="${i}" title="${esc((runs[i].name||'Run')+' · learner seed '+(runs[i].learner?.seed??'—')+' · '+String(runs[i].source||'').slice(0,12))}" ${lines[i].points.length?'':'disabled'}>${swatch(i)}${esc(n)}</button>`).join('');
      card.querySelectorAll('[data-line]').forEach(b=>b.onclick=()=>{
        const i=+b.dataset.line;
        if(shown.has(i)&&available().length===1)return;
        if(shown.has(i))shown.delete(i);else shown.add(i);
        domain(true);paint();change();
      });
      paint();
    }

    // Both plots share one episode axis. Values, scales and paths stay independent.
    function chart(width,height,exporting){
      const visible=available(),start=xs[view[0]],end=xs[view[1]];
      const bands=displayed().map(([key,sets])=>{
        const data=visible.map(i=>clipped(sets[i]));
        const raw=selected()?data.map(trace=>trace.map(p=>({...p,value:p.raw}))):[];
        const domain=scale(data.concat(raw));
        const matches=overlaps(data).map(group=>group.map(k=>names[visible[k]]).join(' and '));
        return {key,sets,data,raw,domain,matches};
      });
      if(!bands[0].domain)return null;
      const overlap=bands.flatMap(b=>b.matches.length?['Identical values in this view · '+(linked?metrics[b.key]+' · ':'')+b.matches.join(' / ')]:[]).join(' · ');
      const top=exporting?98:34,left=Math.max(44,...bands.flatMap(b=>(b.domain?.ticks||[]).map(t=>number(t).length*7+18)));
      const right=width-Math.max(24,number(end).length*4+5);
      if(linked)height+=exporting?350:width<500?187:212;
      const bottom=height-55;
      const x=e=>start===end?(left+right)/2:left+(right-left)*(e-start)/(end-start);
      const spacing=Math.max(34,number(end).length*8+14);
      const tickCount=Math.min(view[1]-view[0]+1,Math.max(2,Math.floor((right-left)/spacing)+1));
      const ticks=[start];
      for(let j=1;j<tickCount-1;j++){
        const candidate=xs[nearest(xs,start+j*(end-start)/(tickCount-1))];
        if(x(candidate)-x(ticks.at(-1))>=spacing&&x(end)-x(candidate)>=spacing)ticks.push(candidate);
      }
      if(end!==start)ticks.push(end);
      let reduced=false;
      const phaseTitle=phase==='validation'?'Checkpoint validation · mean across traffic draws':'Training · '+(selected()?'Trailing '+smooth+'-episode mean with raw observations':'Raw observations');
      const bandHeight=(bottom-top-(linked?50:0))/bands.length;
      const content=bands.map(({key,domain,data,raw},j)=>{
        const y0=top+j*(bandHeight+50),y1=y0+bandHeight;
        const label=metrics[key]+' · '+direction(key);
        const heading=width<470?text(4,y0-16,metrics[key],'start',13,true):text(left,y0-16,label,'start',14,true);
        if(!domain)return heading+text(left,y0+30,'No observations in this range.');
        const y=v=>y1-(v-domain.lo)*bandHeight/(domain.hi-domain.lo);
        bands[j].y=y;bands[j].bounds=[y0,y1];
        const grid=domain.ticks.map(t=>`<path d="M${left} ${y(t)}H${right}" stroke="#dce5eb"/>`+text(left-10,y(t)+4,number(t),'end')).join('');
        const trace=(points,k,isRaw)=>{
          const i=visible[k],sampled=sample(points,Math.max(50,(right-left)/2));
          if(sampled.length<points.length)reduced=true;
          const marks=sampled.filter((p,m)=>sampled.length<=28||p.broken||m===sampled.length-1||sampled[m+1]?.broken);
          return `<g${isRaw?' class="cr-raw" opacity=".42"':''}><path d="${path(sampled,x,y)}" fill="none" stroke="${colors[i]}" stroke-linejoin="round" stroke-width="${isRaw?1.5:2.5}" stroke-dasharray="${dashes[i]||'none'}"/>${marks.map(p=>shape(i,x(p.episode),y(p.value),isRaw?3:4)).join('')}</g>`;
        };
        return heading+grid+raw.map((d,k)=>trace(d,k,true)).join('')+data.map((d,k)=>trace(d,k,false)).join('');
      }).join('');
      const rows=exporting?visible.map((i,k)=>{
        const run=runs[i],env=environment(run),heightY=height+24+k*24;
        const id=String(run.source||'unavailable').slice(0,16);
        const info=['Learner seed '+(run.learner?.seed??'—'),short(run.name??'Run',22),short(env.scenario||'Unknown junction',24),env.duration_s+' s',
          'source '+id,short(phase==='validation'?'traffic '+seeds(run).join(', '):run.learner?.checkpoint||'checkpoint unavailable',39)];
        return `<g transform="translate(20 ${heightY-11})">${swatch(i)}</g>`+text(57,heightY,short((i+1)+'. '+names[i],28),'start',13,true)+text(280,heightY,info.join(' · '),'start',12);
      }).join(''):'';
      const advisories=exporting?['Episodes within a learner share training history. Traffic draws do not represent independent training runs.',...notes,...(overlap?[overlap]:[]),...(reduced?['Display reduced to local extrema.']:[])].flatMap(s=>s.match(/.{1,135}(?:\s+|$)|.{1,135}/g)||[]):[];
      const total=height+(exporting?50+visible.length*24+18*advisories.length:0);
      const metadata=exporting?esc(JSON.stringify({phase,metric,linked,metrics:bands.map(({key})=>({key,label:metrics[key],direction:direction(key)})),pinned,episodes:[start,end],smoothing:phase==='validation'?1:smooth,
        runs:visible.map(i=>({name:runs[i].name,source:runs[i].source,learner:runs[i].learner,environment:environment(runs[i]),traffic:runs[i].config?.[phase]?.traffic_seeds})),notes,overlap,reduced,coverage:bands.map(({key,data})=>({key,observations:data.map(d=>d.length)}))})):'';
      const svg=`<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${total}" viewBox="0 0 ${width} ${total}" font-family="Segoe UI,Arial,sans-serif" role="img" aria-label="${phaseTitle}, ${metrics[metric]}">
        <metadata>${metadata}</metadata><rect width="100%" height="100%" fill="white"/>
        ${exporting?text(20,32,'JunctionRL  /  '+phaseTitle,'start',18,true)+text(20,55,'Descriptive curves · one line per learner · episodes '+start+'–'+end,'start',13):''}
        ${content}
        ${ticks.map(t=>text(x(t),bottom+20,number(t),'middle')).join('')}
        ${text((left+right)/2,bottom+43,'Training episode','middle',12,true)}
        ${rows}${advisories.map((s,i)=>text(20,height+28+visible.length*24+i*18,s)).join('')}
        ${exporting?'':'<g class="cr-cross"></g>'}</svg>`;
      return {svg,x,bands,left,right,top,bottom,reduced,width,overlap};
    }
    function paintPin(){
      const panel=find('.cr-pinned');
      panel.hidden=pinned===null;
      find('.cr-jump').hidden=panel.hidden===false||!geometry;
      if(panel.hidden){panel.replaceChildren();return}
      const training=phase==='training';
      const unavailable=new Map();
      if(training)for(const i of available()){
        const {recording}=runs[i];
        if(recording?.available&&!recording.inspectionReason)continue;
        const reason=recording?.inspectionReason||(recording?.profile==='research'?
          'Open the intact research recording for this learner.':'For future decisions, save a research recording with native observations.');
        if(!unavailable.has(reason))unavailable.set(reason,[]);
        unavailable.get(reason).push(names[i]);
      }
      const values=(l,i)=>{
        const p=l[i].byEpisode.get(pinned);
        return p?number(p.raw)+(selected()?' (mean '+number(p.value)+')':''):'—';
      };
      panel.innerHTML=`<div class="cr-pin-bar"><strong>${training?'Training episode':'Validation after episode'} ${pinned}</strong><button data-action="unpin">Clear selection</button></div>
        <div class="cr-pin-grid"><div class="cr-pin-row cr-pin-head"><span>Learner</span>${displayed().map(([key])=>'<span>'+metrics[key]+'</span>').join('')}<span>${training?'Recording':'Validation draws'}</span></div>
        ${available().map(i=>{
          const p=lines[i].byEpisode.get(pinned),reason=episodeState(runs[i],pinned,p);
          const action=training?`<button data-cr-episode="${esc(runs[i].index)}" ${reason?'disabled':''} aria-label="${esc((reason||'Decisions for training episode')+' '+pinned+' · '+names[i])}">${reason||'Decisions ↗'}</button>`:esc(p?p.draws+' draws':'No observation');
          return `<div class="cr-pin-row"><span>${swatch(i)} ${esc(names[i])}</span>${displayed().map(([key,l])=>'<span><small>'+metrics[key]+'</small>'+values(l,i)+'</span>').join('')}<span>${action}</span></div>`;
        }).join('')}</div>
        ${training?available().filter(i=>checks[i].has(pinned)).map(i=>'<p class="cmp-advice">'+esc(names[i])+' · '+esc(checks[i].get(pinned))+'</p>').join(''):''}
        ${available().map(i=>{
          const p=lines[i].byEpisode.get(pinned);
          if(!p?.service.length)return '';
          const [scheduled,admitted,completed,pending,unfinished]=p.service.map(number);
          return '<p><strong>'+esc(names[i])+'</strong> · '+scheduled+' scheduled · '+admitted+' admitted · '+
            completed+' completed · '+pending+' never admitted · '+unfinished+' admitted without arrival'+
            (training?'':' (mean per validation draw)')+'.</p>';
        }).join('')}
        ${training?available().map(i=>{
          const run=runs[i],recorded=run.availableEpisodes;
          if(!run.recording?.available||run.recording.inspectionReason||!recorded?.length||recorded.includes(pinned))return '';
          const nearestEpisode=recorded.reduce((a,b)=>Math.abs(b-pinned)<Math.abs(a-pinned)?b:a);
          return `<p>${esc(names[i])} · No trace at this episode.
            <button data-cr-episode="${esc(run.index)}" data-recorded="${esc(nearestEpisode)}">Open nearest recording · Episode ${esc(nearestEpisode)}</button></p>`;
        }).join(''):''}
        ${[...unavailable].map(([why,labels])=>'<p>'+esc(labels.join(', '))+' · '+esc(why)+'</p>').join('')}
        ${unavailable.size&&window.Workbench?.results?'<button data-cr-sources>Find another recording</button>':''}
        <p>${training?'Decision links open saved training recordings.':'Validation uses frozen weights.'} ${selected()?'Values show raw observations followed by trailing means.':''}</p>`;
      panel.style.setProperty('--cr-metrics',linked?2:1);
      const sources=panel.querySelector('[data-cr-sources]');
      if(sources)sources.onclick=()=>Workbench.results();
      action('unpin').onclick=()=>{pinned=null;paintPin();clear();change();action('pin').focus()};
      for(const b of panel.querySelectorAll('[data-cr-episode]'))b.onclick=()=>card.dispatchEvent(new CustomEvent('curveepisode',{bubbles:true,detail:{index:+b.dataset.crEpisode,episode:b.dataset.recorded?Number(b.dataset.recorded):pinned}}));
    }
    function paintSpread(){
      const box=find('.cr-spread');
      if(!box.open||box.hidden)return;
      const groups=available().map(i=>({i,s:spread(clipped(lines[i]))})).filter(g=>g.s);
      const lo=Math.min(...groups.map(g=>g.s.min)),hi=Math.max(...groups.map(g=>g.s.max));
      const pos=v=>hi>lo?100*(v-lo)/(hi-lo):50;
      box.querySelector('div').innerHTML=`<p>${metrics[metric]} · Episodes ${xs[view[0]]}–${xs[view[1]]}. Raw ${phase==='training'?'training observations':'checkpoint means'}. Each row describes a single learner over time. These observations are dependent.</p>
        <p>Line · full range &nbsp; Box · middle 50% &nbsp; Marker · median</p>`+
        groups.map(({i,s})=>`<div class="cr-range"><strong>${esc(names[i])} · n=${s.n}</strong><div aria-hidden="true" style="color:${colors[i]}"><i style="left:${pos(s.min)}%;width:${pos(s.max)-pos(s.min)}%"></i>${s.n>=4?`<em style="left:${pos(s.q1)}%;width:${pos(s.q3)-pos(s.q1)}%"></em>`:''}<b style="left:${pos(s.median)}%"></b></div><span>${number(s.min)} – ${number(s.max)} · median ${number(s.median)}</span></div>`).join('')+
        (groups.some(g=>g.s.n<4)?'<p>At least four observations are needed to display the quartile box.</p>':'');
    }
    function csv(){
      const rows=[['source','learner','policy_seed','phase','episode','traffic_seeds','validation_checkpoint','metric','unit_label','preference','raw','plotted','window_size','observations_used','range_start','range_end','selected_episode','visible_points','first_window_episode','warnings',...serviceFields]];
      for(const i of available()){
        const r=runs[i];
        for(const [key,data] of displayed()){
          const points=clipped(data[i]);
          for(const p of points){
            rows.push([r.source,names[i],r.learner?.seed,phase,p.episode,phase==='validation'?seeds(r).join(' '):p.seed,p.checkpoint,key,metrics[key],direction(key),p.raw,p.value,selected()?smooth:1,p.count,xs[view[0]],xs[view[1]],pinned,points.length,p.episode-p.count+1,notes.concat(phase==='training'?checks[i].get(p.episode)||'':'').join(' ').trim(),...serviceFields.map((_,j)=>p.service[j])]);
          }
        }
      }
      download(new Blob([rows.map(row=>row.map(csvCell).join(',')).join('\r\n')],{type:'text/csv;charset=utf-8'}),'junctionrl-'+phase+'-'+metric+'.csv');
    }
    function pin(){
      if(!geometry)return;
      pinned=xs[cursor];paintPin();clear();change();
      find('.cr-pinned').scrollIntoView({block:'nearest'});
    }
    action('pin').onclick=()=>{pin();action('unpin')?.focus()};
    action('csv').onclick=csv;
    find('.cr-spread').ontoggle=paintSpread;
    function paintSummary(){
      const summary=find('.cr-summary');
      summary.hidden=!geometry;
      if(!geometry||!summary.open)return;
      summary.querySelector('div').innerHTML=displayed().map(([key,sets])=>
        '<strong>'+metrics[key]+'</strong>'+available().map(i=>{
          const points=clipped(sets[i]), first=points[0], last=points.at(-1);
          const reading=p=>'Episode '+number(p.episode)+' · '+number(p.raw);
          return `<div class="cr-endpoints"><b>${esc(names[i])}</b>
            <span>${first?reading(first):'No observation'}</span>
            <span>${last===first?'':reading(last)}</span>
            <span>${number(points.length)} recorded</span></div>`;
        }).join('')).join('');
    }
    find('.cr-summary').ontoggle=paintSummary;
    for(const end of ['first','latest'])action(end).onclick=()=>{
      view=end==='first'?[0,99]:[xs.length-100,xs.length-1];
      cursor=end==='first'?view[0]:view[1];
      paint();change();
    };
    action('recover').onclick=()=>{
      const training=card.querySelector('[data-phase=training]');
      training.click();training.focus();
    };
    function paint(){
      drag=null;
      card.querySelectorAll('[data-line]').forEach(b=>b.setAttribute('aria-pressed',shown.has(+b.dataset.line)&&!!lines[+b.dataset.line].points.length));
      const count=view[1]-view[0]+1;
      action('in').disabled=count<=2;
      action('latest').hidden=action('first').hidden=xs.length<=100;
      action('recover').hidden=!!count||phase==='training';
      find('.cr-reading div').textContent=count?
        'Episodes '+number(xs[view[0]])+'–'+number(xs[view[1]])+' · '+number(count)+' of '+number(xs.length)+
        (phase==='training'?' training episodes':' validation checkpoints')+' · '+available().length+' visible of '+runs.length+' learners':
        'No usable '+phase+' observations. Try a different metric or check the run reports.';
      action('out').disabled=action('reset').disabled=count===xs.length;
      const full=document.fullscreenElement===card;
      action('full').textContent=full?'Exit fullscreen':'Fullscreen';
      action('full').setAttribute('aria-label',full?'Exit fullscreen':'Fullscreen chart');
      const width=Math.max(250,plot.clientWidth);
      geometry=chart(width,full?Math.max(260,Math.floor(innerHeight*.60)):width<500?260:305,false);
      find('.cr-overlap').textContent=geometry?.overlap||'';
      action('csv').disabled=action('svg').disabled=action('png').disabled=!geometry;
      plot.innerHTML=geometry?geometry.svg+'<div class="cr-tip" hidden></div>':'<p>No points to plot. Check the available measurements above.</p>';
      plot.tabIndex=geometry?0:-1;
      plot.setAttribute('aria-valuemin',xs[view[0]]||0);
      plot.setAttribute('aria-valuemax',xs[view[1]]||0);
      cursor=Math.max(view[0],Math.min(view[1],cursor));
      plot.setAttribute('aria-valuenow',xs[cursor]||0);
      if(!xs.includes(pinned)||pinned<xs[view[0]]||pinned>xs[view[1]])pinned=null;
      find('.cr-spread').hidden=!geometry;
      find('.cr-spread summary').textContent=phase==='training'?'Distribution across episodes':'Distribution across checkpoints';
      paintSummary();paintSpread();paintPin();
      find('.cr-jump-tip').textContent=phase==='training'?'Click a point or press Enter to inspect recorded decisions.':'Select a point to read the checkpoint values.';
      const note=phase==='validation'?'Each point is a checkpoint mean across recorded validation draws. Held-out results are shown separately.':smooth>1?'Faint lines show raw data. Mean uses up to '+smooth+' consecutive episodes.':'Each point represents one training episode.';
      find('.cr-caption').textContent=note+' '+(geometry?.reduced?'Local extrema shown. ':'')+'Set an episode range or drag to zoom. Use arrows for one point, Page Up or Page Down for 10% of the range, Home or End for endpoints.';
      updateRange();
      plot.removeAttribute('aria-valuetext');
      if(geometry&&document.activeElement===plot)inspect(cursor);
      else clear();
    }
    function cross(index){
      if(!geometry)return;
      const {x,bands}=geometry,episode=xs[index],px=x(episode);
      find('.cr-cross').innerHTML=bands.map(({bounds})=>bounds?`<path d="M${px} ${bounds[0]}V${bounds[1]}" stroke="#6a8498" stroke-dasharray="3 3"/>`:'').join('')+
        bands.map(({sets,y})=>available().map(i=>{
          const p=sets[i].byEpisode.get(episode);
          return p&&y?shape(i,px,y(p.value),5.5):'';
        }).join('')).join('');
    }
    function inspect(index){
      if(!geometry)return;
      cursor=index;
      const {x,width}=geometry,episode=xs[index],px=x(episode);
      const items=available().map(i=>[i,lines[i].byEpisode.get(episode)]);
      const extra=([i,p])=>!p?'No observation':phase==='validation'?p.draws+' traffic draw'+(p.draws===1?'':'s'):
        (smooth>1?'raw '+number(p.raw)+' · ':'')+'traffic seed '+(p.seed??'—');
      const values=i=>displayed().map(([,sets])=>number(sets[i].byEpisode.get(episode)?.value)).join(' / ');
      cross(index);
      const tip=find('.cr-tip');tip.hidden=false;
      tip.innerHTML='<strong>Episode '+episode+'</strong>'+(linked?'<small>'+metrics[metric]+' / '+metrics[linked]+'</small>':'')+items.map(([i,p])=>`<div>${swatch(i)}<span>${esc(names[i])}<small>${esc(extra([i,p]))}</small></span><b>${values(i)}</b></div>`).join('');
      tip.style.left=Math.max(0,Math.min(width-tip.offsetWidth,px>width/2?px-tip.offsetWidth-12:px+12))+'px';
      plot.setAttribute('aria-valuenow',episode);
      plot.setAttribute('aria-valuetext','Episode '+episode+'. '+displayed().map(([k])=>metrics[k]).join(' / ')+'. '+items.map(([i,p])=>names[i]+' '+values(i)+' '+extra([i,p])).join('. '));
    }

    function clear(){
      const group=find('.cr-cross'),tip=find('.cr-tip');
      if(group&&pinned!==null)cross(xs.indexOf(pinned));else group?.replaceChildren();
      if(tip)tip.hidden=true;
    }
    function indexAt(e){
      const rect=plot.getBoundingClientRect(),g=geometry;
      const f=(e.clientX-rect.left-g.left)/(g.right-g.left);
      return Math.min(view[1],Math.max(view[0],nearest(xs,xs[view[0]]+f*(xs[view[1]]-xs[view[0]]))));
    }
    plot.onpointermove=e=>{
      if(!geometry)return;
      const index=indexAt(e);
      if(drag===null){if(find('.cr-tip').hidden||index!==cursor)inspect(index);return}
      const {top,bottom,x}=geometry;
      find('.cr-cross').innerHTML=`<rect x="${Math.min(x(xs[index]),x(xs[drag]))}" y="${top}" width="${Math.abs(x(xs[index])-x(xs[drag]))}" height="${bottom-top}" fill="#009c86" opacity=".16"/>`;
    };
    plot.onpointerdown=e=>{
      if(!geometry||e.button!==0)return;
      drag=indexAt(e);plot.setPointerCapture(e.pointerId);clear();
    };
    plot.onpointerup=e=>{
      if(!geometry||drag===null)return;
      const end=indexAt(e),start=drag;drag=null;
      if(start===end){inspect(end);pin()}
      else{view=[Math.min(start,end),Math.max(start,end)];paint();clear();change()}
    };
    plot.onpointercancel=()=>{drag=null;clear()};
    plot.onpointerleave=()=>{if(drag===null)clear()};
    plot.onblur=clear;plot.onfocus=()=>inspect(cursor);
    plot.onkeydown=e=>{
      if(e.key==='Escape'){clear();return}
      if(e.key==='Enter'){e.preventDefault();pin();action('unpin')?.focus();return}
      const page=Math.max(1,Math.floor((view[1]-view[0]+1)/10));
      const jump={PageUp:cursor+page,PageDown:cursor-page,ArrowLeft:cursor-1,ArrowDown:cursor-1,ArrowRight:cursor+1,ArrowUp:cursor+1,Home:view[0],End:view[1]};
      if(!Object.hasOwn(jump,e.key))return;
      e.preventDefault();inspect(Math.max(view[0],Math.min(view[1],jump[e.key])));
    };
    function zoom(ratio){
      const size=Math.min(xs.length,Math.max(2,Math.round((view[1]-view[0]+1)*ratio)));
      const centre=pinned===null?(view[0]+view[1])/2:xs.indexOf(pinned);
      const start=Math.max(0,Math.min(xs.length-size,Math.round(centre-(size-1)/2)));
      view=[start,start+size-1];paint();change();
    }
    function updateRange(force=false){
      find('.cr-range-picker').hidden=xs.length<2;
      if(xs.length<2){lastRange='';return}
      const bounds=[xs[0],xs.at(-1),xs[view[0]],xs[view[1]]].join(',');
      if(!force&&bounds===lastRange)return;
      lastRange=bounds;
      for(const [field,value] of [[rangeStart,xs[view[0]]],[rangeEnd,xs[view[1]]]]){
        field.min=xs[0];field.max=xs.at(-1);
        field.value=value;
        field.removeAttribute('aria-invalid');
      }
      rangeStatus.textContent='Showing episodes '+xs[view[0]]+' to '+xs[view[1]]+' of '+xs[0]+' to '+xs.at(-1)+'.';
      action('earlier').setAttribute('aria-disabled',view[0]===0);
      action('later').setAttribute('aria-disabled',view[1]===xs.length-1);
    }
    function rangeError(field,text){
      field.setAttribute('aria-invalid','true');
      field.focus();
      rangeStatus.textContent=text;
    }
    rangeForm.onsubmit=e=>{
      e.preventDefault();
      if(xs.length<2)return;
      const first=rangeStart.valueAsNumber,last=rangeEnd.valueAsNumber;
      const bounds='Enter a whole episode number from '+xs[0]+' to '+xs.at(-1)+'.';
      if(!rangeStart.validity.valid)return rangeError(rangeStart,bounds);
      if(!rangeEnd.validity.valid)return rangeError(rangeEnd,bounds);
      if(last<=first)return rangeError(rangeEnd,'The last episode must come after the first episode.');
      const start=xs.findIndex(n=>n>=first),end=xs.findLastIndex(n=>n<=last);
      if(start>=end)return rangeError(rangeEnd,'Choose a range with at least two recorded episodes.');
      view=[start,end];updateRange(true);paint();change();
    };
    function pan(direction){
      const count=view[1]-view[0]+1;
      const start=Math.max(0,Math.min(xs.length-count,view[0]+direction*Math.max(1,Math.floor(count/2))));
      if(start!==view[0]){view=[start,start+count-1];paint();change()}
    }
    action('earlier').onclick=()=>pan(-1);action('later').onclick=()=>pan(1);
    action('in').onclick=()=>zoom(.5);action('out').onclick=()=>zoom(2);
    action('reset').onclick=()=>{view=[0,xs.length-1];paint();change()};
    action('full').hidden=!document.fullscreenEnabled;
    action('full').onclick=async()=>{
      try{if(document.fullscreenElement===card)await document.exitFullscreen();else await card.requestFullscreen()}
      catch{find('.cr-feedback').textContent='Fullscreen unavailable in this browser.'}
    };
    card.onfullscreenchange=paint;
    for(const format of ['svg','png'])action(format).onclick=async()=>{
      try{
        find('.cr-feedback').textContent='';
        const figure=chart(1200,560,true);
        await saveFigure(figure.svg,format,'junctionrl-'+phase+'-'+metric);
      }catch{find('.cr-feedback').textContent='Export unavailable. Try the other format.'}
    };
    card.querySelectorAll('[data-phase]').forEach(b=>b.onclick=()=>{phase=b.dataset.phase;pinned=null;refresh();change()});
    find('.cr-metric').onchange=e=>{metric=e.target.value;refresh(true);change()};
    find('.cr-linked').onchange=e=>{linked=e.target.value;refresh(true);change()};
    find('.cr-smooth').onchange=e=>{smooth=+e.target.value;refresh(true);change()};
    card.writeView=params=>{
      for(const k of ['linked','point','range','hidden'])params.delete(k);
      if(linked)params.set('linked',linked);
      if(pinned!==null)params.set('point',pinned);
      if(xs.length&&(view[0]||view[1]!==xs.length-1))params.set('range',[xs[view[0]],xs[view[1]]].join(','));
      const hidden=runs.map((r,i)=>i).filter(i=>!shown.has(i));
      if(hidden.length)params.set('hidden',hidden.join(','));
    };
    card.restoreView=params=>{
      linked=params.get('linked')||'';
      for(const n of (params.get('hidden')||'').split(','))if(/^\d+$/.test(n))shown.delete(+n);
      if(!shown.size)runs.forEach((_,i)=>shown.add(i));
      refresh();
      const range=(params.get('range')||'').split(',').map(Number);
      const a=xs.indexOf(range[0]),b=xs.indexOf(range[1]);
      if(range.length===2&&a>=0&&b>a)view=[a,b];
      const point=Number(params.get('point'));
      pinned=xs.includes(point)?point:null;
      cursor=pinned?xs.indexOf(pinned):view[0];
      paint();
    };
    refresh();
    let last=plot.clientWidth;
    const observer=new ResizeObserver(()=>{
      if(!card.isConnected){observer.disconnect();return}
      if(last!==plot.clientWidth){last=plot.clientWidth;paint()}
    });
    observer.observe(plot);
  };
})();
