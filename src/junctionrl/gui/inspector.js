/* Training decisions are collected throughout learning, independently of evaluation. */
function renderInspector(container, run, runIndex) {
  const rows = run.decisions || [];
  if (!rows.length) {
    container.innerHTML = '<section class="ji-box"><h2>No decisions in this recording</h2><p>Open a saved training episode from the intact run folder. If recording was off or the episode was omitted, it has no decision trace. You can still inspect available metrics.</p></section>';
    if(typeof window.Workbench?.results==='function'){
      const back=document.createElement('button');
      back.textContent='Open Results';
      back.onclick=()=>Workbench.results();
      container.firstElementChild.append(back);
    }
    return;
  }
  const workbench = !!window.Workbench;
  const episodes = [...new Set(rows.map(d => d.episode))].sort((a,b)=>a-b);
  let episode = episodes.includes(run.selectedEpisode) ? run.selectedEpisode : episodes[0];
  if(workbench){
    const q=new URLSearchParams(location.search);
    if(q.has('episode')&&episodes.includes(Number(q.get('episode'))))episode=Number(q.get('episode'));
  }
  let steps, index, interval, player, evidence=container;
  const fmt = n => Number.isFinite(n) ? Number(n.toFixed(4)).toLocaleString('en-US',{maximumFractionDigits:4}) : '—';
  const sum = a => a.reduce((s,n) => s+n, 0);
  const blocked = d => d.constraints?.[0]?.feasible_stages?.includes(d.action) === false;
  const t = run.timing || {};
  const stage = n => n >= 0 ? 'Stage '+fmt(n) : 'Green';
  function phases(d) {
    let start = d.time_s;
    return d.executed.map(([seconds, states]) => {
      const code = states[0];
      const mixed = workbench&&/[Gg]/.test(code)&&/[yY]/.test(code);
      const kind = mixed?'other':/[Gg]/.test(code) ? 'green' : /[yY]/.test(code) ? 'amber' : /^r+$/i.test(code) ? 'red' : 'other';
      const id = run.stages?.indexOf(code) ?? -1;
      const label = {green:stage(id), amber:'Amber', red:'All red', other:'Signal'}[kind];
      const p = {start, seconds, code, kind, id, label};
      start += seconds;
      return p;
    });
  }

  // Movement schematic. Endpoints use cardinal approaches and right-hand traffic.
  function diagram(id, kind, side) {
    if(workbench)return recordedDiagram(run,id,kind,side);
    const moves = run.movements?.[id] || [];
    const arms = [...new Set((run.movements || []).flat().flatMap(m => m.split('>')))];
    if (arms.length !== 4 || arms.some(a => !'NESW'.includes(a))) return '';
    const path = moves.map(m => {
      const [from,to] = m.split('>').map(a => 'NESW'.indexOf(a));
      const bend = (to-from+4)%4;
      const route = {1:'M49 13 V36 Q49 49 69 49 H105',2:'M49 13 V105',3:'M49 13 V30 Q49 71 31 71 H15'}[bend];
      if (!route) return '';
      const end = {1:'M99 44 L105 49 99 54',2:'M44 99 L49 105 54 99',3:'M21 66 L15 71 21 76'}[bend];
      return `<g transform="rotate(${90*from} 60 60)"><path d="${route}"/><path d="${end}"/></g>`;
    }).join('');
    return `<svg viewBox="0 0 120 120" role="img" aria-label="${esc(moves.join(', ') || kind)}">
      <rect width="120" height="120" rx="10" fill="#eef3f6"/>
      <path fill="#32465a" d="M39 0h42v39h39v42H81v39H39V81H0V39h39z"/>
      <path stroke="#91a1b0" stroke-dasharray="5 3" d="M60 0V36M60 84v36M0 60h36M84 60h36"/>
      <path stroke="#e3ebf1" stroke-width="2" d="M40 36H58M84 40v18M80 84H62M36 80V62"/>
      <g stroke="#68f1cc" stroke-linecap="round" stroke-linejoin="round" fill="none" stroke-width="3.5">${path}</g>
      ${kind==='amber'||kind==='red' ? `<circle cx="60" cy="60" r="11" fill="${kind==='red'?'#ff8284':'#ffc454'}" stroke="#162e42" stroke-width="4"/>` : ''}
      <text x="12" y="17" font-size="11" font-weight="700" fill="#657786">N ↑</text></svg>`;
  }

  function explain(d,c) {
    if (!c) return 'The recording contains the executed signals. It lacks the constraint state needed to explain why this stage ran.';
    if (c.clearance > 0) return `The previous switch has ${fmt(c.clearance)} s of clearance left. Stage ${fmt(c.target)} is already committed and must receive its minimum green before another switch.`;
    if (c.green < t.minimum_green_s && d.action !== c.target)
      return `Stage ${fmt(c.target)} has served ${fmt(c.green)} s of its ${fmt(t.minimum_green_s)} s minimum green. It stays green for another ${fmt(t.minimum_green_s-c.green)} s before clearance.${(workbench&&!run.stages?.[d.action])||d.executed.some(([,states])=>states[0]===run.stages?.[d.action]) ? "" : " Stage "+fmt(d.action)+" receives no green in this interval."}`;
    if (t.maximum_green_s != null && d.action === c.target && c.green + d.duration_s > t.maximum_green_s)
      return `The ${fmt(t.maximum_green_s)} s maximum green forces a switch to the next stage in the cycle even when the learner asks to stay.`;
    if (d.action === c.target) return 'The learner requested the active stage. The timing rules allow it to stay green.';
    return `The minimum green has been served. Changing stages requires ${fmt(t.amber_s)} s of amber and ${fmt(t.all_red_s)} s of all red before the new green.`;
  }
  function inputTable(d) {
    const raw = d.observation;
    const inputs = d.inputs;
    if (!Array.isArray(raw) || !raw.length) return '<p>No policy observation was saved for this decision. Choose another recorded episode or use Signal rules and Measurements to inspect the evidence available here.</p>';
    const junction = run.config?.environment?.kind === 'junction' && raw.length > 5;
    const lanes = junction ? raw.length - 5 : 0;
    const tail = ['Current stage ID','Green age (s)','Clearance remaining (s)','Target stage ID','Horizon remaining (fraction)'];
    const labels = raw.map((_, i) => junction
      ? i < lanes ? 'Lane '+(i+1)+' queue (veh)' : tail[i-lanes]
      : 'Input '+(i+1));
    const stages = run.stage_names?.length;
    const mapped = junction && run.input_name === 'traffic_v1' && stages > 0 &&
      inputs?.length === raw.length + 2 * (stages - 1);
    let at = 0;
    const rows = raw.map((value, i) => {
      const stage = i === lanes || i === lanes + 3;
      const width = mapped && stage ? stages : 1;
      const offset = i - lanes;
      const transform = mapped
        ? offset < 0 ? 'q / (5 + q)' : stage ? 'One-hot by stage ID'
          : offset === 1 ? 'Seconds / 45' : offset === 2
          ? 'Seconds / max(1, amber + all red)' : 'Unchanged'
        : run.input_name === 'raw' ? 'Passed through' : '—';
      const encoded = mapped || run.input_name === 'raw' ? inputs?.slice(at, at + width) : null;
      at += width;
      return '<tr><th scope="row">'+labels[i]+'</th><td>'+fmt(value)+'</td><td>'+transform+'</td><td>'+
        (encoded?.length ? encoded.map(fmt).join(', ') : '—')+'</td></tr>';
    }).join('');
    return '<p><strong>'+fmt(raw.length)+' raw values</strong> at '+fmt(d.time_s)+' s · <strong>'+
      (Array.isArray(inputs) ? fmt(inputs.length)+' policy inputs' : 'Policy inputs unavailable')+
      '</strong>. '+(mapped ? 'These values reconstruct the fixed traffic_v1 transform from the observation.' :
        'Values are shown in the saved observation order.')+'</p>'+
      '<div class="ji-input-scroll" tabindex="0" role="region" aria-label="Observation and policy inputs"><table class="ji-input-table">'+
      '<thead><tr><th>Feature</th><th>Observed</th><th>Transform</th><th>Policy input</th></tr></thead><tbody>'+rows+'</tbody></table></div>';
  }
  function requestService(d, segments) {
    const code = run.stages?.[d.action];
    if (!code || run.stages.filter(state=>state===code).length!==1)
      return 'Requested stage service cannot be identified from the recorded signal codes.';
    const sameGreen = segments.filter(p => p.kind === 'green' && p.code === code);
    const greenSeconds = sum(sameGreen.map(p => p.seconds));
    return 'Requested stage green · '+fmt(greenSeconds)+' of '+fmt(d.duration_s)+' s.'+
      (sameGreen.length ? ' First seen at '+fmt(sameGreen[0].start)+' s.' : '');
  }
  function selectEpisode(initial=false) {
    steps = rows.filter(d=>d.episode===episode).sort((a,b)=>a.step-b.step);
    index = steps.findIndex(d=>blocked(d) && d.measurements?.queue_seconds>0);
    if (index<0) index = Math.max(0,steps.findIndex(blocked));
    interval = 0;
    if(workbench)player.load(episode,steps,index,initial);else display();
  }
  let activeArm=null,layer='overview';
  function centerDecision(){
    const strip=evidence.querySelector('.ji-steps'),active=strip?.querySelector('[aria-pressed=true]');
    if(active)strip.scrollLeft=active.offsetLeft-strip.clientWidth/2+active.clientWidth/2;
  }
  const resize=new ResizeObserver(([entry])=>{
    if(!entry.target.isConnected)resize.disconnect();
    else centerDecision();
  });
  function queueDetail(before,after){
    if(!workbench)return '';
    const arms=run.approachLanes||[];
    if(!after.length||before.length!==after.length||sum(arms.map(a=>a.count))!==after.length)
      return '<p class="sub">The saved queue counts cannot be mapped to approaches. Use the lane table to read values in recorded order.</p>';
    let start=0;
    const summary=arms.map(({name,count},idx)=>{
      const end=start+count;
      const q=sum(after.slice(start,end)),p=sum(before.slice(start,end));
      const tip=esc('Approach '+name+' · lanes '+(start+1)+'–'+end+' · '+p+' before, '+q+' after · select for lane details');
      start=end;
      return '<button data-arm="'+idx+'" aria-pressed="'+(activeArm===idx)+'" data-tip="'+tip+'" aria-label="'+esc(name)+' '+fmt(p)+' → '+fmt(q)+' · '+tip+'"><span><strong>'+esc(name)+'</strong> '+fmt(p)+' → '+fmt(q)+'</span></button>';
    }).join('');
    const arm=arms[activeArm];
    const offset=arm?sum(arms.slice(0,activeArm).map(a=>a.count)):0;
    const detail=arm?`<div class="ji-lanes"><b>${esc(arm.name)} · Recorded lane queues</b>
      <small>Counts are vehicles. Destinations follow the catalogue geometry.</small>
      <div class="ji-input-scroll" tabindex="0" role="region" aria-label="Recorded lane queues for ${esc(arm.name)}"><table><thead><tr><th scope="col">Lane</th><th scope="col">To</th><th scope="col">Before</th><th scope="col">After</th><th scope="col">Change</th></tr></thead><tbody>
      ${Array.from({length:arm.count},(_,i)=>{
        const n=i+offset,change=after[n]-before[n];
        return '<tr><th scope="row">'+(n+1)+'</th><td>'+esc(arm.destinations?.[i]?.join(', ')||'—')+'</td><td>'+fmt(before[n])+'</td><td>'+fmt(after[n])+'</td><td>'+(change>0?'+':'')+fmt(change)+'</td></tr>';
      }).join('')}</tbody></table></div></div>`:'';
    return '<div class="ji-approaches">'+summary+'</div>'+detail;
  }
  function laneTable(before,after,open){
    const count=Math.max(before.length,after.length);
    if(!count)return '';
    return `<details data-key="lanes" ${open}><summary>All recorded lanes</summary>
      <div class="ji-input-scroll" tabindex="0" role="region" aria-label="All recorded lane queues"><table class="ji-lane-table">
        <thead><tr><th scope="col">Lane</th><th scope="col">Before (veh)</th><th scope="col">After (veh)</th></tr></thead>
        <tbody>${Array.from({length:count},(_,i)=>`<tr><th scope="row">${i+1}</th><td>${fmt(before[i])}</td><td>${fmt(after[i])}</td></tr>`).join('')}</tbody>
      </table></div></details>`;
  }
  function bindLayers(){
    const buttons=evidence.querySelectorAll('[data-arm]');
    buttons.forEach(b=>b.onclick=()=>{
      const idx=Number(b.dataset.arm);
      activeArm=activeArm===idx?null:idx;
      display();evidence.querySelector('[data-arm="'+idx+'"]')?.focus({preventScroll:true});
    });
    const keys=['overview','inputs','signal','metrics'];
    const names=['Decision','Policy inputs','Signal rules','Measurements'];
    const strip=document.createElement('div');
    strip.className='ji-layers';strip.setAttribute('role','group');strip.setAttribute('aria-label','Decision evidence');
    strip.innerHTML=keys.map((key,i)=>'<button data-layer="'+key+'" aria-pressed="'+(layer===key)+'">'+names[i]+'</button>').join('');
    evidence.querySelector('.ji-legend')?.before(strip);
    const measurements=evidence.querySelector('[data-reward-inputs]');
    if(measurements)measurements.onclick=()=>strip.querySelector('[data-layer=metrics]').click();
    strip.querySelectorAll('button').forEach(b=>b.onclick=()=>{
      const key=b.dataset.layer;layer=key;
      for(const el of strip.children)el.setAttribute('aria-pressed',el===b);
      evidence.querySelectorAll('details[data-key]:not([data-key=lanes])').forEach(el=>el.open=el.dataset.key===key);
      const summary=evidence.querySelector('details[data-key="'+key+'"] summary');
      if(summary){summary.focus({preventScroll:true});summary.scrollIntoView({block:'nearest'})}
    });
  }
  function display() {
    const d = steps[index], c = d.constraints?.[0], m = d.measurements || {};
    const segments = phases(d), selected = segments[interval];
    const previous = m.previous_queues || [], queues = m.queues || [];
    const peak = Math.max(1,...previous,...queues);
    const verified = Number.isFinite(d.recalculated) && Math.abs(d.recalculated-d.reward)<1e-6;
    const keepOpen = [...container.querySelectorAll('details[open]')].map(el=>el.dataset.key);
    const open = key => keepOpen.includes(key) ? 'open' : '';
    const focus = document.activeElement;
    const restore = container.contains(focus) ? focus.dataset.ji : null;
    const title = (id,fallback) => esc(run.stage_names?.[id] || fallback);
    const offset=workbench?Math.max(0,Math.min(index-8,steps.length-17)):0;
    const visible=workbench?steps.slice(offset,offset+17):steps;
    evidence.innerHTML = `<div class="ji${workbench?' ji-recorded':''}">
      <section class="ji-box">
        <div class="ji-head">
          <div class="ji-row"><select aria-label="Training episode" data-ji="episode" ${workbench&&run.recording?.paged?'hidden':''}>${episodes.map(n=>`<option value="${fmt(n)}" ${n===episode?'selected':''}>Episode ${fmt(n)}</option>`).join('')}</select>
          <span>Training · Traffic seed ${fmt(d.traffic_seed)}</span>${help('Each tile is one recorded training decision. Its colour strip shows the signals that ran, in time order. These decisions may precede the saved checkpoint.')}</div>
          <div class="ji-row"><button id="copyDecision">Copy decision</button>
          ${workbench&&window.Research?'<button class="primary" id="citeInterval">Cite interval</button>':''}</div>
          <div class="ji-row"><button data-ji="prev" aria-label="Previous decision" ${index===0?'disabled':''}>←</button>
          <strong>Decision ${fmt(d.step)} / ${fmt(steps.length)}</strong>
          <button data-ji="next" aria-label="Next decision" ${index===steps.length-1?'disabled':''}>→</button></div>
        </div>
        ${offset||visible.length!==steps.length?'<small class="ji-window">Showing decisions '+fmt(offset+1)+'–'+fmt(offset+visible.length)+' of '+fmt(steps.length)+'. Use the time slider to move anywhere in this episode.</small>':''}
        ${workbench?'<div class="ji-legend"><span>Green</span><span>Amber</span><span>All red</span><small>Focus a decision tile or signal interval, then use ← → to step through that row.</small></div>':''}
        <div class="ji-steps" role="group" aria-label="Recorded decisions">${visible.map((r,i)=>`<button data-ji="d${offset+i}" aria-pressed="${offset+i===index}" aria-label="${fmt(r.time_s)} s · Decision ${fmt(r.step)}" title="Requested ${stage(r.action)} · Reward ${fmt(r.reward)}">
          ${fmt(r.time_s)} s<svg viewBox="0 0 ${Number(r.duration_s)} 1" preserveAspectRatio="none" aria-hidden="true">${phases(r).map(p=>`<rect class="ji-${p.kind}" x="${p.start-r.time_s}" width="${Number(p.seconds)}" height="1"/>`).join('')}</svg></button>`).join('')}</div>
        <p class="ji-copy-status" role="status"></p>
      </section>
      <div class="ji-grid">
        <section class="ji-box">
          <div class="ji-head"><h3>Signal execution ${help('Stage IDs start at zero. Select an executed interval to inspect its indication. Arrows show permitted movements schematically, without lane geometry.')}</h3><strong>${fmt(d.time_s)}–${fmt(d.time_s+d.duration_s)} s</strong></div>
          ${workbench&&run.approaches?.length?player.zoomControls():''}
          <div class="ji-maps">
            <div>${diagram(d.action,'green','requested')}<div><small>Requested</small><b>${stage(d.action)}</b>${title(d.action,'')}</div></div>
            <div>${diagram(selected.id,selected.kind,'executed')}<div><small>Executed · ${fmt(selected.start)} s</small><b>${selected.label}</b>${title(selected.id,selected.kind==='green'?(workbench?'Stage unavailable':'Green'):selected.kind==='other'?'See signal codes':'Clearance')}</div></div>
          </div>
          <div class="ji-selection">
            <strong>${fmt(selected.start)}–${fmt(selected.start+selected.seconds)} s · ${selected.label}</strong>
            <span>${selected.kind==='green'&&Number.isInteger(selected.id)&&selected.id>=0?
              (selected.id===d.action?'Requested stage is green':'A different stage is green'):
              ['amber','red'].includes(selected.kind)?'Clearance indication':'Check the recorded signal codes'}</span>
          </div>
          <div class="ji-track" role="group" aria-label="Executed signal intervals">${segments.map((p,i)=>`<button data-ji="p${i}" aria-pressed="${i===interval}" class="ji-${p.kind}" style="flex:${Number(p.seconds)}" title="${esc(p.code)}">${p.label} · ${fmt(p.seconds)} s<small>${fmt(p.start)}–${fmt(p.start+p.seconds)} s</small></button>`).join('')}</div>
          <div class="ji-axis" aria-hidden="true">${segments.map(p=>`<span style="flex:${Number(p.seconds)}">${fmt(p.start)} s</span>`).join('')}<span>${fmt(d.time_s+d.duration_s)} s</span></div>
          <div class="ji-note"><strong>${blocked(d)?'Request constrained':'Timing rule'}</strong> · ${explain(d,c)}</div>
          <p class="ji-service">${requestService(d,segments)}</p>
          <details data-key="signal" ${open('signal')}><summary>Signal codes and feasible stages</summary>
            <p>Immediately feasible stages · ${c?.feasible_stages?.map(fmt).join(', ') || 'Unavailable'}</p>
            ${segments.map(p=>`<div class="ji-head"><span>${fmt(p.start)} s · ${p.label}</span><code>${esc(p.code)}</code></div>`).join('')}
          </details>
        </section>
        <section class="ji-box">
          <div class="ji-head"><h3>Recorded queues ${help('Halted vehicles in recorded lane order. Before and after are decision snapshots. Approach totals use the catalogue lane order if the recording has the expected lane count. The interval total sums the queue at every simulated second.')}</h3>
            <span>Vehicles</span></div>
          <div class="ji-row ji-key"><span>Before · ${previous.length?fmt(sum(previous)):'—'}</span><span>After · ${queues.length?fmt(sum(queues)):'—'}</span></div>
          ${queues.length?`<div class="ji-bars" aria-hidden="true">${queues.map((v,i)=>`<div title="Lane ${i+1} · ${fmt(previous[i])} → ${fmt(v)} vehicles"><b>${fmt(v)}</b><div><i style="height:${100*(previous[i]??0)/peak}%"></i><i style="height:${100*v/peak}%"></i></div><span>${i+1}</span></div>`).join('')}</div>`:'<p>No ending queue measurements were saved. Check another recorded decision for queue counts.</p>'}
          ${queueDetail(previous,queues)}
          ${laneTable(previous,queues,open('lanes'))}
          <div class="ji-head ji-reward"><h3>Reward check ${help('The recorded reward is compared with the package calculation from stored measurements. Neural network features are not used.')}</h3><code>${esc(run.reward || 'Unknown')}</code></div>
          <div class="ji-row ji-scores"><div><small>Recorded</small><b>${fmt(d.reward)}</b></div><div><small>Recalculated</small><b>${fmt(d.recalculated)}</b></div><strong>${verified?'✓ Match':Number.isFinite(d.recalculated)?'Mismatch':'Unavailable'}</strong></div>
          ${Number.isFinite(d.recalculated)&&!verified?'<p class="ji-note">The calculated score differs from the recording. Open Measurements and check the saved reward definition and inputs before interpreting this score.</p>':''}
          ${run.reward==='queue_sum' && Number.isFinite(d.recalculated) ? `<p>Queue accumulated over ${fmt(d.duration_s)} s · <strong>${fmt(m.queue_seconds)} vehicle-seconds</strong>. The reward is its negative.</p>` : ''}
          ${run.reward==='queue_pln' && !run.config?.environment?.interval_reward
            ? '<p>Configured formula · negative ending queue divided by decision duration. This recording reader cannot verify the recorded score against that formula.</p>'
            : !Number.isFinite(d.recalculated)?'<p>The reader has no independent calculation for this reward. The recorded value remains available.</p>':''}
          ${run.rewardCombination?.terms?.length?`<details data-key="reward" ${open('reward')}><summary>Weighted reward terms</summary>
            <p>${esc(run.rewardCombination.aggregation)} ${esc(run.rewardCombination.scaling)}</p>
            ${run.rewardCombination.terms.map(term=>`<p><strong>${esc(term.weight)} × ${esc(term.name)}</strong> · ${esc(term.equation)}
              <br>Measurements · ${esc(term.measurements.join(', '))}
              ${Object.keys(term.parameters).length?'<br>Parameters · '+esc(JSON.stringify(term.parameters)):''}</p>`).join('')}</details>`:''}
          ${!verified&&workbench?'<button data-reward-inputs>Check recorded measurements</button>':''}
        </section>
      </div>
      <section class="ji-box">
        <details data-key="inputs" ${open('inputs')}><summary>Traffic observation and network inputs · ${esc(run.input_name || 'Unknown')}</summary>
          ${inputTable(d)}
        </details>
        <details data-key="metrics" ${open('metrics')}><summary>All recorded measurements</summary>
          <dl>${Object.entries(m).map(([k,v])=>`<div><dt>${esc(k)}</dt><dd>${esc(JSON.stringify(v))}</dd></div>`).join('')}</dl>
        </details>
      </section></div>`;
    const target = name => container.querySelector('[data-ji="'+name+'"]');
    const cite = container.querySelector('#citeInterval');
    if(cite)cite.onclick=()=>{
      player.pause();
      Research.cite({index:runIndex,episode,step:d.step,interval});
    };
    const copy = container.querySelector('#copyDecision');
    copy.onclick = async () => {
      player?.pause();
      const feedback=container.querySelector('.ji-copy-status');
      const context = {
        source:'training', source_id:run.source, checkpoint_after_training:run.learner.checkpoint, scenario:run.config.environment.scenario,
        algorithm:run.learner.algorithm, learner_seed:run.learner.seed, started_at:run.started_at,
        traffic_seed:d.traffic_seed, episode, decision:d.step, time_s:d.time_s,
        requested_stage:d.action, constraints:d.constraints, executed:d.executed,
        measurements:d.measurements, reward_name:run.reward, reward_combination:run.rewardCombination, recorded:d.reward,
        recalculated:d.recalculated, observation:d.observation, policy_input_encoding:run.input_name,
        reconstructed_policy_inputs:d.inputs
      };
      try {
        await navigator.clipboard.writeText(JSON.stringify(context,null,2));
        feedback.textContent='Decision '+fmt(d.step)+' copied.';
      } catch {feedback.textContent='Clipboard access failed. Allow clipboard access and try again.'}
    };
    target('episode').onchange = e => {episode = Number(e.target.value.replaceAll(',',''));selectEpisode()};
    container.querySelectorAll('button[data-ji]').forEach(button=>button.onclick=()=>{
      const key = button.dataset.ji;
      if(key.startsWith('p') && key!=='prev') interval = +key.slice(1);
      else {index = key==='next'?index+1:key==='prev'?index-1:+key.slice(1);interval=0}
      if(workbench)player.seek(index,interval);else display();
    });
    for(const group of evidence.querySelectorAll('.ji-track,.ji-steps')){
      group.onkeydown=e=>{
        const item=e.target.closest('button[data-ji]');
        if(!item||e.ctrlKey||e.altKey||e.metaKey)return;
        const decisions=group.classList.contains('ji-steps');
        const current=decisions?index:interval, last=(decisions?steps:segments).length-1;
        const targets={ArrowLeft:current-1,ArrowRight:current+1,Home:0,End:last};
        if(!Object.hasOwn(targets,e.key))return;
        e.preventDefault();
        const next=Math.max(0,Math.min(last,targets[e.key]));
        if(decisions){index=next;interval=0}else interval=next;
        if(workbench)player.seek(index,interval);else display();
        target((decisions?'d':'p')+next)?.focus();
      };
    }
    if(workbench){player.bindMaps(evidence);bindLayers()}
    if(restore){
      const same=target(restore);
      (same&&!same.disabled?same:target('d'+index))?.focus({preventScroll:true});
    }
    resize.disconnect();
    resize.observe(evidence.querySelector('.ji-steps'));
    centerDecision();
    if(workbench)window.Research?.mount?.(container);
  }
  if(workbench){
    const panel=document.createElement('section');
    panel.className='ji-box ji-player';
    evidence=document.createElement('div');
    container.replaceChildren(panel,evidence);
    player=recordedPlayer(panel,phases,fmt,(decision,part)=>{
      index=decision;interval=part;display();
    });
  }
  selectEpisode(true);
}

