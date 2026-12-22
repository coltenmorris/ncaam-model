import os, json, requests
UA={"User-Agent":"Mozilla/5.0"}
def get(u,**p): return requests.get(u,params=p,headers=UA,timeout=30)
def note(t,s): print(f"::notice title={t}::"+str(s)[:3800].replace("%","%25").replace("\n","%0A"))
def safe(t,f):
    try: note(t,f())
    except Exception as e: note(t,f"ERR {type(e).__name__}")
SITE="https://site.api.espn.com/apis/site/v2/sports/basketball/womens-college-basketball"
safe("odds all",lambda:[(s["key"],s["active"]) for s in get("https://api.the-odds-api.com/v4/sports",apiKey=os.environ["ODDS_API_KEY"],all="true").json() if "ncaa" in s["key"]])
def direct():
    r=get("https://api.the-odds-api.com/v4/sports/basketball_wncaab/events",apiKey=os.environ["ODDS_API_KEY"]); return r.status_code,r.text[:300]
safe("odds wncaab",direct)
def bpi():
    o=[]
    for y in (2027,2026):
        for u in (f"https://sports.core.api.espn.com/v2/sports/basketball/leagues/womens-college-basketball/seasons/{y}/powerindex",
                  f"https://sports.core.api.espn.com/v2/sports/basketball/leagues/womens-college-basketball/seasons/{y}/types/2/powerindex"):
            r=get(u,limit=2); o.append((u[-40:],r.status_code,r.text[:500]))
    return "\n".join(map(str,o))
safe("bpi core",bpi)
def up():
    o=[]
    for d in ("20261222","20261228","20261230"):
        ev=get(SITE+"/scoreboard",dates=d,groups="50",limit=500).json()["events"]; c=0;s=None
        for e in ev[:40]:
            js=get(SITE+"/summary",event=e["id"]).json(); pc=js.get("pickcenter") or []
            if pc: c+=1; s=s or (e["shortName"],e["status"]["type"]["state"],pc[0].get("provider",{}).get("name"),pc[0].get("details"),pc[0].get("pointSpread"))
        o.append((d,len(ev),"pickcenter",c,s))
    return "\n".join(map(str,o))
safe("upcoming",up)
K="https://api.elections.kalshi.com/trade-api/v2"
def kal():
    o=[]
    for t in ("KXNCAAWBGAME","KXNCAAWBSPREAD"):
        r=get(K+"/events",series_ticker=t,status="open",with_nested_markets="true",limit=200).json().get("events",[])
        o.append((t,len(r),[(e["title"],[(m.get("yes_sub_title"),m.get("floor_strike"),m.get("yes_bid_dollars"),m.get("yes_ask_dollars")) for m in e["markets"]][:6]) for e in r[:2]]))
    return "\n".join(map(str,o))
safe("kalshi",kal)
def pol():
    r=get("https://gamma-api.polymarket.com/events",series_id="10471",closed="false",active="true",limit=200).json()
    return len(r),[(e["title"],[(m.get("sportsMarketType"),m.get("line"),m.get("outcomes"),m.get("outcomePrices")) for m in e["markets"]][:5]) for e in r[:3]]
safe("poly",pol)
