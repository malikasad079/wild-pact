import json,sys
from datetime import date,timedelta,datetime,timezone
from googleapiclient.discovery import build
from src.upload import client
from src import rivals
from src.common import load_json,DATA
rv=load_json(DATA/'reviews.json',{})['videos']
yt=client()
ya=build("youtubeAnalytics","v2",credentials=yt._http.credentials,cache_discovery=False)
def q(**k):
    try: return ya.reports().query(ids="channel==MINE",startDate=str(date.today()-timedelta(days=45)),endDate=str(date.today()),**k).execute().get("rows",[])
    except Exception as e: return str(e)[:200]
print("DIAG source",q(metrics="views,engagedViews,estimatedMinutesWatched,averageViewPercentage",dimensions="insightTrafficSourceType",sort="-views"))
print("DIAG type",q(metrics="views,engagedViews,estimatedMinutesWatched,averageViewPercentage",dimensions="creatorContentType"))
print("DIAG country",q(metrics="views,engagedViews,averageViewPercentage",dimensions="country",sort="-views",maxResults=12))
print("DIAG day",q(metrics="views,engagedViews,subscribersGained,subscribersLost",dimensions="day"))
print("DIAG sub",q(metrics="views,engagedViews",dimensions="subscribedStatus"))
print("DIAG pct",q(metrics="views,engagedViews,averageViewPercentage,averageViewDuration,subscribersGained,likes,shares",dimensions="video",maxResults=60,sort="-views"))
det={v["id"]:v for v in yt.videos().list(part="contentDetails",id=",".join(v["id"] for v in rv)).execute()["items"]}
for v in rv:
    v["seconds"]=rivals._seconds(det[v["id"]]["contentDetails"]["duration"]) if v["id"] in det else 0
    r=q(metrics="audienceWatchRatio,relativeRetentionPerformance",dimensions="elapsedVideoTimeRatio",filters=f"video=={v['id']}") if v["views"]>=100 else []
    print("DIAG curve",v["id"],v["seconds"],v["title"][:30],[(round(a*v["seconds"],1),round(b,2),round(c,2)) for a,b,c in r][::6] if isinstance(r,list) else r)
try:
    d=rivals.study(yt,sorted(rv,key=lambda r:r["published"],reverse=True))
    print("DIAG json",json.dumps({k:x for k,x in d.items() if k!='pictures'},ensure_ascii=True)); print("DIAG pics",len(d["pictures"]))
except Exception as e: print("DIAG study failed",str(e)[:300])
