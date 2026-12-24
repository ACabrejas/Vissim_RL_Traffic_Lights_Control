/* Private planning exchange. Never submit this document to a sweep or worker. */
'use strict';
(function(global,study){
  const format='junctionrl.workbench.definition';
  const fields=[
    ['training.policy_seeds','Learner'],
    ['training.traffic_seeds','Training traffic'],
    ['validation.traffic_seeds','Validation traffic'],
    ['evaluation.traffic_seeds','Held-out traffic']
  ];
  const at=(obj,path)=>path.split('.').reduce((v,k)=>v?.[k],obj);
  function requireValue(ok,message,path='draft'){
    if(!ok)throw Object.assign(Error(message),{path});
  }
  function keys(obj,expected,place){
    requireValue(obj&&Object.getPrototypeOf(obj)===Object.prototype,place+' must be an object.');
    for(const key of Object.keys(obj))requireValue(expected.includes(key),'Unexpected '+place+'.'+key+'. Use explicit seeds only.');
    for(const key of expected)requireValue(Object.hasOwn(obj,key),'Missing '+place+'.'+key+'.');
  }
  function checkSeeds(base,variants){
    requireValue(Array.isArray(variants)&&variants.length>=1&&variants.length<=6,'Choose one to six variants.');
    for(const [i,v] of variants.entries()){
      const prior=new Set();
      for(const [path] of fields){
        const list=at(v?.config,path);
        const prefix='Variant '+(i+1)+' · '+path;
        requireValue(Array.isArray(list)&&list.length&&list.every(n=>Number.isSafeInteger(n)&&n>=0),
          prefix+' requires explicit integers.',path);
        requireValue(list.length===new Set(list).size,prefix+' contains duplicate seeds.',path);
        if(path!=='training.policy_seeds')for(const seed of list){
          requireValue(!prior.has(seed),prefix+' overlaps another traffic split at '+seed+'.',path);
          prior.add(seed);
        }
        const expected=at(base,path);
        requireValue(Array.isArray(expected)&&list.length===expected.length&&list.every((n,j)=>n===expected[j]),
          prefix+' changed. Preserve every seed in its original order.',path);
      }
    }
  }
  // Object key order has no meaning. Array order is part of the experiment.
  function canonical(obj){
    if(Array.isArray(obj))return '['+obj.map(canonical).join(',')+']';
    if(obj&&typeof obj==='object')return '{'+Object.keys(obj).sort().map(k=>JSON.stringify(k)+':'+canonical(obj[k])).join(',')+'}';
    return JSON.stringify(obj);
  }
  async function identity(variants,packageVersion){
    const scientific={format,version:1,packageVersion,configs:variants.map(v=>v.config)};
    const bytes=new TextEncoder().encode(canonical(scientific));
    const digest=await global.crypto.subtle.digest('SHA-256',bytes);
    return Array.from(new Uint8Array(digest),n=>n.toString(16).padStart(2,'0')).join('');
  }
  async function define(draft,variants,packageVersion){
    study.checkDraft(draft);
    checkSeeds(draft.config,variants);
    requireValue(typeof packageVersion==='string'&&packageVersion.length,'Missing package version.');
    requireValue(variants.length===draft.comparison.values.length+1,'Variant count differs from the study.');
    const doc={format,version:1,execution:'planning-only',packageVersion,seedMode:'explicit',
      comparison:structuredClone(draft.comparison),variants:structuredClone(variants)};
    doc.definitionId=await identity(doc.variants,packageVersion);
    requireValue(new TextEncoder().encode(JSON.stringify(doc)).length<=262144,
      'Definition exceeds 256 KiB. Reduce the number of alternatives or seeds.');
    return doc;
  }
  // Rebuild under the new local reference. Never inherit another operator's draft
  // identity, execution preferences, output paths or local source identifier.
  async function open(doc,source,packageVersion,validate){
    requireValue(doc?.format===format,'Choose a portable definition. Drafts, resolved plans and sweeps use different formats.');
    keys(doc,['format','version','execution','packageVersion','seedMode','comparison','variants','definitionId'],'definition');
    requireValue(doc.version===1,'Unsupported definition version.');
    requireValue(doc.execution==='planning-only','Only planning documents can be opened here.');
    requireValue(doc.packageVersion===packageVersion,'Package version differs. Check compatibility before restoring.');
    requireValue(doc.seedMode==='explicit','Derived seed counts cannot reproduce explicit study seeds.');
    checkSeeds(doc.variants?.[0]?.config,doc.variants);
    for(const v of doc.variants)keys(v,['label','config'],'variant');
    requireValue(typeof doc.definitionId==='string'&&/^[0-9a-f]{64}$/.test(doc.definitionId),'Invalid definition ID.');
    const draft=study.checkDraft({schema:1,id:global.crypto.randomUUID(),source,revision:1,workers:1,
      name:'Imported · '+doc.definitionId.slice(0,10),comparison:doc.comparison,config:doc.variants[0].config});
    requireValue(doc.variants.length===draft.comparison.values.length+1,'Variant count differs from the study.');
    const result=await validate(draft);
    if(result.errors.length)throw Error('Package validation failed. '+result.errors[0].message);
    const local=await define(draft,result.variants,packageVersion);
    for(const [i,v] of doc.variants.entries()){
      const difference=study.diff(local.variants[i],v)[0];
      requireValue(!difference,'Variant '+(i+1)+' differs after validation at '+difference?.path+'.');
    }
    requireValue(local.definitionId===doc.definitionId,'Definition ID differs. The experiment or its seed order changed.');
    return draft;
  }
  function difference(expected,doc){
    for(let i=0;i<Math.max(expected.variants.length,doc.variants.length);i++){
      const a=expected.variants[i],b=doc.variants[i];
      if(!a||!b)return 'variant count';
      const diff=study.diff(a.config,b.config)[0];
      if(diff)return 'variant '+(i+1)+' · '+diff.path;
    }
    return '';
  }
  // Pure read model for future result receipts. Caller supplies durable identities.
  // Opening, closing or losing contact with a view never creates a receipt.
  function recordAttempt(previous,receipt){
    const {definitionId,jobId,attemptId,predecessor,target,handle,observedAt,state}=receipt;
    requireValue([definitionId,jobId,attemptId,target,handle,state].every(v=>typeof v==='string'&&v.trim())
      &&typeof observedAt==='string'&&Number.isFinite(Date.parse(observedAt)),'Incomplete attempt receipt.');
    const attempts=previous?.attempts||[];
    requireValue(!previous||(previous.definitionId===definitionId&&previous.jobId===jobId),
      'Retry must keep the experiment and persistent job.');
    requireValue((predecessor??null)===(attempts.at(-1)?.attemptId??null),'Invalid attempt predecessor.');
    requireValue(!attempts.some(a=>a.attemptId===attemptId),'Attempt ID already recorded.');
    return {definitionId,jobId,attempts:[...structuredClone(attempts),
      {attemptId,predecessor:predecessor??null,target,handle,observedAt,state}]};
  }
  function lastKnown(job){
    const attempt=job?.attempts?.at(-1);
    return {definitionId:job?.definitionId??null,jobId:job?.jobId??null,attemptId:attempt?.attemptId??null,
      lastState:attempt?.state??'unknown',observedAt:attempt?.observedAt??null};
  }
  const api=Object.freeze({fields,at,checkSeeds,identity,define,open,difference,recordAttempt,lastKnown});
  if(typeof module!=='undefined')module.exports=api;else global.Portable=api;
})(globalThis,typeof module!=='undefined'?require('./study.js'):Study);
