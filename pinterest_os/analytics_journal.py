"""Append-only daily analytics journal. A changed day is a new version, never an overwrite."""
from datetime import date, datetime
from .pinterest_api_analytics import FIELDS
from .sheets_api import safe_cell

def serialized(record):
    return [str(safe_cell(record.get(h,""))) for h in FIELDS]

def identity(row):
    if len(row)!=len(FIELDS):raise ValueError("Некоректна ширина рядка аналітики.")
    account,scope,rid,day=row[:4]
    if not account or scope not in ("ACCOUNT","PIN") or (scope=="ACCOUNT" and rid) or (scope=="PIN" and not rid.isascii()) or (scope=="PIN" and not rid.isdecimal()):
        raise ValueError("Некоректний ключ аналітики.")
    if date.fromisoformat(day).isoformat()!=day:raise ValueError("Некоректна дата.")
    stamp=datetime.fromisoformat(row[-1])
    if stamp.tzinfo is None:raise ValueError("Час отримання без часового поясу.")
    return (account,scope,rid,day),stamp

def plan(remote,records):
    """Return new keys, changed versions and unchanged count. Reject conflicting history."""
    if remote and list(remote[0])!=list(FIELDS):
        raise ValueError("Це не аркуш накопичувальної аналітики: 15 заголовків не збігаються.")
    latest={}; versions=set()
    for row in remote[1:]:
        key,stamp=identity(row)
        if (key,stamp) in versions:raise ValueError("Повторна версія в аркуші аналітики. Потрібна перевірка.")
        versions.add((key,stamp))
        if key not in latest or stamp>latest[key][0]:latest[key]=(stamp,row)
    pending=[];new=changed=skipped=0; seen=set()
    for record in records:
        row=serialized(record);key,stamp=identity(row)
        if key in seen:raise ValueError("Повторний денний ключ у локальній базі.")
        seen.add(key)
        old=latest.get(key)
        if old is None:new+=1
        elif row[:-1]==old[1][:-1] or stamp<old[0] or (old[1][10]=="READY" and row[10]!="READY"):
            skipped+=1;continue
        elif stamp==old[0]:raise ValueError("Конфлікт різних значень з однаковим часом отримання.")
        else:changed+=1
        pending.append(record)
    pending.sort(key=lambda r:(r["date"],r["account"],r["scope"],r["remote_id"]))
    return pending,new,changed,skipped

def verify(before,after,pending):
    expected=(before if before else [list(FIELDS)])+[serialized(r) for r in pending]
    return after==expected
