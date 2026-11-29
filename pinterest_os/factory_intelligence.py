"""Source-grounded keyword proposals, optional network research and draft generation."""
import json
import re
from datetime import date
from urllib.request import Request,build_opener
from urllib.error import HTTPError,URLError
from .pinterest_import import NoRedirect

TRENDS_PATH="trends/keywords/US/top/growing"
TRENDS_URL="https://api.pinterest.com/v5/"+TRENDS_PATH
STOP=set("a an the to of for and in on with from how what why your our is it as by at or this that".split())

def words(text):
    return [x for x in re.findall(r"[a-z0-9][a-z0-9+-]*",text.casefold()) if x not in STOP and (len(x)>1 or x.isdigit())]

def candidates(source):
    """Ideas only: derived from source text, not observed search queries."""
    seen=set();out=[]
    for seed in (source.get("topic",""),source.get("title","")):
        tokens=words(seed)
        for n in (3,2,1):
            for i in range(min(len(tokens),20)-n+1):
                phrase=" ".join(tokens[i:i+n])
                if phrase not in seen:
                    seen.add(phrase);out.append(phrase)
                if len(out)>=20:return out
    return out

def trends(source,token,get):
    """Keep topical matches from US growing trends; never label relative data volume."""
    seeds=set(words(source["title"]+" "+source.get("topic","")))
    data=get(token,TRENDS_PATH,{"limit":50})
    batch=data.get("trends")
    if not isinstance(batch,list) or len(batch)>50:raise ValueError("Невідома відповідь Pinterest Trends.")
    found=[]
    for item in batch:
        if not isinstance(item,dict) or not isinstance(item.get("keyword"),str):continue
        phrase=item["keyword"].strip()
        if not phrase or len(phrase)>200 or not seeds.intersection(words(phrase)):continue
        fields=[]
        for key,label in (("pct_growth_wow","WoW"),("pct_growth_mom","MoM"),("pct_growth_yoy","YoY")):
            value=item.get(key)
            if type(value) is int and -10001<=value<=10001:fields.append(f"{label} {value}%")
        found.append((phrase,"US growing; "+", ".join(fields)))
    return found

def clip(value,n):
    text=" ".join(str(value).split())
    return text if len(text)<=n else text[:n-1].rstrip()+"…"

def template(source,kind):
    """No invented demand, benefits, or image descriptions. English CTA only."""
    title=clip(source["title"],100)
    disclosure="Affiliate link: I may earn a commission." if source["source_type"]=="AFFILIATE" else ""
    cta={"EDUCATIONAL":"Explore the topic.","LEAD_GEN":"Explore the resource.","PRODUCT":"View the product details."}[kind]
    summary=clip(source.get("summary","") or source["title"],500-len(disclosure)-len(cta)-4)
    return dict(title=title,description=" ".join(x for x in (disclosure,summary,cta) if x),alt_text="",disclosure=disclosure)

def openai_draft(prompt,key,model,opener=None):
    """Explicitly triggered, one bounded request; key only in memory, no tool calls."""
    if not key or any(c.isspace() for c in key):raise ValueError("Введіть чинний OpenAI API key.")
    if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,100}",model):raise ValueError("Некоректна назва моделі.")
    schema={"type":"object","properties":{k:{"type":"string"} for k in ("title","description","alt_text","disclosure")},"required":["title","description","alt_text","disclosure"],"additionalProperties":False}
    body={"model":model,"input":prompt,"store":False,"max_output_tokens":1200,"text":{"format":{"type":"json_schema","name":"pin_copy","schema":schema,"strict":True}}}
    req=Request("https://api.openai.com/v1/responses",data=json.dumps(body).encode(),headers={"Authorization":"Bearer "+key,"Content-Type":"application/json"},method="POST")
    try:
        with (opener or build_opener(NoRedirect())).open(req,timeout=45) as res:raw=res.read(262145)
    except HTTPError as exc:raise ValueError(f"OpenAI API HTTP {exc.code}. Перевірте доступ, модель і бюджет.") from None
    except (URLError,OSError,TimeoutError):raise ValueError("OpenAI API недоступний; автоматичних повторів немає.") from None
    if len(raw)>262144:raise ValueError("Завелика відповідь OpenAI.")
    try:
        payload=json.loads(raw)
        if payload.get("status")!="completed":raise ValueError()
        chunks=[part["text"] for item in payload.get("output",[]) if item.get("type")=="message" for part in item.get("content",[]) if part.get("type")=="output_text"]
        data=json.loads("".join(chunks))
        if set(data)!=set(schema["required"]) or not all(isinstance(v,str) for v in data.values()):raise ValueError()
        data["alt_text"]=""  # Actual image not supplied in this request.
        return data
    except (ValueError,TypeError,KeyError,AttributeError):raise ValueError("OpenAI не повернув придатної чернетки.") from None
