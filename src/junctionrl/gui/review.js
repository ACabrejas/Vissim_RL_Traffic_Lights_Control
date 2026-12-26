'use strict';
// The server validates and pins a plan. Views never derive execution instructions from proposal text.
window.ResearchReview = (() => {
  const heading = metric => metric === 'response' ? 'Signal response · training' : 'Vehicle time loss · held-out';
  const json = value => esc(JSON.stringify(value, null, 2));
  const raw = (label, value) => `<details><summary>${esc(label)}</summary><pre tabindex="0">${json(value)}</pre></details>`;
  const line = (label, value) => `<div><dt>${esc(label)}</dt><dd>${esc(value)}</dd></div>`;
  const chip = (key, value) => `<div><small>${esc(key)}</small><b>${esc(value)}</b></div>`;
  const button = (id, label, primary = false) =>
    `<button type="button" id="research${id}"${primary ? ' class="primary"' : ''}>${esc(label)}</button>`;
  const reviewer = name => `<label>Reviewer<input id="researchReviewer" value="${esc(name)}" required autocomplete="off"></label>`;

  function view(ctx, html) {
    const section = document.createElement('section');
    section.className = 'rr';
    section.innerHTML = html;
    ctx.root.replaceChildren(section);
    const q = selector => section.querySelector(selector);
    const active = () => section.isConnected && ctx.active();
    let pending = false;
    async function work(task) {
      if (pending || !active()) return;
      ctx.message('');
      const previous=document.activeElement;
      let next;
      pending = section.inert = true;
      section.setAttribute('aria-busy','true');
      try {
        next=await task();
      } catch (error) {
        if (active()) ctx.message(error.message);
      } finally {
        pending = section.inert = false;
        section.removeAttribute('aria-busy');
        if(active()&&(document.activeElement===document.body||section.contains(document.activeElement))){
          const target=next||previous;
          if(section.contains(target))target.focus({preventScroll:true});
        }
      }
    }
    function bind(action, handler) {
      const control = q('#research' + action);
      if (control) control.onclick = () => { if (!pending && active()) handler(); };
    }
    async function submit(action, data) {
      await work(async () => {
        const result = await ctx.post(action, data);
        if (active()) ctx.openDetail(result.id);
      });
    }
    return {q, bind, active, work, submit};
  }

  function evidence(rows, ids) {
    if (!rows.length) return '<p>No recording citations in this entry.</p>';
    return `<div class="rr-links">${rows.map(c => `<button type="button" data-review-cite="${esc(c.citationId)}">
      ${ids?.includes(c.citationId) ? 'Cited · ' : ''}${esc(Research.citeName(c))}
      · Learner ${esc(c.learnerSeed)} · Training episode ${esc(c.episode)} ↗</button>`).join('')}</div>`;
  }

  function linkEvidence(ctx, ui, noteId) {
    for (const control of ui.q('.rr-links')?.querySelectorAll('[data-review-cite]') || []) {
      control.onclick = () => ui.work(async () => {
        const id = control.dataset.reviewCite;
        const note = await ctx.post('read', {noteId});
        if (!ui.active()) return;
        const citation = note.entries.flatMap(e => e.citations).find(c => c.citationId === id);
        const index = note.locations?.[id];
        if (!citation || note.checks[id] !== 'verified' || !Number.isSafeInteger(index) || index < 0)
          throw Error('Evidence ' + (note.checks[id] || 'unavailable') + '. Return to the note for the affected citation and how to restore it.');
        ctx.evidence(index, citation);
      });
    }
  }

  function scope(plan) {
    const {definition:{variants,definitionId}, request, workload:w} = plan;
    const base = request.base.config;
    const intervals = variants.map(v => (v.config.environment.decision_s ?? 3) + ' s').join(' vs ');
    const seedRows = [['Learner','training','policy_seeds'],['Training','training'],
      ['Validation','validation'],['Held-out','evaluation']].map(([label,phase,key='traffic_seeds']) => {
      const list = c => c[phase][key].join(', ');
      const saved = list(base), values = variants.map(v => list(v.config));
      return line(label, values.every(v => v === saved) ? saved : saved + ' → ' + values.join(' / '));
    }).join('');
    return `<article class="box">
      <div class="rr-row"><h2>${esc(intervals)} · ${esc(base.algorithm.name.toUpperCase())}</h2><span class="tag">Validated plan</span></div>
      <p>Draft ${esc(plan.draftId)} · Revision ${esc(request.base.revision)} · ${esc(base.environment.scenario.replaceAll('_',' '))} · ${esc(heading(plan.metric))}</p>
      <p>${plan.alternative == null ? 'Use the saved study without changes.' :
        'Only add a ' + esc(plan.alternative) + ' s decision interval. Keep every other setting fixed.'}</p>
      <div class="rr-stats">${chip('Variants',w.variants)}${chip('Learner runs',w.learners)}
        ${chip('Training episodes',w.episodes)}${chip('Simulated training (s)',Planner.num(w.seconds))}</div>
      <p>Local CPU · ${esc(w.workers)} worker${w.workers===1?'':'s'} · ${esc(Planner.num(w.recordingBytes))} recording bytes. Validation, held-out evaluation and reporting add work.</p>
      <h3>Ordered seeds · all variants</h3><dl class="rr-facts">${seedRows}</dl>
      <details><summary>Definition and provenance</summary>
        <dl class="rr-facts">${line('Draft',plan.draftId)}${line('Definition',definitionId)}
        ${line('Note',plan.noteId)}${line('Entry',plan.entryId)}${line('Plan',plan.planId)}</dl>
        <pre tabindex="0">${json(plan.definition)}</pre></details></article>`;
  }

  function disclosure(request) {
    return `<article class="box"><h2>Offline comparison helper</h2>
      <p>Fixed rules use your saved study, interval, measurement and cited observations. Your question records the purpose. No AI model reads it here.</p>
      ${raw('Inspect the exact request', request)}
      <p>After a run, the helper summarises verified measurements and coverage with citations. You decide what to investigate next.</p>
      </article>`;
  }

  function preview(ctx, note, drafts, investigations = []) {
    const entry = note.entries.at(-1);
    if (!drafts.length) {
      const ui=view(ctx, '<article class="box"><h2>Save a baseline first</h2><p>Open Studies and save a draft, then return to this note to preview it.</p>'+
        (typeof Workbench.studies==='function'?button('Studies','Open Studies'):'')+'</article>');
      ui.bind('Studies',()=>Workbench.studies());
      return;
    }
    // Keep the identifying part visible even when a native select clips a long name.
    function distinctPrefix(key) {
      const values = [...new Set(drafts.map(({draft}) => draft[key]).filter(Boolean))];
      let width = 8;
      while (new Set(values.map(v => v.slice(0,width))).size < values.length) width++;
      return id => id ? id.slice(0,width) : 'unavailable';
    }
    const draftRef = distinctPrefix('id'), sourceRef = distinctPrefix('source');
    const labels = new Map();
    for (const {draft:d} of drafts) labels.set(d.name,(labels.get(d.name)||0)+1);
    function option(d) {
      const title = d.name+' · Rev '+d.revision+' · '+(d.config.environment.decision_s ?? 3)+' s';
      const ref = 'Draft '+draftRef(d.id)+' · Source '+sourceRef(d.source);
      const label = labels.get(d.name)>1 ? ref+' · '+title : title+' · '+ref;
      return `<option value="${esc(d.id)}">${esc(label)}</option>`;
    }
    const ui = view(ctx, `<div class="rr-grid"><article class="box">
      <h2>Study and measurement</h2>
      <p class="rr-callout">Preview the settings and workload first. Then choose whether to save a proposal for review or confirm a local run.</p><form id="researchSetup">
      <label>Saved revision<select id="researchDraft" aria-describedby="researchSelection">${drafts.map(({draft})=>option(draft)).join('')}</select></label>
      <p id="researchSelection" role="status"></p>
      <details><summary>Full draft and source IDs</summary><dl class="rr-facts" id="researchIDs"></dl></details>
      <label>Alternative interval in seconds<input type="number" min="1" step="1" id="researchAlternative" aria-describedby="researchLimit" placeholder="Keep saved settings"></label>
      <small id="researchLimit"></small>
      <label>Measurement<select id="researchMetric" aria-describedby="researchDefinition"><option value="response">Signal response · training</option>
        <option value="timeLoss">Vehicle time loss · held-out</option></select></label>
      <small id="researchDefinition"></small>${reviewer('')}
      <button class="primary" id="researchPreview" type="submit">Preview plan</button></form>
      <p>Preview checks the saved study locally. No job starts.</p></article>
      <article class="box"><h2>${esc(entry.question)}</h2><h3>Hypothesis</h3><p>${esc(entry.hypothesis)}</p>
      <h3>Intended test</h3><p>${esc(entry.intendedTest)}</p><h3>Uncertainty</h3><p>${esc(entry.uncertainty)}</p>
      <h3>Evidence in this entry</h3>${evidence(entry.citations)}</article></div><div id="researchPlan"></div>`);
    const {q, bind, active} = ui;
    linkEvidence(ctx, ui, note.noteId);
    const form = q('#researchSetup'), draft = q('#researchDraft'), alternative = q('#researchAlternative');
    const output = q('#researchPlan'), metric = q('#researchMetric');
    const selected = () => drafts[draft.selectedIndex];
    const baseline = drafts.find(row => row.draft.id === entry.study?.draftId) ||
      drafts.find(row => row.draft.comparison?.values?.length === 0);
    if (baseline) draft.value = baseline.draft.id;
    function options() {
      const d = selected().draft;
      q('#researchSelection').textContent = d.name+' · Rev '+d.revision+' · Draft '+draftRef(d.id)+' · Source '+sourceRef(d.source);
      q('#researchIDs').innerHTML = line('Draft',d.id)+line('Source',d.source || 'Unavailable');
      alternative.value = '';
      alternative.disabled = !!selected().draft.comparison?.values?.length;
      q('#researchLimit').textContent = alternative.disabled ? 'This revision already contains a comparison. Use its saved settings, or select a single baseline to add an interval.' :
        'Leave blank to use the saved study, or enter one new interval.';
    }
    function explain() {
      q('#researchDefinition').textContent = metric.value === 'response' ?
        'Measure the wait from the first request to matching green. Repeats keep the original start time. At each boundary, check for green before counting a superseded request. Count unserved requests separately. Record every training episode in research mode.' :
        'Compare time loss in vehicle-seconds on matched held-out traffic. First average the draws for each learner, then weight learners equally.';
    }
    draft.onchange = options;
    metric.onchange = explain;
    options(); explain();
    form.oninput = form.onchange = () => output.replaceChildren();
    form.onsubmit = event => {
      event.preventDefault();
      const reviewer = q('#researchReviewer').value.trim();
      if (!reviewer) return ctx.message('Enter the reviewer name.');
      const data = {noteId:note.noteId, entryId:entry.entryId, draftId:draft.value, token:selected().token,
        alternative:alternative.value ? alternative.valueAsNumber : null, metric:metric.value, reviewer, target:'local'};
      ui.work(async () => {
        output.replaceChildren();
        const plan = await ctx.post('preview', data);
        if (!active()) return;
        const {planId} = plan;
        const used = investigations.find(item => item.id === planId);
        output.innerHTML = `<div class="rr-grid">${scope(plan)}<div class="rr-stack">
          ${disclosure(plan.request)}<article class="box rr-choice"></article></div></div>`;
        output.scrollIntoView({block:'start'});
        if (used) {
          q('.rr-choice').innerHTML = `<h2 tabindex="-1">Already reviewed</h2>
            <p>This exact plan has an investigation. Reopen it to check its status. To run an accepted comparison, select the saved child draft.</p>
            ${button('Existing','Open investigation',true)}`;
          bind('Existing', () => ctx.openDetail(planId));
          return q('.rr-choice h2');
        }
        instruction();
        function instruction() {
          q('.rr-choice').innerHTML = `<h2 tabindex="-1">Choose one instruction</h2>
            <p>Propose only asks for a draft to review. Run and report authorizes one fixed local job.</p>
            <div class="rr-actions">${button('Propose','Propose only',true)}${button('Run','Run and report…')}</div>`;
          bind('Propose', () => ui.submit('propose', {planId}));
          q('.rr-choice').onkeydown=null;
          bind('Run', () => {
            const choice=q('.rr-choice');
            choice.innerHTML = `<h2>Authorize this local study once?</h2>
              <p>${esc(plan.reviewer)} · Draft ${esc(plan.draftId)} · Revision ${esc(plan.request.base.revision)} · ${esc(heading(plan.metric))} · Local CPU</p>
              <p>The local worker will train ${esc(plan.workload.episodes)} episodes across ${plan.workload.variants === 1 ? "one variant" : "both variants"}, evaluate, report and stop. Closing the browser leaves the worker running.</p>
              <div class="rr-actions">${button('Back','Back')}${button('ConfirmRun','Confirm run and report',true)}</div>`;
            const back=()=>{instruction();q('#researchRun').focus()};
            bind('Back', back);
            bind('ConfirmRun', () => ui.submit('run', {planId, confirm:true}));
            choice.onkeydown=e=>{if(e.key==='Escape'){e.preventDefault();back()}};
            q('#researchBack').focus();
          });
        }
        return q('.rr-choice h2');
      });
    };
  }

  function proposalCard(detail) {
    const {proposal:p, plan, status, childId, history} = detail;
    const deciding = detail.mode === 'propose' && status === 'proposed';
    return `<article class="box">
      <div class="rr-row"><h2>${history.some(h=>h.decision==='correct')?'Revised proposal':'Comparison proposal'}</h2><span class="tag">${esc(status)}</span></div>
      ${history.at(-1)?.decision==='correct'?`<div class="rr-correction">
        <strong>Latest correction · ${esc(history.at(-1).reviewer)}</strong>
        <p>${esc(history.at(-1).reason)}</p>
        <p>Check the revised explanation below. The study settings are unchanged.</p>
      </div>`:''}
      ${p ? `<p>Author · ${esc(p.author)}</p><p>${esc(p.rationale)}</p>
      <h3>Expected outcome</h3><p>${esc(p.expectedOutcome)}</p>
      <h3>Uncertainty</h3><p>${esc(p.uncertainty)}</p>
      ${raw('Comparison before and after', {saved:plan.request.base.comparison, proposed:p.comparison})}` : ''}
      <h3>Source decisions</h3>${evidence(plan.request.evidence, p?.citationIds)}
      ${history.length ? `<details><summary>Review history (${history.length})</summary>
        ${history.map(h => `<h3>${esc(({correct:'Correction requested', accept:'Accepted', reject:'Rejected'})[h.decision])} · ${esc(h.reviewer)}</h3>
          <p>${esc(h.reason || 'No comment.')}</p>
          <details><summary>Proposal at review</summary>
            <p>${esc(h.proposal.author)} · ${esc(h.proposal.rationale)}</p>
            <p>${esc(h.proposal.expectedOutcome)}</p><p>${esc(h.proposal.uncertainty)}</p>
            ${raw('Comparison and citations', {comparison:h.proposal.comparison,citationIds:h.proposal.citationIds})}
          </details>`).join('')}</details>` : ''}
      ${deciding ? `<div class="rr-review"><h3>Review proposal · Version ${history.length+1}</h3>${reviewer(plan.reviewer)}
        <p class="rr-callout">Accept to save a separate draft. A correction adds a standard coverage explanation. Reject to close this proposal. None of these choices starts a job.</p>
        <label>Reason or correction<textarea id="researchReason" rows="3" placeholder="Required for correction or rejection"></textarea></label>
        <small>Give a reason for a correction or rejection. Review history keeps your name and comment.</small>
        <div class="rr-actions">${button('Accept','Accept as new draft',true)}${button('Correct','Request correction')}${button('Reject','Reject')}</div></div>` :
        `<p>Reviewer · ${esc(plan.reviewer)}</p>`}
      ${childId ? `<p>Child draft · ${esc(childId)}</p>${button('Child','Review child draft →')}` : ''}
      ${status === 'accepted' ? '<p>Draft saved. No job started. For a separate run, preview this child from the note with its saved settings.</p>' : ''}
      </article>`;
  }

  function reportCard(report,plan) {
    const {summary:s, commentary:c, commentaryError} = report;
    const {coverage:v, findings:f} = s;
    const supplied = f.differences || [];
    const arms = plan.definition.variants;
    const matchedLearners = arms.length===2 && Array.isArray(f.learners) && arms.every(({config})=>{
      const seeds=config.training.policy_seeds;
      return seeds.length===f.learners.length && seeds.every((seed,i)=>seed===f.learners[i]);
    });
    const comparable = matchedLearners && s.metric===plan.metric && v.complete && v.verified===v.expected &&
      v.matched===v.expected && supplied.length===f.learners.length &&
      supplied.every(Number.isFinite) && Number.isFinite(f.meanDifference);
    const withheld = supplied.length>0 && !comparable;
    const differences = comparable ? supplied : [];
    const showMeans=differences.length && f.learnerMeans?.length===2 &&
      f.learnerMeans.every(row=>row.length===differences.length && row.every(Number.isFinite));
    const maximum = Math.max(...differences.map(Math.abs)) || 1;
    return `<article class="box">
      <div class="rr-row"><h2>Measured results</h2><span class="tag">${f.inconclusive||withheld ? 'Inconclusive' : 'Descriptive'}</span></div>
      <p>${esc(heading(s.metric))} · ${esc(s.unit)}</p><p>${esc(s.definition)}</p>
      <p>Reference · ${esc(s.reference)}</p>
      <div class="rr-stats">${chip('Expected',v.expected)}${chip('Verified',v.verified)}${chip('Matched',v.matched)}
        ${chip('Coverage',v.complete ? 'Complete' : 'Incomplete')}</div>
      ${(v.variants || []).map(row => `<p>Variant ${esc(row.variant)} · ${esc(row.verified)} verified${row.served != null ?
        ' · '+esc(row.served)+' served · '+esc(row.superseded)+' superseded · '+esc(row.unserved)+' unserved' : ''}</p>`).join('')}
      ${withheld?'<p class="rr-coverage-warning">Learner differences are incomplete or unmatched. Open Measurements and coverage and check the metric and learner seeds against the reviewed plan.</p>':
        `<p class="${f.inconclusive?'rr-coverage-warning':'rr-callout'}"><strong>${esc(f.description)}</strong></p>`}
      ${differences.length ? `<h3>Alternative minus baseline · ${esc(s.unit)}</h3>
        <p>Each learner has equal weight. Negative values mean a lower ${s.metric==='response'?'wait for green':'time loss'} with the alternative.</p>
        <dl class="rr-facts">${differences.map((d,i)=>`<div><dt>Seed ${esc(f.learners[i])}${showMeans?`<small>Baseline ${esc(Planner.num(f.learnerMeans[0][i]))} · Alternative ${esc(Planner.num(f.learnerMeans[1][i]))}</small>`:''}</dt>
          <dd class="rr-difference"><span aria-hidden="true"><i style="left:${50+Math.min(d,0)/maximum*50}%;width:${Math.abs(d)/maximum*50}%"></i></span>
          ${esc(Planner.num(d))}</dd></div>`).join('')}
        ${line('Mean difference',Planner.num(f.meanDifference))}</dl>` : ''}
      ${s.limitations.map(text=>'<p>'+esc(text)+'</p>').join('')}
      ${!v.complete?'<p class="rr-coverage-warning">The report has incomplete coverage. Open Measurements and coverage to see what was verified, then check the linked local job for missing variants or incomplete evaluation.</p>':''}
      ${raw('Measurements and coverage', {findings:f, coverage:v})}
      ${raw('Source files and hashes ('+s.citations.length+')', s.citations)}
      ${raw('Job and attempts', {context:report.context, job:report.jobId, attempt:report.attemptId, attempts:report.attempts})}
      </article>
      <article class="box"><h2>Rule-based commentary</h2>
      ${withheld ? '<p>Commentary withheld until the comparison matches the reviewed plan.</p>' :
        c ? `<p>${esc(c.author)}</p><p>${esc(c.text)}</p>${raw('Cited evidence IDs',c.citationIds)}` :
        '<p>Measurements are available without commentary.</p>'}
      ${commentaryError&&!withheld ? `<p role="alert">${esc(commentaryError)}</p>
        <p>Retry uses the saved measurements. Training will not restart.</p>
        ${button('Commentary','Retry commentary')}` : ''}</article>`;
  }

  function follow(ctx, ui, item) {
    const status = ui.q('#researchStatus');
    async function poll() {
      if (!ui.active()) return;
      try {
        const res = await fetch('/jobs/'+encodeURIComponent(item.jobId), {cache:'no-store'});
        if (!res.ok) throw Error();
        const job = await res.json();
        if (!ui.active()) return;
        if (job.id !== item.jobId) throw Error();
        status.textContent = [job.state, 'Attempt '+job.attempt, 'Variant '+job.variant+' / '+job.total,
          job.stage, job.progress, job.message].filter(Boolean).join(' · ');
        if (['queued','running','cancelling'].includes(job.state)) {
          setTimeout(poll, 2400);
        } else if (!item.report || (job.attemptId && job.attemptId !== item.report.attemptId)) {
          const current = await ctx.post('detail',{id:item.id});
          if (!ui.active()) return;
          if (current.report && current.report.attemptId !== item.report?.attemptId) {
            detail(ctx,current);
          } else if (!current.report) {
            status.textContent += ' · '+(job.results?.length ?? 0)+' completed variants. Open the job in Execution for progress and available evidence.';
          }
        }
      } catch {
        if (ui.active()) status.textContent = 'Job status unavailable. Open this job in Execution to check its saved attempt.';
      }
    }
    poll();
  }

  function detail(ctx, item) {
    const {plan, id, jobId, report} = item;
    // A correction replaces the proposal under the same investigation ID.
    const revision = item.history.length;
    const ui = view(ctx, `<article class="box">
      <div class="rr-row"><h2>${esc(plan.question)}</h2>
        <div class="rr-actions">${button('Note','Open note')}</div></div>
      ${item.mode==='propose'&&item.status==='proposed'?'<button id="researchJump">Jump to review</button>':''}
      ${item.error ? '<p role="alert">'+esc(item.error)+'</p>' : ''}
      ${jobId ? `<div class="rr-row"><div><h3>Local job · ${esc(jobId)}</h3>
        <p role="status" id="researchStatus">Reading local job…</p></div>
        ${button('Jobs','Open job in Execution →',true)}</div><p>Execution shows progress, logs and available recovery actions.</p>` : ''}
      </article>
      ${report ? '<div class="rr-grid">'+reportCard(report,plan)+'</div>' : ''}
      <div class="rr-grid">${proposalCard(item)}<div class="rr-stack">${scope(plan)}${disclosure(plan.request)}</div></div>`);
    const {q,bind} = ui;
    bind('Jump',()=>q('#researchReviewer').focus());
    bind('Note', () => ctx.openNote(plan.noteId));
    bind('Jobs', () => Workbench.jobs(jobId));
    bind('Child', () => Workbench.reviewDraft(item.childId,ctx.message));
    bind('Commentary', () => ui.submit('commentary', {id}));
    for (const decision of ['accept','reject','correct']) {
      bind(decision[0].toUpperCase()+decision.slice(1), () => {
        const reviewer = q('#researchReviewer').value.trim();
        const reason = q('#researchReason').value.trim();
        if (!reviewer){q('#researchReviewer').focus();return ctx.message('Enter the reviewer name.');}
        if (!reason && decision !== 'accept'){q('#researchReason').focus();return ctx.message('Enter a reason for this decision.');}
        ui.submit('decide', {id,decision,revision,reviewer,reason});
      });
    }
    linkEvidence(ctx,ui,plan.noteId);
    if (jobId) follow(ctx,ui,item);
  }

  return {preview, detail};
})();
