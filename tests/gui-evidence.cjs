'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
global.crypto ??= require('node:crypto').webcrypto;
const asset = name => require(require('node:path').join(process.cwd(), name));
const Study=asset('study.js'), P=asset('portable.js'), C=asset('compare.js'), curves=asset('curves.js');
const source=()=>({
  schema:1,name:'Paired intervals',id:'review',source:'first-machine',revision:3,workers:4,
  comparison:{path:'environment.decision_s',values:[6]},
  config:{
    environment:{kind:'junction',scenario:'protected_cross',duration_s:108,decision_s:9},
    algorithm:{name:'ppo',inputs:'traffic_v1',device:'cpu'},
    training:{policy_seeds:[11,12,13],traffic_seeds:[101,102,103,104,105,106],episodes:6,checkpoint_every_episodes:2},
    validation:{traffic_seeds:[23]},evaluation:{traffic_seeds:[24,25]}
  }
});
const version='0.2.1';
const define=(draft=source())=>P.define(draft,Study.variants(draft),version);
const validate=draft=>({variants:Study.variants(draft),errors:[]});
const reopen=doc=>P.open(JSON.parse(JSON.stringify(doc)),'second-machine',version,validate);
test('A relocated definition reproduces the two full variant configs and all seed lists',async()=>{
  const d=source(),doc=await define(d),restored=await reopen(doc);
  assert.equal(doc.execution,'planning-only');
  assert.equal(doc.variants.length,2);
  assert.deepEqual(doc.variants.map(v=>v.config.environment.decision_s),[9,6]);
  assert.deepEqual(Study.variants(restored),Study.variants(d));
  assert.equal(restored.source,'second-machine');
  assert.notEqual(restored.id,d.id);
  assert.equal(restored.workers,1);
  assert.equal(Study.summary(doc.variants).decisions,540);
  assert.deepEqual(await define(restored),doc);
});
test('Unsorted nonconsecutive seed order survives relocation including zero',async()=>{
  const d=source();
  d.config.training.policy_seeds=[98,0,11];
  d.config.training.traffic_seeds=[2000,440,0,891,300,45];
  d.config.validation.traffic_seeds=[325,12];
  d.config.evaluation.traffic_seeds=[11,2];
  assert.deepEqual((await reopen(await define(d))).config,d.config);
});
test('Names, worker limits, source and destination are outside scientific identity',async()=>{
  const d=source(),doc=await define(d);
  const other={...d,workers:12,name:'Renamed',revision:9,source:'new-location',id:'different'};
  assert.deepEqual(await define(other),doc);
  const resourceA={definition:doc,target:'a',workers:3},resourceB={...resourceA,target:'b',workers:7};
  assert.equal(resourceA.definition.definitionId,resourceB.definition.definitionId);
  assert(!('workers' in doc||'source' in doc||'target' in doc));
});
test('Scientific edits change identity, ordering of object keys does not',async()=>{
  const d=source(),original=await define(d);
  d.config.algorithm={device:'cpu',inputs:'traffic_v1',name:'ppo'};
  assert.equal((await define(d)).definitionId,original.definitionId);
  d.config.training.policy_seeds.reverse();
  const swapped=await define(d);
  assert.notEqual(swapped.definitionId,original.definitionId);
  assert.match(P.difference(swapped,original),/training.policy_seeds/);
  d.comparison.values=[12];
  const altered=await define(d);
  assert.notEqual(swapped.definitionId,altered.definitionId);
  assert.match(P.difference(swapped,altered),/environment.decision_s/);
});
test('Reject a changed value, list reordering, a missing split or a removed variant',async()=>{
  for(const change of [c=>c.training.policy_seeds[1]=60,c=>c.evaluation.traffic_seeds.reverse(),c=>delete c.validation]){
    const doc=await define();
    change(doc.variants[1].config);
    await assert.rejects(reopen(doc),/Variant 2/);
  }
  const doc=await define();
  doc.variants.pop();
  await assert.rejects(reopen(doc),/Variant count/);
});
test('No silent conversion to or from derived sweeps, review plans or unknown versions',async()=>{
  const doc=await define();
  for(const bad of [{seed:1,root:'here',tasks:[]},{schema:1,draft:source(),variants:doc.variants},
    {...doc,seedMode:'counts'},{...doc,seed_counts:{policies:3}},{...doc,version:2},
    {...doc,packageVersion:'2.0.0'},{...doc,execution:'run'}]){
    await assert.rejects(reopen(bad));
  }
  doc.variants[1].config.seed_counts={policies:3};
  await assert.rejects(reopen(doc),/seed_counts/);
});
test('Validation changes or a consistent but tampered set of values cannot pass',async()=>{
  const doc=await define();
  await assert.rejects(P.open(doc,'source',version,()=>({errors:[{message:'unsupported setting'}]})),/unsupported setting/);
  for(const v of doc.variants)v.config.training.traffic_seeds.reverse();
  await assert.rejects(reopen(doc),/Definition ID differs/);
});
test('No duplicates or leakage across traffic phases',async()=>{
  const d=source();
  d.config.evaluation.traffic_seeds=[24,24];
  await assert.rejects(define(d),/duplicate/);
  d.config.evaluation.traffic_seeds=[23,25];
  await assert.rejects(define(d),/overlap/);
});
test('Opt-in references and seeded dropout survive definition transfer and count only affected comparisons',async()=>{
  const d=source(),legacy=await define(d);
  assert.equal(Study.summary(legacy.variants).referenceEpisodes,8);
  d.config.evaluation.reference_controllers={detector_actuated:{gap_s:3,detector_distance_m:25},
    max_pressure:{links:[['iN_0','oS_0',1,1]]}};
  d.config.evaluation.detector_dropout={lane_id:'iN_0',seed:9,start_s:18,end_s:72,duration_s:18,fallback:0};
  const doc=await define(d);
  assert.notEqual(doc.definitionId,legacy.definitionId);
  assert.deepEqual((await reopen(doc)).config.evaluation,d.config.evaluation);
  assert.equal(Study.summary(doc.variants).evaluationEpisodes,24);
  assert.equal(Study.summary(doc.variants).referenceEpisodes,24);
  assert.deepEqual(legacy.variants[0].config.evaluation,{traffic_seeds:[24,25]});
});

