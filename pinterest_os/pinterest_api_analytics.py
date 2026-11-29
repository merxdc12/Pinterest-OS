"""Read-only daily Pinterest analytics; isolated from CSV and financial ledgers."""
from datetime import date, timedelta, datetime, timezone
from urllib.parse import urlsplit, parse_qs
from . import pinterest_import as api
from .storage import utc_now

METRICS=("IMPRESSION","SAVE","OUTBOUND_CLICK")
FIELDS=("account","scope","remote_id","date","board_id","title","destination_url","utm_source","utm_campaign","utm_content","data_status","impressions","saves","outbound_clicks","fetched_at")
SCHEMA="""CREATE TABLE IF NOT EXISTS pinterest_api_daily (
 account TEXT NOT NULL, scope TEXT NOT NULL CHECK(scope IN ('ACCOUNT','PIN')),
 remote_id TEXT NOT NULL, date TEXT NOT NULL, board_id TEXT NOT NULL,
 title TEXT NOT NULL, destination_url TEXT NOT NULL, utm_source TEXT NOT NULL,
 utm_campaign TEXT NOT NULL, utm_content TEXT NOT NULL, data_status TEXT NOT NULL,
 impressions INTEGER, saves INTEGER, outbound_clicks INTEGER, fetched_at TEXT NOT NULL,
 PRIMARY KEY(account,scope,remote_id,date))"""

def migrate(conn):
    conn.execute(SCHEMA)

def period(start,end,today=None):
    today=today or datetime.now(timezone.utc).date()
    a,b=date.fromisoformat(start),date.fromisoformat(end)
    if a>b or b>=today or (b-a).days>=90 or a<today-timedelta(days=90):
        raise ValueError("Період: до 90 днів, у межах останніх 90 днів, без поточного дня.")
    return a,b

def metric(value):
    if value is None: return None
    if isinstance(value,bool) or not isinstance(value,(int,float)) or not 0<=value<=2**53 or int(value)!=value:
        raise ValueError("Некоректне значення лічильника API.")
    return int(value)

def parse_daily(payload,account,scope,pin,start,end):
    a,b=period(start,end)
    if not isinstance(payload,dict) or not isinstance(payload.get("all"),dict):
        raise ValueError("Немає агрегату all у відповіді API.")
    daily=payload["all"].get("daily_metrics")
    if not isinstance(daily,list): raise ValueError("Немає денних записів API.")
    rid=api._id(pin["id"]) if scope=="PIN" else ""
    url=pin.get("link","")
    try: q=parse_qs(urlsplit(url).query)
    except ValueError: q={}
    def utm(k): return q.get(k,[""])[0] if len(q.get(k,[]))==1 else ""
    result=[]; seen=set(); fetched=utc_now()
    for row in daily:
        day=row["date"]
        if not a<=date.fromisoformat(day)<=b or day in seen: raise ValueError("Некоректна або повторна дата API.")
        seen.add(day)
        status=row.get("data_status","UNKNOWN")
        if not isinstance(status,str): raise ValueError("Некоректний статус API.")
        values=row.get("metrics") or {}
        if not isinstance(values,dict): raise ValueError("Некоректні метрики API.")
        counts=[metric(values.get(k)) if status=="READY" else None for k in METRICS]
        result.append((account,scope,rid,day,pin.get("board_id",""),pin.get("title",""),url,utm("utm_source"),utm("utm_campaign"),utm("utm_content"),status,*counts,fetched))
    return result

