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
