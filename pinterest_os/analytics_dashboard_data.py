"""Read-only API dashboard. Never mix account totals with pin sums."""
from datetime import date,timedelta
from .pinterest_api_analytics import api

METRICS=("impressions","saves","outbound_clicks")
LABELS=("Покази","Збереження","Вихідні кліки")

def ratio(n,d):
    return 100*n/d if n is not None and d else None

def fmt(value):
    return "—" if value is None else f"{value:,}".replace(","," ")

def days(start,end):
    a,b=date.fromisoformat(start),date.fromisoformat(end)
    n=(b-a).days+1
    if not 1<=n<=366:raise ValueError("Виберіть період від 1 до 366 днів.")
    return [(a+timedelta(days=i)).isoformat() for i in range(n)]

def read_days(conn,account,start,end):
    rows=conn.execute("""SELECT date,data_status,impressions,saves,outbound_clicks
        FROM pinterest_api_daily WHERE account=? AND scope='ACCOUNT' AND remote_id=''
        AND date BETWEEN ? AND ?""",(account,start,end))
    known={d:(i,s,c) if status=="READY" and None not in (i,s,c) else None for d,status,i,s,c in rows}
    return [(d,known.get(d)) for d in days(start,end)]

def total(values):
    known=[v for v in values if v is not None]
    return tuple(sum(v[i] for v in known) for i in range(3)) if known else (None,None,None)

def rankings(conn,account,start,end,group):
    if group not in ("PIN","BOARD"):raise ValueError("Unknown group")
    key="remote_id" if group=="PIN" else "board_id"
    rows=conn.execute(f"""SELECT {key},MAX(title),
      SUM(CASE WHEN data_status='READY' AND impressions IS NOT NULL AND saves IS NOT NULL AND outbound_clicks IS NOT NULL THEN impressions END),
      SUM(CASE WHEN data_status='READY' AND impressions IS NOT NULL AND saves IS NOT NULL AND outbound_clicks IS NOT NULL THEN saves END),
      SUM(CASE WHEN data_status='READY' AND impressions IS NOT NULL AND saves IS NOT NULL AND outbound_clicks IS NOT NULL THEN outbound_clicks END),
      COUNT(CASE WHEN data_status='READY' AND impressions IS NOT NULL AND saves IS NOT NULL AND outbound_clicks IS NOT NULL THEN 1 END),
      COUNT(*) FROM pinterest_api_daily WHERE account=? AND scope='PIN' AND date BETWEEN ? AND ? GROUP BY {key}""",(account,start,end))
    names=dict(conn.execute("""SELECT r.remote_id,b.name FROM pinterest_remote_boards r JOIN boards b ON b.id=r.board_id WHERE r.account=?""",(account,)))
    result=[]
    for ident,title,i,s,c,ready,received in rows:
        label=(title or "Пін")+" ["+ident+"]" if group=="PIN" else names.get(ident,ident or "Без дошки")
        result.append(dict(id=ident,label=label,values=(i,s,c),ready=ready,received=received))
    return result

def ranked(rows,index,limit=8):
    return sorted((r for r in rows if r["values"][index] is not None),
                  key=lambda r:(-r["values"][index],-r["values"][0],r["id"]))[:limit]

def snapshot(storage,account,start,end):
    account=api._account(account)
    current=read_days(storage.conn,account,start,end)
    n=len(current)
    a=date.fromisoformat(start)
    prev_start=(a-timedelta(days=n)).isoformat()
    prev_end=(a-timedelta(days=1)).isoformat()
    previous=read_days(storage.conn,account,prev_start,prev_end)
    # Equal-length windows; compare only matching relative day positions with complete data.
    pairs=[(v,w) for (_,v),(_,w) in zip(current,previous) if v is not None and w is not None]
    cur_cmp=total([v for v,w in pairs]);prev_cmp=total([w for v,w in pairs])
    totals=total([v for d,v in current])
    delta=tuple((100*(v-w)/w if w else None) if v is not None and w is not None else None for v,w in zip(cur_cmp,prev_cmp))
    return dict(account=account,start=start,end=end,prev_start=prev_start,prev_end=prev_end,
                daily=current,previous=previous,totals=totals,ready=sum(v is not None for d,v in current),
                previous_ready=sum(v is not None for d,v in previous),days=n,matched=len(pairs),
                comparable_current=cur_cmp,comparable_previous=prev_cmp,delta=delta,
                ctr=ratio(totals[2],totals[0]),save_rate=ratio(totals[1],totals[0]),
                pins=rankings(storage.conn,account,start,end,"PIN"),
                boards=rankings(storage.conn,account,start,end,"BOARD"))

def next_steps(data):
    """Evidence + testable hypotheses; no automatic decisions, no inferred revenue."""
    i,s,c=data["totals"]
    if i is None:
        return ["Немає повних READY-даних акаунта. Відкрийте Pinterest API та синхронізуйте вибраний період.",
                "Без даних не оцінюємо ріст, конверсії чи прибуток."]
    actions=[]
    if data["ready"]<data["days"]:
        actions.append(f"Дані неповні: {data['ready']}/{data['days']} днів READY. Оновіть аналітику; відсутні дні не є нулями.")
    if data["matched"]<data["days"]:
        actions.append(f"Порівняння має {data['matched']}/{data['days']} пар днів. Не робіть висновок про загальний ріст за неповним періодом.")
    if not i:
        actions.append("Показів за доступні дні немає. Перевірте доступність пінів, дошки та пошукову релевантність.")
    elif c==0:
        actions.append("Є покази, але немає вихідних кліків за доступні дні. Перевірте цільове посилання, CTA та відповідність зображення наміру користувача.")
    elif c<20:
        actions.append(f"Лише {fmt(c)} кліків: сигнал поки слабкий. Перевіряйте гіпотези малими тестами, не масштабуйте за одним показником.")
    elif data["matched"]==data["days"] and data["delta"][2] is not None and data["delta"][2]<0:
        actions.append("Вихідні кліки знизилися. Порівняйте CTR, теми та посилання пінів між періодами.")
    leaders=ranked(data["pins"],2,1)
    if leaders and leaders[0]["values"][2]>0:
        top=leaders[0]
        actions.append(f"Кандидат на тест нового дизайну: {top['label']} — {fmt(top['values'][2])} кліків; READY {top['ready']}/{top['received']} отриманих записів. Не копіюйте пін без змін.")
    elif ranked(data["pins"],0,1):
        top=ranked(data["pins"],0,1)[0]
        actions.append(f"Перевірте пін із найбільшими показами: {top['label']} — {fmt(top['values'][0])}. Тестуйте CTA та відповідність цільової сторінки.")
    actions.append("Перевірте UTM, конверсії та фактичні витрати у Business / Profitability. Кліки ≠ продажі ≠ чистий прибуток.")
    return actions
