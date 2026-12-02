'use strict';
const fs=require('node:fs'),path=require('node:path'),http=require('node:http'),assert=require('node:assert/strict'),{chromium}=require('playwright');
(async()=>{
 const x=JSON.parse(fs.readFileSync('tests/fixtures/mrt-type-g.json')),s=x.s,id=s.race_id,day=id.slice(0,4)+'-'+id.slice(4,6)+'-'+id.slice(6,8),p=x.item.comparison_plans.G;
 const id2=id.slice(0,-2)+'99',s2={...structuredClone(s),race_id:id2,identity_sha256:'second'};
 let final=null,live=true;const root=path.resolve('.'),server=http.createServer((req,res)=>{const f=path.resolve(root,'.'+decodeURIComponent(req.url.split('?')[0]));if(!f.startsWith(root+path.sep)){res.writeHead(403);return res.end();}try{res.setHeader('Content-Type',f.endsWith('.js')?'application/javascript':f.endsWith('.json')?'application/json':'text/html');res.end(fs.readFileSync(f));}catch(e){res.writeHead(404);res.end();}});
 await new Promise(r=>server.listen(0,'127.0.0.1',r));let browser;
 try{
 browser=await chromium.launch({headless:true,...(process.env.ODDS_BROWSER_PATH?{executablePath:process.env.ODDS_BROWSER_PATH}:{})});const page=await browser.newPage({viewport:{width:390,height:844},isMobile:true,hasTouch:true}),errors=[];page.on('pageerror',e=>errors.push(e.message));await page.clock.install({time:Date.parse(p.generated_at)+1000});
 await page.route('**/data/mrt_research/micro_forward/view_index.json',r=>r.fulfill({json:{schema:'tk-mrt-micro-view-index/v1',race_ids:[id,id2]}}));
 await page.route('**/data/mrt_research/micro_forward/latest.json',r=>r.fulfill({status:404,body:''}));
 await page.route('**/data/mrt_research/micro_forward/snapshots/*.json',r=>r.fulfill({json:r.request().url().includes(id2)?s2:s}));
 await page.route('**/data/mrt/'+day+'/index.json',r=>r.fulfill({json:{races:[{race_id:id,venue_name:'検証会場',identity_sha256:s.identity_sha256},{race_id:id2,venue_name:'検証会場',identity_sha256:s2.identity_sha256}]}}));
 await page.route('**/data/mrt/'+day+'/results.json',r=>r.fulfill({json:{schema:'tk-mrt-results/v1',date:day,results:!live&&final?[final]:[]}}));
 await page.route('https://micro-odds-production.up.railway.app/api/evaluation/micro_forward/day/**',r=>live?r.fulfill({json:{schema:'tk-mrt-micro-synchronized-view/v1',report:{schema:'tk-mrt-micro-forward-score/v1',created_at:p.generated_at,evaluated_races:final?1:0,protocols:{},automatic_promotion:false,delivery:'independent_live_evaluation'},results:{schema:'tk-mrt-results/v1',date:day,results:final?[final]:[]}}}):r.fulfill({status:503,body:''}));
 await page.route('https://micro-odds-production.up.railway.app/api/latest/**',r=>r.fulfill({json:r.request().url().includes(id2)?{schema:'tk-mrt-odds-latest/v1',race_id:id2,identity_sha256:s2.identity_sha256,comparison_unavailable:{G:'G_cross_not_available'}}:x.item}));
 await page.goto('http://127.0.0.1:'+server.address().port+'/mrt-micro.html?race='+id);
 await page.waitForFunction(()=>document.getElementById('g-rows').children.length>0);
 assert.equal(await page.locator('#g-rows tr').count(),p.tickets.length);assert.equal(await page.locator('#g-rows tr.added').count(),p.added_tickets.length);assert.equal(await page.locator('#g-comparison tr').count(),3);
 assert.match(await page.locator('#g-summary').textContent(),new RegExp(p.stake_yen.toLocaleString('ja-JP')));
 for(const width of [320,390]){await page.setViewportSize({width,height:844});assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));}
 const win=p.added_tickets[0].cars.join('-');final={race_id:id,status:'final',roster:s.roster,payouts:{[win]:12000}};
 await page.clock.setFixedTime(Date.parse(s.sales_close_at)+1000);await page.locator('#refresh').click();await page.waitForFunction(()=>document.getElementById('g-state').textContent.includes('締切済み'));
 assert.match(await page.locator('#g-comparison').textContent(),/12,000円/);assert.equal(await page.locator('#g-rows tr.hit').count(),1);
 assert.match(await page.locator('#report-status').textContent(),/レース結果同期済/);assert.match(await page.locator('#report-metrics').textContent(),/1R/);
 live=false;await page.locator('#refresh').click();await page.waitForFunction(()=>document.getElementById('g-state').textContent.includes('締切済み')&&document.getElementById('g-rows').querySelectorAll('tr.hit').length===1);
 assert.match(await page.locator('#g-comparison').textContent(),/12,000円/);
 await page.selectOption('#race',id2);await page.waitForFunction(()=>document.getElementById('g-state').textContent.includes('未収録'));
 assert.equal(await page.locator('#g-rows tr').count(),0);assert.equal(await page.locator('#g-comparison tr').count(),0);
 assert.deepEqual(errors,[]);console.log('Type G mobile: synthetic record, 320/390px, per-race amounts, historical payout and race-switch clearing passed');
 }finally{if(browser)await browser.close();await new Promise(r=>server.close(r));}
})().catch(e=>{console.error(e);process.exitCode=1;});
