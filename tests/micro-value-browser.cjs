'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs'),http=require('node:http');
const {webkit,chromium}=require('playwright');
const base='https://takashikamei2504-sys.github.io/tk-keirin-lab/';
const data='https://raw.githubusercontent.com/takashikamei2504-sys/tk-keirin-lab/refs/heads/research/micro-value-public/micro-value-summary.json';
const fixture={schema:'micro-value-public-v1',paper_only:true,automatic_promotion:false,generated_at:new Date().toISOString(),authenticated_publications:1,total:{races:0,metrics:{},paper:{}},exclusions:{result_missing:1},by_date:{}};
(async()=>{
 const server=http.createServer((req,res)=>{res.setHeader('Content-Type','text/html; charset=utf-8');res.end(fs.readFileSync('micro-value.html'));});
 await new Promise(r=>server.listen(0,'127.0.0.1',r));
 try{
  for(const engine of [chromium,webkit]){
   const browser=await engine.launch();
   try{
    const page=await browser.newPage({viewport:{width:390,height:844},isMobile:true,hasTouch:true});
    const errors=[];page.on('pageerror',e=>errors.push(e.message));
    let payload=fixture,fail=false;
    await page.route(data+'?*',r=>r.fulfill(fail?{status:503,body:''}:{json:payload}));
    await page.goto('http://127.0.0.1:'+server.address().port);
    await page.waitForFunction(()=>document.getElementById('published').textContent==='1R');
    assert.equal(await page.locator('#settled').textContent(),'0R');
    assert.match(await page.locator('#paper').textContent(),/未集計/);
    payload={...fixture,authenticated_publications:2,total:{races:1,metrics:{market:{log_loss:2.1,brier:0.7}},paper:{value_fusion:{eligible_races:1,roi_percent:0,net_yen:-100}}},exclusions:{result_missing:1}};
    await page.locator('#refresh').click();
    await page.waitForFunction(()=>document.getElementById('settled').textContent==='1R');
    assert.match(await page.locator('#paper').textContent(),/0.00%/);
    fail=true;await page.locator('#refresh').click();
    await page.waitForFunction(()=>document.getElementById('status').textContent.includes('取得失敗'));
    assert.equal(await page.locator('#settled').textContent(),'1R');
    for(const width of [320,390]){await page.setViewportSize({width,height:844});assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));}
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