function matched(){
  return Study.variants(source()).map(({config},index)=>{
    config.environment.demand='arterial';
    config.environment.reward='queue_sum';
    const learner={algorithm:'ppo',seed:11,checkpoint:'episode-6',episodes:6};
    const final=[24,25].map((traffic_seed,i)=>{
      const common={routes_sha256:String(i).repeat(64),scheduled:15,inserted:12,arrived:8};
      return {...common,traffic_seed,checkpoint:learner.checkpoint,vehicle_time_loss_s:100+i,
        baselines:{fixed:{...common,vehicle_time_loss_s:index?120:90},queue:{...common,vehicle_time_loss_s:80}}};
    });
    return {source:'variant-'+index,config,learner,final};
  });
}
const metric='vehicle_time_loss_s';
test('The same routes can yield different reference values for each interval',()=>{
  const runs=matched();
  runs[1].final.reverse();
  const model=C.assess(runs);
  assert.equal(model.paired,true);
  assert.deepEqual(model.unverified,[]);
  assert.deepEqual(C.aggregate(model,metric,'fixed').map(row=>row.delta),[10.5,-19.5]);
  assert.deepEqual(C.findings(model,metric,'fixed').map(flag=>flag.index),[1]);
  assert.match(C.csv(model,metric,'fixed'),/Matched/);
});
test('Incomplete, stale and mismatched evidence withholds the paired mean and delta',()=>{
  for(const mutate of [
    r=>r.final.pop(), r=>r.final[0].checkpoint='old',
    r=>r.final[0].routes_sha256='a'.repeat(64),
    r=>r.final[0].baselines.fixed.routes_sha256='wrong',
    r=>r.final[0].scheduled++,
    r=>r.config.training.traffic_seeds.push(24)
  ]){
    const runs=matched();
    mutate(runs[1]);
    const model=C.assess(runs);
    assert.equal(model.paired,false);
    assert.equal(C.aggregate(model,metric,'fixed')[0].actual,null);
    assert.equal(C.aggregate(model,metric,'fixed',24)[0].delta,null);
    assert.match(C.csv(model,metric,'fixed'),/Pairing unavailable/);
  }
});
test('A missing digest preserves descriptive differences with an explicit qualification',()=>{
  const runs=matched();
  delete runs[1].final[0].baselines.queue.routes_sha256;
  const model=C.assess(runs);
  assert.equal(model.paired,true);
  assert.deepEqual(model.unverified,[24]);
  assert.match(C.csv(model,metric,'fixed',24),/Unverified/);
  assert.doesNotMatch(C.csv(model,metric,'fixed',25),/Unverified/);
});
test('Different routes suppress return comparisons and absent recordings have no link',()=>{
  const runs=matched();
  runs.forEach((r,i)=>r.training=[{episode:1,traffic_seed:101,routes_sha256:String(i).repeat(64)}]);
  assert.equal(curves.guard(runs,'training').warnings.some(w=>w.includes('routes differ')),true);
  assert.equal(curves.episodeState({recording:{available:true},availableEpisodes:[1]},2,true),'Episode not recorded');
});
