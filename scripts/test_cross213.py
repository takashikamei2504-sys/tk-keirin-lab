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

if __name__=='__main__':
    unittest.main()
