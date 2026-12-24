'use strict';
// Receipts are workspace records. Only a deliberate action may contact the injected transport.
window.Batch = (() => {
  const capabilities = fetch('/batch-capabilities', {cache:'no-store'})
    .then(response => response.ok ? response.json() : null)
    .then(value => value?.enabled === true && typeof value.live === 'boolean' ? value : null)
    .catch(() => null);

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
  const status = state => state.replaceAll('_',' ').toLowerCase();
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
    const simulated = mode.simulated === true && mode.live === false;
    const dialog = document.createElement('dialog');
    dialog.id = 'batchDialog';
    dialog.className = 'job-modal';
    dialog.setAttribute('aria-labelledby','batchTitle');
    dialog.innerHTML = `<header>
      <div class="job-row"><small>GOOGLE CLOUD BATCH · ${simulated ? 'SIMULATION' : 'OFFLINE'}</small><button id="batchClose">Close</button></div>
      <h2 id="batchTitle"></h2>
      <p>${mode.live ? 'Live transport detected. Provider actions are disabled in this prototype.' :
        simulated ? 'Test mode uses a simulated transport. No cloud charges.' :
        'Offline preview only. Submission, status checks, cancellation and downloads are unavailable.'}</p>
      </header>
      <div class="job-body"><div id="batchPage"></div></div>
      <footer><div role="alert" class="job-error"></div><div role="status"></div>
      <div class="job-row"><button id="batchReload">Reopen history</button>
      <div class="job-actions" id="batchActions"></div></div></footer>`;
    document.body.append(dialog);
    const q = selector => dialog.querySelector(selector);
    const page = q('#batchPage'), actions = q('#batchActions');
    const error = q('[role=alert]'), notice = q('[role=status]');
    let busy = false;
    const close = () => dialog.close();
    q('#batchClose').onclick = close;
    window.addEventListener('popstate', close);
    dialog.onclose = () => {
      window.removeEventListener('popstate', close);
      dialog.remove();
    };
    dialog.showModal();

    function render(title, content) {
      q('#batchTitle').textContent = title;
      page.innerHTML = content;
      page.parentElement.scrollTop = 0;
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
      let response, body;
      try {
        response = await fetch('/batch/' + action, {
          method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(data)
        });
        body = await response.json();
      } catch {
        throw Error('Connection lost. The outcome is unknown.');
      }
      if (!response.ok || body.error) throw Error(body.error || 'Batch request unavailable.');
      if (body.live !== mode.live) throw Error('Batch mode changed. Reload the Workbench.');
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
        error.textContent = e.message + ' Reopen history to check the saved state.';
        actions.replaceChildren();
        if (q('#batchForm')) prepareButton();
      } finally {
        busy = false;
        page.inert = actions.inert = q('#batchReload').disabled = false;
      }
    }

    function prepareButton() {
      button('Prepare', 'Prepare review', () => q('#batchForm').requestSubmit());
    }

    function setup() {
      const input = (key, label, example) => `<label>${label}<input name="${key}" required
        placeholder="${example}" spellcheck="false"></label>`;
      render('Review one variant', `<form id="batchForm" autocomplete="off">
        <label>Study variant<select name="variant"></select></label>
        <section id="batchScience"></section>
        <h3>Deployment target</h3><p>Use identifiers only. Never enter passwords, tokens or keys.</p>
        <div class="batchInputs">
        ${input('project','Project ID','example-study')}
        ${input('region','Region','us-central1')}
        ${input('bucket','Bucket name','example-results')}
        ${input('service_account','Service account email','worker@example-study.iam.gserviceaccount.com')}
        ${input('image','Container image pinned by digest','…pkg.dev/project/repository/image@sha256:…')}
        </div></form><p>One CPU worker. Preparation saves a review in this workspace without uploading anything.</p>`);
      const form = q('#batchForm'), select = form.elements.variant;
      definition.variants.forEach((v,i) => select.add(new Option(v.label || 'Variant ' + (i+1), String(i+1))));
      select.onchange = () => {
        q('#batchScience').innerHTML = science(definition.variants[select.selectedIndex].config);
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
          render('Batch history', warning || '<p>No saved Batch jobs. Choose Review Batch in Review &amp; jobs to prepare one variant.</p>');
          return;
        }
        render('Batch history', warning + '<label>Saved job<select id="batchJobs"></select></label><section id="batchCurrent"></section>');
        const select = q('#batchJobs');
        jobs.forEach(job => select.add(new Option(jobLabel(job), job.review.job_id)));
        select.onchange = () => run('Reading saved attempt…', () => load(select.value));
        await load(select.value);
      });
    }

    async function load(jobId) {
      actions.replaceChildren();
      q('#batchCurrent').replaceChildren();
      const {attempts} = await post('history', {jobId});
      const receipt = await post('current', {jobId});
      if (dialog.open) detail(receipt, attempts);
    }
    q('#batchReload').onclick = history;

    function detail(receipt, attempts = []) {
      const {review:r, review_sha256:digest, state} = receipt;
      const config = JSON.parse(r.files['plan.json']).resolved;
      const spec = r.job.taskGroups[0].taskSpec, policy = r.job.allocationPolicy;
      const active = ['RUNNING','QUEUED','SCHEDULED'].includes(state);
      const pending = ['SUBMISSION_UNKNOWN','CANCEL_REQUESTED','CANCELLATION_IN_PROGRESS',
        'CANCEL_FAILED','CANCEL_UNCERTAIN'].includes(state);
      const verified = state === 'SUCCEEDED' && receipt.local_verified === true;
      const guidance = {
        PREPARED:simulated ? 'Review the exact inputs before confirming. No upload has started.' : 'Review saved locally. Nothing has been uploaded.',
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
      const content = `
        <div class="job-row"><h3>Variant ${esc(r.variant)} · ${esc(config.algorithm.name.toUpperCase())}</h3>
          <b class="batchState">${esc(status(state))}</b></div>
        <p class="batchNotice">${esc(!simulated && !verified && state !== 'PREPARED' ? 'Saved state only. Reopen history to see updates recorded in this workspace.' : guidance[state] || (active ?
          'Closing this window leaves the job running. Refresh to check progress.' : 'Actions unavailable for this state.'))}</p>
        ${simulated && state === 'SUCCEEDED' && !verified ? `<label>Archive basename from the attempt log
          <input id="batchArchive" autocomplete="off" spellcheck="false" placeholder="artifacts-…tar.gz" value="${esc(receipt.archive || '')}"></label>
          <small>Use artifacts- followed by 32 lowercase hexadecimal digits and .tar.gz. Omit the folder.</small>` : ''}
        ${verified ? '<code class="job-path">SHA-256 '+esc(receipt.archive_sha256)+'</code>' : ''}
        <dl class="batchGrid">${field('Project',r.project)}${field('Region',r.region)}${field('Bucket',r.bucket)}
          ${field('Machine',policy.instances[0].policy.machineType)}
          ${field('Task resources',spec.computeResource.cpuMilli/1000+' CPU · '+spec.computeResource.memoryMib+' MiB')}
          ${field('Task limit',spec.maxRunDuration)}</dl>
        <dl class="batchFull">${field('Service account',policy.serviceAccount.email)}
          ${field('Image',spec.runnables[0].container.imageUri)}</dl>
        <p>Offline review incurs no charges. Live costs are unknown and require separate approval.</p>
        ${science(config)}
        <dl class="batchFull">${field('Attempt / Batch job ID',r.attempt)}
          ${field('Last provider observation',receipt.provider_observed_at ? receipt.provider_state+' · '+receipt.provider_observed_at : 'None recorded')}
          ${field('Review SHA-256',digest)}</dl>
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
        page.parentElement.scrollTop = 0;
      } else render('Batch review', content);

      function execute(action, extra = {}) {
        run('Checking attempt…', async () => {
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
          const prior = attempts.filter(a => a.review.attempt !== r.attempt);
          if (result.review.attempt !== r.attempt) prior.push(receipt);
          detail(result, [...prior, result]);
        });
      }
      function confirmAction(action, text, label, extra) {
        actions.replaceChildren();
        notice.textContent = text + ' ' + r.attempt;
        button('Back','Back', () => detail(receipt,attempts), false).focus();
        button('Confirm',label, () => execute(action,extra));
      }
      if (verified) {
        button('Open','Import evidence…', () => confirmAction('open',
          'Do you trust this source? Import recorded evidence without loading models and reopen Experiments. Save any draft first. Attempt',
          'Trust and import'));
      }
      if (!simulated) return;
      if (state === 'PREPARED') {
        button('Submit','Simulate submission', () => confirmAction('submit',
          'Confirm this simulated submission. No spending is authorized. Attempt', 'Confirm submission',
          {approved_sha256:digest}));
      }
      if (active || pending) button('Refresh','Refresh status', () => execute('refresh'));
      if (active) button('Cancel','Cancel attempt', () => confirmAction('cancel',
        'Request cancellation of this attempt?', 'Confirm cancellation'), false);
      if (['FAILED','CANCELLED'].includes(state)) {
        button('Retry','Prepare retry', () => confirmAction('retry',
          'Start a new review from scratch? A new attempt requires separate approval. Previous attempt',
          'Prepare new review'));
      }
      if (state === 'SUCCEEDED' && !verified) {
        const input = q('#batchArchive');
        const retrieve = button('Retrieve','Retrieve and verify', () => execute('retrieve',{archive:input.value}));
        input.oninput = () => { retrieve.disabled = !/^artifacts-[a-f0-9]{32}\.tar\.gz$/.test(input.value); };
        input.oninput();
      }
    }
    if (definition) setup();
    else history();
  }

  return {historyButton, reviewButton};
})();
