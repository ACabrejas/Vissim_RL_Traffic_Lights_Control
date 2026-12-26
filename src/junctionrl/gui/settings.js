window.WorkspaceSettings=(()=>{
  let pendingSave=null,unsaved=null;
  async function request(action,body={},session){
    const headers={'Content-Type':'application/json'};
    if(session)headers['X-JunctionRL-Settings-Session']=session;
    const response=await fetch('/budget/'+action,{method:'POST',headers,body:JSON.stringify(body)});
    const data=await response.json();
    if(!response.ok)throw Error(data.error||'Could not check workspace settings.');
    if(typeof data.enabled!=='boolean'||!Number.isSafeInteger(data.revision)||
       !['EUR','GBP','USD'].includes(data.currency)||typeof data.limit!=='string'||
       !data.session||(session&&session!==data.session))throw Error('Workspace settings unavailable.');
    return data;
  }
  async function show(){
    const root=document.createElement('section');
    root.className='cloud-settings';
    $('#view').replaceChildren(root);
    root.innerHTML=`<h1>Settings</h1><p>Display changes apply immediately in this browser. Cloud permissions require a separate save in this workspace.</p>
      <nav aria-label="Settings sections" class="cs-links">
        <button data-jump="cs-layout">Display</button><button data-jump="cs-resources">Local resources</button><button data-jump="cs-cloud">Cloud spending</button>
      </nav>
      <div class="cs-local-grid">
        <section class="box cs-display" aria-labelledby="cs-layout"><h2 id="cs-layout">Display</h2>
          <label class="cs-display-option"><input type="checkbox" id="cs-compact"> Compact experiment rows</label>
          <label class="cs-display-option"><input type="checkbox" id="cs-keys"> Single-key shortcuts (/ for search, ? for help)</label>
          <label for="cs-rail">Sidebar width on wide screens <output id="cs-rail-width" for="cs-rail"></output></label>
          <input id="cs-rail" type="range" min="192" max="270" step="1">
          <p>Display preferences are saved in this browser.</p>
        </section>
        <section class="box" aria-labelledby="cs-resources"><h2 id="cs-resources">Local resources</h2>
          <dl class="cs-definition"><div><dt>Workers</dt><dd>Set the worker limit in Designer → Study. Each worker can train a separate learner. More workers do not split one learner across processes.</dd></div>
          <div><dt>Disk headroom</dt><dd>Checked on the job output and simulator temporary volumes. Set the free-space reserve before starting the server with <code>JUNCTIONRL_<wbr>LOCAL_<wbr>RESERVE_<wbr>BYTES</code>.</dd></div>
          <div><dt>Recording</dt><dd>Choose the recording profile, frequency and optional limit under Study. The limit applies to each learner’s recorded decisions. Models, logs and temporary files need additional space.</dd></div></dl>
          <button id="cs-studies" type="button">Open Studies →</button>
        </section>
      </div>
      <div class="cs-layout"><form class="box">
      <header><h2 id="cs-cloud">Cloud</h2><strong id="cs-saved">Checking…</strong></header>
      <fieldset disabled>
        <label class="cs-toggle"><input type="checkbox" role="switch" id="allowCloudSpending"
          aria-describedby="cs-impact">Allow cloud spending</label>
        <p id="cs-impact">Off blocks new cloud submissions and retries, including jobs funded by credits. Existing jobs may keep running and accruing charges.</p>
        <div id="cs-budget">
          <b>Maximum cloud spend per investigation</b>
          <div class="cs-amount">
            <label>Currency<select id="cs-currency"><option>EUR</option><option>GBP</option><option>USD</option></select></label>
            <label>Limit<input inputmode="decimal" id="cs-limit" maxlength="19" aria-describedby="cs-limit-help cs-feedback"></label>
          </div>
          <p id="cs-limit-help">You can save a limit while spending is off. Use up to six decimal places. Zero blocks submissions. This limit checks estimates. Actual charges can exceed it.</p>
        </div>
      </fieldset>
      <footer><button class="primary" disabled>Save changes</button><button type="button">Reload</button></footer>
      <p role="status" id="cs-feedback"></p></form>
      <aside class="box"><h3>Before a cloud run</h3>
        <p>Saving applies to Workbench, CLI and Python in this workspace. It never starts or approves a job.</p>
        <p>For experimental Google Batch controls, launch with <code>--batch-live</code>. Review the gross estimate and approve each attempt separately.</p>
        <h3>While spending is off</h3>
        <p>Local studies, offline previews and history remain available. Use a live session to monitor or cancel existing jobs.</p>
      </aside></div>`;
    const find=s=>root.querySelector(s);
    find('#cs-studies').onclick=()=>Workbench.studies();
    root.querySelectorAll('[data-jump]').forEach(b=>b.onclick=()=>{
      const heading=find('#'+b.dataset.jump);
      heading.tabIndex=-1;heading.focus({preventScroll:true});
      heading.scrollIntoView({block:'start'});
    });
    const layout=Workbench.layout();
    const keys=find('#cs-keys');
    keys.checked=Workbench.shortcuts();
    keys.onchange=()=>Workbench.shortcuts(keys.checked);
    const compact=find('#cs-compact'),rail=find('#cs-rail'),width=find('#cs-rail-width');
    compact.checked=layout.compact;
    rail.value=layout.width;
    width.value=layout.width+' px';
    const saveLayout=()=>{
      const applied=Workbench.layout(compact.checked,Number(rail.value));
      width.value=applied.width+' px';
    };
    compact.onchange=saveLayout;
    rail.oninput=saveLayout;
    const form=find('form'),fields=find('fieldset'),save=find('.primary'),reload=form.querySelector('[type=button]');
    const toggle=find('#allowCloudSpending'),currency=find('select'),limit=find('#cs-limit');
    const status=find('[role=status]'),badge=find('#cs-saved');
    let saved;
    function render(data,message){
      saved=data;
      toggle.checked=data.enabled;
      currency.value=data.currency;
      limit.value=data.limit;
      fields.disabled=false;
      badge.textContent=data.enabled?'Saved · On':'Saved · Off';
      badge.classList.toggle('cs-on',data.enabled);
      const restore=unsaved;
      unsaved=null;
      if(restore?.revision===data.revision && restore.session===data.session){
        toggle.checked=restore.enabled;
        currency.value=restore.currency;
        limit.value=restore.limit;
        update();
        status.textContent='Restored unsaved changes in this tab. Save to apply or Reload to discard.';
      }else{
        update();
        status.textContent=restore?'The saved revision changed. Review the current workspace values before editing again.':message;
      }
    }
    function update(){
      limit.removeAttribute('aria-invalid');
      save.disabled=toggle.checked===saved.enabled&&currency.value===saved.currency&&limit.value===saved.limit;
      unsaved=save.disabled?null:{revision:saved.revision,session:saved.session,
        enabled:toggle.checked,currency:currency.value,limit:limit.value};
      status.textContent=save.disabled?'':'Unsaved changes in this tab. The saved setting still applies. Reload discards edits.';
    }
    function failed(error){
      badge.textContent='Check required';
      badge.classList.remove('cs-on');
      fields.disabled=save.disabled=true;
      const reason=error instanceof TypeError?'The workspace did not confirm the request.':error.message;
      status.textContent=/reload/i.test(reason)?reason:reason+' Select Reload to check the saved setting.';
    }
    async function readSettings(discard=false){
      if(discard)unsaved=null;
      fields.disabled=save.disabled=true;
      reload.setAttribute('aria-disabled','true');
      badge.textContent='Checking…';
      badge.classList.remove('cs-on');
      status.textContent=pendingSave?'Waiting for the pending save before reading the workspace…':'Checking the saved setting…';
      try{
        if(pendingSave)await pendingSave.catch(()=>{});
        if(!root.isConnected)return;
        const data=await request('read');
        if(root.isConnected)render(data,discard?'Saved settings loaded.':'');
      }catch(error){failed(error)}
      finally{reload.removeAttribute('aria-disabled')}
    }
    reload.onclick=()=>{if(!reload.hasAttribute('aria-disabled'))return readSettings(true)};
    form.oninput=update;
    form.onsubmit=async event=>{
      event.preventDefault();
      if(save.disabled||fields.disabled)return;
      const enabled=toggle.checked;
      let value=limit.value.trim();
      if(!/^(0|[1-9]\d{0,11})(\.\d{1,6})?$/.test(value)){
        if(!enabled&&saved.enabled){
          value=saved.limit;
          currency.value=saved.currency;
        }else{
          limit.setAttribute('aria-invalid','true');
          status.textContent='Enter a limit of zero or more, with up to six decimal places. For example, enter 5.25 without a currency symbol.';
          limit.focus();
          return;
        }
      }
      const fromForm=form.contains(document.activeElement);
      fields.disabled=save.disabled=reload.disabled=true;
      status.textContent='Saving…';
      try{
        pendingSave=request('save',{enabled,limit:value,currency:currency.value,
          revision:saved.revision},saved.session);
        const next=await pendingSave;
        unsaved=null;
        if(root.isConnected)render(next,'Saved. Reopen any pending reviews before approving a job.');
      }catch(error){failed(error)}
      finally{
        pendingSave=null;
        reload.disabled=false;
        if(fromForm&&root.isConnected&&document.activeElement===document.body){
          if(fields.disabled)reload.focus();
          else{status.tabIndex=-1;status.focus()}
        }
      }
    };
    await readSettings();
  }
  return {show};
})();
