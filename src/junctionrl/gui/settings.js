window.WorkspaceSettings=(()=>{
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
    root.innerHTML=`<h1>Settings</h1><p>Operator preferences for this workspace</p>
      <div class="cs-layout"><form class="box">
      <header><h2>Cloud</h2><strong id="cs-saved">Checking…</strong></header>
      <fieldset disabled>
        <label class="cs-toggle"><input type="checkbox" role="switch" id="allowCloudSpending"
          aria-describedby="cs-impact">Allow cloud spending</label>
        <p id="cs-impact">Off blocks new cloud submissions and retries, including jobs funded by credits. Existing jobs may keep running and accruing charges.</p>
        <div id="cs-budget">
          <b>Maximum cloud spend per investigation</b>
          <div class="cs-amount">
            <label>Currency<select id="cs-currency"><option>EUR</option><option>GBP</option><option>USD</option></select></label>
            <label>Limit<input inputmode="decimal" id="cs-limit" maxlength="19" aria-describedby="cs-limit-help"></label>
          </div>
          <p id="cs-limit-help">You can save a limit while spending is off. Use up to six decimal places. Zero blocks submissions. This limit checks estimates. Actual charges can exceed it.</p>
        </div>
      </fieldset>
      <footer><button class="primary" disabled>Save changes</button><button type="button">Reload</button></footer>
      <p role="status"></p></form>
      <aside class="box"><h3>Before a cloud run</h3>
        <p>Saving applies to Workbench, CLI and Python in this workspace. It never starts or approves a job.</p>
        <p>For experimental Google Batch controls, launch with <code>--batch-live</code>. Review the gross estimate and approve each attempt separately.</p>
        <h3>While spending is off</h3>
        <p>Local studies, offline previews and history remain available. Use a live session to monitor or cancel existing jobs.</p>
      </aside></div>`;
    const find=s=>root.querySelector(s);
    const form=find('form'),fields=find('fieldset'),save=find('.primary'),reload=find('[type=button]');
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
      update();
      status.textContent=message;
    }
    function update(){
      save.disabled=toggle.checked===saved.enabled&&currency.value===saved.currency&&limit.value===saved.limit;
      status.textContent=save.disabled?'':'Unsaved changes. The saved setting still applies.';
    }
    function failed(error){
      badge.textContent='Check required';
      badge.classList.remove('cs-on');
      fields.disabled=save.disabled=true;
      status.textContent=error.message+' Reload to check the saved setting.';
    }
    reload.onclick=show;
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
          status.textContent='Enter a non-negative amount such as 5.25.';
          limit.focus();
          return;
        }
      }
      fields.disabled=save.disabled=reload.disabled=true;
      status.textContent='Saving…';
      try{
        const next=await request('save',{enabled,limit:value,currency:currency.value,
          revision:saved.revision},saved.session);
        render(next,'Saved. Reopen any pending reviews before approving a job.');
      }catch(error){failed(error)}
      finally{reload.disabled=false}
    };
    try{render(await request('read'),'')}catch(error){failed(error)}
  }
  return {show};
})();
