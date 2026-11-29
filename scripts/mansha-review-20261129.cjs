'use strict';
/** Read-only replay of a pinned public snapshot; no model or ticket writes. */

function variant(r,mode,id){return r.modes.find(m=>m.name===mode).variants.find(v=>v.id===id).tickets;}
function pick(r,mode,id){return variant(r,mode,id).slice();}
function settle(r,tickets){const outcomes=new Map(r.evaluation.actual.map(a=>[a.key,a.payout])); const keys=[...new Set(tickets)];let pay=keys.reduce((s,k)=>s+(outcomes.get(k)||0),0);return {rid:r.race_id,date:r.date,n:keys.length,stake:keys.length*100,pay,hit:pay>0,high:keys.some(k=>(outcomes.get(k)||0)>=10000)};}
function summary(v){let b=v.filter(x=>x.stake>0);let stake=b.reduce((s,x)=>s+x.stake,0),pay=b.reduce((s,x)=>s+x.pay,0);let sorted=[...b].sort((a,b)=>b.pay-a.pay||a.rid.localeCompare(b.rid));const ex=k=>{let z=sorted.slice(k),ss=z.reduce((s,x)=>s+x.stake,0);return ss?z.reduce((s,x)=>s+x.pay,0)/ss*100:null;};return {races:b.length,stake,pay,net:pay-stake,hits:b.filter(x=>x.hit).length,highHits:b.filter(x=>x.high).length,hitRate:b.length?100*b.filter(x=>x.hit).length/b.length:null,roi:stake?100*pay/stake:null,withoutTop1:ex(1),withoutTop3:ex(3),withoutTop5:ex(5),gami:b.filter(x=>x.hit&&x.pay<x.stake).length,days:new Set(b.map(x=>x.date)).size};}

const configs=[
 ['T_C_all','展開C・全対象',r=>pick(r,'tactical','C')],
 ['T_C_high','展開C・高リスクのみ',r=>r.risk.priority?pick(r,'tactical','C'):[]],
 ['B_B_high','能力B・高リスクのみ',r=>r.risk.priority?pick(r,'baseline','B'):[]],
 ['T_C_noC7','展開C・チャレンジ除外',r=>r.cat!=='C7'?pick(r,'tactical','C'):[]],
 ['T_C_high_noC7','展開C・高リスク＋チャレンジ除外',r=>r.risk.priority&&r.cat!=='C7'?pick(r,'tactical','C'):[]],
 ['hybrid','7車は展開C／9車は展開A',r=>pick(r,'tactical',r.cars===9?'A':'C')],
 ['hybrid_high','車立て別方式＋高リスクのみ',r=>r.risk.priority?pick(r,'tactical',r.cars===9?'A':'C'):[]],
 ['intersection','能力Cと展開Cの共通買い目だけ',r=>{let b=new Set(pick(r,'baseline','C'));return pick(r,'tactical','C').filter(x=>b.has(x));}],
 ['union','能力Cと展開Cの和集合',r=>[...new Set([...pick(r,'baseline','C'),...pick(r,'tactical','C')])]],
 ['union_high','C和集合・高リスクのみ',r=>r.risk.priority?[...new Set([...pick(r,'baseline','C'),...pick(r,'tactical','C')])]:[]],
 ['agree_race','Cの4点が完全一致したレースのみ',r=>{let b=new Set(pick(r,'baseline','C'));let t=pick(r,'tactical','C');return t.every(x=>b.has(x))?t:[];}],
 ['mid_risk','展開C・高リスク25〜10%層',r=>r.risk.band==='上位25%'?pick(r,'tactical','C'):[]]
];
configs.push(['top10_C','展開C・上位10%のみ',r=>r.risk.band==='上位10%'?pick(r,'tactical','C'):[]]);
configs.push(['top10_C_noC7','展開C・上位10%＋チャレンジ除外',r=>r.risk.band==='上位10%'&&r.cat!=='C7'?pick(r,'tactical','C'):[]]);

