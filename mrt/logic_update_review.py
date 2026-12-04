"""Isolated chronological update audit; never exports or promotes serving weights."""
import collections,copy,datetime,gzip,hashlib,json,pathlib
import joblib,numpy as np
from .research_data import ROOT,MODEL,load_corpus,digest,dump,input_only,results_map,roster,score,comparison,v3
from .research import fit_candidate,retrospective_compare
from .teacher_comparison import run as teacher_compare,summarize
OUT=ROOT/'data/mrt_research/logic_review_20261204'
TEMP=pathlib.Path('/tmp/mrt_dec4_research_candidate.joblib')
PROTOCOL={'training_through':'20261130','test_first':'20261201','test_through':'20261203','candidates':['V3 unchanged architecture refit on seed plus Nov22-30 teacher records'],'fixed_budget_yen':10000,'tuning_on_test':False,'automatic_promotion':False,'prospective_test':False,'purpose':'exploratory chronological replay only; not monthly adoption eligibility','model_path':'temporary research-only cache; no serving model export'}
def train():
 OUT.mkdir(parents=True,exist_ok=True)
 data,audit=load_corpus(ROOT);train=[r for r in data if r['date']<=PROTOCOL['training_through']]
 assert sum(r['date']>'20261121' for r in train)==108
 manifest={'protocol':PROTOCOL,'training_records':len(train),'training_ids_sha256':hashlib.sha256(json.dumps([r['forecast_id'] for r in train]).encode()).hexdigest(),'baseline_model_sha256':digest(MODEL),'audit_at_training':audit}
 dump(OUT/'protocol.json',manifest)
 candidate=fit_candidate(train);joblib.dump(candidate,TEMP,compress=3)
 print('candidate fitted',len(train),flush=True)
def diagnostics(rows):
 def detail(items):
  return {'races':len(items),'teacher_has_pair':sum(r['teacher_has_winning_pair'] for r in items),'model_has_pair':sum(r['mrt_has_winning_pair'] for r in items),'model_B_correct':sum(r['mrt_b_top'] in (r['actual_back'] or []) for r in items),'B_evaluable':sum(bool(r['actual_back']) for r in items),'model_missing_pair':sum(not r['mrt_has_winning_pair'] for r in items),'model_third_only_miss':sum(r['mrt_has_winning_pair'] and not r['mrt_hit'] for r in items),'teacher_profit':sum(r['teacher_return']-10000 for r in items),'model_profit':sum(r['mrt_return']-10000 for r in items),'mean_shared_stake':sum(r['shared_ticket_stake_min_yen'] for r in items)/len(items) if items else None,'miss_classes':dict(collections.Counter(r['mrt_miss_class'] for r in items))}
 return {'all':detail(rows),'teacher_only_hits':detail([r for r in rows if r['teacher_hit'] and not r['mrt_hit']]),'by_field':{str(n):detail([r for r in rows if r['field_size']==n]) for n in [7,9]}}