// Only the workbench receives catalogue approach endpoints. Geometry is schematic.
// Amber and all-red are recorded indications, never inferred movement permissions.
function recordedDiagram(run,id,kind,side){
  const arms=new Map();
  for(const a of run.approaches||[]){
    const [x,y]=a.endpoint_m||[];
    const length=Math.hypot(x,y);
    if(!Number.isFinite(length)||length<=0)continue;
    arms.set(a.name,(r,s=0)=>[+(100+(x*r+y*s)/length).toFixed(2),+(100+(-y*r+x*s)/length).toFixed(2)]);
  }
  if(arms.size<3)return '<small>Layout unavailable</small>';
  const roads=[],lines=[],labels=[];
  for(const [name,p] of arms){
    roads.push(`<path stroke="#33495e" stroke-width="37" d="M100 100L${p(80)}"/>`);
    lines.push(`<path stroke="#acbecb" stroke-width="1.5" stroke-dasharray="4 3" d="M${p(32)}L${p(80)}"/>
      <path stroke="#f0f6fb" stroke-width="2.4" d="M${p(33,-16)}L${p(33,-2)}"/>`);
    const [x,y]=p(90);
    labels.push(`<text x="${x}" y="${y+4}" text-anchor="middle" font-size="12" font-weight="700" fill="#365366">${esc(name)}</text>`);
  }
  const moves=kind==='green'?(run.movements?.[id]||[]):[];
  const paths=moves.map(m=>{
    const [src,dst]=m.split('>'),a=arms.get(src),b=arms.get(dst);
    return a&&b?`<path d="M${a(73,-9)}L${a(36,-9)}C${a(7,-9)} ${b(7,9)} ${b(36,9)}L${b(71,9)}" marker-end="url(#ji-arrow-${side})"/>`:'';
  }).join('');
  const indication={green:'#70f5cf',amber:'#ffca51',red:'#ff8086',other:'#d5e0eb'}[kind];
  const caption={green:'Green',amber:'Amber clearance',red:'All red',other:'Unmapped signal'}[kind];
  const label=side+' · '+(paths?moves.map(m=>m.replace('>',' to ')).join(', '):caption);
  return `<svg class="ji-diagram" viewBox="0 0 200 200" role="img" aria-label="${esc(label)}" data-kind="${kind}">
    <defs><marker id="ji-arrow-${side}" markerUnits="userSpaceOnUse" markerWidth="12" markerHeight="14" refX="8" refY="7" orient="auto">
    <path d="M1 2L8 7L1 12" fill="none" stroke="#70f5cf" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round"/></marker></defs>
    ${roads.join('')}<circle cx="100" cy="100" r="28" fill="#33495e"/>${lines.join('')}${labels.join('')}
    ${paths?`<g fill="none" stroke="#70f5cf" stroke-width="3.7" stroke-linecap="round">${paths}</g>`:
      `<circle cx="100" cy="100" r="15" fill="${indication}" stroke="#183249" stroke-width="5"/>`}
    </svg>`;
}

