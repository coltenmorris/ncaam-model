import os, json, requests
UA={"User-Agent":"Mozilla/5.0"}
SITE="https://site.api.espn.com/apis/site/v2/sports/basketball/womens-college-basketball"
def get(u,**p):
    r=requests.get(u,params=p,headers=UA,timeout=30); return r
def note(t,s):
    s=str(s)[:3800].replace("%","%25").replace("\r","").replace("\n","%0A"); print(f"::notice title={t}::{s}")
def safe(t,f):
    try: note(t,f())
    except Exception as e: note(t,f"ERR {type(e).__name__}")
ids=[]
def sb():
    out=[]
    for d in ("20261103","20261115","20261205","20261220","20261222"):
        js=get(SITE+"/scoreboard",dates=d,groups="50",limit=500).json(); ev=js.get("events",[])
        o=[e for e in ev if e["competitions"][0].get("odds")]
        out.append((d,len(ev),"with odds",len(o)))
        if d!="20261222": ids.extend(e["id"] for e in ev[:: max(1,len(ev)//12)])
        if o: out.append(json.dumps(o[0]["competitions"][0]["odds"][0])[:700])
    return out
safe("scoreboard",sb)
def summ():
    out=[];n=0
    for i in ids:
        js=get(SITE+"/summary",event=i).json(); pc=js.get("pickcenter") or []
        b=js.get("boxscore") or {}
        out.append((i,len(pc),[(p.get("provider",{}).get("name"),p.get("details"),p.get("spread")) for p in pc][:3],len(b.get("players") or [])))
        if pc and not n:
            n=1; out.append(json.dumps(pc[0])[:1200])
            out.append([ (s.get("name"),s.get("displayValue")) for s in b["teams"][0]["statistics"]][:14])
            out.append(b["players"][0]["statistics"][0].get("keys"))
    return "\n".join(map(str,out))
safe("summary",summ)
def bpi():
    out=[]
    u="https://site.web.api.espn.com/apis/fitt/v3/sports/basketball/womens-college-basketball/powerindex"
    for p in ({"season":2027,"seasontype":1},{"season":2027,"seasontype":2},{"season":2027},{}):
        r=get(u,limit=50,page=1,**p)
        try: js=r.json()
        except Exception: js={}
        out.append((p,r.status_code,js.get("currentSeason",{}).get("year"),js.get("requestedSeason"),js.get("pagination"),
          [(c.get("name"),c.get("names")) for c in js.get("categories",[])][:2],json.dumps((js.get("teams") or [None])[0])[:500]))
    return "\n".join(map(str,out))
safe("bpi",bpi)
def core():
    out=[]
    for i in ids[::5]:
        r=get(f"https://sports.core.api.espn.com/v2/sports/basketball/leagues/womens-college-basketball/events/{i}/competitions/{i}/odds")
        js=r.json(); out.append((i,r.status_code,js.get("count"),[(x["provider"]["name"],x.get("details"),(x.get("homeTeamOdds") or {}).get("close",{}).get("pointSpread")) for x in js.get("items",[])][:3]))
    return "\n".join(map(str,out))
safe("coreodds",core)
def odds():
    r=get("https://api.the-odds-api.com/v4/sports",apiKey=os.environ.get("ODDS_API_KEY",""))
    return [(s["key"],s["title"],s["active"]) for s in r.json() if "ncaab" in s["key"]], r.headers.get("x-requests-remaining")
safe("oddsapi",odds)
def kal():
    r=get("https://api.elections.kalshi.com/trade-api/v2/series",category="Sports")
    s=[(x["ticker"],x["title"]) for x in r.json().get("series",[]) if "college basketball" in x["title"].lower() or "NCAAW" in x["ticker"]]
    return r.status_code,s[:60]
safe("kalshi",kal)
def pol():
    return [(x.get("sport"),x.get("name"),x.get("series")) for x in get("https://gamma-api.polymarket.com/sports").json() if any(k in str(x.get("sport")).lower() for k in("cbb","ncaa","wcb","cwb"))]
safe("polymarket",pol)
