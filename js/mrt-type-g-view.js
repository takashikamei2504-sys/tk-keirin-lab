/* Read-only per-race projection of stored Type G. No prediction or purchases. */
(function(root){'use strict';
const key=t=>t.cars.join('-'),sum=ts=>ts.reduce((n,t)=>n+t.yen,0),time=x=>Date.parse(x);
function assess(item,s,entry,at=Date.now()){
 const no=reason=>({state:'unavailable',reason});
 if(s.race_id.slice(0,8)<'20261129'||Object.keys(s.roster||{}).length!==7||/S級|ガールズ/.test((s.race_class||'').normalize('NFKC')))return {state:'out_of_scope',reason:'タイプGは11月29日以降の男子A級・チャレンジ7車が対象です。'};
 if(!item||item.schema!=='tk-mrt-odds-latest/v1')return no('タイプGは未収録です。定期取得待ちです。');
 if(item.race_id!==s.race_id||item.identity_sha256!==s.identity_sha256||entry?.identity_sha256&&entry.identity_sha256!==s.identity_sha256)return no('選択レースの出走情報と一致しません。');
 const p=item.comparison_plans?.G,q=item.quote;
 if(!p){const reasons={G_cross_not_available:'別線予想の事前保存待ち',G_micro_not_yet_frozen:'MICROの固定保存待ち',G_cross_roster:'選手情報の照合待ち',G_cross_time:'別線の保存時刻を確認中',quote_stale:'オッズの更新待ち',quote_not_live_full_pool:'全体発売のオッズ待ち',sales_close_near:'締切直前のため新規保存対象外'};return no('タイプGは未収録：'+(reasons[item.comparison_unavailable?.G]||'条件を満たす事前記録の取得待ち'));}
 const ids=Object.keys(s.roster),market=q?.odds||{},captured=time(q?.captured_at),published=time(q?.published_at),saved=time(p.generated_at),close=Math.min(time(s.sales_close_at),time(q?.sales_close_at));
 if(q?.schema!=='tk-mrt-trifecta-quote/v1'||q.state!=='live'||q.pool!=='all'||q.market!=='trifecta'||q.race_id!==s.race_id||q.identity_sha256!==s.identity_sha256||Object.keys(q.roster||{}).length!==7||!ids.every(c=>q.roster[c]===s.roster[c])||Object.keys(market).length!==210||Object.entries(market).some(([k,v])=>k.split('-').length!==3||new Set(k.split('-')).size!==3||!k.split('-').every(c=>ids.includes(c))||!Number.isFinite(v)||v<1||v>1e8))return no('Gの全三連単オッズ・選手を照合できません。');
 const policy=p.policy,c=p.cross_snapshot;
 if(p.schema!=='tk-micro-type-G-plan/v1'||p.race_id!==s.race_id||p.identity_sha256!==s.identity_sha256||p.micro_protocol_id!==s.protocol_id||p.model_sha256!==s.model_sha256||policy?.id!=='micro-type-G-v1'||policy.first_date!=='2026-11-29'||policy.base_cap_yen!==3000||policy.max_additions!==4||policy.addition_yen!==100||policy.odds_haircut!=='0.80'||policy.minimum_return_ratio!=='1.10'||policy.paper_only!==true||policy.automatic_promotion!==false||p.safety?.paper_only!==true||p.safety.automatic_promotion!==false||p.safety.bets_placed!==false)return no('Gの固定条件・元モデルが一致しません。');
 if(![captured,published,saved,close,at,time(s.generated_at)].every(Number.isFinite)||published>captured||time(s.generated_at)>captured||captured>saved||saved>at||saved>=close-120000||saved-Math.min(published,captured)>1200000||saved<Date.parse('2026-11-29T00:00:00+09:00'))return no('Gの締切前保存時刻を確認できません。');
 if(c?.schema!=='tk-crossline-expanded-shadow/v1'||c.version!=='crossline-expanded-shadow-v1-20261119'||c.date?.replace(/-/g,'')!==s.race_id.slice(0,8)||Number(c.race_no)!==Number(s.race_id.slice(-2))||!Array.isArray(c.identity)||c.identity.length!==7||new Set(c.identity.map(t=>String(t[0]))).size!==7||!c.identity.every(t=>s.roster[t[0]]===String(t[1]))||time(c.cutoff)!==time(s.start_at)||![time(c.saved_at),time(c.source_generated_at)].every(Number.isFinite)||time(c.source_generated_at)>time(c.saved_at)||time(c.saved_at)>saved)return no('Gの別線原本を照合できません。');
 const valid=ts=>Array.isArray(ts)&&ts.every(t=>Array.isArray(t.cars)&&t.cars.length===3&&new Set(t.cars).size===3&&t.cars.every(v=>ids.includes(String(v)))&&Number.isInteger(t.yen)&&t.yen>=100&&t.yen%100===0)&&new Set(ts.map(key)).size===ts.length;
 const a=p.methods?.A_odds,b=p.methods?.G_base,g=p.methods?.G;
 if(![a,b,g,p.tickets,p.added_tickets].every(valid))return no('Gの買い目形式が不正です。');
 const original=new Map(s.methods.A_original.map(t=>[key(t),t.yen])),amap=new Map(a.map(t=>[key(t),t.yen])),bmap=new Map(b.map(t=>[key(t),t.yen])),extra=g.filter(t=>!bmap.has(key(t))),cross=c.variants?.['10'];
 const equal=(a,b)=>a.length===b.length&&a.every((t,i)=>key(t)===key(b[i])&&t.yen===b[i].yen);
 if(!Array.isArray(cross)||cross.length!==10||new Set(cross).size!==10||a.some(t=>original.get(key(t))!==t.yen)||sum(a)>10000||b.some(t=>!amap.has(key(t))||t.yen>amap.get(key(t)))||sum(b)>3000||sum(g)>3400||sum(g)!==p.stake_yen||!equal(g,p.tickets)||extra.length>4||!equal(extra,p.added_tickets)||!b.every(t=>g.some(v=>key(v)===key(t)&&v.yen===t.yen))||extra.some(t=>t.yen!==100||original.has(key(t))||!cross.includes(key(t)))||!b.length&&g.length||g.some(t=>Math.floor(Math.floor(market[key(t)]*t.yen+1e-6)*.8+1e-6)<Math.ceil(sum(g)*1.1-1e-6)))return no('Gの金額・追加目・払戻条件が一致しません。');
 const payload={plan:p,quote:q,added:new Set(extra.map(key)),fixedEligible:saved<=time(s.sales_close_at)-600000};
 if(at>=close)return {...payload,state:'historical',reason:'締切済み：最新の事前保存記録です。'};
 if(at>=close-120000||at-Math.min(published,captured)>1200000)return {...payload,state:'reference',reason:'更新待ち・参考記録：オッズ鮮度または締切直前の条件を満たしません。'};
 return {...payload,state:g.length?'ready':'skip',reason:g.length?'タイプGの最新保存案（検証用）':'保存済みの見送り：仮想購入0円'};
}
function settlement(ts,state){const stake=sum(ts);if(state?.status!=='final')return {stake,payout:null,net:null};const payout=ts.reduce((n,t)=>n+(state.payouts[key(t)]||0)*t.yen/100,0);return {stake,payout,net:payout-stake};}
const api={assess,settlement};if(typeof module==='object'&&module.exports){module.exports=api;return;}
const $=id=>document.getElementById(id),yen=x=>x===null?'—':x.toLocaleString('ja-JP')+'円',stamp=x=>new Date(x).toLocaleString('ja-JP',{timeZone:'Asia/Tokyo'});
function clear(){if(!$('g-panel'))return;$('g-panel').hidden=true;for(const id of ['g-rows','g-comparison'])$(id).replaceChildren();for(const id of ['g-state','g-time','g-summary','g-evaluation-note'])$(id).textContent='';}
function row(id,values,cls=''){const tr=document.createElement('tr');if(cls)tr.className=cls;for(const value of values){const td=document.createElement('td');td.textContent=value;tr.append(td);}$(id).append(tr);}
function render(item,s,entry,raceState){clear();if(!$('g-panel'))return;$('g-panel').hidden=false;const r=assess(item,s,entry);$('g-state').textContent=r.reason;if(!r.plan)return;
 const p=r.plan;$('g-time').textContent='G保存 '+stamp(p.generated_at)+' ／ オッズ取得 '+stamp(r.quote.captured_at);$('g-summary').textContent=p.tickets.length+'点 ・ 合計 '+yen(p.stake_yen)+' ／ 別線追加 '+p.added_tickets.length+'点・'+yen(sum(p.added_tickets));
 $('g-evaluation-note').textContent=(r.fixedEligible?'締切10分前の評価候補です。':'締切10分前以降の参考記録です。')+' 表示は最新保存案。日次成績は10分前以前の有効案を別に選びます。';
 for(const [m,label] of [['A_odds','A＋オッズ'],['G_base','減額のみ'],['G','G・別線補完']]){const v=settlement(p.methods[m],raceState);row('g-comparison',[label,yen(v.stake),yen(v.payout),v.net===null?'—':(v.net>0?'+':'')+yen(v.net)]);}
 for(const t of p.tickets){const add=r.added.has(key(t)),hit=raceState?.status==='final'&&Object.hasOwn(raceState.payouts,key(t));row('g-rows',[key(t),yen(t.yen),add?'別線追加':'元の買い目',r.quote.odds[key(t)].toFixed(1)+'倍',hit?'的中':'—'],hit?'hit':add?'added':'');}
}
root.MrtTypeGView={...api,clear,render};
})(typeof globalThis!=='undefined'?globalThis:this);