// Playback operates on the selected recorded episode only. A stable outer shell
// keeps the native range input mounted while the decision evidence changes.
function recordedPlayer(panel,phases,fmt,show){
  let episode,records,offsets,position,time,end,timer,playing=false,valid=false;
  let expanded=false,zoom=1,cx=100,cy=100,pendingLink,linkedAt=-Infinity;
  const reduced=matchMedia('(prefers-reduced-motion: reduce)').matches;
  const target=name=>panel.querySelector('[data-player="'+name+'"]');
  panel.innerHTML=`<div class="ji-player-tools">
    <div class="ji-player-controls">
      <button data-player="prev" aria-label="Previous recorded interval" title="Previous interval">❮</button>
      <button data-player="play" class="primary" aria-label="Play recorded signals">▶ Play</button>
      <button data-player="next" aria-label="Next recorded interval" title="Next interval">❯</button>
      <select data-player="speed" aria-label="Recorded playback speed">
        <option value="0.5">0.5×</option><option value="1">1×</option><option value="2">2×</option><option value="4">4×</option>
      </select>
    </div>
    <div class="ji-play-clock"><strong>Recorded signals</strong>
      ${help('Only recorded signal intervals are stepped through. The queue counts and reward below describe the full decision. Drag the slider, use its arrow keys or press Space on it to play and pause.')}
      <span data-player="readout"></span></div>
    <div class="ji-progress"><input type="range" step="1" aria-label="Recorded time in seconds" data-player="scrub"></div>
  </div>
  <p class="ji-play-warning" role="status"></p>`;
  const slider=target('scrub'),play=target('play'),speed=target('speed');
  const warning=panel.querySelector('.ji-play-warning');
  speed.value=reduced?'0.5':'1';
  function pause(){
    if(playing&&pendingLink&&panel.isConnected)writeLink();
    clearTimeout(timer);playing=false;
    play.textContent=valid&&time===end?'↻ Replay':'▶ Play';
    play.setAttribute('aria-label',valid&&time===end?'Replay recorded signals':'Play recorded signals');
  }
  function writeLink(){
    clearTimeout(pendingLink);pendingLink=null;
    if(!panel.isConnected)return;
    const p=records[position];
    const url=new URL(location.href);
    for(const [k,v] of Object.entries({episode,step:p.step,interval:p.part}))
      url.searchParams.set(k,v);
    if(valid&&time!==p.start)url.searchParams.set('t',time);else url.searchParams.delete('t');
    if(url.href!==location.href){
      history.replaceState(history.state,'',url);
      linkedAt=performance.now();
    }
  }
  function update(){
    const p=records[position];
    // Avoid pushing history updates for every pixel during a drag or high-speed playback.
    const wait=420-(performance.now()-linkedAt);
    if((playing||scrubbing)&&wait>0){
      clearTimeout(pendingLink);pendingLink=setTimeout(writeLink,wait);
    }else writeLink();
    target('prev').disabled=position===0;
    target('next').disabled=position===records.length-1;
    slider.value=time;
    const label=valid&&time===end?'Episode end':p.label;
    const value=valid?fmt(time)+' / '+fmt(end)+' s · '+label:label;
    target('readout').textContent=value;
    target('readout').dataset.kind=p.kind;
    slider.setAttribute('aria-valuetext',value);
    if(!playing)pause();
  }
  function jump(place,second=records[place].start,force=false){
    const changed=place!==position;
    if(valid&&!force)warning.textContent='';
    position=place;time=second;
    if(changed||force)show(records[place].decision,records[place].part);
    update();
  }
  function seek(decision,part){
    pause();
    if(valid)warning.textContent='';
    jump(offsets[decision]+part,undefined,true);
  }
  function at(second){
    let l=0,r=records.length-1;
    while(l<r){
      const mid=Math.ceil((l+r)/2);
      if(records[mid].start<=second)l=mid;else r=mid-1;
    }
    jump(l,second);
  }
  function tick(){
    clearTimeout(timer);
    timer=setTimeout(()=>{
      if(!panel.isConnected||document.hidden||!playing){pause();return}
      at(Math.min(end,time+1));
      if(time>=end)pause();else tick();
    },1000/Number(speed.value));
  }
  function toggle(){
    if(!valid)return;
    if(playing){pause();return}
    if(time===end)jump(0);
    playing=true;
    play.textContent='Ⅱ Pause';play.setAttribute('aria-label','Pause recorded signals');
    tick();
  }
  play.onclick=toggle;
  target('prev').onclick=()=>{pause();jump(position-1)};
  target('next').onclick=()=>{pause();jump(position+1)};
  slider.oninput=()=>{if(playing)pause();at(slider.valueAsNumber)};
  let scrubbing=false;
  slider.onpointerdown=()=>{pause();scrubbing=true};
  slider.onpointerup=slider.onpointercancel=slider.onlostpointercapture=()=>{
    scrubbing=false;if(pendingLink)writeLink();
  };
  slider.onkeydown=e=>{
    if(e.key===' '){e.preventDefault();if(!e.repeat)toggle()}
  };
  speed.onchange=()=>{if(playing)tick()};
  function load(number,steps,initialIndex,initial){
    pause();
    episode=number;records=[];offsets=[];
    valid=true;
    for(const [decision,d] of steps.entries()){
      offsets.push(records.length);
      let duration=0;
      phases(d).forEach((p,part)=>{
        if(!Number.isSafeInteger(p.start)||!Number.isSafeInteger(p.seconds)||p.seconds<1||
           (records.length&&records.at(-1).end!==p.start))valid=false;
        records.push({...p,decision,part,step:d.step,end:p.start+p.seconds});duration+=p.seconds;
      });
      if(d.duration_s!==duration)valid=false;
    }
    end=records.at(-1).end;
    slider.min=records[0].start;slider.max=end;
    slider.disabled=play.disabled=speed.disabled=!valid;
    const notes=[];
    if(!valid)notes.push('This recording has gaps or inconsistent timing. Use the Previous and Next interval buttons to inspect the available signals.');
    let start=offsets[initialIndex],second;
    const q=new URLSearchParams(location.search);
    if(initial&&['episode','step','interval','t'].some(k=>q.has(k))){
      const parse=(k,fallback)=>q.has(k)?(/^\d+$/.test(q.get(k))?Number(q.get(k)):NaN):fallback;
      const id=parse('step',steps[initialIndex].step),part=parse('interval',0);
      const match=records.findIndex(p=>p.step===id&&p.part===part);
      const p=records[match],t=parse('t',p?.start);
      if(parse('episode',episode)===episode&&p&&(!q.has('t')||(valid&&t>=p.start&&
          (t<p.end||(match===records.length-1&&t===end))))){
        start=match;second=t;
      }else{
        notes.push('The linked position is unavailable. Showing episode '+episode+', decision '+steps[initialIndex].step+'. Open the matching original run or choose a recorded position.');
      }
    }
    warning.textContent=notes.join(' ');
    jump(start,second,true);
  }
  const visibility=()=>{if(document.hidden)pause()};
  document.addEventListener('visibilitychange',visibility);
  // The workbench replaces #view on route and run changes, including paged episodes.
  const disconnect=new MutationObserver(()=>{
    if(panel.isConnected)return;
    clearTimeout(pendingLink);pendingLink=null;
    pause();disconnect.disconnect();document.removeEventListener('visibilitychange',visibility);
  });
  disconnect.observe(panel.closest('#view')||panel.parentElement,{childList:true,subtree:true});

  function zoomControls(){
    return `<div class="ji-zoom">
      <button data-player="expand" aria-expanded="${expanded}">${expanded?'Compact':'Enlarge'} diagrams</button>
      <div class="ji-zoom-tools">
        <button data-player="out" aria-label="Zoom diagrams out">−</button>
        <button data-player="reset" aria-label="${Math.round(zoom*100)}% · Reset diagram scale and position">${Math.round(zoom*100)}%</button>
        <button data-player="in" aria-label="Zoom diagrams in">+</button>
        ${help('Both diagrams share a view. Zoom in, then use the pan buttons, drag a diagram or focus it and use arrow keys. Home resets the view. Movement arrows are schematic.')}
      </div>
      <div class="ji-pan" role="group" aria-label="Pan diagrams" ${zoom>1?'':'hidden'}>
        <button data-player="left" aria-label="Pan diagrams left">←</button>
        <button data-player="up" aria-label="Pan diagrams up">↑</button>
        <button data-player="down" aria-label="Pan diagrams down">↓</button>
        <button data-player="right" aria-label="Pan diagrams right">→</button>
      </div></div>`;
  }
  function bindMaps(evidence){
    const btn=name=>evidence.querySelector('[data-player="'+name+'"]');
    if(!btn('expand'))return;
    const maps=[...evidence.querySelectorAll('.ji-diagram')];
    function transform(){
      const half=100/zoom;
      cx=Math.max(half,Math.min(200-half,cx));cy=Math.max(half,Math.min(200-half,cy));
      for(const map of maps){
        map.setAttribute('viewBox',[cx-half,cy-half,2*half,2*half].join(' '));
        map.setAttribute('tabindex',zoom>1?'0':'-1');
        map.classList.toggle('ji-pannable',zoom>1);
      }
      btn('reset').textContent=Math.round(zoom*100)+'%';
      btn('reset').setAttribute('aria-label',btn('reset').textContent+' · Reset diagram scale and position');
      btn('out').disabled=zoom<=1;btn('in').disabled=zoom>=3;
      evidence.querySelector('.ji-pan').hidden=zoom<=1;
      for(const [key,atEdge] of [['left',cx<=half],['right',cx>=200-half],['up',cy<=half],['down',cy>=200-half]])
        btn(key).setAttribute('aria-disabled',atEdge);
      evidence.querySelector('.ji-grid').classList.toggle('ji-expanded',expanded);
      btn('expand').setAttribute('aria-expanded',expanded);
      btn('expand').textContent=(expanded?'Compact':'Enlarge')+' diagrams';
    }
    function reset(){
      const moveFocus=maps.includes(document.activeElement);
      zoom=1;cx=cy=100;transform();
      if(moveFocus)btn('reset').focus({preventScroll:true});
    }
    function pan(dx,dy){
      if(zoom<=1)return;
      pause();const distance=24/zoom;
      cx+=dx*distance;cy+=dy*distance;transform();
    }
    btn('expand').onclick=()=>{expanded=!expanded;transform()};
    btn('reset').onclick=reset;
    btn('in').onclick=()=>{zoom=Math.min(3,zoom+.5);transform()};
    btn('out').onclick=()=>{
      zoom=Math.max(1,zoom-.5);transform();
      if(btn('out').disabled)btn('reset').focus({preventScroll:true});
    };
    const directions={left:[-1,0],right:[1,0],up:[0,-1],down:[0,1]};
    for(const [name,delta] of Object.entries(directions))btn(name).onclick=()=>pan(...delta);
    for(const map of maps){
      let drag;
      map.onpointerdown=e=>{
        if(zoom<=1||e.button!==0)return;
        pause();map.setPointerCapture(e.pointerId);
        drag={x:e.clientX,y:e.clientY,cx,cy};
      };
      map.onpointermove=e=>{
        if(!drag)return;
        const unit=200/(zoom*map.getBoundingClientRect().width);
        cx=drag.cx+(drag.x-e.clientX)*unit;cy=drag.cy+(drag.y-e.clientY)*unit;
        transform();
      };
      map.onpointerup=map.onpointercancel=map.onlostpointercapture=()=>{drag=null};
      map.onkeydown=e=>{
        if(e.key==='Home'){e.preventDefault();reset();return}
        const direction=e.key.startsWith('Arrow')&&directions[e.key.slice(5).toLowerCase()];
        if(!direction)return;
        e.preventDefault();pan(...direction);
      };
    }
    transform();
  }
  return {load,seek,pause,zoomControls,bindMaps};
}