def evaluate():
 data,audit=load_corpus(ROOT);current=joblib.load(MODEL);candidate=joblib.load(TEMP)
 assert candidate['history_through']=='20261130'
 validation=[r for r in data if PROTOCOL['test_first']<=r['date']<=PROTOCOL['test_through']]
 test_refs=[json.loads(p.read_text()) for p in (ROOT/'data/mrt_teacher/records').glob('*.json') if PROTOCOL['test_first']<=json.loads(p.read_text())['date']<=PROTOCOL['test_through']]
 assert len(test_refs)==49, 'Wait for all 49 December teacher records'
 input_excluded=[{'race_id':r['race_id'],'forecast_id':r['forecast_id'],'reason':'No independently verified pre-start input; no reconstruction from post-race data'} for r in test_refs if r['forecast_id'] not in {v['forecast_id'] for v in validation}]
 for day in ['2026-12-01','2026-12-02','2026-12-03']:
  assert json.loads((ROOT/'data/mrt_teacher/days'/(day+'.json')).read_text())['state']=='up_to_date', 'Collection incomplete'
 report=retrospective_compare(current,candidate,validation)
 report.update(input_excluded=input_excluded,collected_test_records=len(test_refs),candidate_model_sha256=digest(TEMP),protocol=PROTOCOL,validation_available=len(validation),corpus_audit=audit,baseline_model_sha256=digest(MODEL),production_unchanged=digest(MODEL)==json.loads((OUT/'protocol.json').read_text())['baseline_model_sha256'])
 # Same-race teacher/saved-model comparison is a separate diagnostic, not model training.
 comp=teacher_compare(ROOT)
 with gzip.open(OUT/'teacher_comparison.json.gz','wt',encoding='utf-8') as f:json.dump(comp,f,ensure_ascii=False)
 report['teacher_comparison']={period:{'metrics':summarize(rows),'diagnostics':diagnostics(rows)} for period,rows in [('november',[r for r in comp['rows'] if r['date']<='20261130']),('december',[r for r in comp['rows'] if '20261201'<=r['date']<='20261203'])]}
 refs=[json.loads(p.read_text()) for p in (ROOT/'data/mrt_teacher/records').glob('*.json')]
 nov=[r for r in refs if '20261122'<=r['date']<='20261130']
 report['explanation_extraction_audit']={'races':len(nov),'parsed_condition_branches':sum(len(r['labels'].get('condition_scenarios',[])) for r in nov),'races_with_condition_branches':sum(bool(r['labels'].get('condition_scenarios')) for r in nov),'unresolved_conditions':sum(r['labels'].get('unresolved_conditions',0) for r in nov),'races_with_unresolved_conditions':sum(bool(r['labels'].get('unresolved_conditions')) for r in nov),'unresolved_action_mentions':sum(r['labels'].get('unresolved_action_mentions',0) for r in nov),'interpretation':'Extractor unresolved counters are diagnostics, not labeled parsing accuracy; no full article copied.'}
 # Supplement: include paid races with disqualified riders, whose top-three payouts
 # are independently verified by teacher_compare, while retaining the primary rule.
 resmap=results_map(ROOT);validrefs={v['race_id']:v for v in validation};extended=[]
 for frozen in comp['rows']:
  rid=frozen['race_id']
  if rid not in validrefs:continue
  r=validrefs[rid];res=resmap[rid];inp=input_only(r)
  cur=score(v3.predict_input(current,inp),res,roster(r),r)
  cand=score(v3.predict_input(candidate,inp),res,roster(r),r)
  assert cur['payout']==frozen['mrt_return']
  extended.append({'race_id':rid,'date':r['date'],'month':r['date'][:6],'field_size':len(r['roster']),'race_class':r['entry'].get('race_class') or '不明','current':cur,'candidate':cand})
 report['supplement_including_disqualifications']={'purpose':'Coverage sensitivity using independently verified payable outcomes; no model selection or tuning','metrics':comparison(extended),'rows':extended}
 report['teacher_same_primary_cohort']=summarize([x for x in comp['rows'] if x['race_id'] in {r['race_id'] for r in report['rows']}])
 report['B_evaluable_races']=sum(row['current']['B_correct'] is not None for row in report['rows'])
 report['snapshot_baseline_differences']=[]
 frozen={r['race_id']:r for r in comp['rows']}
 for row in report['rows']:
  snap=frozen.get(row['race_id'])
  if snap and (row['current']['payout']!=snap['mrt_return'] or row['current']['points']!=snap['mrt_points']):
   report['snapshot_baseline_differences'].append({'race_id':row['race_id'],'replay_payout':row['current']['payout'],'saved_payout':snap['mrt_return'],'replay_points':row['current']['points'],'saved_points':snap['mrt_points']})
 dump(OUT/'replay.json',report)
 print(json.dumps({k:v for k,v in report.items() if k!='rows'},ensure_ascii=False),flush=True)
