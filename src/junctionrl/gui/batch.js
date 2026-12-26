'use strict';
// Receipts are workspace records. Only a deliberate action may contact a provider.
window.Batch = (() => {
  async function readMode() {
    try {
      const response = await fetch('/batch-capabilities', {cache:'no-store', redirect:'error'});
      if (!response.ok) return null;
      const flags = await response.json();
      if (flags?.enabled !== true || typeof flags.live !== 'boolean' ||
          typeof flags.simulated !== 'boolean' || (flags.live && flags.simulated)) return null;
      if (flags.live) {
        if (typeof flags.session !== 'string' || !/^[A-Za-z0-9_-]{43}$/.test(flags.session)) return null;
      } else if ('session' in flags) return null;
      return {live:flags.live, simulated:flags.simulated, session:flags.session};
    } catch {
      return null;
    }
  }
  const capabilities = readMode();
  let modeChanged = false;

  async function historyButton(host) {
    const mode = await capabilities;
    if (!mode || !host?.isConnected || host.querySelector('#batchHistory')) return;
    const button = document.createElement('button');
    button.id = 'batchHistory';
    button.textContent = 'Batch history';
    button.onclick = () => show(mode);
    host.append(button);
  }

  async function reviewButton(anchor, definition, valid) {
    const mode = await capabilities;
    if (!mode || !anchor?.isConnected || !valid()) return;
    const button = document.createElement('button');
    button.id = 'batchReview';
    button.textContent = 'Review Batch…';
    button.onclick = () => { if (valid()) show(mode, definition, valid); };
    anchor.before(button);
  }

  const field = (name, value) => `<div><dt>${esc(name)}</dt><dd>${esc(value ?? 'Unavailable')}</dd></div>`;
  const slot = number => 'Variant '+number+' in execution · '+(number===1?'Baseline':'Variant '+(number-1))+' in Designer';
  const status = state => state.replaceAll('_',' ').toLowerCase();
  const budgetKnown = b => ['EUR','GBP','USD'].includes(b?.currency) && typeof b.enabled === 'boolean'
    && (b.enabled || b.committed !== null || b.remaining !== null);
  const knownRevision = b => Number.isSafeInteger(b?.revision) && b.revision >= 0;
  const money = value => typeof value === 'string' && /^[0-9]{1,12}(?:\.[0-9]{1,6})?$/.test(value);
  const positive = value => money(value) && /[1-9]/.test(value);
  // Compare the six decimal places accepted by the ledger without binary rounding.
  function millionths(amount) {
    const [whole, fraction=''] = amount.split('.');
    return BigInt(whole + fraction.padEnd(6,'0'));
  }
  function canSubmit(b) {
    // The server binds the exact estimate, settings and commitments to this approval
    // and rechecks the allowance atomically before staging.
    return budgetKnown(b) && b.enabled && b.allowed === true && !b.reason &&
      positive(b.estimated) && positive(b.remaining) && positive(b.limit) && money(b.committed) &&
      millionths(b.estimated) <= millionths(b.remaining) &&
      millionths(b.committed) + millionths(b.remaining) === millionths(b.limit) &&
      knownRevision(b) && typeof b.assumptions === 'string' && b.assumptions.trim() &&
      typeof b.approval === 'string' && /^[a-f0-9]{64}$/.test(b.approval);
  }

  function spending(b, prepared) {
    if (!budgetKnown(b)) {
      return `<p class="batchRisk">Spending details unavailable. Submission blocked. ${esc(b?.reason || '')}</p>`;
    }
    const cost = amount => money(amount) ? b.currency + ' ' + amount : 'Unknown';
    const off = b.enabled !== true;
    const reason = prepared && !canSubmit(b) && !off ? b.reason || 'Review the spending settings and estimate.' : '';
    return `<section class="batchBudget">
      <h3>Cloud spending · ${off ? 'Off' : 'On'}</h3>
      <p>Saved settings revision · ${knownRevision(b) ? b.revision : 'Unknown'}</p>
      <dl class="batchGrid">${field('Gross estimate · this attempt',cost(b.estimated))}
        ${field('Committed · investigation',cost(b.committed))}
        ${field('Remaining of '+cost(b.limit),cost(b.remaining))}</dl>
      ${b.assumptions ? '<p><strong>Assumptions</strong> · '+esc(b.assumptions)+'</p>' : ''}
      ${off ? '<p class="batchRisk">New submissions and retries are off, including jobs paid with credits. Check Settings → Cloud. Existing jobs continue.</p>' : ''}
      ${reason ? '<p class="batchRisk">Submission blocked. '+esc(reason)+'</p>' : ''}
      <small>Estimates count before credits. Earlier attempts still count after cancellation or failure. Actual charges can exceed the limit.</small>
    </section>`;
  }
  function science(config) {
    const seeds = values => values?.join(', ');
    return `<dl class="batchGrid">
      ${field('Decision interval', (config.environment.decision_s ?? 3) + ' s')}
      ${field('Episodes per learner', config.training.episodes)}
      ${field('Learner seeds', seeds(config.training.policy_seeds))}
      ${field('Training traffic', seeds(config.training.traffic_seeds))}
      ${field('Validation traffic', seeds(config.validation.traffic_seeds))}
      ${field('Held-out traffic', seeds(config.evaluation.traffic_seeds))}</dl>`;
  }

  function show(mode, definition, valid) {
    if (document.getElementById('batchDialog')) return;
    const {live, simulated, session} = mode;
    const interactive = live || simulated;
    const dialog = document.createElement('dialog');
    dialog.id = 'batchDialog';
    dialog.dataset.mode = live ? 'live' : simulated ? 'simulated' : 'preview';
    dialog.className = 'job-modal';
    dialog.setAttribute('aria-labelledby','batchTitle');
    dialog.innerHTML = `<header>
      <div class="job-row"><small>GOOGLE CLOUD BATCH · EXPERIMENTAL · ${live ? 'LIVE' : simulated ? 'SIMULATION' : 'OFFLINE'}</small><button id="batchClose">Close</button></div>
      <h2 id="batchTitle" tabindex="-1">Batch history</h2>
      <p>${live ? 'Live mode. Submission can incur charges. Closing the Workbench does not stop a job.' :
        simulated ? 'Test mode uses a simulated transport. No cloud charges.' :
        'Offline preview only. Submission, status checks, cancellation and downloads are unavailable.'}</p>
      </header>
      <div class="job-body" role="region" aria-labelledby="batchTitle" tabindex="0"><div id="batchPage"></div></div>
      <footer><div role="alert" tabindex="-1" class="job-error"></div><div role="status"></div>
      <div class="job-row"><button id="batchReload">Reopen history</button>
      <div class="job-actions" id="batchActions"></div></div></footer>`;
    document.body.append(dialog);
    const q = selector => dialog.querySelector(selector);
    const page = q('#batchPage'), actions = q('#batchActions');
    const error = q('[role=alert]'), notice = q('[role=status]');
    let busy = false;
    const close = () => dialog.close();
    q('#batchClose').onclick = close;
    page.addEventListener('click', event => {
      if (!event.target.closest('#batchSettings') || busy || !dialog.open) return;
      close();
      Workbench.settings();
      const heading = document.querySelector('.cs-layout h2');
      if (heading) {
        heading.tabIndex = -1;
        heading.focus();
      }
    });
    window.addEventListener('popstate', close);
    dialog.onclose = () => {
      window.removeEventListener('popstate', close);
      dialog.remove();
    };
    dialog.showModal();

    function render(title, content) {
      q('#batchTitle').textContent = title;
      page.innerHTML = content;
      dialog.scrollTop = page.parentElement.scrollTop = 0;
      actions.replaceChildren();
      error.textContent = '';
      notice.textContent = '';
    }

    function button(id, name, click, primary = true) {
      const b = document.createElement('button');
      b.id = 'batch' + id;
      b.textContent = name;
      b.onclick = click;
      if (primary) b.className = 'primary';
      actions.append(b);
      return b;
    }

    async function post(action, data) {
      const current = await readMode();
      if (modeChanged || !current || current.live !== live ||
          current.simulated !== simulated || current.session !== session) {
        modeChanged = true;
        throw Error('Batch session changed or unavailable. Reload the Workbench.');
      }
      if (!dialog.open) throw Error('Dialog closed.');
      if (['prepare','submit','retry'].includes(action) && definition && !q('#batchCurrent') && !valid())
        throw Error('The study changed. Close Batch and review the draft again.');
      let response, body;
      try {
        const headers = {'Content-Type':'application/json'};
        if (live) headers['X-JunctionRL-Batch-Session'] = session;
        response = await fetch('/batch/' + action, {
          method:'POST', redirect:'error', headers,
          body:JSON.stringify(data)
        });
        body = await response.json();
      } catch {
        throw Error('Connection lost. The outcome is unknown.');
      }
      if (response.status === 409) modeChanged = true;
      if (!response.ok || body.error) throw Error(body.error || 'Batch request unavailable.');
      if (body.live !== live || ('simulated' in body && body.simulated !== simulated)) {
        modeChanged = true;
        throw Error('Batch mode changed. Check the attempt after reloading the Workbench.');
      }
      return body;
    }

    async function run(message, task) {
      if (busy || !dialog.open) return;
      busy = true;
      error.textContent = '';
      notice.textContent = message;
      page.inert = actions.inert = q('#batchReload').disabled = true;
      try {
        await task();
      } catch (e) {
        if (!dialog.open) return;
        notice.textContent = '';
        const help = q('#batchForm') ? ' Check the selected variant and deployment identifiers before preparing again.' :
          ' Reopen history to check the saved state before trying again.';
        error.textContent = modeChanged ? e.message : e.message + help;
        actions.replaceChildren();
        if (modeChanged) {
          q('#batchReload').hidden = true;
          page.replaceChildren();
        } else if (q('#batchForm')) prepareButton();
      } finally {
        busy = false;
        page.inert = actions.inert = q('#batchReload').disabled = false;
        if (dialog.open) {
          if (error.textContent) error.focus();
          else if (!dialog.contains(document.activeElement)) q('#batchTitle').focus();
        }
      }
    }

    function prepareButton() {
      button('Prepare', 'Prepare review', () => q('#batchForm').requestSubmit());
    }

    function setup() {
      const input = (key, label, example) => `<label>${label}<input name="${key}" required
        placeholder="${example}" spellcheck="false"></label>`;
      render('Review one variant', `<form id="batchForm" autocomplete="off">
        <p class="batchPlan">Definition <code>${esc(definition.definitionId)}</code></p>
        <label>Study variant<select name="variant"></select></label>
        <section id="batchScience"></section>
        <h3>Deployment target</h3><p>Use the project that will pay for the job. Enter a bucket name without gs:// and the full image address ending in @sha256: followed by its digest. Never enter passwords, tokens or keys.</p>
        <div class="batchInputs">
        ${input('project','Project ID','example-study')}
        ${input('region','Region','us-central1')}
        ${input('bucket','Bucket name','example-results')}
        ${input('service_account','Service account email','worker@example-study.iam.gserviceaccount.com')}
        ${input('image','Container image pinned by digest','…pkg.dev/project/repository/image@sha256:…')}
        </div></form><p>One CPU worker. Preparation saves a review in this workspace without uploading anything. Check resources and estimated spending there before deciding whether to proceed.</p>`);
      const form = q('#batchForm'), select = form.elements.variant;
      definition.variants.forEach((v,i) => select.add(new Option(v.label || 'Variant ' + (i+1), String(i+1))));
      select.onchange = () => {
        const config = definition.variants[select.selectedIndex].config;
        q('#batchScience').innerHTML = '<strong>'+esc(slot(select.selectedIndex+1))+' · '+
          esc(config.algorithm.name.toUpperCase())+' · '+esc(config.environment.scenario)+'</strong>'+science(config);
      };
      select.onchange();
      form.onsubmit = event => {
        event.preventDefault();
        run('Preparing review…', async () => {
          if (!valid()) throw Error('The study changed. Review the draft again.');
          const {variant, ...target} = Object.fromEntries(new FormData(form));
          const receipt = await post('prepare', {definition, variant:Number(variant), target});
          if (!valid() || receipt.review.definition_id !== definition.definitionId ||
              receipt.review.variant !== Number(variant)) throw Error('Study or variant mismatch.');
          const r = receipt.review;
          if (r.project !== target.project || r.region !== target.region || r.bucket !== target.bucket ||
              r.job?.allocationPolicy?.serviceAccount?.email !== target.service_account ||
              r.job?.taskGroups?.[0]?.taskSpec?.runnables?.[0]?.container?.imageUri !== target.image)
            throw Error('The saved destination differs from the selected deployment target.');
          if (dialog.open) detail(receipt);
        });
      };
      prepareButton();
    }

    function jobLabel({review:r,state}) {
      return r.project + ' · variant ' + r.variant + ' · ' + status(state) + ' · ' + r.job_id.slice(0,10);
    }

    function history() {
      run('Reading workspace…', async () => {
        const {jobs, unreadable} = await post('list', {});
        if (!dialog.open) return;
        const warning = unreadable ? '<p role="alert">Some saved reviews could not be read. Check the workspace before preparing another job.</p>' : '';
        if (!jobs.length) {
          render('Batch history', warning || '<p>No saved Batch jobs. Choose Review Batch in the study review to prepare one variant.</p>');
          return;
        }
        render('Batch history', warning + '<label>Saved job<select id="batchJobs"></select></label><section id="batchCurrent"></section>');
        const select = q('#batchJobs');
        jobs.forEach(job => select.add(new Option(jobLabel(job), job.review.job_id)));
        select.onchange = async () => {
          await run('Reading saved attempt…', () => load(select.value));
          if (dialog.open && !error.textContent) select.focus();
        };
        await load(select.value);
      });
    }

    async function load(jobId) {
      actions.replaceChildren();
      q('#batchCurrent').replaceChildren();
      const {attempts} = await post('history', {jobId});
      const receipt = await post('current', {jobId});
      if (receipt.review.job_id !== jobId) throw Error('Saved job mismatch.');
      if (dialog.open) detail(receipt, attempts);
    }
    q('#batchReload').onclick = history;

    function detail(receipt, attempts = []) {
      const {review:r, review_sha256:digest, state, budget} = receipt;
      const plan = JSON.parse(r.files['plan.json']);
      const config = plan.resolved;
      const limits = plan.resources;
      const guarded = Number.isSafeInteger(limits?.minimum_free_bytes) && limits.minimum_free_bytes >= 0;
      const canReconcile = state === 'PREPARED' && budget?.can_reconcile_locally === true;
      const measure = (value,unit) => typeof value === 'number' && Number.isFinite(value) && value >= 0
        ? value.toLocaleString() + ' ' + unit : 'Unknown';
      const spec = r.job.taskGroups[0].taskSpec, policy = r.job.allocationPolicy;
      const active = ['RUNNING','QUEUED','SCHEDULED'].includes(state);
      const pending = ['SUBMISSION_UNKNOWN','CANCEL_REQUESTED','CANCELLATION_IN_PROGRESS',
        'CANCEL_FAILED','CANCEL_UNCERTAIN'].includes(state);
      const generation=receipt.archive_generation;
      const knownGeneration=typeof generation==='string' && /^[1-9][0-9]{0,19}$/.test(generation);
      const verified = (generation==null || knownGeneration) && state === 'SUCCEEDED' && receipt.local_verified === true &&
        /^artifacts-[a-f0-9]{32}\.tar\.gz$/.test(receipt.archive) && /^[a-f0-9]{64}$/.test(receipt.archive_sha256);
      const retryable = ['FAILED','CANCELLED'].includes(state);
      const spendingBlocked = !budgetKnown(budget) || !budget.enabled ||
        (state === 'PREPARED' && !canSubmit(budget)) || (retryable && !positive(budget.remaining));
      const guidance = {
        PREPARED:canReconcile ? 'An interrupted reservation can be released locally. Reopen this receipt after reconciliation before seeking approval again.' :
          !interactive ? 'Review saved locally. Nothing has been uploaded.' :
          spendingBlocked || !guarded ? 'Submission blocked. Check the spending and storage details below.' :
          'Review the exact inputs before confirming. No upload has started.',
        STAGING:'An upload may still be active. Check the writer and staged objects before starting over.',
        SUBMISSION_UNKNOWN:'Submission outcome unknown. Refresh this attempt to reconcile it. Do not resubmit.',
        CANCEL_UNCERTAIN:'Cancellation outcome unknown. Refresh before acting again.',
        CANCEL_FAILED:'Cancellation failed. Refresh to check whether the job is still active.',
        CANCEL_REQUESTED:'Cancellation requested. Refresh to confirm the final state.',
        CANCELLATION_IN_PROGRESS:'Cancellation is pending. Refresh to confirm the final state.',
        FAILED:'Check the failed attempt before preparing a replacement.',
        CANCELLED:'Cancellation confirmed. A new attempt starts from the beginning.',
        SUCCEEDED:verified ? 'Verified locally. Import only evidence from a source you trust.' :
          'Scheduler finished. Retrieve the archive to verify the results locally.'
      };
      const resources = `<dl class="batchGrid">${field('Project',r.project)}${field('Region',r.region)}${field('Bucket',r.bucket)}
          ${field('Machine',policy.instances[0].policy.machineType)}
          ${field('Task resources',spec.computeResource.cpuMilli/1000+' CPU · '+spec.computeResource.memoryMib+' MiB')}
          ${field('Task limit',spec.maxRunDuration)}</dl>
        <dl class="batchFull">${field('Service account',policy.serviceAccount.email)}
          ${field('Image',spec.runnables[0].container.imageUri)}</dl>
        <details class="batchResources" open><summary>Runtime and storage review</summary>
          ${guarded ? `<dl class="batchGrid">
            ${field('Estimated elapsed time',measure(limits.estimated_wall_seconds,'s'))}
            ${field('Estimated output',measure(limits.estimated_output_bytes,'B'))}
            ${field('Minimum free space',measure(limits.minimum_free_bytes,'B'))}
            ${field('Job storage ceiling',measure(limits.max_job_storage_bytes,'B'))}</dl>
            ${(limits.warnings??[]).map(w => '<p>'+esc(w)+'</p>').join('')}` :
            '<p>This legacy receipt has no reviewed runtime storage guard. Use a newly prepared review for future work.</p>'}
        </details>`;
      const identity = `<div class="batchPlan">
        <strong>${esc(r.project)} · ${esc(r.region)}</strong>
        <span>${esc(slot(r.variant))}</span>
        <span>${esc(config.algorithm.name.toUpperCase())} · ${esc(config.environment.scenario)}</span>
        <span>Attempt <code>${esc(r.attempt)}</code></span></div>`;
      const content = `
        <div class="job-row"><h3>Saved deployment</h3>
          <b class="batchState" data-warning="${pending || state==='FAILED' || state==='STAGING'}">Saved status · ${esc(status(state))}</b></div>
        ${identity}
        ${state!=='PREPARED'?`<dl class="batchFull">${field('Last provider observation',receipt.provider_observed_at ?
          receipt.provider_state+' · '+receipt.provider_observed_at : 'None recorded')}</dl>`:''}
        <p class="batchNotice">${esc(!interactive && !verified && state !== 'PREPARED' ? 'Saved state only. Reopen history to see updates recorded in this workspace.' : guidance[state] || (active ?
          'Closing this window leaves the job running. Refresh to check progress.' : 'Actions unavailable for this state.'))}</p>
        ${interactive && state === 'SUCCEEDED' && !verified ? `<label>Archive basename from the attempt log
          <input id="batchArchive" aria-describedby="batchArchiveHelp" autocomplete="off" spellcheck="false" placeholder="artifacts-…tar.gz" value="${esc(receipt.archive || '')}"></label>
          <small id="batchArchiveHelp">Use artifacts- followed by 32 lowercase hexadecimal digits and .tar.gz. Omit the folder. Retrieving results may incur transfer charges even when cloud spending is off.</small>` : ''}
        ${verified ? '<code class="job-path">'+esc(receipt.archive)+'<br>Storage generation · '+(knownGeneration?esc(generation):'Unknown (not recorded)')+'<br>SHA-256 '+esc(receipt.archive_sha256)+'</code>' : ''}
        ${spending(budget,state === 'PREPARED')}
        ${retryable && budget?.enabled && !positive(budget.remaining) ? '<p class="batchRisk">Retry blocked. No verified allowance remains for this investigation.</p>' : ''}
        ${spendingBlocked && window.Workbench?.settings ? '<button id="batchSettings" type="button">Open cloud settings</button>' : ''}
        ${resources}
        ${science(config)}
        <dl class="batchFull">${field('Review SHA-256',digest)}</dl>
        <details><summary>Study and attempt history</summary>
          <dl class="batchFull">${field('Study',r.definition_id)}${field('Workspace job',r.job_id)}
          ${field('Predecessor',r.predecessor ?? 'First attempt')}${field('Receipt updated',receipt.updated)}</dl>
          ${attempts.map(a=>'<p>'+esc(a.review.attempt)+' · '+esc(status(a.state))+'</p>').join('')}</details>
        <details><summary>Reviewed YAML and deployment files</summary>
          ${Object.entries({...r.files,'job.json':JSON.stringify(r.job,null,2)}).map(([name,text]) =>
            '<h4>'+esc(name)+'</h4><pre tabindex="0">'+esc(text)+'</pre>').join('')}</details>`;
      if (q('#batchCurrent')) {
        const selected = q('#batchJobs').selectedOptions[0];
        selected.textContent = jobLabel(receipt);
        q('#batchCurrent').innerHTML = content;
        actions.replaceChildren();
        notice.textContent = '';
        dialog.scrollTop = page.parentElement.scrollTop = 0;
      } else render('Batch review', content);

      function execute(action, extra = {}) {
        run('Checking attempt…', async () => {
          if (['submit','reconcile','retry','retrieve','cancel','open'].includes(action)) {
            const latest = await post('current', {jobId:r.job_id});
            if (latest.state !== state || latest.review_sha256 !== digest ||
                JSON.stringify(latest.review) !== JSON.stringify(r))
              throw Error('The reviewed attempt has changed. No action sent.');
            if (action === 'open' && (latest.local_verified !== true || latest.archive !== receipt.archive ||
                latest.archive_sha256 !== receipt.archive_sha256 ||
                (latest.archive_generation??null) !== (receipt.archive_generation??null)))
              throw Error('The verified archive changed. Check the local files before importing.');
            if (action === 'submit' && (!canSubmit(latest.budget) || latest.budget.currency !== budget.currency ||
                latest.budget.approval !== budget.approval || latest.budget.revision !== budget.revision)) {
              // Remove stale consent and show only the newly checked allowance.
              const section = q('#batchCurrent') || page;
              section.innerHTML = `<h3>Spending review expired</h3>${identity}${spending(latest.budget,true)}`;
              dialog.scrollTop = page.parentElement.scrollTop = 0;
              const changed = knownRevision(latest.budget) && latest.budget.revision !== budget.revision;
              throw Error(changed ?
                'Saved settings changed from revision '+budget.revision+' to '+latest.budget.revision+'. No submission sent.' :
                'Spending settings, estimate or commitments changed. No submission sent.');
            }
            if (action === 'reconcile' && latest.budget?.can_reconcile_locally !== true)
              throw Error('The receipt no longer permits local reconciliation.');
            if (action === 'retry' && (latest.budget?.enabled !== true || !positive(latest.budget.remaining)))
              throw Error('A new review requires enabled spending and remaining verified allowance.');
          }
          const result = await post(action, {jobId:r.job_id, attemptId:r.attempt, ...extra});
          if (!dialog.open) return;
          if (action === 'open') {
            if (!Array.isArray(result.indices) || !result.indices.length ||
                result.indices.some(i => !Number.isSafeInteger(i) || i < 0))
              throw Error('No readable experiments were imported.');
            window.history.replaceState(null,'','/#library');
            location.reload();
            return;
          }
          if (result.review.job_id !== r.job_id || (action === 'retry' ?
              result.review.predecessor !== r.attempt || result.review.attempt === r.attempt :
              result.review.attempt !== r.attempt || result.review_sha256 !== digest))
            throw Error('Unexpected attempt returned.');
          const prior = attempts.filter(a => a.review.attempt !== r.attempt);
          if (result.review.attempt !== r.attempt) prior.push(receipt);
          detail(result, [...prior, result]);
        });
      }
      function back() {
        detail(receipt,attempts);
        q('#batchTitle').focus();
      }
      function editEstimate() {
        actions.replaceChildren();
        const section = q('#batchCurrent') || page;
        section.innerHTML = `<h3>Estimate gross cost · Variant ${esc(r.variant)}</h3>
          ${identity}
          <p>Save a local estimate for this attempt before credits. This never submits a job or grants approval.</p>
          <form id="batchQuote">
            <label>Gross cost (${esc(budget.currency)})
              <input id="batchAmount" inputmode="decimal" required autocomplete="off" placeholder="1.25"></label>
            <label>Pricing assumptions
              <textarea id="batchAssumptions" required maxlength="2000" rows="4"
                placeholder="Include rate source, runtime, storage, logs and data transfer."></textarea></label>
          </form>
          ${resources}
          <dl class="batchFull">${field('Attempt / Batch job ID',r.attempt)}</dl>`;
        dialog.scrollTop = page.parentElement.scrollTop = 0;
        const form = q('#batchQuote'), amount = q('#batchAmount'), assumptions = q('#batchAssumptions');
        amount.value = budget.estimated ?? '';
        assumptions.value = budget.assumptions ?? '';
        amount.oninput = () => amount.setCustomValidity(positive(amount.value) ? '' :
          'Enter a positive amount with up to 12 whole digits and 6 decimal places. Use a decimal point.');
        assumptions.oninput = () => assumptions.setCustomValidity(assumptions.value.trim() ? '' : 'Describe your estimate.');
        form.onsubmit = e => {
          e.preventDefault();
          amount.oninput();
          assumptions.oninput();
          if (form.reportValidity()) execute('quote',{review_sha256:digest, currency:budget.currency,
            amount:amount.value, assumptions:assumptions.value.trim()});
        };
        button('Back','Back', back,false);
        button('SaveEstimate','Save estimate', () => form.requestSubmit());
        amount.focus();
      }
      function confirmLive(action) {
        const submit = action === 'submit';
        const section = q('#batchCurrent') || page;
        actions.replaceChildren();
        section.innerHTML = `<h3>${submit ? 'Submit a live job' : 'Cancel a live job'} · Variant ${esc(r.variant)}</h3>
          ${identity}
          <p class="batchRisk">${submit ?
            'This uploads the reviewed files and requests paid compute. Check your budget for compute, storage, logs and data transfer. The task timeout does not cap charges.' :
            'Cancellation can discard unfinished work. Charges can continue until the job stops and retained storage may still cost money.'}</p>
          ${submit ? spending(budget,true) : ''}
          ${resources}
          <dl class="batchFull">${field('Review SHA-256',digest)}${field('Attempt / Batch job ID',r.attempt)}</dl>
          <label>Enter the exact attempt ID to ${submit ? 'submit' : 'cancel'}
            <input id="batchMatch" autocomplete="off" autocapitalize="none" spellcheck="false"></label>
          <label class="batchConsent"><input type="checkbox" id="batchCost" autocomplete="off">
            ${submit ? 'I have spending approval for this project, resource allocation and attempt.' :
              'I am authorized to cancel this attempt and understand the potential costs and loss of work.'}</label>`;
        dialog.scrollTop = page.parentElement.scrollTop = 0;
        const match = q('#batchMatch'), cost = q('#batchCost');
        section.querySelector('h3').tabIndex = -1;
        section.querySelector('h3').focus();
        const ready = () => match.value === r.attempt && cost.checked;
        button('Back','Back', back, false);
        const confirm = button('Confirm',submit ? 'Submit live job' : 'Confirm cancellation', () => {
          if (ready()) execute(action, submit ? {approved_sha256:budget.approval} : {});
        });
        confirm.disabled = true;
        const reason = document.createElement('small');
        reason.id = 'batchConsentHelp';
        reason.setAttribute('role','status');
        section.append(reason);
        match.setAttribute('aria-describedby',reason.id);
        match.oninput = cost.onchange = () => {
          confirm.disabled = !ready();
          reason.textContent = match.value !== r.attempt ?
            (match.value ? 'The ID must match exactly, including the jr- prefix.' : 'Enter the attempt ID shown above.') :
            cost.checked ? 'ID matched and approval recorded for this form.' : 'ID matched. Check the consent box to continue.';
        };
        match.oninput();
      }

      function confirmAction(action, text, label, extra) {
        actions.replaceChildren();
        notice.textContent = text + ' ' + r.attempt + ' · ' + r.project + ' · Variant ' + r.variant;
        button('Back','Back', back, false).focus();
        button('Confirm',label, () => execute(action,extra));
      }
      if (verified) {
        button('Open','Import evidence…', () => confirmAction('open',
          'Do you trust this source? Import recorded evidence without loading models and reopen Results. Save any draft first. Attempt',
          'Trust and import'));
      }
      if (state === 'PREPARED' && budgetKnown(budget)) {
        button('Estimate',budget.estimated ? 'Edit estimate…' : 'Add estimate…',editEstimate,!canSubmit(budget));
      }
      if (canReconcile) {
        button('Reconcile','Reconcile local reservation…', () => confirmAction('reconcile',
          'Release this reservation only if the journal still confirms staging never started. This action uses the local journal and needs fresh approval before any submission. Attempt',
          'Confirm local reconciliation'),false);
      }
      if (!interactive) return;
      if (live && (!/^jr-[a-f0-9]{32}$/.test(r.attempt) || !/^[a-f0-9]{64}$/.test(digest) ||
          !/^[a-f0-9]{32}$/.test(r.job_id) || !r.project || !r.region || !r.bucket ||
          !policy.instances[0].policy.machineType || !policy.serviceAccount.email ||
          !spec.runnables[0].container.imageUri || !spec.computeResource.cpuMilli ||
          !spec.computeResource.memoryMib || !spec.maxRunDuration))
        throw Error('Incomplete Batch review. Live actions disabled.');
      if (state === 'PREPARED' && guarded && !canReconcile && canSubmit(budget)) {
        if (live) button('Submit','Review live submission…', () => confirmLive('submit'));
        else button('Submit','Simulate submission', () => confirmAction('submit',
          'Confirm this simulated submission. No spending is authorized. Attempt', 'Confirm submission',
          {approved_sha256:budget.approval}));
      }
      if (active || pending) button('Refresh','Refresh status', () => execute('refresh'));
      if (active && live) button('Cancel','Cancel attempt…', () => confirmLive('cancel'), false);
      else if (active) button('Cancel','Cancel attempt', () => confirmAction('cancel',
        'Request cancellation of this attempt?', 'Confirm cancellation'), false);
      if (retryable && guarded && budgetKnown(budget) && budget.enabled && positive(budget.remaining)) {
        button('Retry','Prepare retry', () => confirmAction('retry',
          'Start a new review from scratch? A new attempt requires separate approval. Previous attempt',
          'Prepare new review'));
      }
      if (state === 'SUCCEEDED' && !verified) {
        const input = q('#batchArchive');
        const retrieve = button('Retrieve','Retrieve and verify', () => execute('retrieve',{archive:input.value}));
        input.oninput = () => {
          retrieve.disabled = !/^artifacts-[a-f0-9]{32}\.tar\.gz$/.test(input.value);
          input.setAttribute('aria-invalid',String(Boolean(input.value) && retrieve.disabled));
        };
        input.oninput();
      }
    }
    if (definition) setup();
    else history();
  }

  return {historyButton, reviewButton};
})();