function analyze(data){
 const rows=data.rows.filter(r=>r.evaluation?.status==='evaluated'),dev=rows.filter(r=>r.date<='2026-11-22'),test=rows.filter(r=>r.date>='2026-11-23');
 const checks=[];for(const r of rows)for(const mode of ['baseline','tactical'])for(const id of ['A','B','C']){const v=settle(r,pick(r,mode,id)),old=r.evaluation.by_mode[mode][id];if(v.stake!==old.stake||v.pay!==old.payout||v.hit!==old.hit)checks.push(r.race_id);}
 let state=634;function rng(){state=(Math.imul(state,1664525)+1013904223)>>>0;return state/4294967296;}
 function bootstrap(v){const days=[...new Set(v.map(x=>x.date))],groups=days.map(d=>v.filter(x=>x.date===d));let vals=[];for(let i=0;i<5000;i++){let s=0,p=0;for(let j=0;j<days.length;j++){const g=groups[Math.floor(rng()*days.length)];s+=g.reduce((a,b)=>a+b.stake,0);p+=g.reduce((a,b)=>a+b.pay,0);}if(s)vals.push(100*p/s);}vals.sort((a,b)=>a-b);return [vals[Math.floor(.025*vals.length)],vals[Math.floor(.975*vals.length)]];}
 const all=data.summary.by_variant['tactical/C'],c7=data.by_category.C7.by_variant['tactical/C'],b=data.summary.by_variant['tactical/B'];
 const marginal=rows.map(r=>{const c=new Set(pick(r,'tactical','C'));return settle(r,pick(r,'tactical','B').filter(k=>!c.has(k)));});
 return {schema:'tk-mansha-review-20261129/v1',source:{git_blob_sha:'0538c373ac21cc5352af10b09f2f529eea2d7fc8',generated_at:data.generated_at,detail_from:data.detail_from,aggregate_races:data.summary.evaluated,detail_evaluated:rows.length,development:{from:'2026-11-16',through:'2026-11-22',races:dev.length},confirmation:{from:'2026-11-23',through:'2026-11-28',races:test.length},pending:data.summary.pending},caveats:['Exploratory comparison of 14 rules; no selection-adjusted significance or prospective proof claimed.','The source has 51 pending results, including Nov29; they are excluded, never counted as losses.','Aggregate covers1043 races; detailed policy replay covers702 only; do not pool these denominators.','Maximum payout removal removes both payout and stake for the same purchased race; ties by race_id.','Day-block percentile bootstrap uses5000 replicates, seed634; 13 and6 days give imprecise uncertainty.','Actual pre-race odds are absent; no EV or >=100x price filter is evaluated.'],reconciliation_errors:checks,aggregate:data.summary,risk_high:data.risk_high,by_category:data.by_category,full_exclude_challenge:{races:all.races-c7.races,stake:all.stake-c7.stake,pay:all.payout-c7.payout,roi:100*(all.payout-c7.payout)/(all.stake-c7.stake),withoutTop1:100*(all.payout-c7.payout-all.payout_top)/(all.stake-c7.stake-all.stake_top)},marginal_third:{aggregate:{stake:b.stake-all.stake,pay:b.payout-all.payout,roi:100*(b.payout-all.payout)/(b.stake-all.stake)},detail:summary(marginal)},candidates:configs.map(([id,label,fn])=>({id,label,development:summary(dev.map(r=>settle(r,fn(r)))),confirmation:summary(test.map(r=>settle(r,fn(r)))),all:summary(rows.map(r=>settle(r,fn(r))))})),bootstrap:configs.filter(([id])=>['T_C_all','T_C_noC7','T_C_high_noC7','top10_C','top10_C_noC7','B_B_high','hybrid_high'].includes(id)).map(([id,label,fn])=>({id,all:bootstrap(rows.map(r=>settle(r,fn(r)))),confirmation:bootstrap(test.map(r=>settle(r,fn(r))))})),late_under_5min:rows.filter(r=>Date.parse(r.cutoff)-Date.parse(r.saved_at)<300000).map(r=>r.race_id),timing_sensitivity:configs.filter(([id])=>['T_C_all','T_C_noC7','top10_C_noC7'].includes(id)).map(([id,label,fn])=>({id,confirmation:summary(test.filter(r=>Date.parse(r.cutoff)-Date.parse(r.saved_at)>=300000).map(r=>settle(r,fn(r))))})),automatic_adoption:false};
}

module.exports={analyze};
if(require.main===module){
 const fs=require('node:fs'),crypto=require('node:crypto');
 const raw=fs.readFileSync(process.argv[2]||'data/routed_history/mansha_shadow_evaluation.json');
 const sha=crypto.createHash('sha1').update(Buffer.from('blob '+raw.length+'\0')).update(raw).digest('hex');
 if(sha!=='0538c373ac21cc5352af10b09f2f529eea2d7fc8')throw Error('Input snapshot differs from this review; use the pinned Git blob');
 const result=analyze(JSON.parse(raw));
 if(result.reconciliation_errors.length)throw Error('Saved evaluations do not reconcile');
 console.log(JSON.stringify(result,null,2));
}
