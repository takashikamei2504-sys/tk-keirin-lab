"use strict";
const {webkit}=require("playwright"),assert=require("node:assert/strict"),fs=require("node:fs"),http=require("node:http"),path=require("node:path");
(async()=>{
 const base=path.resolve("."),id="202612075301",date="2026-12-07";
 const snapshot=JSON.parse(fs.readFileSync("data/mrt_research/micro_forward/snapshots/"+id+".json"));
 const rows=[["23","取手"],["43","岐阜"],["53","奈良"],["55","和歌山"],["61","玉野"],["81","小倉"]].map(([code,venue_name])=>({race_id:"20261207"+code+"01",venue_name,start_at:snapshot.start_at}));
 const oldCatalog={schema:"tk-mrt-micro-view-index/v1",race_ids:rows.filter(x=>!["43","53"].includes(x.race_id.slice(8,10))).map(x=>x.race_id)};
 const index={schema:"tk-mrt-day/v1",date,checked_at:snapshot.generated_at,races:rows};
 const server=http.createServer((req,res)=>{const file=path.resolve(base,"."+decodeURIComponent(req.url.split("?")[0]));if(!file.startsWith(base+path.sep)){res.writeHead(403);return res.end()}try{res.setHeader("Content-Type",file.endsWith(".js")?"application/javascript":file.endsWith(".json")?"application/json":"text/html");res.end(fs.readFileSync(file))}catch(e){res.writeHead(404);res.end()}});
 await new Promise(r=>server.listen(0,"127.0.0.1",r));
 const browser=await webkit.launch({headless:true});
 try{
 const page=await browser.newPage({viewport:{width:390,height:844},isMobile:true,hasTouch:true});
 await page.clock.install({time:Date.parse("2026-12-07T20:00:00+09:00")});
 await page.route("https://**",r=>r.fulfill({status:404,body:"offline fixture"}));
 await page.route("**/view_index.json*",r=>r.fulfill({json:oldCatalog}));
 await page.route("**/data/mrt/2026-12-07/index.json*",r=>r.fulfill({json:index}));
 await page.route("**/snapshots/"+id+".json*",r=>r.fulfill({json:snapshot}));
 await page.goto("http://127.0.0.1:"+server.address().port+"/mrt-micro.html");
 await page.waitForFunction(()=>document.querySelectorAll("#venue option").length===6);
 assert.deepEqual(await page.locator("#venue option").allTextContents(),["取手","岐阜","奈良","和歌山","玉野","小倉"]);
 await page.locator("#venue").selectOption("53");
 await page.locator("#race-panel").waitFor({state:"visible"});
 assert.match(await page.locator("#race-title").textContent(),/奈良 1R/);
 assert.equal(await page.locator("#ticket-rows tr").count(),snapshot.methods.A_original.length);
 console.log("PASS MICRO iPhone WebKit: six venues despite four-venue stale catalog, direct validated Nara snapshot");
 }finally{await browser.close();await new Promise(r=>server.close(r))}
})().catch(e=>{console.error(e);process.exit(1)});
