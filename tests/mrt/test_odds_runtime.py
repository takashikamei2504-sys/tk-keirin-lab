import importlib.util
import json
from pathlib import Path
import tempfile
import io
import tarfile
import threading
import unittest
from unittest.mock import patch,Mock
from urllib.request import urlopen
from urllib.error import HTTPError
from http.server import ThreadingHTTPServer

spec=importlib.util.spec_from_file_location('runtime',Path(__file__).resolve().parents[2]/'ops/micro_odds/runtime.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

class RuntimeTest(unittest.TestCase):
    def test_persist_failure_and_public_api(self):
        with tempfile.TemporaryDirectory() as tmp:
            app=m.Runtime(tmp,fetch=lambda p:(_ for _ in ()).throw(OSError('offline')))
            status=app.cycle();self.assertEqual(status['state'],'error')
            self.assertEqual(m.odds.read(app.status_path)['stop_reason'],'OSError: offline')
            p=Path(tmp)/'data/mrt_odds/latest/202611271234.json'
            m.odds.write(p,{'saved':True})
            a=Path(tmp)/'data/mrt_odds/plans_A/2026-11-27/202611271234/123456-test.json'
            m.odds.write(a,{'A_saved':True})
            g=Path(tmp)/'data/mrt_odds/plans_G/2026-11-27/202611271234/123456-test.json'
            m.odds.write(g,{'G_saved':True})
            restarted=m.Runtime(tmp)
            m.odds.write(restarted.evaluation.report_path,{'report':'live'})
            m.odds.write(restarted.evaluation.status_path,{'state':'ok'})
            daily={'schema':'tk-mrt-results/v1','date':'2026-11-27','results':[{'race_id':'202611271234','status':'pending'}]}
            view={'schema':'tk-mrt-micro-synchronized-view/v1','report':{'report':'live'},'days':{'2026-11-27':daily}}
            m.odds.write(restarted.evaluation.view_path,view)
            server=ThreadingHTTPServer(('127.0.0.1',0),m.handler(restarted))
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            try:
                base='http://127.0.0.1:'+str(server.server_port)
                with urlopen(base+'/api/latest/202611271234.json') as r:
                    self.assertEqual(json.load(r),{'saved':True})
                    self.assertEqual(r.headers['Cache-Control'],'no-store')
                    self.assertEqual(r.headers['Access-Control-Allow-Origin'],m.ORIGIN)
                with urlopen(base+'/api/archive/2026-11-27') as r:
                    with tarfile.open(fileobj=io.BytesIO(r.read()),mode='r:gz') as archive:
                        self.assertIn('data/mrt_odds/latest/202611271234.json',archive.getnames())
                        self.assertIn('data/mrt_odds/plans_A/2026-11-27/202611271234/123456-test.json',archive.getnames())
                        self.assertIn('data/mrt_odds/plans_G/2026-11-27/202611271234/123456-test.json',archive.getnames())
                with urlopen(base+'/api/evaluation/micro_forward/latest.json') as r:
                    self.assertEqual(json.load(r),{'report':'live'});self.assertEqual(r.headers['Access-Control-Allow-Origin'],m.ORIGIN)
                with urlopen(base+'/api/evaluation/status') as r:self.assertEqual(json.load(r)['state'],'ok')
                with urlopen(base+'/api/evaluation/micro_forward/day/2026-11-27.json') as r:
                    self.assertEqual(json.load(r),{'schema':view['schema'],'report':view['report'],'results':daily})
                    self.assertEqual(r.headers['Cache-Control'],'no-store')
                    self.assertEqual(r.headers['Access-Control-Allow-Origin'],m.ORIGIN)
                for path in ['/api/evaluation/micro_forward/day/2026-11-28.json','/api/evaluation/../../runtime-status.json','/api/latest/../../runtime-status.json','/runtime-status.json','/api/trigger']:
                    with self.assertRaises(HTTPError) as ex:urlopen(base+path)
                    self.assertEqual(ex.exception.code,404)
            finally:server.shutdown();server.server_close();thread.join()
    def test_cycle_start_is_captured_before_variable_input_sync(self):
        with tempfile.TemporaryDirectory() as tmp:
            started=m.odds.stamp('2026-11-28T09:00:00+09:00')
            after_sync=started+m.timedelta(seconds=25)
            captured=[]
            def collect(**kwargs):
                captured.append(kwargs['cycle_started_at']);return {'state':'ok'}
            app=m.Runtime(tmp,collect=collect)
            app.sync=lambda at:None
            with patch.object(m.odds,'now',side_effect=[started,after_sync]):app.cycle()
            self.assertEqual(captured,[started])

    def test_retry_loop_reuses_scheduled_anchor(self):
        with tempfile.TemporaryDirectory() as tmp:
            app=m.Runtime(tmp)
            start='2026-11-28T09:00:00+09:00'
            app.cycle=Mock(side_effect=[{'state':'partial','cycle_started_at':start},{'state':'ok'}])
            app.stop=Mock()
            app.stop.is_set.side_effect=[False,True]
            app.stop.wait.side_effect=[False,True]
            app.loop()
            self.assertEqual(app.cycle.call_count,2)
            self.assertEqual(app.cycle.call_args.kwargs,{'cycle_started_at':m.odds.stamp(start)})

    def test_evaluation_lock_does_not_block_odds(self):
        with tempfile.TemporaryDirectory() as tmp:
            app=m.Runtime(tmp,collect=lambda **kw:{'state':'ok'});app.sync=lambda at:None
            app.evaluation.lock.acquire()
            try:self.assertEqual(app.cycle()['state'],'ok')
            finally:app.evaluation.lock.release()

    def test_overlap(self):
        with tempfile.TemporaryDirectory() as tmp:
            app=m.Runtime(tmp);app.lock.acquire()
            self.assertIsNone(app.cycle());app.lock.release()

if __name__=='__main__':unittest.main()
