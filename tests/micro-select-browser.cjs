'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),http=require('node:http');
const {webkit,chromium}=require('playwright');
const base='https://raw.githubusercontent.com/takashikamei2504-sys/tk-keirin-lab/refs/heads/research/micro-select-public/micro-select-view/';
const common={paper_only:true,automatic_promotion:false,generated_at:'2026-12-11T00:00:00Z'};
const summary={...common,schema:'tk-micro-select-view/v1',authenticated_publications:0,settled:0,days:{},trials:{},exclusions:{}};
const keys=['original','odds','select_original','select_odds','band_odds','shape_odds'];
const row={race_id:'202612113603',generated_at:'2026-12-11T00:07:00Z',published_at:'2026-12-11T00:08:00Z',decision_cutoff:'2026-12-11T00:16:00Z',status:'pending',features:{field_size:'7',race_class:'Ａ級',line_shape:'3+2+2',line_count:'3',market_top5_mass:.3},methods:Object.fromEntries(keys.map(k=>[k,[{cars:['1','2','3'],yen:100}]]))};
(async()=>{
 const server=http.createServer((q,r)=>{r.setHeader('Content-Type','text/html; charset=utf-8');r.end(fs.readFileSync('micro-select.html'))});
 await new Promise(r=>server.listen(0,'127.0.0.1',r));
 try{for(const engine of [chromium,webkit]){
 const b=await engine.launch();try{const p=await b.newPage({viewport:{width:390,height:844},isMobile:true,hasTouch:true}),errors=[];p.on('pageerror',e=>errors.push(e.message));
 let fast={...common,schema:'tk-micro-select-fast/v1',races:[row]},s=summary,fail=false;
 await p.route(base+'fast.json?*',r=>r.fulfill(fail?{status:503,body:''}:{json:fast}));
 await p.route(base+'summary.json?*',r=>r.fulfill(fail?{status:503,body:''}:{json:s}));
 const settled={...row,status:'settled',winning:'1-2-3',payout100:500,results:Object.fromEntries(keys.map(k=>[k,{stake_yen:100,payout_yen:500,net_yen:400,hit:true,gami:false}]))};
 await p.route(base+'days/20261211.json?*',r=>r.fulfill({json:{...common,schema:summary.schema,date:'20261211',races:[settled]}}));
 await p.goto('http://127.0.0.1:'+server.address().port);
 await p.waitForFunction(()=>document.getElementById('race').value==='202612113603'&&!document.getElementById('detail').hidden);
 assert.match(await p.locator('#methods').textContent(),/1-2-3/);assert.match(await p.locator('#fast-status').textContent(),/速報 1R/);assert.equal(await p.locator('#venue').inputValue(),'36');
 s={...summary,authenticated_publications:1,settled:1,days:{'20261211':{saved:1,settled:1}}};
 await p.locator('#refresh').click();await p.waitForFunction(()=>document.getElementById('race-status').textContent==='確定結果照合済み');assert.match(await p.locator('#result').textContent(),/500円/);
 fail=true;await p.locator('#refresh').click();await p.waitForFunction(()=>document.getElementById('fast-status').textContent.includes('更新失敗'));assert.match(await p.locator('#result').textContent(),/500円/);
 for(const width of [320,390]){await p.setViewportSize({width,height:844});assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))}
 assert.deepEqual(errors,[]);console.log(engine.name()+': fast-only rendering, settled precedence, failure retention and mobile widths passed');
 }finally{await b.close()}}
 }finally{await new Promise(r=>server.close(r))}
})().catch(e=>{console.error(e);process.exitCode=1});