def render():
 r=json.loads((OUT/'replay.json').read_text());m=r['metrics'];nov=r['teacher_comparison']['november'];dec=r['teacher_comparison']['december']
 a=m['current'];b=m['candidate'];d=nov['diagnostics']['teacher_only_hits'];e=r['explanation_extraction_audit']
 lines=['# Mr.T追加蓄積データによるMRTロジック更新検証（2026年12月4日）','',
 '追加学習のみの更新は今回採用しない。構造改善の研究余地はあるが、利益指標の改善を確認できていない。本番モデルは変更していない。以下は時系列を分けた過去再計算であり、将来の成績を保証する前向き検証ではない。自動採用は行わない。','',
 '## 対象と方法','',
 f"既存7,126件に、11月22〜30日の本家公開予想108件を加え、計7,234件で現行V3と同じ構造を再学習した。12月1〜3日は学習・パラメータ選択に使わず比較用とした。検証用に利用可能な予想は{r['validation_available']}件、通常決着として比較できたのは{m['paired_races']}件。レース前入力がない1件（202612012801）は比較から除外し、事後入力で埋めていない。その他の除外理由も replay.json に全件記録。両者とも1レース1万円。候補は1種類に固定し、比較結果を見た後の調整はしていない。",'',
 '12月1〜3日の49件は、日付「12月3日」と「12月03日」の文字列照合差により取得が保留されていた。日付として比較する修正と誤日付・曖昧日付を拒否するテストを追加し、公開予想と別ページの実結果を再照合して収集した。当日未公開予想は対象外。新規入力はレース前の保存時刻と選手IDを確認して使用。全文の再掲載はしていない。','',
 '既存7,126件の出走表は事後取得を含むため、過去全期間を独立した前向き検証とは扱わない。本家の公開時刻も独立検証していない。','',
 '## 12月分での現行版と追加学習版の比較','',
 '| 項目 | 現行V3 | 追加学習版 |','|---|---:|---:|',
 f"| 比較レース | {a['races']} | {b['races']} |",
 f"| 的中率 | {100*a['hit_rate']:.2f}% | {100*b['hit_rate']:.2f}% |",
 f"| 回収率 | {a['return_percent']:.2f}% | {b['return_percent']:.2f}% |",
 f"| B的中率 | {100*a['B_accuracy']:.2f}% | {100*b['B_accuracy']:.2f}% |",
 f"| 平均買い目点数 | {a['mean_points']:.2f} | {b['mean_points']:.2f} |",
 f"| 本家買い目の平均再現率 | {100*a['teacher_ticket_recall']:.2f}% | {100*b['teacher_ticket_recall']:.2f}% |",'',
 '本家買い目再現率は、本家の三連単のうちモデル買い目にも含まれる割合を各レースで求めた平均。点数の増加でも上昇するため、単独では品質改善と判断しない。','',
 '### 高配当依存を確認する共通レース除外','',
 '| 除外するレース数 | 現行回収率 | 追加学習版回収率 |','|---|---:|---:|']
 for x in m['highest_payout_exclusions']:
  lines.append(f"| {x['removed']} | {x['current']['return_percent']:.2f}% | {x['candidate']['return_percent']:.2f}% |")
 ext=r['supplement_including_disqualifications']['metrics'];ea=ext['current'];eb=ext['candidate']
 lines+=['','### 失格者が出たレースも含めた48件での補足比較','',
 '研究側の厳格な通常決着条件では失格者が出た3件を除外した。ただし、その3件も三連単の払戻は確定しており、本家・保存済み予想との照合を通過しているため、全48件で同じ候補を追加比較した。候補の再学習や調整はしていない。収集49件のうち、レース前入力がない1件のみ比較不能。','',
 '| 項目 | 現行V3 | 追加学習版 |','|---|---:|---:|',
 f"| 比較レース | {ea['races']} | {eb['races']} |",
 f"| 的中率 | {100*ea['hit_rate']:.2f}% | {100*eb['hit_rate']:.2f}% |",
 f"| 回収率 | {ea['return_percent']:.2f}% | {eb['return_percent']:.2f}% |",
 f"| B的中率 | {100*ea['B_accuracy']:.2f}% | {100*eb['B_accuracy']:.2f}% |",
 f"| 本家買い目の平均再現率 | {100*ea['teacher_ticket_recall']:.2f}% | {100*eb['teacher_ticket_recall']:.2f}% |",'',
 f"同じ48件での本家回収率は{dec['metrics']['teacher_roi_percent']:.2f}%（15件的中）。45件・48件の双方で追加学習版の回収率は下がった。上記の高配当除外方針による比較でも優位性は確認できず、今回の単純な追加学習版は採用しない。",'']
 lines+=['','現行・候補のどちらかの払戻が大きい順で、同じレースを双方から除外した。3日間の小標本のため、日・会場への偏りは未解消。','',
 '## 11月の本家との相違から分かった更新余地','',
 f"同一条件で比較できる105件では、本家回収率{nov['metrics']['teacher_roi_percent']:.2f}%、MRTは{nov['metrics']['mrt_roi_percent']:.2f}%。本家のみ的中した{d['races']}件のうち、MRTの1・2着ペア自体がないケースは{d['model_missing_pair']}件、ペアはあるが3着がないケースは{d['model_third_only_miss']}件だった。3着の一律補完だけでは、主要な取りこぼしを解消できない。",'',
 '優先する仮説は次の順序。すべて追加検証を要し、今回の結果だけで構造変更を採用しない。','',
 '1. **1・2着ペアを本家の購入優先度から直接学ぶ。** 現行はBを推定し、B条件付きの着順を順に推定している。本家のペア単位の予算配分を別の教師目標とし、特に現行で車自体は買っているのに組合せとして落としている筋を検証する。実着順と本家の選択を分けて評価する。',
 '2. **9車を分けて検証する。** 11月9車21件では本家121.24%、MRT74.37%。平均点数は本家28.71点、MRT21.38点。7車84件では本家76.80%、MRT89.22%。本家に全体を近づけるだけでは改善にならず、9車のペア選択・点数・配分を個別に扱う必要がある。少数の高配当の影響は残る。',
 '3. **解説の条件分岐の抽出と買い目への接続を改善する。** 現行の着順学習は標準で実着順75%・本家買い目25%の混合目標を用いる。動作ラベルの学習ヘッドは現行V3の買い目推論に直接は使用されず、出力解説はB仮説と買い目から組み立てる定型文が中心。解説ラベルを追加するだけで展開推論が深まる実装ではない。',
 f"   11月108件では条件分岐を{e['parsed_condition_branches']}件抽出した一方、解釈未確定の条件表現は{e['unresolved_conditions']}件（{e['races_with_unresolved_conditions']}レース）、動作表現は{e['unresolved_action_mentions']}件あった。これは抽出器の未確定カウンターであり、文章全体の解析精度ではない。人手で正解を付ける小規模な評価集合を作り、主体・否定・条件・代替展開を評価する余地が大きい。",'',
 '## 採用判断','',
 f"追加学習による回収率差は{b['return_percent']-a['return_percent']:+.2f}ポイント、的中率差は{100*(b['hit_rate']-a['hit_rate']):+.2f}ポイント。本家再現度と利益指標の両方で判定し、改善が一貫しない場合は現行を維持する。",'',
 '今回の比較は月次の採用条件（検証100件・14日、さらに前向き200件・28日）を満たさない。候補は一時的な研究用キャッシュにのみ保存し、自動候補登録・シャドウ稼働・本番モデル差し替えは実施していない。本番採用には比較結果を受けた意思決定が必要。', '',
 f"本番モデルSHA-256: `{r['baseline_model_sha256']}`。検証終了時も一致: `{r['production_unchanged']}`。保存済み現行予想と再計算の払戻・点数の差異: {len(r['snapshot_baseline_differences'])}件。",'',
 '再実行: `OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2 python -m mrt.logic_update_review train` → `python -m mrt.logic_update_review evaluate` → `python -m mrt.logic_update_review render`。学習には protocol.json に固定した日付を使用する。', '',
 '詳細: protocol.json（事前固定条件）、replay.json（レース別・車数別・級班別と除外理由）、teacher_comparison.json.gz（本家との同一レース比較、gzip圧縮）。']
 (OUT/'REPORT.md').write_text('\n'.join(lines)+'\n')
if __name__=='__main__':
 import sys
 {'train':train,'evaluate':evaluate,'render':render}[sys.argv[1]]()