def fetch(token,account,start,end,progress=lambda msg:None,get=api.api_get):
    period(start,end)
    snapshot=api.fetch_snapshot(token,account,get)
    if len(snapshot["pins"])>200: raise ValueError("Понад 200 пінів: потрібна пакетна синхронізація.")
    q={"start_date":start,"end_date":end,"metric_types":",".join(METRICS),"app_types":"ALL","split_field":"NO_SPLIT"}
    progress("Отримання аналітики акаунта…")
    rows=parse_daily(get(token,"user_account/analytics",dict(q,content_type="ORGANIC")),account,"ACCOUNT",{},start,end)
    errors=[]
    for i,pin in enumerate(snapshot["pins"],1):
        progress(f"Аналітика пінів: {i}/{len(snapshot['pins'])}")
        try: rows.extend(parse_daily(get(token,"pins/"+api._id(pin["id"])+"/analytics",q),account,"PIN",pin,start,end))
        except ValueError as exc:
            errors.append((pin["id"],str(exc)))
            if any("HTTP "+x in str(exc) for x in ("401","403","429")): break
    return {"snapshot":snapshot,"rows":rows,"errors":errors}

def save(storage,result):
    rows=result["rows"]
    account=result["snapshot"]["account"]
    seen=set()
    for r in rows:
        key=r[:4]
        if key in seen or r[0]!=account: raise ValueError("Дублікат або неправильний акаунт.")
        seen.add(key)
    with storage.conn:
        storage.conn.executemany("""INSERT INTO pinterest_api_daily VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
          ON CONFLICT(account,scope,remote_id,date) DO UPDATE SET
          board_id=excluded.board_id,title=excluded.title,destination_url=excluded.destination_url,
          utm_source=excluded.utm_source,utm_campaign=excluded.utm_campaign,utm_content=excluded.utm_content,
          data_status=excluded.data_status,impressions=excluded.impressions,saves=excluded.saves,
          outbound_clicks=excluded.outbound_clicks,fetched_at=excluded.fetched_at
          WHERE pinterest_api_daily.data_status!='READY' OR excluded.data_status='READY'""",rows)
    return len(rows)

def report(storage,account,start,end,group):
    if group not in ("ACCOUNT","PIN","BOARD","UTM"): raise ValueError("Невідома група.")
    cols={"ACCOUNT":"account","PIN":"remote_id","BOARD":"board_id","UTM":"CASE WHEN utm_source='' THEN '(без UTM)' ELSE utm_source||' / '||utm_campaign||' / '||utm_content END"}
    field=cols[group]
    scope="ACCOUNT" if group=="ACCOUNT" else "PIN"
    rows=storage.conn.execute(f"""SELECT {field},MAX(title),SUM(CASE WHEN impressions IS NOT NULL AND saves IS NOT NULL AND outbound_clicks IS NOT NULL THEN impressions END),SUM(CASE WHEN impressions IS NOT NULL AND saves IS NOT NULL AND outbound_clicks IS NOT NULL THEN saves END),SUM(CASE WHEN impressions IS NOT NULL AND saves IS NOT NULL AND outbound_clicks IS NOT NULL THEN outbound_clicks END),
       SUM(CASE WHEN data_status='READY' AND impressions IS NOT NULL AND saves IS NOT NULL AND outbound_clicks IS NOT NULL THEN 1 ELSE 0 END),
       COUNT(*) FROM pinterest_api_daily WHERE account=? AND scope=? AND date BETWEEN ? AND ?
       GROUP BY {field} ORDER BY SUM(outbound_clicks) DESC,SUM(impressions) DESC""",(account,scope,start,end))
    board_names=dict(storage.conn.execute("SELECT rb.remote_id,b.name FROM pinterest_remote_boards rb JOIN boards b ON b.id=rb.board_id WHERE rb.account=?",(account,)))
    return [(board_names.get(r[0],r[0]) if group=="BOARD" else ((r[1] or "Pin")+" ["+r[0]+"]" if group=="PIN" else r[0]),*r[2:]) for r in rows]

def export_rows(storage,account,start,end):
    return [dict(zip(FIELDS,r)) for r in storage.conn.execute("SELECT "+",".join(FIELDS)+" FROM pinterest_api_daily WHERE account=? AND date BETWEEN ? AND ? ORDER BY scope,remote_id,date",(account,start,end))]
