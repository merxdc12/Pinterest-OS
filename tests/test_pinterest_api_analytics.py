from datetime import datetime, timezone, timedelta
import pytest
from pinterest_os.storage import Storage
from pinterest_os import pinterest_api_analytics as a

def dates():
    end=datetime.now(timezone.utc).date()-timedelta(days=1)
    return str(end-timedelta(days=1)),str(end)

def payload(start,end):
    return {'all':{'daily_metrics':[
        {'date':start,'data_status':'READY','metrics':{'IMPRESSION':12.0,'SAVE':2,'OUTBOUND_CLICK':1}},
        {'date':end,'data_status':'PROCESSING','metrics':{'IMPRESSION':0,'SAVE':0,'OUTBOUND_CLICK':0}}]}}

def test_upsert_partial_and_scope(tmp_path):
    s=Storage(tmp_path/'db.sqlite3')
    start,end=dates()
    pin={'id':'123456789012345678','board_id':'12','title':'Pin','link':'https://ithutir.com/?utm_source=pint&utm_campaign=test&utm_content=pint_001'}
    account=a.parse_daily(payload(start,end),'ithutir','ACCOUNT',{},start,end)
    pins=a.parse_daily(payload(start,end),'ithutir','PIN',pin,start,end)
    result={'snapshot':{'account':'ithutir'},'rows':account+pins}
    a.save(s,result);a.save(s,result)
    assert s.conn.execute('SELECT COUNT(*) FROM pinterest_api_daily').fetchone()[0]==4
    assert a.report(s,'ithutir',start,end,'ACCOUNT')[0][1:]==(12,2,1,1,2)
    assert a.report(s,'ithutir',start,end,'UTM')[0][0]=='pint / test / pint_001'
    changed=payload(start,end)
    changed['all']['daily_metrics'][0]['data_status']='PROCESSING'
    a.save(s,{'snapshot':{'account':'ithutir'},'rows':a.parse_daily(changed,'ithutir','ACCOUNT',{},start,end)})
    assert a.report(s,'ithutir',start,end,'ACCOUNT')[0][1:]==(12,2,1,1,2)
    assert not s.conn.execute('SELECT 1 FROM pinterest_metrics').fetchall()
    assert len(a.export_rows(s,'ithutir',start,end))==4
    s.close()

def test_invalid_and_missing_not_zero():
    start,end=dates()
    p=payload(start,end)
    p['all']['daily_metrics'][0]['metrics'].pop('SAVE')
    rows=a.parse_daily(p,'ithutir','ACCOUNT',{},start,end)
    assert rows[0][12] is None and rows[1][11:14]==(None,None,None)
    p['all']['daily_metrics'][0]['metrics']['IMPRESSION']=-1
    with pytest.raises(ValueError):a.parse_daily(p,'ithutir','ACCOUNT',{},start,end)
    with pytest.raises(ValueError):a.period(start,'2099-01-01')

def test_duplicate_batch_is_rejected(tmp_path):
    s=Storage(tmp_path/'db.sqlite3')
    start,end=dates()
    rows=a.parse_daily(payload(start,end),'ithutir','ACCOUNT',{},start,end)
    with pytest.raises(ValueError):a.save(s,{'snapshot':{'account':'ithutir'},'rows':rows+rows})
    assert not s.conn.execute('SELECT 1 FROM pinterest_api_daily').fetchall()
    s.close()
