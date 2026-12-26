'use strict';

window.Deploy = (() => {
  function show(doc, valid = () => true) {
    if (document.querySelector('#deploy-dialog')) return;
    const dialog = document.createElement('dialog');
    dialog.id = 'deploy-dialog';
    dialog.setAttribute('aria-labelledby', 'deploy-title');
    dialog.setAttribute('aria-describedby', 'deploy-info');
    dialog.innerHTML = `
      <header><div><small>OFFLINE EXPORT</small>
        <h2 id="deploy-title">Deployment plan</h2></div>
        <button type="button" id="deploy-close" aria-label="Close deployment plan">×</button></header>
      <p id="deploy-info">Create one ZIP per variant for review. No credentials are needed. Nothing is submitted or uploaded.</p>
      <form>
        <div class="deploy-grid">
          <label>Deployment target<select id="deploy-target">
            <option value="batch">Google Cloud Batch</option>
            <option value="slurm">Slurm</option>
          </select></label>
          <label>Study variant<select id="deploy-variant"></select></label>
        </div>
        <section><div class="deploy-head"><strong id="deploy-plan"></strong><span>Definition · <code></code></span></div>
        <p id="deploy-config"></p><dl></dl></section>
        <p class="deploy-hint"></p>
        <div id="deploy-result" hidden><strong>ZIP contents</strong><ul></ul></div>
        <p id="deploy-status" role="status"></p>
        <footer><button id="deploy-build" class="primary" type="submit">Prepare ZIP</button>
          <a class="action primary" id="deploy-download" hidden>Download ZIP ↓</a></footer>
      </form>`;
    document.body.append(dialog);
    const q = selector => dialog.querySelector(selector);
    const variant = q('#deploy-variant'), target = q('#deploy-target');
    const output = q('#deploy-result'), status = q('#deploy-status');
    const build = q('#deploy-build'), link = q('#deploy-download');
    const controller = new AbortController();
    const reviewed = JSON.stringify(doc);
    // Worker changes invalidate the review without changing the scientific definition.
    const current = () => valid() && JSON.stringify(doc) === reviewed;
    doc.variants.forEach(({label}, i) => variant.add(new Option(label || 'Variant ' + (i + 1), String(i + 1))));
    q('code').textContent = doc.definitionId.slice(0,12);
    q('code').title = doc.definitionId;
    function clear() {
      if (link.href) URL.revokeObjectURL(link.href);
      link.removeAttribute('href');
      link.hidden = output.hidden = true;
      build.hidden = false;
      status.textContent = '';
      status.className = '';
    }
    function update() {
      clear();
      const cfg = doc.variants[variant.selectedIndex].config;
      q('#deploy-plan').textContent = target.selectedOptions[0].text+' · '+variant.selectedOptions[0].text+' · slot '+variant.value+' · 1 worker';
      q('.deploy-hint').textContent = 'Unpack in a fresh directory. ' + (target.value==='batch' ?
        'Review the project, storage and compute settings before submitting separately. Cloud charges may apply.' :
        'Review the partition, time limit and storage settings for your cluster before submitting separately.');
      q('#deploy-config').textContent = [cfg.algorithm.name.toUpperCase(), cfg.environment.scenario,
        (cfg.environment.decision_s ?? 3) + ' s decisions', cfg.training.episodes + ' episodes per learner'].join(' · ');
      q('dl').replaceChildren();
      for (const [label, values] of [
        ['Learner seeds',cfg.training.policy_seeds],['Training traffic',cfg.training.traffic_seeds],
        ['Validation traffic',cfg.validation.traffic_seeds],['Held-out traffic',cfg.evaluation.traffic_seeds]]) {
        const dt = document.createElement('dt'), dd = document.createElement('dd');
        dt.textContent = label;
        dd.textContent = values.join(', ');
        q('dl').append(dt, dd);
      }
    }
    q('form').onsubmit = async event => {
      event.preventDefault();
      if (build.disabled || build.hidden) return;
      build.disabled = variant.disabled = target.disabled = true;
      status.className = '';
      status.textContent = 'Preparing files locally…';
      try {
        if (!current()) throw Error('Study changed. Close this window and review it again.');
        const body = JSON.stringify({definition:doc,target:target.value,variant:Number(variant.value)});
        const response = await fetch('/deploy',{method:'POST',headers:{'Content-Type':'application/json'},body,signal:controller.signal});
        const plan = await response.json();
        if (!dialog.open) return;
        if (!current()) throw Error('Study changed. Close this window and review it again.');
        if (!response.ok || plan.error) throw Error(plan.error || 'Cannot prepare this plan.');
        const label = variant.value==='1' ? 'baseline' : 'variant-'+(Number(variant.value)-1);
        if (plan.name!=='junctionrl-'+target.value+'-'+label+'.zip'||!Array.isArray(plan.files)||!plan.files.length)
          throw Error('The archive differs from the selected plan.');
        const bytes = Uint8Array.from(atob(plan.archive), c => c.charCodeAt(0));
        if (!bytes.length || plan.bytes!==bytes.length) throw Error('The archive is incomplete.');
        q('ul').replaceChildren(...plan.files.map(file=>{
          const item = document.createElement('li');
          item.textContent = file;
          return item;
        }));
        link.download = plan.name;
        link.href = URL.createObjectURL(new Blob([bytes],{type:'application/zip'}));
        link.hidden = output.hidden = false;
        build.hidden = true;
        const size = bytes.length<1024 ? bytes.length+' B' : (bytes.length/1024).toFixed(1)+' KiB';
        status.textContent = plan.name+' · '+plan.files.length+' files · '+size+' · Ready for review';
        link.focus();
      } catch (error) {
        if (controller.signal.aborted) return;
        status.className = 'deploy-error';
        status.textContent = error instanceof SyntaxError ? 'Offline deployment is unavailable in this build.' :
          error.message+' Check the selected variant and local server, then prepare the ZIP again.';
      } finally {
        build.disabled = target.disabled = variant.disabled = false;
        if (dialog.open && !build.hidden) build.focus();
      }
    };
    link.onclick = event => {
      if (current()) return;
      event.preventDefault();
      clear();
      status.className = 'deploy-error';
      status.textContent = 'Study changed. Close this window and review it again.';
      build.focus();
    };
    variant.onchange = target.onchange = update;
    q('#deploy-close').onclick = () => dialog.close();
    const close = () => dialog.close();
    window.addEventListener('popstate',close);
    dialog.addEventListener('keydown',event=>event.stopPropagation());
    dialog.onclose = () => {
      window.removeEventListener('popstate',close);
      controller.abort();
      clear();
      dialog.remove();
    };
    update();
    dialog.showModal();
    target.focus();
  }
  return {show};
})();
