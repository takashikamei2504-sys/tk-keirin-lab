import copy
from datetime import timedelta
from itertools import permutations
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest
from mrt import odds,type_g as g
from test_odds import original,micro,page,URL,AT

def fixture():
    p=original();s=micro(p);s.update({'schema':'tk-mrt-micro-forward/v1','model_sha256':'fixed','start_at':p['start_at']})
    s['methods']['A_original']=copy.deepcopy(s['methods']['D_hybrid'])
    q=odds.parse(page().replace('11:59現在','12:42現在'),URL.removesuffix('?pageType=showResult')+odds.QUERY,p,AT+timedelta(minutes=43))
    q['odds']={k:200.0 for k in q['odds']}
    bought={g.key(t) for t in s['methods']['A_original']}
    keys=[k for k in q['odds'] if k not in bought][:10]
    ident=[[int(k),v,'rider'] for k,v in s['roster'].items()]
    c={'schema':'tk-crossline-expanded-shadow/v1','version':'crossline-expanded-shadow-v1-20261119',
       'race_id':'2026-11-26:函館:1','date':'2026-11-26','venue':'函館','race_no':1,'identity':ident,
       'source_generated_at':'2026-11-26T10:00:00+09:00','saved_at':'2026-11-26T11:00:00+09:00',
       'cutoff':p['start_at'],'lineup':[[1,2,3],[4,5],[6,7]],'variants':{str(n):keys[:n] for n in (4,6,8,10)}}
    c['baseline']={'race_id':c['race_id'],'identity':ident,'lineup':c['lineup'],
                   'source_generated_at':c['source_generated_at'],'saved_at':c['saved_at'],
                   'forecast':{'candidate4':keys[:4],'eligible':False}}
    return p,s,q,c,AT+timedelta(minutes=43)

