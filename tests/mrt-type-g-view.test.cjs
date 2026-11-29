'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),{assess,settlement}=require('../js/mrt-type-g-view.js');
const fixture=JSON.parse(fs.readFileSync('tests/fixtures/mrt-type-g.json'));
const x=()=>structuredClone(fixture),base=x(),p=base.item.comparison_plans.G,at=Date.parse(p.generated_at)+1000;
assert.equal(assess(base.item,base.s,base.entry,at).state,'ready');
assert.equal(assess(base.item,base.s,base.entry,Math.max(Date.parse(base.item.quote.published_at),Date.parse(base.item.quote.captured_at))+21*60000).state,Date.parse(base.s.sales_close_at)<=Math.max(Date.parse(base.item.quote.published_at),Date.parse(base.item.quote.captured_at))+21*60000?'historical':'reference');
assert.equal(assess(base.item,base.s,base.entry,Date.parse(base.s.sales_close_at)+1000).state,'historical');
assert.equal(assess(null,base.s,base.entry,at).state,'unavailable');
for(const edit of [
 x=>x.item.comparison_plans.G.stake_yen+=100,
 x=>x.item.comparison_plans.G.tickets[0].yen+=100,
 x=>x.item.quote.roster['1']='wrong',
 x=>x.item.quote.odds={},
 x=>x.item.comparison_plans.G.generated_at=x.s.sales_close_at,
 x=>x.item.comparison_plans.G.cross_snapshot.saved_at=x.s.sales_close_at,
 x=>x.item.comparison_plans.G.model_sha256='wrong',
 x=>x.item.comparison_plans.G.safety.bets_placed=true
]){const y=x();edit(y);assert.equal(assess(y.item,y.s,y.entry,at).state,'unavailable');}
let y=x();y.s.race_class='Ｓ級一般';assert.equal(assess(null,y.s,null,at).state,'out_of_scope');
y=x();y.s.roster['8']='8';assert.equal(assess(null,y.s,null,at).state,'out_of_scope');
y=x();y.item.comparison_plans.G=null;y.item.comparison_unavailable.G='G_cross_not_available';assert.match(assess(y.item,y.s,y.entry,at).reason,/別線/);
y=x();y.item.comparison_plans.G.methods.G=[];y.item.comparison_plans.G.methods.G_base=[];y.item.comparison_plans.G.tickets=[];y.item.comparison_plans.G.added_tickets=[];y.item.comparison_plans.G.stake_yen=0;assert.equal(assess(y.item,y.s,y.entry,at).state,'skip');
const win=p.added_tickets[0].cars.join('-');assert.equal(settlement(p.tickets,{status:'final',payouts:{[win]:12000}}).payout,12000);
assert.equal(settlement(p.tickets,{status:'pending'}).payout,null);assert.equal(settlement(p.tickets,{status:'excluded'}).payout,null);
console.log('Type G: synthetic saved record, amount/identity/time guards, skip/scope, stale/historical and settlement passed');
