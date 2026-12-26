/* Deterministic planning only. All saved configurations still pass through the package adapter. */
'use strict';
const Study = (() => {
  const factors = ['environment.decision_s', 'environment.duration_s', 'environment.reward',
    'environment.demand', 'algorithm.inputs', 'training.episodes'];
  const integerFields = new Set(['environment.decision_s', 'environment.duration_s',
    'training.episodes', 'training.checkpoint_every_episodes',
    'training.recording.every_episodes', 'training.recording.byte_limit']);
  const seedFields = ['training.policy_seeds', 'training.traffic_seeds',
    'validation.traffic_seeds', 'evaluation.traffic_seeds'];
  const nameFields = new Set(['environment.scenario', 'environment.reward', 'environment.demand',
    'algorithm.name', 'algorithm.inputs', 'training.recording.profile']);
  const labels = {
    'environment.duration_s':'Episode length','environment.decision_s':'Decision interval',
    'training.episodes':'Episodes per learner','training.checkpoint_every_episodes':'Save every',
    'training.recording.every_episodes':'Record every','training.recording.byte_limit':'Recording cap',
    'environment.scenario':'Junction','environment.reward':'Reward','environment.demand':'Demand profile',
    'algorithm.name':'Algorithm','algorithm.inputs':'Network input','training.recording.profile':'Recording detail',
    'training.policy_seeds':'Learner seeds','training.traffic_seeds':'Training traffic',
    'validation.traffic_seeds':'Validation traffic','evaluation.traffic_seeds':'Held-out traffic'
  };
  const isObject = obj => obj !== null && typeof obj === 'object' && Object.getPrototypeOf(obj) === Object.prototype;
  const read = (obj,path) => path.split('.').reduce((o,key)=>o?.[key],obj);
  const copy = value => structuredClone(value);

  function expect(ok,path,message) {
    if (!ok) throw Object.assign(new Error(message),{path});
  }
  function fields(obj,path,required,optional=[]) {
    expect(isObject(obj),path,'Expected an object for '+path+'.');
    for (const key of required) expect(Object.hasOwn(obj,key),path,'Missing field '+path+'.'+key+'.');
    const allowed = [...required,...optional];
    for (const key of Object.keys(obj)) expect(allowed.includes(key),path,'Unknown field '+path+'.'+key+'.');
  }
  function text(value,path,max=256) {
    expect(typeof value === 'string' && value.trim() && value.length <= max &&
      !/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/.test(value),path,'Enter valid text for '+path+'.');
  }
  function safeTree(value,path,depth=0) {
    expect(depth < 16,path,'Nested structure is too deep.');
    if (Array.isArray(value)) {
      expect(value.length <= 10000,path,'Reduce the number of entries in '+path+'.');
      value.forEach(item=>safeTree(item,path,depth+1));
    } else if (isObject(value)) {
      for (const [key,item] of Object.entries(value)) {
        expect(!['__proto__','constructor','prototype'].includes(key),path,'Unsafe field name.');
        safeTree(item,path+'.'+key,depth+1);
      }
    } else {
      expect(value === null || typeof value === 'boolean' || typeof value === 'string' ||
        Number.isFinite(value),path,'Expected JSON data in '+path+'.');
    }
  }
  function setting(path,value) {
    if (integerFields.has(path)) {
      expect(Number.isSafeInteger(value)&&value>0,path,'Enter a whole number of 1 or more for '+labels[path]+'.');
    } else if (nameFields.has(path)) {
      expect(typeof value === 'string' && /^[a-zA-Z0-9_-]{1,100}$/.test(value),path,'Choose a listed option for '+labels[path]+'.');
    } else if (seedFields.includes(path)) {
      expect(Array.isArray(value) && value.every(Number.isSafeInteger),path,'Enter whole numbers separated by commas in '+labels[path]+'.');
      expect(value.length <= (path==='training.policy_seeds'?256:10000),path,'This seed list exceeds the local planning limit.');
    } else {
      expect(false,path,'Unsupported proposal field '+path+'.');
    }
  }

  // Structural checks belong here. Scientific constraints and package defaults live in normalize().
  function checkDraft(d) {
    fields(d,'draft',['schema','id','name','source','revision','config','comparison','workers']);
    expect(d.schema===1,'schema','Unsupported draft version.');
    text(d.id,'id'); text(d.name,'name'); text(d.source,'source',2048);
    expect(Number.isSafeInteger(d.revision) && d.revision>=0 && d.revision<Number.MAX_SAFE_INTEGER,
      'revision','Invalid draft revision.');
    expect(Number.isSafeInteger(d.workers) && d.workers>0,'workers','Choose at least one worker.');
    const c=d.config;
    fields(c,'config',['environment','algorithm','training','validation','evaluation']);
    fields(c.environment,'environment',['kind','scenario','duration_s'],
      ['decision_s','reward','demand','composition','pedestrians','reward_parameters','interval_reward','stage_indices','fixed_green_s','signal_timing',
       'observation_profile','reward_combination']);
    expect(c.environment.kind==='junction','environment.kind','The designer currently supports junctions. Choose a junction preset or use the command-line experiment for a corridor.');
    fields(c.algorithm,'algorithm',['name'],['parameters','device','inputs']);
    fields(c.training,'training',['policy_seeds','traffic_seeds','episodes','checkpoint_every_episodes'],
      ['tensorboard','recording']);
    fields(c.validation,'validation',['traffic_seeds']);
    fields(c.evaluation,'evaluation',['traffic_seeds'],['reference_controllers','detector_dropout']);
    if (Object.hasOwn(c.evaluation,'reference_controllers')) {
      const references=c.evaluation.reference_controllers;
      fields(references,'evaluation.reference_controllers',[],['webster','detector_actuated','max_pressure']);
      for (const [id,settings] of Object.entries(references))
        expect(isObject(settings),'evaluation.reference_controllers.'+id,'Expected reference settings.');
    }
    if (Object.hasOwn(c.evaluation,'detector_dropout'))
      fields(c.evaluation.detector_dropout,'evaluation.detector_dropout',
        ['lane_id','seed','start_s','end_s','duration_s','fallback']);
    if (Object.hasOwn(c.training,'recording'))
      fields(c.training.recording,'training.recording',[],['profile','every_episodes','byte_limit']);
    if (Object.hasOwn(c.algorithm,'parameters')){
      expect(isObject(c.algorithm.parameters),'algorithm.parameters','Expected controller parameters.');
      for(const [key,value] of Object.entries(c.algorithm.parameters))
        expect(value!=='invalid number','algorithm.parameters.'+key,'Enter a complete number or clear the field for the default.');
    }
    if (Object.hasOwn(c.algorithm,'device')) text(c.algorithm.device,'algorithm.device');
    if (Object.hasOwn(c.training,'tensorboard'))
      expect(typeof c.training.tensorboard==='boolean','training.tensorboard','TensorBoard must be true or false.');
    for (const path of [...seedFields,...integerFields,...nameFields]) {
      const value=read(c,path);
      if (path==='environment.demand' && isObject(value)) {
        expect(Object.keys(value).length>0&&Object.keys(value).every(arm=>/^[A-Z]{1,5}$/.test(arm)),path,
          'Use named approaches for custom demand.');
        for(const [arm,list] of Object.entries(value)){
          expect(Array.isArray(list)&&list.length&&list.every(v=>Number.isInteger(v)&&v>=0&&v<=3600),
            path+'.'+arm,'Use hourly rates from 0 to 3,600, separated by commas.');
          expect(list.length===value.N?.length,path+'.'+arm,'Use the same number of periods on all four approaches.');
        }
      } else if (value!==undefined) setting(path,value);
    }
    safeTree(d,'draft');
    checkComparison(d);
    return copy(d);
  }

  function checkComparison(draft) {
    const comparison=draft.comparison;
    fields(comparison,'comparison',['path','values']);
    const {path,values}=comparison;
    expect(Array.isArray(values) && values.length<=5,'comparison.values','Choose at most five alternatives.');
    expect(factors.includes(path) || (path==='' && !values.length),
      'comparison.path','Choose a supported comparison factor.');
    const seen=new Set([read(draft.config,path) ?? (path==='environment.decision_s'?3:undefined)]);
    for (const value of values) {
      try { setting(path,value) } catch (error) { error.path='comparison.values'; throw error }
      expect(!seen.has(value),'comparison.values','Alternative values must differ from each other and the baseline.');
      seen.add(value);
    }
  }
  function write(config,path,value) {
    const keys=path.split('.');
    const field=keys.pop();
    const parent=keys.reduce((obj,key)=>obj?.[key],config);
    expect(isObject(parent),path,'Enable '+keys.join('.')+' before editing this field.');
    parent[field]=copy(value);
    if(path==='environment.decision_s'&&config.environment.interval_reward&&config.algorithm.parameters)
      delete config.algorithm.parameters.gamma;
  }
  function variants(draft) {
    checkComparison(draft);
    const rows=[{label:'Baseline',config:copy(draft.config)}];
    draft.comparison.values.forEach((value,i)=>{
      const config=copy(draft.config);
      write(config,draft.comparison.path,value);
      rows.push({label:'Variant '+(i+1),config});
    });
    return rows;
  }

  // Targets use complete episodes. A rollout can delay a save or overshoot the target.
  function summary(variants,exposure) {
    const rows=[],jobs=[];
    for (const [index,{label,config}] of variants.entries()) {
      const effective=exposure?.[index];
      const {training:t,environment:e}=config;
      const duration=e.duration_s, interval=e.decision_s??3;
      for (const [path,n] of [['environment.duration_s',duration],['environment.decision_s',interval],
        ['training.episodes',t.episodes],['training.checkpoint_every_episodes',t.checkpoint_every_episodes]]) {
        expect(Number.isSafeInteger(n)&&n>0,path,'Enter a whole number of 1 or more for '+labels[path]+'.');
      }
      const runs=t.policy_seeds.length;
      const product=(n,count)=>n===null?null:n*count;
      const steps=effective?effective.episode.decisions:Math.ceil(duration/interval);
      const checkpoints=effective?effective.checkpoints.count_per_learner:Math.ceil(t.episodes/t.checkpoint_every_episodes);
      const perLearnerEpisodes=effective?effective.training.completed_episodes_per_learner:t.episodes;
      const perLearnerSeconds=effective?effective.training.simulated_s_per_learner:t.episodes*duration;
      const perLearnerDecisions=effective?effective.training.decisions_per_learner:t.episodes*steps;
      const finalValidationEpisodes=effective?effective.validation.final.episodes:runs*config.validation.traffic_seeds.length;
      const validationEpisodes=effective?effective.validation.retained_checkpoints.episodes:checkpoints*finalValidationEpisodes;
      const draws=config.evaluation.traffic_seeds.length;
      const conditions=config.evaluation.detector_dropout?2:1;
      const enabledReferences=Object.keys(config.evaluation.reference_controllers??{});
      const references=2+enabledReferences.length;
      const dropoutReferences=1+Number(enabledReferences.includes('max_pressure'));
      const evaluationEpisodes=effective?effective.evaluation.learned.episodes:runs*draws*conditions;
      // Each reference is shared by the learners in a single variant.
      const referenceEpisodes=effective?effective.evaluation.total.episodes-evaluationEpisodes:
        (references+(conditions-1)*dropoutReferences)*draws;
      const recordingBytes=t.recording?runs*(t.recording.byte_limit??0):0;
      const uncappedRecording=!!t.recording&&t.recording.byte_limit===undefined;
      rows.push({label,steps,checkpoints,runs,episodes:product(perLearnerEpisodes,runs),
        seconds:product(perLearnerSeconds,runs),decisions:product(perLearnerDecisions,runs),
        validationEpisodes,validationSeconds:product(validationEpisodes,duration),
        finalValidationEpisodes,finalValidationSeconds:finalValidationEpisodes*duration,
        evaluationEpisodes,evaluationSeconds:evaluationEpisodes*duration,
        referenceEpisodes,referenceSeconds:referenceEpisodes*duration,recordingBytes,uncappedRecording});
      for (const seed of t.policy_seeds)
        jobs.push({variant:label,seed,episodes:perLearnerEpisodes,seconds:perLearnerSeconds,decisions:perLearnerDecisions});
    }
    const totals={rows,jobs,sharedExposure:Array.isArray(exposure)};
    for (const key of ['runs','episodes','seconds','decisions','validationEpisodes','validationSeconds',
      'finalValidationEpisodes','finalValidationSeconds','evaluationEpisodes','evaluationSeconds',
      'referenceEpisodes','referenceSeconds','recordingBytes']) {
      totals[key]=rows.some(row=>row[key]===null)?null:rows.reduce((n,r)=>n+r[key],0);
      expect(totals[key]===null||Number.isSafeInteger(totals[key])&&totals[key]>=0,
        key==='recordingBytes'?'training.recording.byte_limit':'training.episodes','Workload exceeds the planning range.');
    }
    totals.explicitRecordingBytes=totals.recordingBytes;
    totals.uncappedRecording=rows.some(row=>row.uncappedRecording);
    if(totals.uncappedRecording)totals.recordingBytes=null;
    return totals;
  }

  function diff(before,after) {
    const result=[];
    function walk(a,b,path) {
      if (a===b) return;
      if (isObject(a)&&isObject(b)) {
        const keys=new Set([...Object.keys(a),...Object.keys(b)]);
        for (const k of [...keys].sort()) walk(a[k],b[k],path?path+'.'+k:k);
      } else if (Array.isArray(a)&&Array.isArray(b)&&JSON.stringify(a)===JSON.stringify(b)) {
        return;
      } else result.push({path,before:copy(a),after:copy(b)});
    }
    walk(before,after,'');
    return result;
  }

  function proposal(draft,p) {
    fields(p,'proposal',['schema','draftId','revision','author','reason','changes']);
    expect(p.schema===1,'schema','Unsupported proposal version.');
    expect(p.draftId===draft.id && p.revision===draft.revision,'revision',
      'Stale proposal. Request a proposal for this draft and revision.');
    text(p.author,'author'); text(p.reason,'reason',2000);
    expect(isObject(p.changes) && Object.keys(p.changes).length,'changes','Include at least one proposed change.');
    const result=copy(draft);
    for (const [path,value] of Object.entries(p.changes)) {
      setting(path,value);
      write(result.config,path,value);
    }
    expect(diff(draft.config,result.config).length,'changes','The proposal leaves the draft unchanged.');
    result.revision++;
    return checkDraft(result);
  }
  return Object.freeze({variants,summary,diff,proposal,checkDraft});
})();
if (typeof module !== 'undefined') module.exports=Study;
