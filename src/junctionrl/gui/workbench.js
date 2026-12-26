'use strict';
window.Workbench=(()=>{
  const icons={
    dashboard:'M3 10L12 3L21 10V21H15V14H9V21H3Z',
    jobs:'M5 4h14v16H5zM9 8l6 4-6 4z',
    settings:'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6M12 1v4m0 14v4M1 12h4m14 0h4M4 4l3 3m10 10 3 3M4 20l3-3M17 7l3-3',
    notebook:'M6 3h14v18H6zM3 7h5M3 12h5M3 17h5M11 8h6M11 12h5',
    studies:'M3 6h7l2 2h9v12H3zM3 10h18',
    library:'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
    compare:'M3 20h18M5 16V9m7 7V4m7 12v-5',
    data:'M4 6c0-5 16-5 16 0s-16 5-16 0v12c0 5 16 5 16 0V6M4 12c0 5 16 5 16 0',
    inspect:'M14 14l6 6M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0',
    design:'M3 7h4m4 0h10M3 17h10m4 0h4M11 7a2 2 0 1 1-4 0 2 2 0 1 1 4 0M17 17a2 2 0 1 1-4 0 2 2 0 1 1 4 0',
    plan:'M9 5H5v16h14V5h-4M9 3h6v4H9zM8 12l2 2 5-4M8 17h8',
    report:'M6 3h8l5 5v13H6zM14 3v6h5M9 13h7M9 17h5',
    decisions:'M3 12h4l3-8 4 16 3-8h4',
    info:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M9.5 9a2.5 2.5 0 1 1 4 2c-1 .7-1.5 1.2-1.5 2.5M12 17v.1',
    arrow:'M4 12h15M13 6l6 6-6 6',
    open:'M13 4h7v7M20 4L10 14M9 5H4v15h15v-5',
    check:'M5 12l4 4 10-10',
    bookmark:'M6 3h12v18l-6-4-6 4z',
    filter:'M3 5h18M6 12h12M9 19h6',
    menu:'M3 5h18M3 12h18M3 19h18'
  };
  const icon=(key,w=18)=>`<svg width="${w}" height="${w}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${icons[key]}"/></svg>`;
  const nav={dashboard:'Home',design:'Designer',jobs:'Execution',report:'Plots & reports',data:'Inspector',
    settings:'Settings',library:'Results',compare:'Compare',studies:'Studies',notebook:'Notebook',
    inspect:'Run overview',decisions:'Decisions',plan:'Review & jobs'};
  const primary=['dashboard','studies','jobs','library','notebook','settings'];
  const selectedView={plan:'studies',design:'studies',compare:'library',report:'library',inspect:'library',data:'library',decisions:'library'};
  const tabsByName=['inspect','decisions','design','plan'];
  const tabHash=['overview','decisions','designer','review'];
  const read=(k,defaultValue)=>{try{return JSON.parse(localStorage.getItem('jr:'+k))??defaultValue}catch{return defaultValue}};
  const persist=(k,v)=>{try{localStorage.setItem('jr:'+k,JSON.stringify(v))}catch{toast('Browser settings unavailable in this session.')}};
  const alg=r=>String(r?.learner?.algorithm||r?.name||'Unknown').replaceAll('_',' ').toUpperCase();
  const env=r=>r?.config?.environment||{};
  const pretty=v=>typeof v==='string'?title(v):typeof v==='object'&&v?'Custom':'—';
  const tag=(v,t='')=>`<span class="wb-tag ${t}">${esc(v)}</span>`;
  const short=r=>r.source.slice(0,16);
  let items=[],chosen=[],current=0,section='',request=0,toastTimer,reader=0,packageVersion='';
  const blankFilters=()=>({text:'',status:'',reward:'',demand:'',scenario:'',sort:'default',pinned:false,page:0});
  let filter=blankFilters();
  const stars=new Set(read('stars',[]));
  const usable=r=>r?.config?.environment&&r.learner?.algorithm;
  const comparable=r=>usable(r)&&!r.template;
  const complete=r=>usable(r)&&r.final.length&&!r.errors.length;
  const byKey=key=>{
    const matches=items.filter(r=>short(r)===key&&(!jobRows||jobRows.has(r.index)));
    return matches.length===1?matches[0]:undefined;
  };
  const fromQuery=()=>new URLSearchParams(location.search);
  const slugList=()=>chosen.map(i=>short(items[i]));
  const api=async path=>{
    const response=await fetch(path);
    if(!response.ok)throw Error('Could not read the saved data. Verify the folder and package format.');
    return response.json();
  };
  const railWidth=()=>Math.max(192,Math.min(270,Number(read('rail-width',220))||220));
  function applyLayout(compact=read('compact',false),width=railWidth()){
    document.body.classList.toggle('wb-compact',compact);
    document.body.style.setProperty('--rail-preference',width+'px');
  }
  function layout(compact,width){
    if(typeof compact==='boolean'&&Number.isInteger(width)&&width>=192&&width<=270){
      persist('compact',compact);
      persist('rail-width',width);
      applyLayout(compact,width);
    }
    return {compact:read('compact',false),width:railWidth()};
  }
  function toast(message){
    const el=$('#toast');
    el.innerHTML=esc(message)+' <button aria-label="Dismiss message">×</button>';el.hidden=false;
    el.querySelector('button').onclick=()=>el.hidden=true;
    clearTimeout(toastTimer);
    if(message.endsWith('copied.'))toastTimer=setTimeout(()=>el.hidden=true,5000);
  }
  function routeUrl(key,i=current){
    const url=new URL(location.pathname,location.origin);
    if(jobRows&&(['library','compare','data','report'].includes(key)||(tabsByName.includes(key)&&jobRows.has(i))))
      url.searchParams.set('job',loadedJob);
    if(tabsByName.includes(key))url.searchParams.set('run',short(items[i]));
    if(key==='compare')url.searchParams.set('set',slugList().join(','));
    url.hash=tabHash[tabsByName.indexOf(key)]||key;
    return url;
  }
  function navigate(key,i=current){
    if(key==='compare'&&section==='compare'){
      document.body.classList.remove('menu-open');
      $('#menu')?.setAttribute('aria-expanded','false');
      view.focus();return;
    }
    if(key==='design'&&section==='design'&&view.querySelector('#studio')){
      document.body.classList.remove('menu-open');
      $('#menu')?.setAttribute('aria-expanded','false');
      $('#designer-title')?.focus();
      return;
    }
    if(key==='compare'&&chosen.length<2){
      if(section!=='library')navigate('library');
      const first=$('[data-pick]:not(:checked):enabled');
      if(first){first.focus();toast('Select two to six runs. The same traffic draws are needed for paired differences.')}
      else if($('#wb-all-runs')){$('#wb-all-runs').focus();toast('This job has too few runs. Show the entire library to choose another.')}
      else toast('Open two or more run folders in the same workspace to compare them.');
      return;
    }
    if(tabsByName.includes(key)&&!usable(items[i])){
      navigate('library');toast('Open an experiment with a readable manifest first.');return;
    }
    const url=routeUrl(key,i);
    if(url.href!==location.href)history.pushState(null,'',url);
    dispatch();
  }
  function shell(key){
    section=key;document.body.classList.remove('menu-open');
    const parent=selectedView[key]||key;
    const button=k=>`<button data-nav="${k}" ${key===k?'aria-current="page"':parent===k?'aria-current="location"':''}>${icon(k,20)}${nav[k]}${k==='compare'?'<span class="wb-count">'+chosen.length+'</span>':''}</button>`;
    $('#rail').innerHTML=`<div class="wb-logo"><img src="mark.svg" width="34" alt="">JunctionRL</div>
      <nav aria-label="Workbench"><h3>Workspace</h3>${primary.filter(k=>k!=='notebook'||window.Research).map(button).join('')}
      <h3>Quick access</h3>${['design','compare','data'].map(button).join('')}</nav>
      <div class="wb-rail-foot"><button data-manual>${icon('info')}Field guide</button><small id="wb-version">${esc(packageVersion)}</small></div>`;
    $('#context').innerHTML=['library','report','data','compare'].includes(key)?
      `<nav class="wb-context" aria-label="Results">${['library','report','data','compare'].map(k=>`<button data-result="${k}" ${key===k?'aria-current="page"':''}>${k==='library'?'Run library':nav[k]}</button>`).join('')}</nav>`:
      jobRows&&tabsByName.includes(key)?'<button id="back-results">← '+esc(jobSummary)+'</button>':'';
    $('#context').querySelectorAll('[data-result]').forEach(b=>b.onclick=()=>navigate(b.dataset.result));
    if($('#back-results'))$('#back-results').onclick=()=>navigate('library');
    $('#crumb').innerHTML=`<div><button id="menu" aria-label="Toggle navigation" aria-controls="rail" aria-expanded="false">${icon('menu')}</button>
      <button id="home">Workspace</button><span class="wb-slash">/</span><b>${nav[key]}</b></div>
      <div><span class="wb-local"><i></i>Local<span>${items.some(r=>!r.template)?' · Source runs read only':' workspace'}</span></span><button data-manual aria-label="Help and shortcuts" data-tip="Field guide and shortcuts (?)">${icon('info',20)}</button></div>`;
    $('#home').onclick=()=>navigate('dashboard');
    $('#crumb').querySelector('[data-manual]').setAttribute('aria-label','Help and shortcuts');
    document.querySelector('main').setAttribute('aria-label',nav[key]);
    $('#menu').onclick=()=>{
      const opened=document.body.classList.toggle('menu-open');
      $('#menu').setAttribute('aria-expanded',String(opened));
      if(opened)($('#rail [aria-current="page"]')||$('#rail [aria-current]')||$('#rail button')).focus();
    };
    document.querySelectorAll('[data-nav]').forEach(b=>b.onclick=()=>navigate(b.dataset.nav));
    document.querySelectorAll('[data-manual]').forEach(b=>b.onclick=manual);
    document.title=nav[key]+' · JunctionRL';
  }
  function resetView(key){
    window.Designer?.leave();reader++;request++;
    $('#toolbar').classList.remove('in-design','starter');$('#toolbar').replaceChildren();
    if($('#manual').open)$('#manual').close();
    $('#alerts').replaceChildren();view.replaceChildren();releaseHelp();
    if(section){
      $('#toast').hidden=true;
      document.querySelector('main').focus({preventScroll:true});
    }
    shell(key);window.scrollTo(0,0);
  }
  function beginRun(i){
    current=i;
    persist('active',short(items[i]));
    resetView(tabsByName[Math.max(0,tabHash.indexOf(location.hash.slice(1).split('/')[0]))]);
    view.innerHTML='<div class="box" role="status">Opening saved run…</div>';
    return request;
  }
  function onTab(k){
    if(!items.length)return;
    $('#wb-return')?.remove();
    if(k===1&&(history.state?.fromChart||history.state?.fromNotebook)){
      const back=document.createElement('button');
      back.id='wb-return';back.textContent=history.state.fromNotebook?'← Return to notebook':'← Return to chart';back.onclick=()=>history.back();
      $('#alerts').prepend(back);
    }
    reader++;
    if(section!==tabsByName[k]){
      history.pushState(null,'',routeUrl(tabsByName[k]));
      shell(tabsByName[k]);window.scrollTo(0,0);
    }
  }
  function evidence(i,episode,step,interval){
    if(!Number.isSafeInteger(i)||!comparable(items[i])||![episode,step,interval].every(Number.isSafeInteger)||
        episode<1||step<1||interval<0){
      toast('The cited recording is unavailable. Reopen the original run folder.');return;
    }
    const url=routeUrl('decisions',i);
    for(const [key,value] of Object.entries({episode,step,interval}))url.searchParams.set(key,value);
    history.pushState({fromNotebook:true,runIndex:i},'',url);
    return dispatch();
  }
  function jobs(jobId){
    if(!jobId)return navigate('jobs');
    const url=routeUrl('jobs');
    url.searchParams.set('monitor',jobId);
    history.pushState(null,'',url);
    return dispatch();
  }
  async function dispatch(){
    const key=location.hash.slice(1).split('/')[0];
    const query=fromQuery();
    const scope=query.get('job');
    if(scope&&scope!==loadedJob){location.reload();return}
    jobRows=scope?loadedRows:null;
    if(jobRows){
      chosen=chosen.filter(i=>jobRows.has(i));
      if(!jobRows.has(current))current=items.find(r=>jobRows.has(r.index)&&usable(r))?.index??current;
    }
    const page=tabHash.includes(key)?tabsByName[tabHash.indexOf(key)]:['compare','report','data','studies','library','jobs'].includes(key)?key:query.has('run')?(byKey(query.get('run'))?.template?'design':'inspect'):'library';
    if(page==='compare'&&query.has('set')){
      const keys=query.get('set').split(',');
      const refs=keys.map(byKey);
      if(keys.length<2||keys.length>6||new Set(keys).size!==keys.length||refs.some(r=>!comparable(r))){
        chosen=[];library();toast('The linked comparison is incomplete. Reopen the original result folders and select the runs again.');return;
      }

      chosen=refs.map(r=>r.index);persist('selection',slugList());
    }
    if(key==='settings'){resetView('settings');return window.WorkspaceSettings.show()}
    if(key==='notebook'&&window.Research){resetView('notebook');return Research.show()}
    if(key==='dashboard'||(!key&&!query.has('run')))return dashboard();
    if(page==='jobs'){resetView('jobs');return window.Jobs.show(query.get('monitor'))}
    if(page==='library')return library();
    if(page==='studies')return studies();
    if(page==='data'||page==='report')return resources(page);
    if(page==='compare')return chosen.length>=2?comparison():library();
    const ref=query.get('run');
    const fresh=['#designer/new-demo','#designer/new-research','#designer/new-tempe_i744','#review/import'].includes(location.hash);
    const source=ref!==null?byKey(ref):fresh?items.find(r=>r.template&&usable(r)):items[current];
    if(!source||!usable(source)){
      library();
      $('#alerts').insertAdjacentHTML('afterbegin','<section class="notice" role="alert"><b>Source unavailable</b><p>This link does not identify a single readable run. Open the original job or select its result folder. Your draft and evidence are unchanged.</p><button id="locate-job">Find job</button> <button id="locate-draft">Find saved draft</button></section>');
      $('#locate-job').onclick=()=>jobs(jobRows?loadedJob:null);
      $('#locate-draft').onclick=()=>navigate('studies');return;
    }
    if(!ref){
      const url=new URL(location.href);
      url.searchParams.set('run',short(source));
      if(!url.hash)url.hash=source.template?'designer':'overview';
      history.replaceState(null,'',url);
    }
    try{
      if(await openRun(source.index) && section==='inspect' && history.state?.fromComparison){
        const target=$('#final h2');
        if(target){
          target.tabIndex=-1;
          target.focus({preventScroll:true});
          target.scrollIntoView({block:'center'});
        }
      }
    }catch(e){failed(e)}
  }
  let jobRows=null,jobSummary='',loadedJob='',loadedRows=null;
  async function start(){
    try{
      const jobId=fromQuery().get('job');
      if(jobId){
        const res=await fetch('/results',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({jobId})});
        const info=await res.json();
        if(res.ok&&Array.isArray(info.indices)&&info.indices.length&&info.indices.every(i=>Number.isSafeInteger(i)&&i>=0)){
          loadedJob=jobId;
          jobRows=loadedRows=new Set(info.indices);
          jobSummary='Job '+jobId.slice(0,12)+' · '+info.available+' of '+info.total+(info.total===1?' variant available':' variants available');
        }else{
          history.replaceState(null,'','/?monitor='+encodeURIComponent(jobId)+'#jobs');
          toast((info.error||'No readable results were returned.')+' Check this job’s stage and output folder, then retry Open results.');
        }
      }
      workbenchCapabilities().then(capabilities=>{
        if(typeof capabilities.version==='string'){
          packageVersion='JunctionRL '+capabilities.version;
          if($('#wb-version'))$('#wb-version').textContent=packageVersion;
        }
      }).catch(()=>{});
      names=await api('/runs');
      let next=0;
      const pool=async()=>{
        while(next<names.length){
          const i=next++;
          try{items[i]=await api('/catalog/'+i)}
          catch(e){items[i]={index:i,source:'missing-'+i,name:names[i],config:{},learner:{},errors:[e.message],final:[],recording:{}}}
          view.textContent='Reading run summaries · '+items.filter(Boolean).length+' / '+names.length;
        }
      };
      await Promise.all(Array.from({length:Math.min(3,names.length)},pool));
      if(jobRows&&[...jobRows].some(i=>!items[i])){
        history.replaceState(null,'','/?monitor='+encodeURIComponent(loadedJob)+'#jobs');
        jobRows=loadedRows=null;
        toast('The job list changed. Check this job and open its results again.');
      }
      if(!items.some(r=>r.template)){
        // A preset created while inspecting results must remain available without those folders.
        const starter=await api('/starter');
        items.push({...starter,index:items.length});
        names.push(starter.name);
      }
      current=(byKey(read('active',''))||items.find(usable)||items[0]).index;
      const saved=read('selection',null);
      chosen=(saved||[]).map(byKey).filter(comparable).map(r=>r.index).slice(0,6);
      if(!saved&&names.length>1){
        const valid=items.filter(comparable);
        if(valid.length>=2&&valid.length<=6)chosen=valid.map(r=>r.index);
      }
      if(jobRows){
        const valid=items.filter(r=>jobRows.has(r.index)&&usable(r));
        if(valid.length)current=valid[0].index;
        chosen=valid.length<=6?valid.map(r=>r.index):[];
      }
      applyLayout();
      window.addEventListener('storage',event=>{
        if(!['jr:compact','jr:rail-width','jr:shortcuts','jr:stars',null].includes(event.key))return;
        applyLayout();
        const settings=layout(),compact=$('#cs-compact'),rail=$('#cs-rail');
        if(compact)compact.checked=settings.compact;
        if(rail&&document.activeElement!==rail){
          rail.value=settings.width;
          $('#cs-rail-width').value=settings.width+' px';
        }
        if($('#cs-keys'))$('#cs-keys').checked=read('shortcuts',true);
        $('#density')?.setAttribute('aria-pressed',String(settings.compact));
        if(event.key==='jr:stars'||!event.key){
          stars.clear();for(const source of read('stars',[]))stars.add(source);
          if(section==='library'&&$('#wb-rows')){
            const focused=document.activeElement;
            const slot=focused.dataset.star;
            rows();
            if(slot!=null)($('[data-star="'+slot+'"]')||$('#wb-pinned')).focus({preventScroll:true});
          }
        }
      });
      document.querySelector('main').addEventListener('click',event=>{
        const b=event.target.closest('[data-skip-to]');
        if(!b)return;
        const target=view.querySelector(b.dataset.skipTo);
        if(target){
          target.focus({preventScroll:true});
          target.scrollIntoView({block:'center',inline:'nearest'});
        }else view.focus();
      });
      $('.wb-skip').onclick=e=>{e.preventDefault();view.focus();view.scrollIntoView({block:'start'})}; window.addEventListener('popstate',dispatch);
      // Browsers can leave part of a text field below the viewport on Tab,
      // particularly at large zoom. Leave fully visible controls in place.
      document.addEventListener('focusin',e=>{
        const field=e.target;
        if(!field.matches('textarea,input,select')||!field.matches(':focus-visible'))return;
        requestAnimationFrame(()=>{
          if(field!==document.activeElement)return;
          const bounds=field.getBoundingClientRect();
          if(bounds.top<4||bounds.bottom>innerHeight-4)
            field.scrollIntoView({block:'center',inline:'nearest'});
        });
      });
      document.addEventListener('keydown',e=>{
        if(e.key==='Tab'&&!$('#manual').open&&document.body.classList.contains('menu-open')){
          const buttons=$('#rail').querySelectorAll('button');
          if(e.shiftKey&&document.activeElement===buttons[0]){e.preventDefault();buttons[buttons.length-1].focus()}
          if(!e.shiftKey&&document.activeElement===buttons[buttons.length-1]){e.preventDefault();buttons[0].focus()}
        }
        if(e.key==='Escape'&&!document.querySelector('dialog[open]')&&document.body.classList.contains('menu-open')){
          document.body.classList.remove('menu-open');$('#menu').setAttribute('aria-expanded','false');$('#menu').focus();
        }
        if(!read('shortcuts',true)||document.querySelector('dialog[open]')||e.ctrlKey||e.metaKey||e.altKey||e.target.closest('input,select,textarea,[contenteditable]')||$('#manual').open)return;
        if(e.key==='?')manual();
        if(e.key==='/'&&items.some(r=>!r.template)){e.preventDefault();if(section!=='library')navigate('library');$('#wb-search')?.focus()}
      });
      document.addEventListener('click',e=>{
        if(!e.target.closest('#rail,#menu')){document.body.classList.remove('menu-open');$('#menu')?.setAttribute('aria-expanded','false')}
      });
      document.addEventListener('curveepisode',event=>{
        const {index:i,episode}=event.detail;
        if(!Number.isInteger(i)||!items[i]||!Number.isInteger(episode)||episode<1)return;
        const url=routeUrl('decisions',i);
        url.searchParams.set('episode',episode);url.searchParams.set('step',1);
        history.replaceState({returnLearner:i},'',location.href);
        history.pushState({fromChart:true},'',url);dispatch();
      });
      await dispatch();
    }catch(e){failed(e)}
  }
  let capabilities;
  function workbenchCapabilities(){
    capabilities??=api('/capabilities').catch(error=>{capabilities=null;throw error});
    return capabilities;
  }
  async function prepareRun(i,r){
    const caps=await workbenchCapabilities();
    const layout=caps.scenarios[r.config?.environment?.scenario];
    r.approaches=layout?.approaches||[];
    r.approachLanes=layout?.approach_lanes||[];
    if(r.source!==items[i].source)throw Error('This run changed since the library opened. Refresh to reload it.');
    if(!r.recording?.paged||r.recording.inspectionReason)return;
    const requested=location.hash==='#decisions'?fromQuery().get('episode'):null;
    const page=await api('/episode/'+i+'/'+(requested&&r.availableEpisodes?.includes(+requested)?Number(requested):0));
    if(page.source!==r.source)throw Error('Recording source changed. Reload the library.');
    for(const k of ['decisions','timing','stages','selectedEpisode','availableEpisodes'])r[k]=page[k];
    if(page.errors?.length)r.errors=unique([...r.errors,...page.errors]);
  }
  async function pageInspector(r,episode=r.selectedEpisode||r.availableEpisodes?.[0]){
    const seq=++reader, i=current;
    if(fromQuery().has('episode')&&r.availableEpisodes?.includes(Number(fromQuery().get('episode'))))episode=Number(fromQuery().get('episode'));
    if(!episode){view.innerHTML='<div class="box">No readable recording is available for this learner.</div>';return}
    view.innerHTML='<div class="box" role="status">Reading episode '+esc(episode)+'…</div>';
    try{
      const first=r.decisions?.[0]?.episode===episode;
      const page=first?r:await api('/episode/'+i+'/'+episode);
      if(seq!==reader)return;
      if(r.source!==page.source)throw Error('The source changed. Refresh the library.');
      const episodes=r.availableEpisodes||[];
      const start=Math.max(0,episodes.indexOf(episode)-50);
      const options=episodes.slice(start,start+101);
      view.innerHTML=`<div class="wb-paging"><label>Recorded episode <select aria-label="Load recorded episode">${options.map(n=>'<option '+(n===episode?'selected':'')+'>'+esc(n)+'</option>').join('')}</select></label>${episodes.length>101?'<form id="wb-jump"><input required aria-label="Episode number" type="number" min="1" max="'+episodes.at(-1)+'" placeholder="Episode"><button>Go</button></form>':''}<span>${episodes.length} available · one episode loaded</span></div><div id="wb-episode"></div>`;
      if($('#wb-jump'))$('#wb-jump').onsubmit=e=>{
        e.preventDefault();const num=Number($('#wb-jump input').value);
        if(episodes.includes(num))chooseEpisode(num);else toast('This episode has no committed recording.');
      };
      $('.wb-paging select').onchange=e=>chooseEpisode(+e.target.value);
      function chooseEpisode(number){
        const url=routeUrl('decisions',i);
        url.searchParams.set('episode',number);
        history.replaceState(history.state,'',url);pageInspector(r,number);
      };
      if(page.decisions.length)renderInspector($('#wb-episode'),{...r,...page,approaches:r.approaches,selectedEpisode:episode},i);
      else $('#wb-episode').textContent=page.errors.join(' ')||'This episode has no readable decisions.';
    }catch(e){if(seq===reader)view.textContent=e.message}
  }
  function top(title,sub,actions=''){
    $('#toolbar').innerHTML=`<div class="wb-head"><div><h1>${title}</h1><p>${sub}</p></div><div class="wb-tools">${actions}</div></div>`;
  }
  function spark(r){
    const points=r.sparkline||[];
    if(points.length<2||points.some(v=>!Number.isFinite(v)))return '—';
    const max=Math.max(...points,1);
    const path=points.map((v,i)=>(i?'L':'M')+(2+i*96/(points.length-1)).toFixed(2)+' '+(29-26*v/max).toFixed(2)).join(' ');
    const hint='Training mean queue · '+points.map(v=>v.toFixed(1)).join(' → ')+' vehicles. Each line has its own scale.';
    return `<svg class="wb-spark" viewBox="0 0 100 32" data-tip="${esc(hint)}" aria-label="${esc(hint)}" role="img"><path d="${path} L98 31H2Z" fill="#e3f5f1"/><path d="${path}" stroke="#047e71" stroke-width="2" fill="none" stroke-linejoin="round"/></svg>`;
  }
  function saveComparison(url){
    const saved=new URL(url);
    saved.searchParams.delete('job');
    persist('lastComparison',{params:saved.search,keys:slugList()});
  }
  async function continuity(){
    const host=$('#wb-continuity');
    const saved=read('lastComparison',null);
    const refs=Array.isArray(saved?.keys)?saved.keys.map(byKey):[];
    const resume=refs.length>=2&&refs.length<=6&&refs.every(comparable)&&typeof saved.params==='string';
    const issues=items.filter(r=>!r.template&&(!jobRows||jobRows.has(r.index))&&!complete(r));
    const url=resume?new URLSearchParams(saved.params):null;
    const ref=url?.get('ref')||'fixed';
    const description=resume?refs.map(alg).join(' · ')+' / '+(refs[Number(ref)]?alg(refs[Number(ref)]):pretty(ref))+' / '+(url.get('traffic')==='all'||!url.has('traffic')?'All draws':'Draw '+url.get('traffic')):'';
    let studies=[];
    let failed=false;
    try{
      const entries=await api('/studies');
      studies=entries.map(e=>({...e,run:items.find(r=>r.source===e.source)})).filter(e=>e.run).sort((a,b)=>String(b.savedAt).localeCompare(String(a.savedAt)));
    }catch{failed=true}
    if(!host.isConnected)return;
    const latest=studies[0];
    const card=(id,heading,line,cta)=>`<button id="${id}"><small>${heading}</small><b>${esc(line)}</b><span>${cta} ${icon('arrow',14)}</span></button>`;
    host.innerHTML=(resume?card('wb-resume','Last comparison',description,'Resume comparison'):'')+
      (latest?card('wb-recent','Latest saved study',latest.name+' · Rev '+latest.revision,'Review study'):failed?card('wb-recent','Saved studies','Index unavailable','Retry in studies'):'')+
      (issues.length?card('wb-attention','Needs review',alg(issues[0])+' · '+(issues[0].errors[0]||'No verified evaluation'),'Inspect '+issues.length+' affected'):'');
    if($('#wb-attention'))$('#wb-attention').onclick=()=>{filter={...blankFilters(),status:'issues'};history.replaceState({...history.state,libraryFilters:filter},'',location.href);library();$('#wb-search').focus()};
    if($('#wb-resume'))$('#wb-resume').onclick=()=>{
      const dest=routeUrl('compare');url.delete('job');if(jobRows)url.set('job',loadedJob);dest.search=url.toString();dest.searchParams.set('set',saved.keys.join(','));
      history.pushState(null,'',dest);dispatch();
    };
    if($('#wb-recent'))$('#wb-recent').onclick=()=>{
      if(!latest)return navigate('studies');
      openStudy(latest);
    };
  }

  function library(){
    resetView('library');
    if(items.length===1&&items[0].template){
      top('Results','Create a study or reopen results from a local job.');
      view.innerHTML='<section class="box"><h2>No run folders open</h2><p>Open a completed job in Execution, or start a study. To inspect an existing folder, run <code>junctionrl-gui path/to/run</code> from your terminal.</p><button class="primary" id="begin">Design study →</button> <button id="reconnect">Execution</button></section>';
      $('#begin').onclick=()=>navigate('studies');
      $('#reconnect').onclick=()=>navigate('jobs');return;
    }
    const scoped=items.filter(r=>!r.template&&(!jobRows||jobRows.has(r.index)));
    const saved=history.state?.libraryFilters;
    if(saved)filter={...blankFilters(),...saved};
    for(const key of ['scenario','reward','demand']){
      if(filter[key]&&!scoped.some(r=>env(r)[key]===filter[key]))filter[key]='';
    }
    const n=scoped.length,ready=scoped.filter(complete).length,recorded=scoped.filter(r=>r.recording?.available).length;
    top('Run library','Open a learner to inspect it, or select two to six runs. Check that their traffic and measurement windows match.',
      `<button id="density" aria-pressed="${document.body.classList.contains('wb-compact')}">${icon('menu',16)}Compact</button>
      <button class="primary" id="wb-compare">Compare runs ${icon('arrow')}</button>`);
    if(jobRows){
      const heading=$('#toolbar h1');
      heading.tabIndex=-1;
      heading.focus({preventScroll:true});
      $('#alerts').innerHTML='<div class="notice wb-scope">'+esc(jobSummary)+' · <button id="wb-all-runs">Show entire library</button></div>';
      $('#wb-all-runs').onclick=()=>{jobRows=null;history.replaceState(null,'','/#library');library()};
    }
    $('#density').onclick=()=>{
      const on=document.body.classList.toggle('wb-compact');
      persist('compact',on);$('#density').setAttribute('aria-pressed',on);
    };
    $('#wb-compare').onclick=()=>navigate('compare');
    const counters=[['','library','Experiments',n],['ready','check','Ready to inspect',ready],['records','decisions','With recordings',recorded],['issues','info','Needs review',n-ready]];
    const select=(label,key,list)=>`<select aria-label="${label}" id="wb-${key}"><option value="">${label}</option>${unique(list.filter(v=>typeof v==='string')).map(v=>'<option value="'+esc(v)+'" '+(filter[key]===v?'selected':'')+'>'+esc(pretty(v))+'</option>').join('')}</select>`;
    view.innerHTML=`<div class="wb-stats">${counters.map(([key,id,label,v])=>`<button data-status="${key}"><span>${icon(id,21)}</span><div><small>${label}</small><b>${v}</b></div></button>`).join('')}</div>
    <div id="wb-continuity"></div><section class="wb-library">
      <div class="wb-filters"><label>${icon('inspect',17)}<input type="search" placeholder="Search runs, methods, seeds…" aria-label="Search experiments" id="wb-search" value="${esc(filter.text)}">${read('shortcuts',true)?'<kbd>/</kbd>':''}</label>
        ${select('All junctions','scenario',scoped.map(r=>env(r).scenario))}
        ${select('All rewards','reward',scoped.map(r=>env(r).reward))}
        ${select('All demand','demand',scoped.map(r=>env(r).demand))}
        <button id="wb-pinned" data-tip="Show bookmarked runs" aria-label="Bookmarked only" aria-pressed="${filter.pinned}">${icon('bookmark')}</button>
        <button id="reset-library">Clear filters</button></div>
      <div id="wb-tray"></div>
      <p id="wb-subset" role="status" class="wb-filter-note"></p>
      <div id="wb-rows" tabindex="-1" role="region" aria-label="Filtered runs"></div>
      <div id="wb-foot"></div>
    </section><p class="wb-fine">Training traces use independent scales. Held-out metrics describe saved draws. Check replication and matched demand before interpreting differences.</p>`;
    continuity();
    function clearFilters(){
      filter=blankFilters();
      history.replaceState({...history.state,libraryFilters:filter},'',location.href);
      library();$('#wb-search').focus();
    }
    $('#reset-library').onclick=clearFilters;
    $('#wb-search').oninput=e=>{filter.text=e.target.value;filter.page=0;rows()};
    for(const k of ['scenario','reward','demand'])$('#wb-'+k).onchange=e=>{filter[k]=e.target.value;filter.page=0;rows()};
    document.querySelectorAll('[data-status]').forEach(b=>b.onclick=()=>{filter.status=b.dataset.status;filter.page=0;rows()});
    $('#wb-pinned').onclick=()=>{filter.pinned=!filter.pinned;$('#wb-pinned').setAttribute('aria-pressed',filter.pinned);filter.page=0;rows()};
    rows();
  }
  function matches(r){
    if(r.template||(jobRows&&!jobRows.has(r.index)))return false;
    const e=env(r);
    if(filter.status==='ready'&&!complete(r)||filter.status==='issues'&&complete(r)||filter.status==='records'&&!r.recording?.available)return false;
    if(filter.pinned&&!stars.has(r.source))return false;
    if(['scenario','demand','reward'].some(key=>filter[key]&&e[key]!==filter[key]))return false;
    const text=[r.name,alg(r),r.learner.seed,'seed '+r.learner.seed,e.scenario,e.reward,pretty(e.demand),r.learner.checkpoint,r.started_at].join(' ').replaceAll('_',' ').toLowerCase();
    return filter.text.trim().toLowerCase().replaceAll('_',' ').split(/\s+/).every(word=>text.includes(word));
  }
  const loss=r=>r.final?.length?mean(r.final.map(x=>x.vehicle_time_loss_s)):null;
  function toggle(i){
    if(chosen.includes(i))chosen=chosen.filter(v=>v!==i);
    else if(chosen.length===6)toast('Six runs selected. Remove one to add another.');
    else chosen.push(i);
    persist('selection',slugList());rows();
  }
  function rows(){
    const matchesList=items.filter(matches);
    const sorters={name:(a,b)=>alg(a).localeCompare(alg(b)),loss:(a,b)=>(loss(a)??Infinity)-(loss(b)??Infinity),date:(a,b)=>String(b.started_at).localeCompare(String(a.started_at))};
    const sorter=sorters[filter.sort.replace('-','')];
    if(sorter)matchesList.sort((a,b)=>(filter.sort.startsWith('-')?-1:1)*sorter(a,b));
    const count=matchesList.length;
    filter.page=Math.max(0,Math.min(filter.page,Math.ceil(count/25)-1));
    const start=filter.page*25, list=matchesList.slice(start,start+25);
    if(section==='library')history.replaceState({...history.state,libraryFilters:filter},'',location.href);
    const outside=chosen.filter(i=>!matchesList.includes(items[i])).length;
    $('#wb-subset').textContent=(count===1?'1 matching run':count+' matching runs')+
      (outside?' · '+outside+' selected outside these filters. Clear filters to see them.':'');
    $('#reset-library').disabled=Object.keys(blankFilters()).every(key=>filter[key]===blankFilters()[key]);
    document.querySelectorAll('[data-status]').forEach(b=>b.setAttribute('aria-pressed',b.dataset.status===filter.status));
    $('#wb-compare').disabled=chosen.length<2;
    $('#wb-compare').innerHTML='Compare'+(chosen.length>1?' '+chosen.length:' runs')+' '+icon('arrow');
    $('.wb-count').textContent=chosen.length;
    $('#wb-tray').innerHTML=`<b>${chosen.length} of 6 selected</b>${chosen.length===1?'<span>Select one more run to compare.</span>':''}${chosen.map(i=>`<button data-drop="${i}" aria-label="${esc(items[i].name)} · ${esc(alg(items[i]))} · Seed ${esc(items[i].learner.seed??'—')} × Remove from comparison">${esc(items[i].name)} · ${esc(alg(items[i]))} · Seed ${esc(items[i].learner.seed??'—')} <span>×</span></button>`).join('')}${chosen.length?'<button id="clear">Clear</button>':'<span>Select at least two runs to compare.</span>'}<small>${count} of ${jobRows?.size??items.filter(r=>!r.template).length} runs</small>`;
    if($('#clear'))$('#clear').onclick=()=>{chosen=[];persist('selection',[]);rows();$('#wb-search').focus()};
    document.querySelectorAll('[data-drop]').forEach(b=>b.onclick=()=>{
      toggle(+b.dataset.drop);
      ($('[data-pick="'+b.dataset.drop+'"]')||$('#wb-search')).focus({preventScroll:true});
    });
    const sort=(name,label)=>`<button data-sort="${name}">${label} ${filter.sort===name?'↑':filter.sort==='-'+name?'↓':'↕'}</button>`;
    $('#wb-rows').innerHTML=count?`<table class="wb-table"><thead><tr><th aria-label="Selected"></th><th>${sort('name','Experiment')}</th><th>Junction & demand</th><th>Episodes</th><th>Queue · veh ${help('Training mean queue in vehicles. Each miniature chart uses its own scale. Open Compare for a common axis.')}</th><th>${sort('loss','Held-out loss')} ${help('Mean held-out time loss across saved traffic draws, in vehicle-seconds. This is descriptive, not a ranking.')}</th><th>Evidence</th><th aria-label="Actions"></th></tr></thead><tbody>
      ${list.map(r=>{
        const e=env(r),i=r.index,ok=usable(r),star=stars.has(r.source);
        const status=complete(r)?tag('Ready'):tag('Review','warning');
        return `<tr class="${chosen.includes(i)?'wb-chosen':''}">
        <td><input type="checkbox" data-pick="${i}" aria-label="Compare ${esc(r.name)}, learner ${esc(r.learner.seed)}" ${chosen.includes(i)?'checked':''} ${ok?'':'disabled'}></td>
        <td><button class="wb-link" data-open="${i}">${esc(alg(r))}<small>${esc(r.name)} · Seed ${esc(r.learner.seed??'—')}</small></button></td>
        <td>${esc(pretty(e.scenario))}<small>${esc(pretty(e.demand))} · ${esc(e.duration_s??'—')} s</small></td>
        <td>${esc(r.trainingCount??'—')}<small>${esc(e.decision_s??3)} s clock</small></td>
        <td>${spark(r)}</td><td>${format(loss(r))}<small>veh·s</small></td>
        <td>${complete(r)?status:`<button class="wb-evidence" data-issue="${i}" aria-label="Review evidence for ${esc(r.name)}">Review issue</button>`}</td>
        <td><button class="wb-star" data-star="${i}" aria-pressed="${star}" aria-label="Bookmark ${esc(r.name)}, learner ${esc(r.learner.seed)}">${icon('bookmark',17)}</button></td></tr>`;
      }).join('')}</tbody></table>`:'<div class="wb-empty"><h2>No matching runs</h2><p>Try a different search or remove filters.</p><button id="resetFilters">Clear filters</button></div>';
    $('#wb-foot').innerHTML=`<span>${count?start+1:0}–${Math.min(count,start+25)} of ${count}</span>${count>25?'<button id="previous">Previous</button><button id="next">Next</button>':''}`;
    if($('#previous')){
      $('#previous').disabled=start===0;$('#next').disabled=start+25>=count;
      $('#previous').onclick=()=>{filter.page--;rows();$('#wb-rows').focus()};$('#next').onclick=()=>{filter.page++;rows();$('#wb-rows').focus()};
    }
    if($('#resetFilters'))$('#resetFilters').onclick=()=>$('#reset-library').click();
    view.querySelectorAll('[data-sort]').forEach(b=>b.onclick=()=>{filter.sort=filter.sort===b.dataset.sort?'-'+b.dataset.sort:b.dataset.sort;rows();$('[data-sort="'+b.dataset.sort+'"]').focus()});
    view.querySelectorAll('[data-pick]').forEach(b=>b.onchange=()=>{toggle(+b.dataset.pick);$('[data-pick="'+b.dataset.pick+'"]')?.focus({preventScroll:true})});
    function explain(i){
      const r=items[i],dialog=$('#manual');
      dialog.innerHTML=`<div class="wb-help-top"><h2 id="help-heading">Check ${esc(r.name)}</h2><button id="dismiss" aria-label="Close evidence details">×</button></div>
        <p>${r.errors.map(esc).join('<br>')||'No verified held-out evaluation was found.'}</p>
        <p>Leave this run out of comparisons until its evaluation and source records are complete. Check the job stage and logs, or reopen the complete original run folder.</p>
        <div class="flex">${usable(r)?'<button id="issue-overview">Inspect available data</button>':''}<button id="issue-job">Open Execution</button></div>`;
      $('#dismiss').onclick=()=>dialog.close();
      if($('#issue-overview'))$('#issue-overview').onclick=()=>{dialog.close();navigate('inspect',i)};
      $('#issue-job').onclick=()=>{dialog.close();jobs(jobRows?loadedJob:null)};
      dialog.showModal();
    }
    view.querySelectorAll('[data-issue]').forEach(b=>b.onclick=()=>explain(+b.dataset.issue));
    view.querySelectorAll('[data-open]').forEach(b=>b.onclick=()=>usable(items[b.dataset.open])?navigate('inspect',+b.dataset.open):explain(+b.dataset.open));
    view.querySelectorAll('[data-star]').forEach(b=>b.onclick=()=>{
      const id=items[b.dataset.star].source;
      if(stars.has(id))stars.delete(id);else stars.add(id);
      persist('stars',[...stars]);if(filter.pinned&&list.length===1&&filter.page)filter.page--;
      rows();$('[data-star="'+b.dataset.star+'"]')?.focus({preventScroll:true});
    });
  }

  async function comparison(){
    resetView('compare');
    const ticket=request;
    top('Compare experiments','Matched traffic, training histories and configuration differences.',
      '<button id="wb-copy">Copy link</button><button class="primary" id="wb-change">Edit selection</button>');
    $('#wb-change').onclick=()=>navigate('library');
    $('#wb-copy').onclick=async()=>{
      try{await navigator.clipboard.writeText(location.href);toast('Local comparison link copied.')}
      catch{toast('Copy the comparison address from the browser.')}
    };
    view.innerHTML='<div class="box" role="status">Reading selected checkpoint histories…</div>';
    try{
      const data=await Promise.all(chosen.map(i=>api('/series/'+i)));
      if(ticket!==request)return;
      if(data.some(r=>r.source!==items[r.index].source))throw Error('A checkpoint changed. Reload the library before comparing.');
      const frame=document.createElement('section');
      view.replaceChildren(frame);
      renderComparison(frame,data,(i,draw)=>{
        const url=routeUrl('inspect',i);
        if(draw && draw!=='all')url.searchParams.set('draw',draw);
        history.pushState({fromComparison:true},'',url);
        dispatch();
      });
      bindComparisonURL(frame);
    }catch(e){
      if(ticket!==request)return;
      view.innerHTML='<section class="box" role="alert"><h2>Comparison unavailable</h2><p>'+esc(e.message)+'</p><p>Reload the original run folders and check the selection before interpreting the results.</p><button id="change-runs">Edit selection</button> <button id="reload-runs">Reload sources</button></section>';
      $('#change-runs').onclick=()=>navigate('library');
      $('#reload-runs').onclick=()=>location.reload();
    }
  }
  function bindComparisonURL(frame,single=false){
    const query=fromQuery();
    const controls={metric:'[data-cmp-metric]',ref:'[data-cmp-ref]',traffic:'[data-cmp-draw]',curve:'.cr-metric',smooth:'.cr-smooth'};
    const trade=frame.querySelector('.cmp-trade');
    const phase=query.get('phase');
    if(trade){
      const x=frame.querySelector('[data-trade-x]'),y=frame.querySelector('[data-trade-y]');
      const known=value=>[...x.options].some(opt=>opt.value===value);
      if(known(query.get('x'))&&known(query.get('y'))&&query.get('x')!==query.get('y')){
        x.value=query.get('x');y.value=query.get('y');x.dispatchEvent(new Event('change'));
      }
      if(query.get('trade')==='1')trade.open=true;
    }
    if(phase==='validation')frame.querySelector('[data-phase=validation]')?.click();
    for(const [param,selector] of Object.entries(controls)){
      const el=frame.querySelector(selector),val=query.get(param);
      if(val!==null&&el&&!el.disabled&&Array.from(el.options).some(o=>o.value===val&&!o.disabled)){
        el.value=val;el.dispatchEvent(new Event('change',{bubbles:true}));
      }
    }
    const chart=frame.querySelector('.cr-card');
    chart?.restoreView?.(query);
    const returning=history.state?.returnLearner;
    if(Number.isInteger(returning)){
      history.replaceState(null,'',location.href);
      requestAnimationFrame(()=>{
        const link=frame.querySelector('[data-cr-episode="'+returning+'"]:enabled')
          ||frame.querySelector('.cr-pinned:not([hidden]) [data-action=unpin]')||frame.querySelector('.cr-plot');
        if(!link?.isConnected)return;
        link.focus({preventScroll:true});
        link.scrollIntoView({block:'center'});
      });
    }
    function save(){
      if(!frame.isConnected)return;
      const url=routeUrl(single?'inspect':'compare');
      if(single)for(const key of ['draw','checkpoint','validationMetric']){
        const value=fromQuery().get(key);
        if(value!==null)url.searchParams.set(key,value);
      }
      for(const [param,selector] of Object.entries(controls)){
        const el=frame.querySelector(selector);
        if(el&&!el.disabled&&el.value)url.searchParams.set(param,el.value);
      }
      const phase=frame.querySelector('[data-phase][aria-pressed=true]')?.dataset.phase;
      if(phase)url.searchParams.set('phase',phase);
      if(trade?.open){
        url.searchParams.set('trade','1');
        url.searchParams.set('x',frame.querySelector('[data-trade-x]').value);
        url.searchParams.set('y',frame.querySelector('[data-trade-y]').value);
      }
      chart?.writeView?.(url.searchParams);
      history.replaceState(history.state,'',url);
      if(!single)saveComparison(url);
    }
    if(!single)saveComparison(new URL(location.href));
    frame.addEventListener('curvechange',save);
    frame.addEventListener('change',save,true);
    trade?.addEventListener('toggle',save);
    frame.addEventListener('click',e=>{if(e.target.closest('[data-phase]'))save()});
  }
  function openStudy(entry,edit=false){
    const url=routeUrl(edit?'design':'plan',entry.run.index);
    url.hash+='/'+entry.id;
    history.pushState(null,'',url);
    return dispatch();
  }
  async function reviewDraft(draftId,message=toast){
    const ticket=request;
    let entries;
    try{entries=await api('/studies')}
    catch{if(ticket===request)message('Cannot read the saved study index. Reopen the same workspace.');return}
    if(ticket!==request)return;
    const entry=entries.find(e=>e.id===draftId);
    if(!entry)return message('The accepted draft is unavailable. Check the workspace and reopen this investigation.');
    const run=items.find(r=>r.source===entry.source&&usable(r));
    if(!run)return message('Reopen this workspace with the original source run to review the accepted draft.');
    return openStudy({...entry,run});
  }
  function starters(){
    const choices=[
      ['demo','decisions','Start with demo','6 short episodes','Learn the controls at a protected crossing. Check queues and completed trips.'],
      ['research','design','Research preset','3 learner seeds','Compare settings across independent training runs. Set your own recording limit.'],
      ['tempe_i744','data','Tempe i744','Public benchmark','Inspect a real junction layout with recorded demand and a detector outage.'],
      ['import','open','Import definition','Portable file','Verify an experiment and its ordered seeds before opening a separate draft.']
    ];
    return `<section class="wb-start" aria-label="New study">
      <div class="wb-start-head"><div><h2>Design a study</h2><p>Choose a starting point. Nothing runs until you review and confirm.</p></div>
      <button type="button" id="wb-tour">${icon('info')} First study walkthrough</button></div>
      <div class="wb-options">${choices.map(([key,symbol,label,scope,body])=>`
        <button data-new-study="${key}">${icon(symbol,23)}<b>${label}</b><small>${scope}</small><span>${body}</span></button>`).join('')}
      </div></section>`;
  }
  function bindStarters(){
    view.querySelectorAll('[data-new-study]').forEach(b=>b.onclick=()=>{
      const choice=b.dataset.newStudy;
      history.pushState(null,'',choice==='import'?'/#review/import':'/#designer/new-'+choice);
      dispatch();
    });
    $('#wb-tour').onclick=walkthrough;
  }
  function walkthrough(){
    const dialog=$('#manual');
    dialog.innerHTML=`<div class="wb-help-top"><h2 id="help-heading">Your first study</h2><button id="dismiss" aria-label="Close walkthrough">×</button></div>
      <p>What changes if a signal controller can request a stage every six seconds instead of nine?</p>
      <ol class="wb-walk">
        <li><b>Choose a starting point</b><p>Open the demo and name the draft. In Scenario, keep the 108-second episode. The clock shows 12 scheduled requests.</p></li>
        <li><b>Change one setting</b><p>In Study, enter 6 as an alternative decision interval. Expect 18 requests per episode. Keep the same traffic and learner seeds so both variants see matched demand.</p></li>
        <li><b>Save and review</b><p>Save draft lets you resume in Studies. Review study shows both variants, timing and storage. You can finish this lesson without launching a job.</p></li>
        <li><b>Follow an approved run</b><p>Local training requires the experiment dependencies. After you confirm, open Execution. Saved checkpoints show what can be recovered.</p></li>
        <li><b>Check the outcome</b><p>Open results and compare completed trips before interpreting delay. Use Inspector to trace a signal. Cite a recorded interval in Notebook to support a claim.</p></li>
      </ol><div class="flex"><button id="walk-demo" class="primary">Start with demo</button><a class="action" target="_blank" rel="noopener" href="/guide">Read operator guide ↗</a></div>`;
    $('#dismiss').onclick=()=>dialog.close();
    $('#walk-demo').onclick=()=>{dialog.close();view.querySelector('[data-new-study="demo"]').click()};
    dialog.showModal();dialog.scrollTop=0;
  }
  async function studies(){
    resetView('studies');
    const ticket=request;
    top('Studies','Save a draft to return to it in this workspace. Source runs stay unchanged.',
      '<button id="jump-start" class="primary">New study…</button>'+
      (comparable(items[current])?'<button id="wb-new">Fork '+esc(items[current].name)+' '+icon('arrow')+'</button>':''));
    $('#jump-start').onclick=()=>{
      const start=view.querySelector('.wb-start h2');
      start.tabIndex=-1;
      start.focus({preventScroll:true});
      start.closest('section').scrollIntoView({block:'start'});
    };
    if($('#wb-new'))$('#wb-new').onclick=async()=>{
      if(!usable(items[current]))return navigate('library');
      history.pushState(null,'',routeUrl('inspect'));
      try{
        if(await openRun(current)&&section==='inspect')await Designer.fork();
      }catch(error){failed(error)}
    };
    view.innerHTML='<section id="saved"><h2>Saved drafts</h2><div role="status">Reading drafts…</div></section>'+starters();
    bindStarters();
    const list=$('#saved');
    try{
      const records=await api('/studies');
      if(ticket!==request)return;
      const entries=records.map(entry=>({...entry,run:items.find(r=>r.source===entry.source&&usable(r))}));
      list.innerHTML='<div class="wb-saved-head"><h2>Saved drafts</h2>'+(entries.length?'<input id="find-draft" aria-label="Search saved drafts" type="search" placeholder="Search drafts"><span id="draft-count" role="status"></span>':'')+'</div>'+(entries.length?'':'<p>No saved studies yet. Choose a starting point below, then use Save draft.</p>')+'<div class="wb-files">'+entries.map((e,i)=>`<article class="box">
        <div class="wb-file-title">${icon('studies',20)}<h3>${esc(e.name)}</h3></div>
        <p class="sub">Revision ${esc(e.revision)} · ${esc(new Date(e.savedAt).toLocaleString())}</p>
        <p>${e.run?(e.run.template?'Independent draft':'Source · '+esc(e.run.name)+' · '+esc(alg(e.run))+' · Seed '+esc(e.run.learner.seed)):'Source unavailable. Open the original job results in Execution or relaunch with the original run folder.'}</p>
        <p>${esc(e.method.toUpperCase())} · ${esc(pretty(e.scenario))} · ${esc(e.variants)} variant${e.variants===1?'':'s'}</p>
        <div>${e.run?`<button data-edit="${i}" class="primary">Edit draft</button><button data-study="${i}">Review</button>`:'<button data-find-source>Open Execution</button>'}</div>
      </article>`).join('')+'</div><p class="wb-fine">If this tab has newer unsaved edits, opening the study preserves those changes.</p>';
      const find=$('#find-draft');
      if(find){
        const cards=list.querySelectorAll('article');
        find.oninput=()=>{
          let shown=0;
          const term=find.value.trim().toLowerCase().replaceAll('_',' ');
          cards.forEach(card=>{
            card.hidden=!card.textContent.toLowerCase().replaceAll('_',' ').includes(term);
            if(!card.hidden)shown++;
          });
          $('#draft-count').textContent=shown?shown+' of '+entries.length:'No matches. Clear the search to see all drafts.';
        };
        find.oninput();
      }
      list.querySelectorAll('[data-find-source]').forEach(b=>b.onclick=()=>jobs());
      view.querySelectorAll('[data-study],[data-edit]').forEach(button=>button.onclick=()=>{
        const entry=entries[+(button.dataset.study??button.dataset.edit)];
        const url=routeUrl(button.hasAttribute('data-edit')?'design':'plan',entry.run.index);
        url.hash+='/'+entry.id;history.pushState(null,'',url);dispatch();
      });
    }catch{if(ticket===request)list.textContent='Cannot read saved studies. Check workspace access and reopen Studies. Source runs are unchanged.'}
  }

  function dashboard(){
    resetView('dashboard');
    const recent=items.filter(complete).sort((a,b)=>(Date.parse(b.started_at)||0)-(Date.parse(a.started_at)||0));
    top('Home','Plan a signal experiment, follow the run and inspect the evidence.',
      '<button id="resume-saved">'+icon('studies')+' Saved drafts</button><button id="resume-job">'+icon('jobs')+' Monitor jobs</button>');
    $('#resume-saved').onclick=()=>navigate('studies');
    $('#resume-job').onclick=()=>jobs();
    view.innerHTML=starters()+`<div class="wb-dashboard">
      <section class="box wb-dash-card" aria-labelledby="dash-studies">
        <header><h2 id="dash-studies">Saved studies</h2><button id="browse-studies">Browse studies</button></header>
        <div id="recent-studies" role="status">Reading workspace…</div>
      </section>
      <section class="box wb-dash-card" aria-labelledby="dash-execution">
        <header><h2 id="dash-execution">Local execution</h2><button id="wb-queue">Open queue</button></header>
        <div class="wb-snapshot"><span id="wb-snapshot-time" role="status"></span><button id="refresh-snapshot">Refresh activity</button></div>
        <div id="wb-job-overview">Reading workspace jobs…</div>
      </section>
      <section class="box wb-dash-card" aria-labelledby="dash-results">
        <header><h2 id="dash-results">Recent results</h2><button id="wb-results">Open results</button></header>
        ${recent.length?`<ul class="wb-dash-list">${recent.slice(0,4).map(r=>`<li>
          <button data-recent="${r.index}"><span><b>${esc(r.name)}</b><small>${esc(alg(r))} · Learner ${esc(r.learner.seed)} · ${r.final.length} held-out draws</small></span>${icon('arrow')}</button>
        </li>`).join('')}</ul>`:'<p class="wb-dash-note">After a job finishes, choose Open results in Execution. You can also open completed run folders when starting the Workbench.</p>'}
      </section>
    </div>`;
    $('#wb-queue').onclick=()=>navigate('jobs');
    $('#wb-results').onclick=()=>navigate('library');
    bindStarters();
    $('#browse-studies').onclick=()=>navigate('studies');
    const saved=$('#recent-studies');
    api('/studies').then(records=>{
      if(!saved.isConnected)return;
      const entries=records.sort((a,b)=>Date.parse(b.savedAt)-Date.parse(a.savedAt)).slice(0,4);
      saved.innerHTML=entries.length?`<ul class="wb-dash-list">${entries.map((e,i)=>{
        e.run=items.find(r=>r.source===e.source&&usable(r));
        return `<li><button data-resume="${i}"><span><b>${esc(e.name)}</b><small>${esc(pretty(e.scenario))} · ${esc(e.method.toUpperCase())} · ${esc(new Date(e.savedAt).toLocaleString())}</small></span>${e.run?icon('arrow'):tag('Find source','warning')}</button></li>`;
      }).join('')}</ul>`:'<p class="wb-dash-note">Save a draft in Designer to continue here later. Saving never starts a job.</p>';
      saved.querySelectorAll('[data-resume]').forEach(b=>b.onclick=()=>{
        const e=entries[+b.dataset.resume];return e.run?openStudy(e,true):navigate('studies');
      });
    }).catch(()=>{if(saved.isConnected)saved.textContent='Drafts unavailable. Browse studies to retry.'});
    view.querySelectorAll('[data-recent]').forEach(button=>button.onclick=()=>navigate('inspect',+button.dataset.recent));
    const meter=$('#wb-job-overview');
    const refresh=$('#refresh-snapshot'),time=$('#wb-snapshot-time');
    const update=()=>{
      if(!meter.isConnected||refresh.getAttribute('aria-disabled')==='true')return;
      refresh.setAttribute('aria-disabled','true');
      time.textContent='Refreshing…';
      api('/jobs').then(rows=>{
      if(!meter.isConnected)return;
      time.textContent='Snapshot at '+new Date().toLocaleTimeString();
      const running=rows.filter(j=>['running','cancelling'].includes(j.state));
      const queued=rows.filter(j=>j.state==='queued');
      const needsReview=rows.filter(j=>['failed','interrupted','unreadable'].includes(j.state));
      const seen=new Set();
      const visible=[...running,...queued,...needsReview,...rows].filter(j=>{
        if(seen.has(j.id))return false;
        seen.add(j.id);
        return true;
      }).slice(0,4);
      meter.innerHTML=`<dl class="wb-dash-counts"><div><dt>Active</dt><dd>${running.length}</dd></div>
        <div><dt>Queued</dt><dd>${queued.length}</dd></div><div><dt>Needs review</dt><dd>${needsReview.length}</dd></div></dl>
        ${visible.length?`<ul class="wb-dash-list">${visible.map(j=>`<li><button data-monitor="${esc(j.id)}">
          <span><b>Job ${esc(j.id.slice(0,12))}</b><small>${esc(pretty(j.stage))}${Number.isInteger(j.workers)?' · '+j.workers+' approved workers':''}</small></span>
          ${tag(pretty(j.state),['failed','interrupted','unreadable'].includes(j.state)?'warning':'')}</button></li>`).join('')}</ul>`:'<p class="wb-dash-note">No local jobs in this workspace.</p>'}`;
      meter.querySelectorAll('[data-monitor]').forEach(button=>button.onclick=()=>jobs(button.dataset.monitor));
      }).catch(()=>{
        if(meter.isConnected){
          time.textContent='Refresh failed. Open the queue to reconnect.';
          meter.textContent='Current job status unavailable.';
        }
      }).finally(()=>refresh.removeAttribute('aria-disabled'));
    };
    refresh.onclick=update;
    update();
  }

  function resources(key){
    resetView(key);
    const data=key==='data';
    top(nav[key],data?'Open a recorded episode to trace requested and executed signals.':'Open plots and reports for saved checkpoints and held-out traffic.',
      data?'':'<button id="wb-results-compare">Compare runs '+icon('arrow')+'</button>');
    if($('#wb-results-compare'))$('#wb-results-compare').onclick=()=>navigate('compare');
    view.innerHTML=`<div class="wb-files">${items.filter(r=>!r.template&&(!jobRows||jobRows.has(r.index))).map(r=>{
      const x=r.recording||{},enabled=data?x.available:r.report;
      const context=esc(alg(r))+' · Seed '+esc(r.learner.seed??'—');
      const description=data?`${esc(x.profile||'No profile')} · ${x.episodeCount||0} saved episodes · ${format((x.bytes||0)/1024)} KiB`:
        esc(r.learner.checkpoint||'Missing checkpoint')+' · '+r.final.length+' held-out draws';
      return `<article class="box"><div class="wb-file-title">${icon(data?'decisions':'report',20)}<b>${context}</b></div>
        <p class="sub">${esc(r.name)} · ${esc(pretty(env(r).scenario))}</p><p>${description}</p>
        <div>${enabled?(data?'<button data-review="'+r.index+'">Inspect training decisions →</button>':'<a class="action" rel="noopener" target="_blank" href="/report/'+r.index+'">'+(r.learnerCount>1?'Shared report':'Source report')+' ↗</a>'):tag('Unavailable','warning')}
        ${data&&x.paged?tag('Episode paging'):''}${!data&&usable(r)?'<button data-overview="'+r.index+'">Open plots</button>':''}</div>
        ${data&&x.inspectionReason?'<p class="sub">'+esc(x.inspectionReason)+'</p>':''}
        ${r.errors.length?'<details><summary>Evidence notes</summary><p>'+r.errors.map(esc).join('<br>')+'</p></details>':''}</article>`;
    }).join('')}</div>`;
    if(!view.firstElementChild.childElementCount)view.innerHTML='<section class="box wb-empty"><h2>'+ (data?'No saved recordings':'No results in the library')+'</h2><p>Reopen a completed job from Execution or open a saved run folder.</p><button id="wb-open-execution">Open Execution</button></section>';
    if($('#wb-open-execution'))$('#wb-open-execution').onclick=()=>navigate('jobs');
    view.querySelectorAll('[data-overview]').forEach(b=>b.onclick=()=>navigate('inspect',+b.dataset.overview));
    view.querySelectorAll('[data-review]').forEach(b=>b.onclick=()=>navigate('decisions',+b.dataset.review));
  }
  function manual(){
    const dialog=$('#manual');
    const sections=[
      ['dashboard','From question to evidence','Start with demo to learn the controls. Pick one change to test and save a draft. Review the planned traffic, seeds, workers and storage before you approve anything. Follow the job in Execution. In Results, check how many vehicles arrived before interpreting delay. Use Inspector to trace a decision and Notebook to record what it supports.'],
      ['jobs','Follow an attempt','Open a job to see progress and saved checkpoints. Closing a tab does not stop execution. If work stops, read the last recorded stage and check storage before choosing a recovery action.'],
      ['report','Read a report','Plots show changes within a run. A shared report may cover several learners. Use the run name and learner seed to identify which one is in view.'],
      ['data','Find a recording','Choose a run with recorded episodes. A missing recording does not invalidate a saved score. To collect decisions for a future run, choose a recording profile in Designer.'],
      ['library','Find and compare runs','Search by algorithm, folder, learner seed, scenario or reward. Select two to six rows, then Compare. Check the actual traffic seeds and configuration differences before interpreting a chart. A bookmark stays in this browser on this port.'],
      ['compare','Read traffic results','Each traffic seed is one planned demand draw. A learner seed identifies independent training. More traffic draws do not give you more trained policies. Use a fixed-time or queue controller as the reference. Inspect admissions and unfinished traffic when interpreting delay.'],
      ['inspect','Trace a checkpoint','Training records the evolving policy. Validation measures saved snapshots on reserved traffic. Final evaluation uses its own held-out draws. Selecting an earlier snapshot does not change the checkpoint used in the final panel.'],
      ['decisions','Explain a signal','Play or scrub saved intervals, then enlarge and pan the stage diagrams. Minimum green and clearance can delay a request. Queue bars show before and after snapshots for the entire decision. Approach totals follow the installed catalogue lane order when dimensions agree. The recording contains no vehicle trajectories.'],
      ['settings','Cloud spending','Allow cloud spending is off by default. Turning it on and saving a limit never approves a job. Turning it off blocks new submissions and retries, including credit-funded attempts. Existing work, storage and downloads may still incur charges. Use the live session to check or cancel existing jobs.'],
      ['notebook','Investigate a question','Choose Cite interval in Decisions to collect training evidence. Add another interval to cite a later signal. Save a note and select a saved study for review. Propose only uses a fixed comparison helper. An external AI client operates through the study interface. Run and report requires separate confirmation for one local job. Reopen Execution to check progress or recover an interrupted attempt.'],
      ['studies','Reopen saved work','Studies lists saved drafts in this workspace. Reopen missing sources before editing. Open a draft to edit or review it. Newer unsaved work stays in the current tab. Drafts remain separate from the experiment data.'],
      ['design','Prepare a study','Fork the active run, set the scenario and controller, then compare one factor in Study. Keep traffic splits disjoint. Use Save draft for persistent local work. More contains import, export and reset. For transfer, use Review & jobs → Export definition. Check definition file can open it as a separate draft. A proposal can edit a draft but cannot start execution.'],
      ['plan','Check planned workloads','Simulated seconds describe traffic exposure. Real elapsed time and total disk usage are unknown until measured. Checkpoint validation and automatic final validation are counted separately. Review & jobs shows the planned workload. Choose Run locally and confirm to start. Reopen Execution for progress and recovery.']
    ];
    const glossary=[
      ['Episode, decision and stage','An episode is one simulation. At each decision the controller requests a stage, a group of movements that may receive green together. Safety timing can prevent a requested stage from taking effect immediately.'],
      ['Controller · PPO and MlpPolicy','Proximal Policy Optimization (PPO) trains a controller from recent experience. On-policy means it collects fresh examples with its current policy before the next update. MlpPolicy is a neural network that uses the selected observations to choose a request.'],
      ['Rollout and batch size','For one PPO learner, n_steps gives the decisions collected before an update. A minibatch cannot contain more samples than that rollout. With n_steps 6 and batch_size 32, only six examples are available at once. Check Study budget before starting.'],
      ['Policy inputs · traffic_v1','A policy uses the observations available at each decision. The traffic_v1 encoding changes each queue count q to q / (5 + q). Five vehicles become 0.5. The saved queue counts remain in vehicles. Check the exact features under Controller.'],
      ['Reward · queue_sum and queue_pln','The demo uses native queue_sum. It adds the negative lane queue counts every second during the decision (vehicle-seconds). The separate queue_pln reward divides the negative final queue by the actual decision duration (vehicles per second). With 2, 3 and 4 queued vehicles in successive seconds the scores are −9 and −4/3 respectively. Check the reward and interval together before comparing returns.'],
      ['Recording limit and disk space','A recording cap is a byte limit for each learner. Removing a cap still leaves the free-space reserve in force. Review Study before launch and Settings → Local resources for disk guidance. A blocked attempt cannot change its own cap.'],
      ['Discount and half-life','Discount (gamma) sets the weight of future rewards. Half-life expresses that decay in simulated seconds for full decision intervals. Shortening the interval at the same gamma puts more weight on near-term outcomes.'],
      ['Training, validation and evaluation','Training changes the model. Validation scores saved checkpoints. Evaluation measures the chosen checkpoint on traffic held out of both. Use separate traffic seeds for each split.'],
      ['Learner seeds and traffic seeds','Learner seeds (policy seeds) initialise separate training runs. Traffic seeds choose demand. Repeating 1,500 episodes with six traffic seeds still reuses six demand schedules.'],
      ['Checkpoint and attempt','A checkpoint is a saved learner state. Live activity can be ahead of the last save. Recovery starts a new attempt for the same job and may repeat work after the last usable checkpoint.'],
      ['Admission and completion','Both rates use scheduled trips as the denominator. The mean gives each traffic draw equal weight. Report counts alongside delay so missing trips do not make a controller look better.'],
      ['Time loss · veh·s','Total vehicle time lost relative to unobstructed travel. Compare equivalent demand, horizons and admissions. Lower is better.'],
      ['Mean queue · veh','Average number of queued vehicles during the episode. The small chart in the run library samples this measure separately for each run.'],
      ['Arrived / admitted / due','Trips completed, vehicles admitted to the network, and scheduled departures. A low arrival count can hide unfinished trips.'],
      ['Return','Sum of the training rewards for an episode. Reward definitions and time aggregation can differ. Compare traffic outcomes first.'],
      ['Paired difference','Subtract the reference from the learner for each matched traffic draw. The chosen metric determines whether a positive or negative difference favours the learner.'],
      ['Uncertainty','A tiny fixture with one learner cannot establish a reliable advantage. Inspect individual seeds, coverage and the evaluation protocol.']
    ];
    dialog.innerHTML=`<div class="wb-help-top"><h2 id="help-heading">Field guide</h2><button id="dismiss" aria-label="Close field guide">×</button></div>
      <p><a class="wb-how" target="_blank" rel="noopener" href="/guide">Open walkthrough ↗</a></p>
      <p class="sub">${read('shortcuts',true)?'Outside this guide, press <kbd>?</kbd> for help.'+(items.some(r=>!r.template)?' Use <kbd>/</kbd> to search recorded runs.':''):'Single-key shortcuts are off in Settings.'} Press <kbd>Esc</kbd> to close.</p>
      ${sections.map(([id,name,body])=>`<details ${id===section?'open':''}><summary>${name}</summary><p>${body}</p></details>`).join('')}
      <h3>Metric glossary</h3>${glossary.map(([name,body])=>'<details><summary>'+name+'</summary><p>'+body+'</p></details>').join('')}`;
    const search=document.createElement('input');
    search.type='search';search.placeholder='Search help';search.setAttribute('aria-label','Search field guide');
    search.className='wb-guide-search';
    const count=document.createElement('p');
    count.className='sub';count.setAttribute('role','status');
    dialog.querySelector('.wb-help-top').after(search,count);
    const topics=[...dialog.querySelectorAll('details')],initial=topics.map(d=>d.open);
    search.oninput=()=>{
      const query=search.value.trim().toLowerCase();
      topics.forEach((d,i)=>{
        const words=(d.querySelector('summary').textContent+' '+d.querySelector('p').textContent).toLowerCase().replaceAll('_',' ');
        const terms=query.split(/[^a-z0-9]+/).filter(Boolean);
        d.hidden=!!query&&!terms.every(term=>words.split(/[^a-z0-9]+/).some(word=>word.startsWith(term)));
        d.open=query?!d.hidden:initial[i];
      });
      const found=topics.filter(d=>!d.hidden).length;
      count.textContent=!query?'':found?found+(found===1?' matching topic':' matching topics'):'No match. Try “traffic”, “training” or “signal”.';
      dialog.querySelector('h3').hidden=!!query;
    };
    $('#dismiss').onclick=()=>dialog.close();dialog.showModal();dialog.scrollTop=0;
  }
  return {start,beginRun,studies:()=>navigate('studies'),results:()=>navigate('library'),
    shortcuts:(value)=>{if(typeof value==='boolean')persist('shortcuts',value);return read('shortcuts',true)},onTab,bindComparisonURL,jobs,layout,settings:()=>navigate('settings'),evidence,reviewDraft,notebook:(route='')=>navigate('notebook'+(route?'/'+route:'')),open:i=>navigate('inspect',i),obsolete:t=>t!==request,isStarter:i=>items[i]?.template===true,isPaged:i=>items[i]?.recording?.paged,prepareRun,pageInspector};
})();
