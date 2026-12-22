"""One-off: pull a stretch of women's games (box scores + DraftKings lines).
usage: python womens_backfill.py START END OUT.json.gz"""
import os; os.environ["NCAA_SPORT"]="womens"
import sys, json, gzip, time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import espn, players
a,b,out=date.fromisoformat(sys.argv[1]),date.fromisoformat(sys.argv[2]),sys.argv[3]
def tries(f,*x):
    for k in range(4):
        try: return f(*x)
        except Exception as e:
            err=e; time.sleep(1.5*(k+1))
    raise err
days=[a+timedelta(days=i) for i in range((b-a).days+1)]
def line(js):
    r={}
    for p in js.get("pickcenter") or []:
        nm=(p.get("provider") or {}).get("name","")
        if "live" in nm.lower() or p.get("spread") is None: continue
        ps=(p.get("pointSpread") or {}).get("home") or {}
        r={"book":nm,"home":p["spread"],"details":p.get("details"),"ou":p.get("overUnder"),
           "open":(ps.get("open") or {}).get("line"),"close":(ps.get("close") or {}).get("line")}
        break
    return r
def one(t):
    d,g=t; names={}
    try: js=tries(players.fetch_summary,g["game_id"])
    except Exception as e: return g["game_id"],{"date":d,"err":type(e).__name__},{}
    x=players.parse_box(js,names) or {"nobox":True}
    x.update(date=d,neutral=g["neutral"],line=line(js),start=g["start"].isoformat() if g["start"] else None,
             ids=[g["away"]["id"],g["home"]["id"]],nm=[g["away"]["location"],g["home"]["location"]],
             sc=[g["away"]["score"],g["home"]["score"]])
    return g["game_id"],x,names
with ThreadPoolExecutor(6) as ex:
    boards=list(ex.map(lambda d:(d,tries(espn.get_games,d)),days))
    todo=[(d.isoformat(),g) for d,gs in boards for g in gs if g["completed"]]
    res=list(ex.map(one,todo))
games={i:x for i,x,_ in res}; names={}
for _,_,n in res: names.update(n)
with gzip.open(out,"wt") as f: json.dump({"games":games,"names":names},f,separators=(",",":"))
L=[x for x in games.values() if x.get("line")]
print(f"::notice title={os.path.basename(out)}::{len(games)} games, {len(L)} with a line, {sum('err' in x for x in games.values())} errors, {sum(bool(x.get('nobox')) for x in games.values())} no box; sample {L[:1] and L[0]['line']}")