class TypeGTest(unittest.TestCase):
    def test_fixed_formula_rank_four_extras_and_no_original_mutation(self):
        _,s,q,c,at=fixture();before=copy.deepcopy(s)
        with patch.dict(g.POLICY,{'first_date':'2026-11-26'}):p=g.plan(q,s,c,at)
        self.assertEqual(s,before);self.assertEqual(p['stake_yen'],3400);self.assertEqual(len(p['added_tickets']),4)
        self.assertEqual([g.key(t) for t in p['added_tickets']],c['variants']['10'][:4])
        self.assertEqual(sum(t['yen'] for t in p['methods']['G_base']),3000)
        self.assertTrue(g.safe(p['tickets'],q));self.assertFalse(p['safety']['automatic_promotion'])
        # Legacy D and A have no new G data or amounts embedded in them.
        self.assertEqual(odds.plan(q,s,at)['policy'],odds.POLICY)

    def test_base_skip_no_new_entry_low_price_rejected_and_roster_time_guards(self):
        _,s,q,c,at=fixture()
        with patch.dict(g.POLICY,{'first_date':'2026-11-26'}):
            low=copy.deepcopy(q);low['odds']={k:1 for k in q['odds']}
            p=g.plan(low,s,c,at);self.assertEqual(p['tickets'],[])
            low=copy.deepcopy(q)
            for k in c['variants']['10']:low['odds'][k]=1
            p=g.plan(low,s,c,at);self.assertEqual(p['added_tickets'],[])
            bad=copy.deepcopy(c);bad['identity'][0][1]='wrong'
            with self.assertRaisesRegex(ValueError,'roster'):g.plan(q,s,bad,at)
            bad=copy.deepcopy(c);bad['saved_at']=(at+timedelta(seconds=1)).isoformat()
            with self.assertRaisesRegex(ValueError,'time'):g.plan(q,s,bad,at)
        with self.assertRaisesRegex(ValueError,'registration'):g.plan(q,s,c,at)

    def test_saved_G_reproduction_fixed_cutoff_and_tamper_exclusion(self):
        _,s,q,c,at=fixture()
        with TemporaryDirectory() as tmp,patch.dict(g.POLICY,{'first_date':'2026-11-26'}):
            root=Path(tmp);rid=s['race_id'];p=g.plan(q,s,c,at)
            odds.write(root/'data/mrt_research/micro_forward/snapshots'/(rid+'.json'),s)
            odds.write(root/'data/mrt_odds/snapshots/2026-11-26'/rid/'quote.json',q)
            f=root/'data/mrt_odds/plans_G/2026-11-26'/rid/'G.json';odds.write(f,p)
            odds.write(root/'data/mrt/2026-11-26/results.json',{'results':[{'race_id':rid,'status':'final','roster':s['roster'],'payouts':{g.key(p['added_tickets'][0]):10000}}]})
            out=g.evaluate(root);trial=next(iter(out['trials'].values()))
            self.assertEqual(trial['evaluated_races'],1);self.assertEqual(trial['summary']['G']['payout'],10000)
            self.assertEqual(trial['summary']['G_base']['payout'],0);self.assertFalse(trial['eligible_for_human_review'])
            self.assertEqual(out['uncovered_final_7car_MICRO'],[])
            later=g.plan(q,s,c,at+timedelta(minutes=3));odds.write(f.with_name('later.json'),later)
            self.assertEqual(next(iter(g.evaluate(root)['trials'].values()))['evaluated_races'],1)
            p['stake_yen']+=100;odds.write(f,p)
            self.assertEqual(g.evaluate(root)['trials'],{})

    def test_runtime_optional_cross_sync_and_archive_import(self):
        from test_odds_runtime import m
        from scripts.micro_odds_backup import restore
        import io,tarfile,json
        p,s,q,c,at=fixture();rid=p['race_id'];day='2026-11-26';base='data/mrt/'+day+'/'
        filename=rid+'-abc.json';cross=str(g.cross_path(day,p['venue_name'],1))
        manifest={'schema':'tk-mrt-day/v1','date':day,'races':[{'status':'ready','race_id':rid,'file':filename,'sales_close_at':p['sales_close_at'],'identity_sha256':p['identity_sha256']}]}
        files={base+'index.json':manifest,base+filename:p,'data/mrt_research/micro_forward/snapshots/'+rid+'.json':s,cross:c}
        with TemporaryDirectory() as tmp:
            app=m.Runtime(tmp,fetch=lambda path:files[path]);app.sync(at)
            self.assertEqual(odds.read(Path(tmp)/cross),c)
            def missing(path):
                if path==cross:raise OSError('cross offline')
                return files[path]
            app.fetch=missing;app.sync(at)  # Optional G source never fails original input sync.
            buf=io.BytesIO()
            with tarfile.open(fileobj=buf,mode='w:gz') as ar:
                payload=b'{}';info=tarfile.TarInfo('data/mrt_odds/plans_G/'+day+'/'+rid+'/test.json');info.size=len(payload);ar.addfile(info,io.BytesIO(payload))
            self.assertEqual(restore(buf.getvalue(),Path(tmp),day),1)

    def test_collector_saves_G_and_failure_does_not_block_A_D(self):
        from unittest.mock import patch as mockpatch
        from mrt.odds import run,write
        p,s,q,c,at=fixture()
        at=AT+timedelta(minutes=32);q={**q,'captured_at':at.isoformat(),'published_at':at.isoformat()}
        with TemporaryDirectory() as tmp,patch.dict(g.POLICY,{'first_date':'2026-11-26'}):
            root=Path(tmp);rid=s['race_id']
            write(root/'data/mrt/2026-11-26/index.json',{'races':[{'race_id':rid,'file':rid+'-test.json','status':'ready','identity_sha256':p['identity_sha256']}]})
            write(root/'data/mrt/2026-11-26'/(rid+'-test.json'),p);write(root/'data/mrt_research/micro_forward/snapshots'/(rid+'.json'),s)
            write(root/g.cross_path('2026-11-26','函館',1),c)
            with mockpatch('mrt.odds.parse',return_value=q):
                result=run(root,clock=lambda:at,get=lambda u:'page',discover=lambda:{rid:URL})
            self.assertEqual(result['counts']['comparison_G_plans_saved'],1)
            saved=list((root/'data/mrt_odds/plans_G').glob('*/*/*.json'));self.assertEqual(len(saved),1)
            # A later G failure is isolated after original D/A files are saved.
            at2=at+timedelta(minutes=10)
            with mockpatch('mrt.odds.parse',return_value={**q,'captured_at':at2.isoformat(),'published_at':at2.isoformat()}),mockpatch('mrt.type_g.plan',side_effect=OSError('G offline')):
                result=run(root,clock=lambda:at2,get=lambda u:'page',discover=lambda:{rid:URL})
            self.assertEqual(result['counts']['plans_saved'],1);self.assertEqual(result['counts']['comparison_A_plans_saved'],1)
            self.assertEqual(result['counts']['comparison_G_unavailable'],1)

if __name__=='__main__':unittest.main()
