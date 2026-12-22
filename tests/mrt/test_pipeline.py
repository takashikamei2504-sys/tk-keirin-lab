import datetime as dt,pathlib,sys,unittest,tempfile,json
from unittest.mock import patch
ROOT=pathlib.Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'mrt/engine'))
from mrt.entry import serving_card,PendingFieldSize,UnsupportedFieldSize
from mrt.publish import freeze,identity,run
from mrt.results import parse_result
class PipelineContracts(unittest.TestCase):
 def input(self):
  players={str(c):{'rider_id':str(100+c),'score':80.,'style':'逃' if c in [1,4,6] else '追'} for c in range(1,8)}
  return {'race_id':'202611234201','date':'20261123','venue':42,'race_no':1,'roster':list(range(1,8)),'lines':[[1,2,3],[4,5],[6,7]],'unknown_cars':[],'names':{str(c):str(c) for c in range(1,8)},'entry':{'players':players}}
 def test_freeze_rejects_late_and_training_dates(self):
  r=self.input();meta={'start_at':'2026-11-23T16:05:00+09:00','sales_close_at':'2026-11-23T16:00:00+09:00'};close=dt.datetime.fromisoformat(meta['sales_close_at'])
  with self.assertRaises(ValueError):freeze(r,meta,{'history_through':'20261121'},close)
  with self.assertRaises(ValueError):freeze(r,meta,{'history_through':'20261123'},close-dt.timedelta(minutes=5))
  with patch('mrt.publish.tool.options',return_value={}),patch('mrt.publish.now',return_value=close):
   with self.assertRaises(ValueError):freeze(r,meta,{'history_through':'20261121'},close-dt.timedelta(minutes=5))
 def test_closed_short_field_is_confirmed_without_freezing(self):
  rid='202611234201';date='2026-11-23';close=dt.datetime.fromisoformat('2026-11-23T16:00:00+09:00');now=close+dt.timedelta(hours=1)
  meta={'sales_close_at':close.isoformat(),'start_at':'2026-11-23T16:05:00+09:00','field_size':5}
  confirmed={**meta,'field_confirmation_source':'public_day_feed','field_confirmation_at':now.isoformat()}
  def card(raw,race_id,lineup_feed=None,observed_at=None):
   if lineup_feed is None:raise PendingFieldSize(meta)
   raise UnsupportedFieldSize(confirmed)
  def get(url,refresh=False):
   if 'api_race_list' in url:return 'race_id='+rid
   if 'raw.githubusercontent' in url:return json.dumps({'date':date})
   return 'entry'
  with tempfile.TemporaryDirectory() as root,patch('mrt.publish.joblib.load',return_value={}),patch('mrt.publish.Fetcher.__init__',return_value=None),patch('mrt.publish.Fetcher.get',side_effect=get),patch('mrt.publish.serving_card',side_effect=card),patch('mrt.publish.now',return_value=now),patch('mrt.publish.time.sleep'),patch('mrt.publish.freeze') as frozen:
   result=run(date,root)
   self.assertEqual(result['races'][0]['availability_reason'],'unsupported_field_size')
   self.assertEqual(result['races'][0]['field_confirmation_source'],'public_day_feed')
   self.assertEqual(result['errors'],[])
   frozen.assert_not_called()
 def test_input_identity_changes(self):
  r=self.input();meta={'start_at':'x','sales_close_at':'y'};a=identity(r,meta);r['lines'][0]=[2,1,3];self.assertNotEqual(a,identity(r,meta));r=self.input();r['entry']['players']['1']['rider_id']='999';self.assertNotEqual(a,identity(r,meta))
 def test_no_unconfirmed_entry(self):
  with self.assertRaises(ValueError):serving_card('<title>nothing</title>','202611234201')
 def result(self):
  rows=''.join('<tr class="PlayerList">'+''.join('<td>'+v+'</td>' for v in [str(c)+'着','',str(c),'<a href="https://keirin.netkeiba.com/db/profile/?id='+str(100+c)+'">選手</a>','','','逃','B' if c==1 else ''])+'</tr>' for c in range(1,8))
  return '<link rel="canonical" href="https://keirin.netkeiba.com/race/result/?race_id=202611234201"><p>レースが確定しました</p><div class="Race_Data">発走 16:05 締切 16:00</div><table id="All_Result_Table">'+rows+'</table><tr class="Tan3"><td class="Result">1&gt;2&gt;3</td><td class="Payout">1,500円</td></tr>'
 def test_result_requires_same_riders_and_schedule(self):
  p={'race_id':'202611234201','start_at':'2026-11-23T16:05:00+09:00','input':self.input()};h=self.result();r=parse_result(h,p);self.assertEqual(r['payouts'],{'1-2-3':1500});self.assertEqual(r['back'],[1])
  with self.assertRaises(ValueError):parse_result(h.replace('id=101','id=999'),p)
  with self.assertRaises(ValueError):parse_result(h.replace('発走 16:05','発走 16:15'),p)
  r=parse_result(h.replace('6着','棄').replace('7着','失'),p);self.assertEqual((r['status'],r['payouts'],r['statuses'],r['roster']['7'],sorted(r['ranks'])),('final',{'1-2-3':1500},{'6':'棄','7':'失'},'107',['1','2','3','4','5']))
  with self.assertRaises(ValueError):parse_result(h.replace('7着','失').replace('1&gt;2&gt;3','1&gt;2&gt;7'),p)
  with self.assertRaises(ValueError):parse_result(h.replace('7着','失').replace('1&gt;2&gt;3','1&gt;2&gt;4'),p)  # 4 is rank 4, not top3
  with self.assertRaises(ValueError):parse_result(h.replace('7着','失').replace('id=107','id=999'),p)
  for word,label in (('欠','欠場'),('取消','取消')):
   r=parse_result(h.replace('7着',word),p);self.assertEqual((r['status'],r['reason_code']),('excluded','refund_race_not_accounted'));self.assertIn('車番7'+label,r['reason']);self.assertIn('checked_at',r);self.assertNotIn('payouts',r)
  with self.assertRaises(ValueError):parse_result(h.replace('7着','落'),p)
  self.assertEqual(parse_result(h.replace('レースが確定しました','レース前'),p)['status'],'pending')
if __name__=='__main__':unittest.main()
