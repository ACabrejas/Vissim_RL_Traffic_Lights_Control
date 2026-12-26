'use strict';
// A selection lives in this tab until saved. The server verifies citations again on append.
window.Research = (() => {
  const pins = new Map();
  const pending = new Map();
  let reading = false;
  const route = path => Workbench.notebook(path);
  const openNote = id => route('note/' + id);
  const openDetail = id => route('detail/' + id);
  const stamp = time => new Date(time).toLocaleString();
  const pretty = word => word.charAt(0).toUpperCase() + word.slice(1);
  const badge = text => '<span class="rn-tag">' + esc(pretty(text)) + '</span>';
  const fields = {question:'Question', hypothesis:'Hypothesis', intendedTest:'Intended test', uncertainty:'Uncertainty'};
  const citeName = c => {
    const {intervalStartSeconds:start,intervalDurationSeconds:duration} = c;
    const when = Number.isFinite(duration) ? start + '–' + (start + duration) + ' s' : 'From ' + start + ' s';
    return when + ' · Decision ' + c.step;
  };
  const signal = c => Number.isInteger(c.greenStage) ? 'Stage ' + c.greenStage + ' green' :
    /y/i.test(c.signal) ? 'Amber' : /^r+$/i.test(c.signal) ? 'All red' : 'Signal ' + c.signal;
  const pinText = c => `<strong>${esc(citeName(c))}</strong>
    <span>Requested stage ${esc(c.requestedStage)} at ${esc(c.decisionStartSeconds)} s · ${esc(signal(c))}</span>
    <small>${esc(c.algorithm.toUpperCase())} · Seed ${esc(c.learnerSeed)} · Episode ${esc(c.episode)} · Training draw ${esc(c.trafficSeed)}</small>
    ${c.sourceHint?'<small>Source '+esc(c.sourceHint.slice(0,12))+(c.job?' · Variant '+esc(c.job.variant)+' · Job '+esc(c.job.jobId.slice(0,12)):'')+'</small>':''}`;

  async function post(action, data) {
    let response, result;
    try {
      response = await fetch('/research/' + action, {
        method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(data), redirect:'error'
      });
      result = await response.json();
    } catch {
      throw Error('Connection lost. Reopen Notebook to check the saved state before trying again.');
    }
    if (!response.ok || (result.error && !result.id)) throw Error(result.error || 'Research action unavailable.');
    return result;
  }

  function mount(container) {
    const grid = container.querySelector('.ji-recorded .ji-grid');
    if (!grid) return;
    grid.querySelector('#rnTray')?.remove();
    grid.classList.toggle('rn-pinned', pins.size > 0);
    if (!pins.size) return;
    const tray = document.createElement('aside');
    tray.id = 'rnTray';
    tray.className = 'ji-box rn';
    tray.innerHTML = `<div class="rn-row"><h3>Research note</h3>${badge(pins.size + ' selected')}</div>
      <p>Select another signal interval and cite it to compare observations.</p>
      <div class="rn-scroll">${[...pins.values()].map(c => `<div class="rn-pin"><div>${pinText(c)}</div>
        <button data-drop-pin="${esc(c.citationId)}" aria-label="Remove ${esc(citeName(c))}">×</button></div>`).join('')}</div>
      <div class="rn-row"><button id="useCitations" class="primary">Write note</button>
      <button id="extendNote">Add to existing note</button></div>`;
    grid.append(tray);
    tray.querySelectorAll('[data-drop-pin]').forEach((b,index) => b.onclick = () => {
      pins.delete(b.dataset.dropPin);
      mount(container);
      const remaining=container.querySelectorAll('[data-drop-pin]');
      (remaining[Math.min(index,remaining.length-1)]||container.querySelector('#citeInterval'))?.focus();
    });
    tray.querySelector('#useCitations').onclick = () => route('new');
    tray.querySelector('#extendNote').onclick = () => route();
  }

  async function cite(position) {
    if (reading) return;
    reading = true;
    const button = document.querySelector('#citeInterval');
    const alerts = document.querySelector('#alerts');
    const grid = document.querySelector('#view .ji-recorded');
    if (button) button.disabled = true;
    try {
      const {citation} = await post('cite', position);
      if (!pins.has(citation.citationId) && pins.size >= 32) throw Error('A note supports up to 32 intervals.');
      pins.set(citation.citationId, citation);
      alerts.querySelector('.rn-warn')?.remove();
      if (document.querySelector('#view .ji-recorded')) {
        mount(document.querySelector('#view'));
        const tray=document.querySelector('#rnTray');
        tray?.querySelector('#useCitations')?.focus({preventScroll:true});
        tray?.scrollIntoView({block:'nearest'});
      }
    } catch (e) {
      if (grid?.isConnected) {
        const warning = document.createElement('p');
        warning.className = 'rn-warn';
        warning.setAttribute('role','alert');
        warning.textContent = e.message;
        alerts.querySelector('.rn-warn')?.remove();
        alerts.append(warning);
      }
    } finally {
      reading = false;
      if (button) button.disabled = false;
    }
  }

  function evidence(index, c) {
    if (Number.isSafeInteger(index) && index >= 0)
      Workbench.evidence(index, c.episode, c.step, c.interval);
  }

  function investigations(root, rows, linked = false) {
    root.innerHTML = rows.length ? rows.map((row,i) => `<button class="rn-link" data-investigation="${i}">
      <span>${esc(row.question)}<small>${row.mode === 'run' ? 'Run and report' : 'Proposal'} · ${esc(row.id.slice(0,10))}</small></span>
      ${badge(row.status)}</button>`).join('') : linked ? '<p>Choose Plan investigation to preview a saved study for this note.</p>' :
      '<p>No investigations yet. Open a saved note to preview a study.</p>';
    root.querySelectorAll('[data-investigation]').forEach(b =>
      b.onclick = () => openDetail(rows[+b.dataset.investigation].id));
  }

  function library(root, {notes, investigations:rows}) {
    root.innerHTML = `<section class="rn-start" aria-label="Notebook tools">
      <div><strong>From signal to study</strong>
        <p>Start with a question, or cite a signal in Decisions. A saved note can support a study proposal.</p></div>
      ${typeof Workbench.results==='function'?'<button id="rnFindRun">Find a recording</button>':''}
      ${notes.length+rows.length?'<label>Filter notes and investigations<input type="search" id="rnSearch" placeholder="Question, status or ID"></label><span role="status" id="rnCount"></span>':''}
      </section>
      <div class="rn-columns">
      <section class="box"><div class="rn-row"><h2>Notes · ${notes.length}</h2>
        <button id="newNote" class="primary">New note</button></div>
        ${pins.size ? '<p class="rn-callout">'+pins.size+' intervals selected. Start a note or open an existing note and append an entry.</p>' : ''}
        ${notes.length ? notes.map((note,i) => `<button class="rn-link" data-note="${i}">
          <span>${esc(note.question)}<small>Note ${esc(note.noteId.slice(0,10))}</small></span>${badge(note.status)}</button>`).join('') :
          '<p>Start with a question or choose <strong>Cite interval</strong> in Decisions to collect recorded evidence.</p>'}
      </section>
      <section class="box"><h2>Investigations · ${rows.length}</h2><div id="rnInvestigations"></div></section>
    </div>`;
    root.querySelector('#newNote').onclick = () => route('new');
    root.querySelectorAll('[data-note]').forEach(b => b.onclick = () => openNote(notes[+b.dataset.note].noteId));
    investigations(root.querySelector('#rnInvestigations'), rows);
    const find=root.querySelector('#rnFindRun'),search=root.querySelector('#rnSearch');
    if(find)find.onclick=()=>Workbench.results();
    if(search)search.oninput=()=>{
      const query=search.value.trim().toLocaleLowerCase();
      let count=0;
      root.querySelectorAll('.rn-link').forEach(button=>{
        const row=button.hasAttribute('data-note')?notes[button.dataset.note]:rows[button.dataset.investigation];
        button.hidden=![row.question,row.status,row.noteId,row.id,button.innerText].some(value=>
          String(value||'').toLocaleLowerCase().includes(query));
        if(!button.hidden)count++;
      });
      root.querySelector('#rnCount').textContent=query?(count?count+(count===1?' matching record':' matching records'):'No matches. Clear the filter to see all records.'):'';
    };
  }

  const availability = (note, c) => note.checks[c.citationId] || 'missing';
  const remedy = {
    missing:'Open the intact original run folder with this episode in the same workspace, then refresh the note.',
    changed:'Restore the original manifest and episode recording, then refresh the note. Cite the changed recording anew if that is the evidence you intend to use.',
    ambiguous:'Open the same workspace with one intact copy of the original run folder, then refresh the note.'
  };
  function entryView(entry, note, number) {
    const rows = entry.citations;
    const claims = entry.claims.map(claim => {
      const refs = claim.citationIds.map(id => rows.findIndex(c => c.citationId === id));
      const unresolved = refs.some(i => i < 0 || availability(note,rows[i]) !== 'verified');
      const m = claim.metric;
      return `<article class="rn-claim">
        <div class="rn-row"><strong>${esc(pretty(claim.kind))} · ${esc(claim.role)}</strong>
        <div class="rn-refs">${refs.map(i=>i<0?'Unknown source':
          `<button data-source-ref="rn-${number}-${i}">Source ${i+1}</button>`).join(' ')}</div></div>
        ${unresolved ? '<span class="rn-warn">Unresolved evidence · saved statement only</span>' : ''}
        <p>${esc(claim.text)}</p>
        ${m ? '<div class="rn-measure"><small>'+esc(m.name)+' · '+esc(m.definition)+'</small><strong>'+esc(unresolved ? 'Unresolved' : [m.value,m.unit].join(' ').trim())+'</strong></div>' : ''}
      </article>`;
    }).join('');
    const unavailable = rows.some(c => availability(note,c) !== 'verified');
    return `<div class="rn-columns">
      <section class="box">
        <div class="rn-row"><h2>Entry ${number}</h2>${badge(entry.status)}</div>
        <small>${esc(entry.author)} · ${esc(stamp(entry.createdAt))}</small>
        ${Object.entries(fields).map(([k,title]) => '<h3>'+title+'</h3><p>'+esc(entry[k])+'</p>').join('')}
        ${entry.study ? '<details><summary>Saved study · revision '+esc(entry.study.revision)+'</summary><pre>'+esc(JSON.stringify(entry.study,null,2))+'</pre></details>' : ''}
        ${claims}
      </section>
      <section class="box"><h2>Cited intervals · ${rows.length}</h2>
        ${unavailable ? '<p class="rn-warn">Statements with an unresolved citation are saved but unverified. Follow the remedy beside the affected interval.</p>' : ''}
        ${rows.map((c,i) => {
          const check = availability(note,c);
          const index=note.locations?.[c.citationId];
          const canOpen = check === 'verified' && Number.isSafeInteger(index) && index>=0;
          return `<div class="rn-source" id="rn-${number}-${i}" tabindex="-1" ${canOpen?'':'data-citation-unavailable'}>
            <div class="rn-row"><strong>Source ${i+1}</strong>${check==='verified' ? badge(check) : '<span class="rn-warn">'+esc(check)+'</span>'}</div>
            <div class="rn-pin"><div>${pinText(c)}</div></div>
            <button data-evidence="${esc(c.citationId)}" ${canOpen?'':'disabled'}>View decision →</button>
            ${canOpen?'':`<p>${esc(remedy[check]||remedy.missing)}</p>${typeof Workbench.results==='function'?'<button type="button" data-rn-results>Open Results</button> ':''}<button type="button" data-rn-recheck>Recheck citation</button>`}
            <details><summary>Recording and citation details</summary><p>The raw interval index starts at 0 within each decision.</p><pre tabindex="0">${esc(JSON.stringify(c,null,2))}</pre></details>
          </div>`;
        }).join('') || '<p>Manual note without recorded evidence.</p>'}
      </section></div>`;
  }

  // Export the entries and verification snapshot shown to the reader. Run indices
  // are temporary pointers into this server session and have no portable meaning.
  function exportNote({schemaVersion,noteId,entries,checks},checksReceivedAt) {
    const artifact = {format:'junctionrl.workbench.note',version:1,schemaVersion,noteId,entries,checks,checksReceivedAt};
    const url = URL.createObjectURL(new Blob([JSON.stringify(artifact,null,2)],{type:'application/json'}));
    const link = document.createElement('a');
    link.href = url;
    link.download = 'junctionrl-note-' + noteId + '-' + entries.length + '.json';
    link.click();
    setTimeout(()=>URL.revokeObjectURL(url),1000);
  }

  function thread(ctx, note, records) {
    const {root} = ctx, entries = note.entries, latest = entries.at(-1);
    const checksReceivedAt = new Date().toISOString();
    const missing = latest.citations.some(c => availability(note,c) !== 'verified');
    root.innerHTML = `<div class="rn-row rn-controls">
      <button id="rnExport">Export note (JSON) ↓</button>
      <button id="editNote">${pins.size ? 'Append with selected evidence' : 'Append entry'}</button>
      <button class="primary" id="planNote" ${missing?'disabled':''}>Plan investigation →</button></div>
      ${missing ? '<div class="rn-warn"><p>Resolve the cited intervals before using this entry for a study.</p><button type="button" id="rnAffected">Go to affected citation</button></div>' : ''}
      <p class="rn-fine">Export includes all entries, authors, claims, recording hashes and source checks received at <time datetime="${checksReceivedAt}">${esc(stamp(checksReceivedAt))}</time> (browser time). Recordings stay separate. Refresh to check for changes. Review personal details before sharing.</p>
      <div class="rn-overview">
        <strong>Latest entry · ${entries.length} of ${entries.length}</strong>
        <span>${latest.claims.length} ${latest.claims.length===1?'claim':'claims'} · ${latest.citations.length?
          'Verified citations '+latest.citations.filter(c=>availability(note,c)==='verified').length+' of '+latest.citations.length:'No citations'}</span>
        ${latest.citations.length?'<span>Verification checks the recording. You assess the claim.</span>':''}
      </div>
      ${entryView(latest,note,entries.length)}
      <section class="box"><h2>Earlier entries · ${entries.length-1}</h2>
      ${entries.slice(0,-1).reverse().map((item,i) => `<details>
        <summary>Entry ${entries.length-1-i} · ${esc(item.question)} · ${esc(item.status)}</summary>
        ${entryView(item,note,entries.length-1-i)}</details>`).join('') || '<p>Appending preserves this entry and its evidence.</p>'}</section>
      <section class="box"><h2>Linked investigations</h2><div id="rnLinked"></div></section>`;
    root.querySelectorAll('[data-source-ref]').forEach(button=>button.onclick=()=>{
      const source=root.querySelector('#'+button.dataset.sourceRef);
      source.focus({preventScroll:true});source.scrollIntoView({block:'center'});
    });
    root.querySelector('#rnExport').onclick = () => exportNote(note,checksReceivedAt);
    root.querySelector('#editNote').onclick = () => route('append/'+note.noteId);
    root.querySelector('#planNote').onclick = () => route('plan/'+note.noteId);
    const affected=root.querySelector('#rnAffected');
    if(affected)affected.onclick=()=>root.querySelector('[data-citation-unavailable]')?.focus();
    root.querySelectorAll('[data-rn-results]').forEach(button=>button.onclick=()=>Workbench.results());
    root.querySelectorAll('[data-rn-recheck]').forEach(button=>button.onclick=()=>show('rnRefresh'));
    root.querySelectorAll('[data-evidence]').forEach(button => button.onclick = async () => {
      try {
        const current = await post('read',{noteId:note.noteId});
        if (!ctx.active()) return;
        const id = button.dataset.evidence;
        if (current.checks[id] !== 'verified' || !Number.isSafeInteger(current.locations?.[id]) || current.locations[id]<0)
          throw Error('Evidence changed or unavailable. Reopen the note to check its sources.');
        const c = current.entries.flatMap(e => e.citations).find(c => c.citationId === id);
        evidence(current.locations[id],c);
      } catch (e) {ctx.message(e.message);}
    });
    investigations(root.querySelector('#rnLinked'),records.investigations.filter(r => r.noteId===note.noteId),true);
  }

  function editor(ctx, note) {
    const {root} = ctx;
    const prior = note?.entries.at(-1);
    const key = note?.noteId || 'new';
    const draft = pending.get(key) || {entry:{...prior}, head:prior?.entryId, claims:[], citations:new Map(),
      composing:{}, checked:new Set()};
    const stale = prior?.entryId !== draft.head;
    if (!pending.has(key)) {
      for (const c of prior?.citations || []) {
        if (availability(note,c) === 'verified') draft.citations.set(c.citationId,c);
      }
      draft.checked = new Set(draft.citations.keys());
    }
    for (const [id,c] of pins) if (!draft.citations.has(id)) {
      draft.citations.set(id,c);
      draft.checked.add(id);
    }
    const {entry,claims,citations,checked,composing} = draft;
    const options = (words,selected) => words.map(w =>
      `<option value="${w}" ${w===selected?'selected':''}>${pretty(w)}</option>`).join('');
    root.innerHTML = `<form id="rnForm" class="rn-columns">
      <section class="box rn-fields">
        <h2>${prior?'Append entry '+(note.entries.length+1):'New research note'}</h2>
        <p>${prior?'Earlier entries keep their claims. This entry starts with the previous text and verified intervals. Add claims for this revision below.' :
            'Keep a local record of your question and how you would test it.'}</p>
        <label>Question<textarea name="question" rows="2" required placeholder="What do you want to find out?">${esc(entry.question)}</textarea></label>
        <div class="rn-pair">
          <label>Author<input name="author" required value="${esc(entry.author)}"></label>
          <label>Status<select name="status">${options(['open','inconclusive','supported','contradicted'],entry.status)}</select></label>
        </div>
        ${['hypothesis','intendedTest','uncertainty'].map(k =>
          `<label>${fields[k]}<textarea name="${k}" rows="2" required>${esc(entry[k])}</textarea></label>`).join('')}
        ${prior ? '<details><summary>Previous entry and claims</summary><pre>'+esc(JSON.stringify(prior,null,2))+'</pre></details>':''}
      </section>
      <section class="box rn-fields"><h2>Evidence and claims</h2>
        <p>Tick sources for each claim. All listed intervals are saved with the entry. Remove any you want to exclude.</p>
        <div id="rnPins"></div>
        <div id="rnClaimStatus" role="status"></div>
        <div id="rnClaims"></div>
        <div id="rnCompose">
        <label>New claim<textarea id="claimText" rows="3" placeholder="What did you observe or reconstruct?">${esc(composing.text)}</textarea></label>
        <div class="rn-pair">
          <label>Evidence type<select id="claimKind">${options(['observed','reconstructed','inferred'],composing.kind)}</select></label>
          <label>Role<select id="claimRole">${options(['supporting','contrary'],composing.role)}</select></label>
        </div>
        <p class="rn-fine">An observation comes from the recording. A reconstruction combines observations. An inference interprets them.</p>
        <details ${composing.metricName?'open':''}><summary>Add a measurement</summary>
          <label>Metric<input id="metricName" value="${esc(composing.metricName)}"></label>
          <label>Definition<input id="metricDefinition" value="${esc(composing.metricDefinition)}"></label>
          <div class="rn-pair"><label>Value<input type="number" step="any" id="metricValue" value="${esc(composing.metricValue)}"></label>
          <label>Unit<input id="metricUnit" value="${esc(composing.metricUnit)}"></label></div>
        </details>
        <button type="button" id="addClaim">Add claim</button></div>
      </section>
      <div class="box rn-save">
        <span>${stale?'Another entry was saved. Check the latest note before appending.':'Only this tab keeps unsaved edits. Saving does not start an investigation.'}</span>
        <button id="rnDiscard" type="button">Discard edits</button>
        <button id="saveNote" class="primary" ${stale?'disabled':''}>${prior?'Append entry':'Save note'}</button>
      </div></form>`;
    const q = selector => root.querySelector(selector);
    const form = q('form');
    const inputs = {text:'#claimText',kind:'#claimKind',role:'#claimRole',metricName:'#metricName',
      metricDefinition:'#metricDefinition',metricValue:'#metricValue',metricUnit:'#metricUnit'};
    function remember() {
      Object.assign(entry,Object.fromEntries(new FormData(form)));
      for (const [k,id] of Object.entries(inputs)) composing[k]=q(id).value.trim();
      pending.set(key,draft);
    }
    form.oninput = remember;

    function draw() {
      const rows = [...citations.values()];
      const describe=()=>q('#rnClaimStatus').textContent=rows.length?
        rows.length+' intervals to save · '+checked.size+' selected for next claim · '+claims.length+' claims added':'';
      describe();
      q('#rnCompose').hidden = !rows.length && !composing.text;
      q('#rnPins').innerHTML = rows.map((c,i) => {
        const used = claims.some(item => item.citationIds.includes(c.citationId));
        return `<div class="rn-pin">
          <label><input type="checkbox" data-ref="${i}" ${checked.has(c.citationId)?'checked':''}>
            <span><small>Source ${i+1}</small>${pinText(c)}</span></label>
          <button type="button" data-remove="${i}" ${used?'disabled title="Remove the linked claim first."':''}
            aria-label="Remove source ${i+1}">×</button></div>`;
      }).join('') || '<p class="rn-callout">You can save a manual note now. To add evidence, choose Cite interval in Decisions and return to this editor.</p>';
      root.querySelectorAll('[data-ref]').forEach(box => box.onchange=()=>{
        const id = rows[+box.dataset.ref].citationId;
        if (box.checked) checked.add(id); else checked.delete(id);
        describe();
        remember();
      });
      root.querySelectorAll('[data-remove]').forEach(button => button.onclick=()=>{
        const id = rows[+button.dataset.remove].citationId;
        checked.delete(id); citations.delete(id); pins.delete(id);
        remember(); draw();
        (q('[data-remove]:enabled')||q('#saveNote')).focus();
      });
      q('#rnClaims').innerHTML = claims.map((item,i) =>
        `<article class="rn-claim"><div class="rn-row"><strong>${esc(pretty(item.kind))} · ${esc(item.role)}</strong>
        <button type="button" data-remove-claim="${i}">Remove</button></div>
        <p>${esc(item.text)}</p><small>Sources ${item.citationIds.map(id=>rows.findIndex(c=>c.citationId===id)+1).join(', ')}
        ${item.metric?' · '+esc(item.metric.name)+' '+esc(item.metric.value)+' '+esc(item.metric.unit):''}</small></article>`).join('');
      root.querySelectorAll('[data-remove-claim]').forEach(b=>b.onclick=()=>{
        claims.splice(+b.dataset.removeClaim,1);remember();draw();q('#claimText').focus();
      });
    }
    draw();
    function addClaim() {
      remember();
      const {text,kind,role,metricName:name,metricDefinition:definition,metricValue:value,metricUnit:unit} = composing;
      if (!text || !checked.size) {ctx.message('Write the claim and select its sources.');return false;}
      const claim = {text,kind,role,citationIds:[...checked]};
      if (name || definition || unit || value) {
        if (!name || !definition || !unit || !Number.isFinite(Number(value))) {
          ctx.message('Give the measurement a name, definition and unit. Any value must be finite.');return false;
        }
        claim.metric = {name,definition,unit};
        if (value) claim.metric.value = Number(value);
      }
      claims.push(claim);
      for (const id of ['#claimText','#metricName','#metricDefinition','#metricValue','#metricUnit']) q(id).value='';
      remember();draw();ctx.message('');
      return true;
    }
    q('#addClaim').onclick = () => {
      if(addClaim())q('#claimText').focus();
    };
    q('#rnDiscard').onclick = () => {
      pending.delete(key);
      if (prior) openNote(key); else route();
    };
    form.onsubmit = async event => {
      event.preventDefault();
      if (form.inert || stale) return;
      remember();
      if (composing.text || composing.metricName || composing.metricValue || composing.metricUnit || composing.metricDefinition) {
        if (!addClaim()) return;
      }
      const data = {entry:{...Object.fromEntries(new FormData(form)),claims,citations:[...citations.values()]}};
      if (prior) Object.assign(data,{noteId:key,predecessor:draft.head});
      form.inert = true;
      try {
        const saved = await post('save',data);
        pending.delete(key);
        for (const id of citations.keys()) pins.delete(id);
        if (ctx.active()) openNote(saved.entry.noteId);
      } catch (e) {
        ctx.message(e.message);
        form.inert=false;
      }
    };
  }

  async function show(restoreFocus) {
    const [,page,id] = location.hash.split('/');
    const titles = {note:'Research note',new:'Write a note',append:'Append an entry',plan:'Plan investigation',
      detail:'Investigation',job:'Investigation'};
    const heading = document.querySelector('#toolbar');
    heading.innerHTML = `<div class="wb-head"><div><h1>${esc(titles[page] || 'Notebook')}</h1>
      <p>${page?'Local workspace · Source runs remain read only':'Keep evidence, review study proposals and follow local investigations.'}</p></div>
      <div class="wb-tools">${page?'<button id="rnHome">← Notebook</button>':''}
      ${['append','plan'].includes(page)?'<button id="rnParent">Return to note</button>':''}
      ${!page||['note','detail','job'].includes(page)?'<button id="rnRefresh">Refresh</button>':''}</div></div>`;
    if (page) heading.querySelector('#rnHome').onclick = () => route();
    const parent = heading.querySelector('#rnParent'), refresh = heading.querySelector('#rnRefresh');
    if (parent) parent.onclick = () => openNote(id);
    if (refresh) refresh.onclick = () => show('rnRefresh');
    if (restoreFocus==='rnRefresh') refresh?.focus({preventScroll:true});
    const view = document.querySelector('#view');
    view.innerHTML = '<div role="alert" class="rn-warn" hidden></div><div class="rn" id="rnRoot"><p role="status">Reading workspace…</p></div>';
    const root = view.querySelector('#rnRoot'), warning=root.previousElementSibling;
    const active = () => root.isConnected;
    const message = text => {
      if (!active()) return;
      warning.hidden = !text;
      warning.textContent = text;
      if (text) warning.scrollIntoView({block:'nearest'});
    };
    const ctx = {root,post,active,message,evidence,openNote,openDetail};
    try {
      if (page==='new') return editor(ctx);
      if (page==='detail') {
        const detail = await post('detail',{id});
        if (active()) await ResearchReview.detail(ctx,detail);
        return;
      }
      const records = await post('list',{});
      if (!active()) return;
      if (page==='job') {
        const match = records.investigations.find(row => row.jobId === id);
        if (!match) throw Error('No linked investigation found. Check the workspace and job ID.');
        const detail = await post('detail',{id:match.id});
        if (active()) await ResearchReview.detail(ctx,detail);
        return;
      }
      if (!['note','append','plan'].includes(page)) return library(root,records);
      const note = await post('read',{noteId:id});
      if (!active()) return;
      if (page==='note') thread(ctx,note,records);
      if (page==='append') editor(ctx,note);
      if (page==='plan') await ResearchReview.preview(ctx,note,records.drafts,records.investigations);
    } catch (e) {
      if (active()) {
        root.innerHTML='<section class="box"><h2>Notebook unavailable</h2><p>Check the workspace connection and try reading this page again.</p><button id="rnRetry">Retry</button></section>';
        root.querySelector('#rnRetry').onclick=()=>show();
        message(e.message);
      }
    }
  }

  return {show, mount, cite, citeName, forJob:jobId => route('job/'+jobId)};
})();
