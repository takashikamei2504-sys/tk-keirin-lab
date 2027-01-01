from condor import record, dt, JST
for size in (7,9):
    db={'days':{}}
    r=dict(venue='場',race_number=1,n_cars=size,entries=[dict(car_number=i,line_position=f'{i}-1') for i in range(1,size+1)],close_time='10:00',start_time='10:05')
    def step(h):
        record(db,dict(date='2026-12-30',races=[r]),dt.datetime(2026,12,30,h,tzinfo=JST))
        return db['days']['2026-12-30']['場-1']
    assert step(9)['status']=='open'
    r.update(result_top3=[2,3,1],payout_trifecta=2000)
    assert step(10)['status']=='done'
    db={'days':{}}
    assert step(10)['status']=='missed'
    db={'days':{}}
    r.update(result_top3=[],payout_trifecta=None)
    assert step(10)['status']=='missed'
    db={'days':{}}
    r['entries'][0]['line_position']='2-1'
    assert step(9)['status']=='waiting'

import condor
html='<h2>2027年01月01日 払戻金一覧</h2><h3>3連単</h3><span class="velodrome">松山競輪</span><table>'
tr='<tr><td class="race">1R</td><td class="order">1-5-7</td><td class="refund">2,030円</td></tr>'
condor.fetch=lambda url:html+tr+'</table>'
assert not condor.payouts(html+tr+tr+'</table>','2027-01-01')
assert condor.payouts(html+tr.replace('1-5-7','9-8-7')+'</table>','2027-01-01')[('松山',1)]==([9,8,7],2030)
x=dict(status='pending',at='2027-01-01T08:00',size=7)
db={'days':{'2027-01-01':{'松山-1':x}}}
feed=dict(date='2027-01-01',races=[dict(venue='松山',race_number=1,start_time='10:05')])
for h in (10,11):
    condor.supplement(db,feed,dt.datetime(2027,1,1,h,tzinfo=JST))
    assert x['status']==('pending' if h==10 else 'done')
assert x['pay']==2030 and x['result']==[1,5,7]
