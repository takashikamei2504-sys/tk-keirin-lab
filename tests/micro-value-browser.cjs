'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs'),http=require('node:http');
const {webkit,chromium}=require('playwright');
const base='https://takashikamei2504-sys.github.io/tk-keirin-lab/';
const data='https://raw.githubusercontent.com/takashikamei2504-sys/tk-keirin-lab/refs/heads/research/micro-value-public/micro-value-summary.json';
const fastUrl=data.replace('micro-value-summary.json','micro-value-fast.json');
const revision="a".repeat(40);
const sample={schema:"micro-value-races-v1",paper_only:true,automatic_promotion:false,date:"20261204",races:[{race_id:"202612047402",status:"pending",paper_protocol:"micro-value-paper-v1",published_at:"2026-12-03T23:47:00Z",quote_published_at:"2026-12-03T23:45:00Z",training_races:596,candidates:[{cars:"1-2-3",quoted_odds:50,value_fusion:.03,two_stage_fusion:.02}],outside:{value_fusion:.97,two_stage_fusion:.98}}]};
const coverage={schema:'micro-value-coverage-v1',date:'20261204',checked_at:'2026-12-04T01:00:00Z',scope:'catalog_and_local_snapshots',known_races:3,closed_windows:2,saved_closed:1,authenticated_saved:1,settled:0,verified_save_rate:50,generation_lower_bound:1,paper_no_selection:{value_fusion:0,two_stage_fusion:1},run_evidence_available:true,counts:{saved:1,expired_no_generation_step:1,upcoming:1},races:[{race_id:'202612047402',cutoff:'2026-12-04T00:00:00Z',state:'expired_no_generation_step'}],generation_steps:[]};
const fixture={coverage,schema:'micro-value-public-v1',paper_only:true,automatic_promotion:false,generated_at:new Date().toISOString(),authenticated_publications:1,total:{races:0,metrics:{},paper:{}},exclusions:{result_missing:1},by_date:{}};
(async()=>{
 const server=http.createServer((req,res)=>{res.setHeader('Content-Type','text/html; charset=utf-8');res.end(fs.readFileSync('micro-value.html'));});
 await new Promise(r=>server.listen(0,'127.0.0.1',r));
 try{
  for(const engine of [chromium,webkit]){
   const browser=await engine.launch();
   try{
    const page=await browser.newPage({viewport:{width:390,height:844},isMobile:true,hasTouch:true});
    const errors=[];page.on('pageerror',e=>errors.push(e.message));
    let payload={...fixture,race_days:{"20261204":{count:1,revision}}},fail=false,dayPayload=sample,fastFail=false,dayReads=0;
    let fastPayload={schema:'micro-value-fast-v1',paper_only:true,automatic_promotion:false,generated_at:new Date().toISOString(),races:[]};
    await page.route(fastUrl+'?*',r=>r.fulfill(fastFail?{status:503,body:''}:{json:fastPayload}));
    await page.route("**/"+revision+"/micro-value-races/20261204.json",r=>{dayReads++;return r.fulfill({json:dayPayload})});
    await page.route(data+'?*',r=>r.fulfill(fail?{status:503,body:''}:{json:payload}));
    await page.goto('http://127.0.0.1:'+server.address().port);
    await page.waitForFunction(()=>document.getElementById('published').textContent==='1R');
    assert.equal(await page.locator('#settled').textContent(),'0R');
    await page.waitForFunction(()=>document.getElementById('venue-overview').textContent.includes('高知'));
    assert.deepEqual(await page.evaluate(()=>['53','54','74','75'].map(code=>venueNames[code])),['奈良','京都向日町','高知','松山']);
    assert.match(await page.locator('#venue-overview').textContent(),/高知1 \/ 0未集計/);
    assert.equal(await page.locator('#coverage-rate').textContent(),'50.0%');
    assert.equal(await page.locator('#coverage-saved').textContent(),'1/2R');
    assert.match(await page.locator('#coverage-counts').textContent(),/生成工程の記録なし/);
    assert.match(await page.locator('#coverage-skips').textContent(),/TWO-STAGE 1R/);
    await page.waitForFunction(()=>document.getElementById("race-status").textContent==="確定結果待ち");
    assert.equal(await page.locator("#race-venue").inputValue(),"74");
    assert.equal(await page.locator("#race-number").inputValue(),"202612047402");
    assert.match(await page.locator("#race-candidates").textContent(),/1-2-3/);
    assert.match(await page.locator("#race-candidates").textContent(),/1.50/);
    assert.match(await page.locator("#value-selection").textContent(),/1-2-3/);
    assert.equal(await page.locator("#two-stage-selection").textContent(),"該当なし");
    assert.match(await page.locator("#race-result").textContent(),/未確認/);
    assert.match(await page.locator('#paper').textContent(),/未集計/);
    const early={...sample.races[0],race_id:"202612048603",generated_at:"2026-12-04T02:37:17Z",published_at:"2026-12-04T02:37:18Z",decision_cutoff:"2026-12-04T02:46:00Z"};
    // A feed can change while its generation timestamp and day revision remain unchanged.
    const readsBeforeFast=dayReads;
    fastPayload={...fastPayload,races:[early]};
    await page.locator('#refresh').click();
    await page.waitForFunction(()=>[...document.getElementById('race-venue').options].some(x=>x.value==='86'));
    assert.equal(dayReads,readsBeforeFast,'unchanged immutable day revision must not be downloaded again');
    await page.locator('#race-venue').selectOption('86');
    assert.equal(await page.locator('#race-number').inputValue(),"202612048603");
    assert.match(await page.locator('#fast-status').textContent(),/認証済み速報/);
    assert.match(await page.locator('#venue-selected-title').textContent(),/別府/);
    assert.match(await page.locator('#venue-overview').textContent(),/別府1 \/ 0未集計/);
    assert.equal(await page.locator('#published').textContent(),'1R');
    await page.locator('#race-venue').selectOption('74');
    const nextRevision="b".repeat(40);
    dayPayload={...sample,races:[{...sample.races[0],status:"settled",winning:"1-2-3",payout_yen:5000,paper:{value_fusion:{stake_yen:100,payout_yen:5000,net_yen:4900}}}]};
    await page.route("**/"+nextRevision+"/micro-value-races/20261204.json",r=>r.fulfill({json:dayPayload}));
    payload={...fixture,race_days:{"20261204":{count:1,revision:nextRevision}},authenticated_publications:2,total:{races:1,metrics:{market:{log_loss:2.1,brier:0.7}},paper:{value_fusion:{eligible_races:1,roi_percent:0,net_yen:-100}}},exclusions:{result_missing:1}};
    await page.locator('#refresh').click();
    await page.waitForFunction(()=>document.getElementById('settled').textContent==='1R');
    assert.match(await page.locator('#paper').textContent(),/0.00%/);
    await page.waitForFunction(()=>document.getElementById("race-status").textContent==="確定結果照合済み");
    assert.match(await page.locator("#race-result").textContent(),/5,000円/);
    assert.match(await page.locator("#race-paper").textContent(),/4,900円/);
    assert.match(await page.locator('#venue-detail').textContent(),/5,000\.0%/);
    assert.match(await page.locator('#venue-detail').textContent(),/100\.0%/);
    assert.match(await page.locator('#venue-overview').textContent(),/高知1 \/ 1未集計5,000\.0%/);
    const modelTest=await page.evaluate(()=>aggregateVenue([{status:'settled',paper:{value_fusion:{stake_yen:100,payout_yen:200}}},{status:'settled',paper:{value_fusion:{stake_yen:900,payout_yen:0}}},{status:'settled',paper:{value_fusion:{stake_yen:0,payout_yen:0}}},{status:'pending',paper:{value_fusion:{stake_yen:100,payout_yen:10000}}}],r=>r.paper.value_fusion));
    assert.deepEqual(modelTest,{n:3,bet:2,hits:1,stake:1000,pay:200,net:-800,roi:20,hitRate:50});
    fastPayload={...fastPayload,races:[early,{...early,race_id:'202612047402'}]};
    await page.locator('#refresh').click();
    await page.waitForFunction(()=>document.getElementById('fast-status').textContent.includes('2R'));
    await page.waitForFunction(()=>document.getElementById('race-status').textContent==='確定結果照合済み');
    fail=true;fastFail=true;await page.locator('#refresh').click();
    await page.waitForFunction(()=>document.getElementById('status').textContent.includes('取得失敗'));
    assert.equal(await page.locator('#settled').textContent(),'1R');
    assert.match(await page.locator('#race-result').textContent(),/5,000円/);
    for(const width of [320,390]){await page.setViewportSize({width,height:844});assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));}
    // A notification link must open its race even if both moving feeds are stale/unavailable.
    const direct=await browser.newPage({viewport:{width:390,height:844},isMobile:true,hasTouch:true});
    const pin="c".repeat(40),target={...early,race_id:"202612042611"};
    await direct.route(data+'?*',r=>r.fulfill({status:503,body:''}));
    await direct.route(fastUrl+'?*',r=>r.fulfill({json:{...fastPayload,races:[]}}));
    await direct.route("**/"+pin+"/micro-value-fast.json?*",r=>r.fulfill({json:{...fastPayload,races:[target]}}));
    await direct.goto('http://127.0.0.1:'+server.address().port+'/?race='+target.race_id+'&feed='+pin);
    await direct.waitForFunction(()=>document.getElementById('race-number').value==='202612042611'&&!document.getElementById('race-detail').hidden);
    assert.equal(await direct.locator('#race-venue').inputValue(),'26');
    assert.match(await direct.locator('#venue-selected-title').textContent(),/西武園/);
    await direct.close();
    assert.deepEqual(errors,[]);
    console.log(engine.name()+': fixture rendering, refresh, failure retention, mobile widths passed');
   }finally{await browser.close();}
  }
  if(process.env.MICRO_VALUE_LIVE==='1'){
   const browser=await webkit.launch();
   try{
    const page=await browser.newPage({viewport:{width:390,height:844},isMobile:true,hasTouch:true});
    const expected=await (await page.request.get(data+'?t='+Date.now(),{timeout:30000})).json();
    assert.equal(expected.schema,'micro-value-public-v1');
    const response=await page.goto(base+'micro-value.html',{waitUntil:'domcontentloaded',timeout:30000});
    assert.equal(response.status(),200);
    await page.waitForFunction(()=>document.getElementById('status').textContent.includes('最終集計'),{},{timeout:30000});
    assert.match(await page.locator('#published').textContent(),/^\d[\d,]*R$/);
    assert.match(await page.locator('#settled').textContent(),/^\d[\d,]*R$/);
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    await page.screenshot({path:'micro-value-live.png',fullPage:true});
    console.log('Public WebKit display: '+await page.locator('#status').textContent()+', '+await page.locator('#published').textContent()+' authenticated, '+await page.locator('#settled').textContent()+' settled');
   }finally{await browser.close();}
  }
 }finally{await new Promise(r=>server.close(r));}
})().catch(e=>{console.error(e);process.exitCode=1;});
