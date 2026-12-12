import copy
from datetime import datetime
import unittest
from shadow import apply, render, MODELS

DAY='2026-12-12'
def at(t):return datetime.fromisoformat(DAY+'T'+t+':00+09:00')


class ShadowTest(unittest.TestCase):
    def setUp(self):
        self.r={'race_id':'202612128504','venue':'佐世保','race_number':4,'n_cars':9,'is_girls':False,
                'entries':[{'car_number':n,'rider_id':str(100+n),'class_rank':'S2','is_absent':False} for n in range(1,10)],
                'start_time':'12:33','close_time':'12:28'}
        self.ledger={'day':DAY,'races':{}}
    def tick(self,observed,generated=None):
        apply(self.ledger,{'date':DAY,'generated_at':at(generated or observed).isoformat(),'races':[self.r]},at(observed),'fixture')
    def result(self,pick):
        self.r.update(result_top3=pick,result_places=[[n] for n in pick],payout_trifecta=4820,
                      payouts={'trifecta':[{'combo':pick,'payout':4820}]})
    def test_pair_freeze_settle_and_correct(self):
        self.tick('11:00')
        record=self.ledger['races'][self.r['race_id']]
        fixed=copy.deepcopy(record['fixed'])
        for picks in fixed['picks'].values():self.assertEqual(len(set(map(tuple,picks))),6)
        self.tick('11:10')
        self.result([2,4,1]);self.tick('12:40')
        self.assertEqual(record['history'][0]['result']['returns'],{MODELS[0]:4820,MODELS[1]:0})
        self.tick('12:45','12:40')
        self.assertEqual(len(record['history']),1)
        self.result([8,7,5]);self.tick('13:05')
        self.assertEqual(record['history'][-1]['result']['returns'],{MODELS[0]:0,MODELS[1]:4820})
        self.assertEqual(record['fixed'],fixed)
        self.assertIn('固定 1R ／ 確定 1R',render([self.ledger]))
    def test_late_or_ineligible(self):
        self.tick('12:28')
        self.result([2,4,1]);self.tick('12:50')
        self.assertFalse(self.ledger['races'])
        self.r.pop('payouts');self.r.pop('result_places');self.r.pop('result_top3');self.r.pop('payout_trifecta')
        self.r['entries'][0]['is_absent']=True
        self.tick('11:00')
        self.assertFalse(self.ledger['races'])
    def test_refund_or_inconsistent_labels(self):
        self.tick('11:00');self.result([2,4,1]);self.r['payout_trifecta']=100
        self.tick('12:50')
        rec=self.ledger['races'][self.r['race_id']]
        self.assertEqual(rec['history'],[])
        self.r['entries'][7]['is_absent']=True;self.tick('13:05')
        self.assertIn('返還',rec['status'])
        self.assertIn('確定 0R',render([self.ledger]))

if __name__=='__main__':unittest.main()
