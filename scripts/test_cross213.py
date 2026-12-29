import unittest
from cross213 import JST,update,stats,law,picks
from datetime import datetime


class Test(unittest.TestCase):
    def test_rules(self):
        order=[7,2,1,3,5,4,6]
        lines=[[3,7],[2,5],[1,4,6]]
        self.assertEqual([t['pat'] for t in picks(order,lines)],['214','314'])
        self.assertEqual(law([1,3,5]),[2,3])
        self.assertEqual(law([7,6,2]),[7,1])
        self.assertEqual(picks(order,[[3,7],[2],[1,4,5,6]])[0]['cars'],[1,7,3])
        self.assertEqual(picks(order,[[7,1],[2,3,4,5,6]])[0]['modes'],['A'])
        self.assertEqual(picks(order,[[5,7],[2,3,4,1,6]])[0]['modes'],['B'])

    def test_lifecycle(self):
        db={'days':{}}
        entries=[dict(car_number=i,competition_score=100-i,class_rank='A2',line_position=p)
                 for i,p in enumerate(['1-2','2-1','1-1','2-2','2-3','3-1','3-2'],1)]
        r=dict(entries=entries,venue='松戸',race_number=2,close_time='12:00',start_time='12:05',n_cars=7)
        prev=dict(r,race_number=1,close_time='11:30')
        day='2026-12-29'
        feed=dict(date=day,races=[prev,r])
        def tick(h,m):
            update(db,feed,datetime(2026,12,29,h,m,tzinfo=JST))
            return db['days'][day]['rows']['松戸-2']
        row=tick(11,40)
        self.assertNotIn('ABC',row['tickets'][0]['modes'])
        prev.update(result_top3=[1,3,4],payout_trifecta=810)
        tick(11,50)
        tick(11,51)
        self.assertEqual(row['tickets'][0]['modes'],['A','B','AB','ABC'])
        self.assertEqual(stats(db)['ALL']['bets'],0)
        r.update(result_top3=[2,1,3],payout_trifecta=1500)
        tick(12,10)
        tick(12,30)
        for item in stats(db).values():
            self.assertEqual(item,dict(races=1,bets=1,hits=1,total=1500,maximum=1500))
        self.assertEqual(db['days'][day]['rows']['松戸-1']['status'],'missed')
        db['days'].clear()
        prev.pop('result_top3')
        r.pop('result_top3')
        r.pop('payout_trifecta')
        tick(11,40)
        prev['result_top3']=[1,3,4]
        self.assertNotIn('checked',tick(12,0))
        r['entries'][0]['is_absent']=True
        self.assertEqual(tick(12,20)['status'],'excluded')

    def test_secondary_source(self):
        from cross213 import payouts,supplement
        html = """2026年12月29日 払戻金一覧<h3>3連単</h3>
        <span class="velodrome">岐阜競輪</span><table>
        <tr><td class="race">1R</td><td class="order"><p><span>1</span>-3-4</p></td>
        <td class="refund"><span>1,240</span></td></tr>
        <tr><td class="race">2R</td><td class="order">2-1-3 2-3-1</td>
        <td class="refund">200 300</td></tr></table><h3>2車単</h3>"""
        with self.assertRaises(ValueError):
            payouts(html,'2026-12-28')
        confirmed=payouts(html,'2026-12-29')
        self.assertEqual(confirmed,{('岐阜',1):([1,3,4],1240)})
        r=dict(venue='岐阜',race_number=1,n_cars=7,entries=[{}]*7,start_time='10:00')
        feed=dict(date='2026-12-29',races=[r])
        supplement(feed,confirmed,datetime(2026,12,29,9,59,tzinfo=JST))
        self.assertNotIn('result_top3',r)
        supplement(feed,confirmed,datetime(2026,12,29,10,8,tzinfo=JST))
        self.assertEqual(r['payout_trifecta'],1240)

    def test_daily_rollover(self):
        from cross213 import recalc
        row=dict(status='done',tickets=[dict(cars=[2,1,3],modes=['A','B','AB'])],
                 result=[2,1,3],pay=1300)
        db={'days':{'2026-12-28':{'rows':{'x':row}},'2026-12-29':{'rows':{}}}}
        recalc(db)
        recalc(db)
        self.assertEqual(db['stats']['ALL']['total'],1300)
        self.assertEqual(db['days']['2026-12-29']['stats']['ALL']['bets'],0)
        self.assertEqual(db['stats']['ABC']['bets'],0)

if __name__=='__main__':
    unittest.main()
