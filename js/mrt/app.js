(function(){'use strict';const $=id=>document.getElementById(id),C=MRTManualB;let day=null,payload=null,row=null,shown=null,savedRecord=null,revision=0;const yen=n=>n.toLocaleString('ja-JP')+'円';
async function getJSON(url){const c=new AbortController(),timer=setTimeout(()=>c.abort(),20000);try{const r=await fetch(url,{cache:'no-store',signal:c.signal});if(!r.ok)throw Error('HTTP '+r.status);return await r.json()}finally{clearTimeout(timer)}}
async function json(url){if((url.startsWith('data/mrt/')||url.startsWith('data/mrt_teacher/'))){try{return await getJSON('https://raw.githubusercontent.com/takashikamei2504-sys/tk-keirin-lab/main/'+url)}catch(e){}}return getJSON(url)}
function invalidate(){shown=null;savedRecord=null;$('output').hidden=true;$('copy-text').hidden=true}
function option(select,value,text,disabled=false){const o=new Option(text,value);o.disabled=disabled;select.add(o)}
function dayPath(date){if(!/^\d{4}-\d{2}-\d{2}$/.test(date))throw Error('日付形式不正');return 'data/mrt/'+date+'/'}
let refreshing=false,loadingRace=false;
function validDay(d,date){if(d?.schema!=='tk-mrt-day/v1'||d.date!==date||!Array.isArray(d.races)||!Array.isArray(d.errors)||!Number.isFinite(Date.parse(d.checked_at)))throw Error('配信日付・形式不一致');return d}
async function newestDay(date){
 const path=dayPath(date)+'index.json',suffix='?v='+Date.now();
 const candidates=await Promise.allSettled([getJSON('https://raw.githubusercontent.com/takashikamei2504-sys/tk-keirin-lab/main/'+path+suffix),getJSON(path+suffix)]);
 const valid=[];for(const c of candidates)if(c.status==='fulfilled')try{valid.push(validDay(c.value,date))}catch(e){}
 if(!valid.length)throw Error('配信元を確認できません');
 valid.sort((a,b)=>Date.parse(b.checked_at)-Date.parse(a.checked_at));return valid[0]
}
function dayStatus(d){const age=Date.now()-Date.parse(d.checked_at);return '配信確認：'+new Date(d.checked_at).toLocaleString('ja-JP')+'。取得不可 '+d.errors.length+'件。'+(age>75*60000?' 最終確認から75分以上経過。参考表示です。':'')}
async function refresh(background=false){
 if(background&&(refreshing||loadingRace||document.hidden))return;
 const token=++revision,date=$('date').value,same=day?.date===date,previous=same?$('race').value:null;
 refreshing=true;
 if(!same){invalidate();payload=null;row=null;day=null;$('generate').disabled=true;$('race').disabled=true;$('race').replaceChildren();$('line').replaceChildren();$('lineup').textContent=''}
 if(!background)$('status').textContent='配信済みの出走情報を確認しています。';
 try{
  let d=await newestDay(date);if(token!==revision||date!==$('date').value)return;
  if(same&&day&&Date.parse(d.checked_at)<Date.parse(day.checked_at))d=day;
  const selected=d.races.find(r=>r.race_id===previous)||d.races.find(r=>r.file&&r.status==='ready')||d.races.find(r=>r.file);
  const unchanged=!!(payload&&row&&selected?.file&&row.race_id===selected.race_id&&row.file===selected.file&&row.identity_sha256===selected.identity_sha256);
  day=d;$('race').replaceChildren();
  for(const r of d.races)option($('race'),r.race_id,(r.venue_name||r.race_id.slice(8,10))+' '+(r.race_no||Number(r.race_id.slice(-2)))+'R'+(r.file?'':'（予測なし）'),!r.file);
  $('race').disabled=!d.races.some(r=>r.file);$('status').textContent=dayStatus(d);
  if(!selected){invalidate();payload=null;row=null;$('generate').disabled=true;$('status').textContent+=' 利用できる予測は未配信です。';return}
  $('race').value=selected.race_id;
  if(unchanged){row=selected;if(shown)$('freshness').textContent=C.eligibility(payload,row)||'締切前の保存対象です。投票前には最新の出走情報・締切をご確認ください。';return}
  await loadRace();
 }catch(e){if(token===revision)$('status').textContent=(same&&day?dayStatus(day)+' 更新失敗：':'取得できません：')+e.message+'。次の更新時に再取得します。'}
 finally{refreshing=false}
}
async function loadRace(){loadingRace=true;const token=++revision;invalidate();payload=null;$('generate').disabled=true;$('mode').value='automatic';$('rule').value='leader';$('manual').hidden=true;$('line').replaceChildren();$('lineup').textContent='';row=day?.races.find(r=>r.race_id===$('race').value);if(!row?.file){loadingRace=false;$('status').textContent=dayStatus(day)+' 選択レースは予測未配信：'+(row?.reason||'取得待ち');return}const requested=row;try{if(!/^\d{12}-[a-f0-9]{16}\.json$/.test(requested.file))throw Error('配信パス不正');const p=await json(dayPath(day.date)+requested.file);if(token!==revision)return;C.valid(p);if(p.race_id!==requested.race_id||p.identity_sha256!==requested.identity_sha256)throw Error('入力変更を検出。出走情報を再取得してください');payload=p;for(const line of p.lines)option($('line'),line.join('-'),line.map(c=>c+' '+(p.names[String(c)]||'')).join(' → '));$('lineup').textContent='並び：'+p.lines.map(l=>l.join('―')).join(' ／ ')+'　予算：'+yen(p.budget_yen);$('generate').disabled=false;$('status').textContent=dayStatus(day);generate(false);}catch(e){if(token===revision)$('status').textContent='予測を表示できません：'+e.message}finally{loadingRace=false}}
function renderTickets(tickets){
 const groups=MRTFormation.pairGroups(tickets);$('tickets').replaceChildren();$('ticket-rows').replaceChildren();
 for(const g of groups){
  const card=document.createElement('article');card.className='formation-card';card.dataset.first=g.first;card.dataset.second=g.second;card.dataset.thirds=g.thirds.join(',');
  const title=document.createElement('h3');title.className='formation-pair-title';title.textContent=g.formation;card.append(title);
  for(const t of g.tickets){
   const item=document.createElement('div');item.className='formation-item';item.dataset.ticket=t.cars.join('-');item.dataset.yen=t.yen;const key=document.createElement('span'),amount=document.createElement('strong');key.textContent=t.cars.join('-');amount.textContent=yen(t.yen);item.append(key,amount);card.append(item);
   const tr=document.createElement('tr');for(const value of [t.cars.join('―'),yen(t.yen),t.scenario_id]){const td=document.createElement('td');td.textContent=value;tr.append(td)}$('ticket-rows').append(tr);
  }
  const subtotal=document.createElement('p');subtotal.className='formation-pair-subtotal';subtotal.textContent=g.count+'点 ／ 小計 '+yen(g.subtotal);card.append(subtotal);$('tickets').append(card);
 }
 return groups;
}
function generate(save=true){invalidate();if(!payload||!row)return;try{const line=$('mode').value==='manual'?$('line').value:null,rule=$('rule').value;shown=C.choose(payload,line,rule);$('heading').textContent=line===null?'自動B予測':'手動Bライン '+line;$('commentary').textContent=shown.commentary;const groups=renderTickets(shown.tickets);$('total').textContent='フォーメーション '+groups.length+'組 ／ 三連単 '+shown.tickets.length+'点 ／ 合計 '+yen(shown.budget_yen);$('freshness').textContent=C.eligibility(payload,row)||'締切前の保存対象です。投票前には最新の出走情報・締切をご確認ください。';$('source').textContent='出走表取得 '+new Date(payload.entry_observed_at).toLocaleString('ja-JP')+' ／ 計算 '+new Date(payload.generated_at).toLocaleString('ja-JP')+' ／ 入力確認 '+new Date(row.checked_at).toLocaleString('ja-JP');$('source-link').href=payload.source_url;if(!save){$('saved').textContent='配信済みの予想を表示しています。端末に保存するには表示・保存ボタンを押してください。'}else try{const saved=C.record(payload,row,line,rule,localStorage);savedRecord=saved.record||null;$('saved').textContent=saved.saved?'この端末に、この条件の最初の締切前予測を保存しました。':saved.existing?'この条件の最初の締切前保存を保持しています。':'締切前保存の対象外：'+saved.reason}catch(e){$('saved').textContent='端末に保存できませんでした。JSON保存をご利用ください。'}$('output').hidden=false;window.mrtOutput=shown;}catch(e){$('status').textContent=e.message;shown=null}}
function exportJSON(value,name){const url=URL.createObjectURL(new Blob([JSON.stringify(value,null,2)],{type:'application/json'})),a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)}
function history(){return Object.keys(localStorage).filter(k=>k.startsWith(C.KEY)).map(k=>{try{return JSON.parse(localStorage.getItem(k))}catch(e){return {schema:'unreadable'}}})}
$('refresh').onclick=()=>refresh();$('date').onchange=()=>refresh();$('race').onchange=loadRace;$('mode').onchange=()=>{$('manual').hidden=$('mode').value!=='manual';invalidate()};$('line').onchange=invalidate;$('rule').onchange=invalidate;$('generate').onclick=()=>generate(true);
$('copy').onclick=async()=>{if(!shown)return;const text=payload.venue_name+' '+payload.race_no+'R\n'+MRTFormation.copy(shown.tickets)+'\n合計 '+yen(shown.budget_yen)+'\n\n解説\n'+shown.commentary;try{await navigator.clipboard.writeText(text);$('saved').textContent='コピーしました。'}catch(e){$('copy-text').hidden=false;$('copy-text').value=text;$('copy-text').focus();$('copy-text').select()}};
$('export').onclick=()=>{if(shown)exportJSON({schema:'tk-mrt-export/v1',exported_at:new Date().toISOString(),race_id:payload.race_id,input:payload.input,displayed_output:shown,displayed_is_pre_race_eligible:!C.eligibility(payload,row),first_device_record:savedRecord},'mrt-'+payload.race_id+'.json')};
$('history-export').onclick=()=>{try{exportJSON({schema:'tk-mrt-history/v1',records:history()},'mrt-device-history.json')}catch(e){$('evaluation').textContent='保存領域を読み取れません：'+e.message}};
$('evaluate').onclick=async()=>{$('evaluate').disabled=true;try{const records=history(),results=new Map(),dates=[...new Set(records.filter(r=>/^\d{12}$/.test(r.race_id)).map(r=>r.race_id.slice(0,4)+'-'+r.race_id.slice(4,6)+'-'+r.race_id.slice(6,8)))];await Promise.all(dates.map(async date=>{try{const data=await json(dayPath(date)+'results.json');if(data.schema==='tk-mrt-results/v1')for(const r of data.results)results.set(r.race_id,r)}catch(e){}}));const groups={};for(const r of records){const condition=r.condition||'読取不可',g=groups[condition]||(groups[condition]={n:0,pending:0,excluded:0,stake:0,payout:0}),ev=C.evaluate(r,results.get(r.race_id));if(ev.status==='pending')g.pending++;else if(ev.status==='excluded')g.excluded++;else{g.n++;g.stake+=ev.stake;g.payout+=ev.payout}}$('evaluation').replaceChildren();for(const [condition,g]of Object.entries(groups)){const p=document.createElement('p');p.textContent=(condition==='auto'?'自動':condition)+'：照合'+g.n+'件、結果待ち'+g.pending+'件、対象外'+g.excluded+'件'+(g.stake?' ／ 仮想回収率 '+(100*g.payout/g.stake).toFixed(1)+'%':'');$('evaluation').append(p)}if(!records.length)$('evaluation').textContent='この端末にはまだ保存予測がありません。';}catch(e){$('evaluation').textContent='照合できません：'+e.message}finally{$('evaluate').disabled=false}};
let teacherRevision=0;
async function loadTeacherStatus(){const token=++teacherRevision,date=$('date').value;$('teacher-status').textContent='公開予想の収集状況を取得しています。';try{const d=await json('data/mrt_teacher/status.json');if(token!==teacherRevision||date!==$('date').value)return;if(d.schema!=='tk-mrt-teacher-status/v1'||d.expert_id!==634)throw Error('収集記録の形式が異なります');const day=d.days.find(x=>x.date===date),labels={waiting_day_end:'当日の全レース終了待ち',up_to_date:'確認した公開予想を蓄積済み',pending:'公開・結果照合待ちを再確認中',no_public_forecasts_observed:'公開予想はまだ確認できません',error:'取得エラー・次回再確認',paused:'取得を一時停止・次回再確認'};$('teacher-status').textContent='最終確認 '+new Date(d.checked_at).toLocaleString('ja-JP')+' ／ 本人予想の累計保存 '+d.records+'件。'+(day?date+'：'+(labels[day.state]||day.state)+'。公表一覧で確認 '+day.forecast_ids.length+'件、保存 '+day.paired.length+'件、再確認待ち '+Object.keys(day.pending||{}).length+'件。':'選択日の収集記録はありません。収集開始日は '+d.start_date+' です。');}catch(e){if(token===teacherRevision)$('teacher-status').textContent='収集状況を取得できません：'+e.message}}
$('teacher-collection-panel').addEventListener('toggle',()=>{if($('teacher-collection-panel').open)loadTeacherStatus()});$('teacher-refresh').onclick=loadTeacherStatus;$('date').addEventListener('change',()=>{if($('teacher-collection-panel').open)loadTeacherStatus()});
setInterval(()=>{if(payload&&shown&&C.eligibility(payload,row)){$('freshness').textContent=C.eligibility(payload,row)}},30000);
setInterval(()=>refresh(true),60000);document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh(true)});
$('date').value=new Date(Date.now()+9*3600000).toISOString().slice(0,10);refresh();})();
