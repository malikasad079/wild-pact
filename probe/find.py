"""Temporary: which free real pictures and films exist for the waiting stories, and three test pictures from Cloudflare."""
import base64, json, os, re, subprocess, time, urllib.error, urllib.parse, urllib.request, uuid
from concurrent.futures import ThreadPoolExecutor
UA = {"User-Agent": "WildPactBot/1.0 (https://github.com/malikasad079/wild-pact; low-volume)"}
def get(u, h={}, data=None, t=40):
    for k in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(u, data=data, headers={**UA, **h}), timeout=t) as r: return r.read()
        except urllib.error.HTTPError as e:
            if e.code != 429 or k == 2: raise
            time.sleep(6)
Q = {"wojtek": ["Wojtek bear soldier", "cat:Wojtek (bear)"], "simon": ["Able Seacat Simon", "HMS Amethyst 1949 Yangtze"],
 "reckless": ["cat:Sergeant Reckless"], "cherami": ["Cher Ami pigeon", "cat:Carrier pigeons in World War I"], "bobbie": ["cat:Bobbie the Wonder Dog"],
 "smoky": ["Smoky war dog Wynne"], "magawa": ["APOPO HeroRAT", "cat:APOPO"], "jambo": ["Jambo gorilla Jersey Zoo"], "christian": ["Christian the lion", "George Adamson lion"],
 "owen": ["Owen and Mzee", "Haller Park tortoise hippo"], "thula": ["Lawrence Anthony Thula Thula elephant"], "endal": ["Endal assistance dog"],
 "faith": ["St Augustine Watling Street church ruins 1940"], "emily": ["Emily cow statue Peace Abbey"], "whale": ["humpback whale disentanglement"],
 "ningnong": ["Phuket tsunami 2004"], "inky": ["National Aquarium of New Zealand"], "duck": ["duck ducklings storm drain rescue"]}
def commons(a):
    story, q = a
    p = {"action": "query", "format": "json", "prop": "imageinfo", "iiprop": "url|size|extmetadata|mediatype", "iiurlwidth": 330}
    if q.startswith("cat:"): p |= {"generator": "categorymembers", "gcmtitle": "Category:" + q[4:], "gcmtype": "file", "gcmlimit": 25}
    else: p |= {"generator": "search", "gsrsearch": q, "gsrnamespace": 6, "gsrlimit": 12}
    try: d = json.loads(get("https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode(p)))
    except Exception as e: print(story, q, e); return []
    out = []
    for g in (d.get("query", {}).get("pages", {}) or {}).values():
        i = (g.get("imageinfo") or [{}])[0]; m = i.get("extmetadata", {})
        v = lambda k: re.sub("<[^>]+>", " ", (m.get(k) or {}).get("value", ""))[:400].strip()
        out.append({"story": story, "title": g["title"], "url": i.get("url"), "thumb": i.get("thumburl"), "w": i.get("width"), "h": i.get("height"), "type": i.get("mediatype"),
                    "license": v("LicenseShortName"), "date": v("DateTimeOriginal"), "artist": v("Artist"), "credit": v("Credit"), "desc": v("ImageDescription"), "page": i.get("descriptionurl")})
    return out
def archive(a):
    u = "https://archive.org/advancedsearch.php?" + urllib.parse.urlencode({"q": a[1], "rows": 10, "output": "json"}) + "".join(f"&fl[]={k}" for k in ("identifier", "title", "licenseurl", "year", "collection"))
    try: return [{"story": a[0], **x} for x in json.loads(get(u))["response"]["docs"]]
    except Exception as e: print("archive", a[0], e); return []
A = {"reckless": 'mediatype:movies AND "Sergeant Reckless"', "pigeon": 'mediatype:movies AND pigeon AND collection:(prelinger OR FedFlix)', "wojtek": 'mediatype:movies AND Wojtek bear',
     "amethyst": 'mediatype:movies AND "HMS Amethyst"', "newsreel": 'mediatype:movies AND collection:universal_newsreels AND (dog OR horse OR elephant OR cat)'}
os.makedirs("out", exist_ok=True)
with ThreadPoolExecutor(3) as ex:
    rows = [y for r in ex.map(commons, [(s, q) for s, qs in Q.items() for q in qs]) for y in r]
    arch = [y for r in ex.map(archive, A.items()) for y in r]
seen = set(); rows = [r for r in rows if r["thumb"] and not (r["title"] in seen or seen.add(r["title"]))]
def dl(a):
    n, r = a; r["n"] = n
    try: open(f"out/{n:03d}.jpg", "wb").write(get(r["thumb"]))
    except Exception as e: print("thumb", n, e)
with ThreadPoolExecutor(3) as ex: list(ex.map(dl, enumerate(rows)))
json.dump({"commons": rows, "archive": arch}, open("out/found.json", "w"), indent=1, ensure_ascii=False)
print(len(rows), "pictures", len(arch), "films")
acc, tok = os.environ["CF_ACCOUNT_ID"].strip(), os.environ["CF_API_TOKEN"].strip()
def draw(name, prompt, seed, ref=None):
    b = uuid.uuid4().hex
    body = b"".join(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in {"prompt": prompt, "width": 768, "height": 1344, "seed": seed}.items())
    if ref: body += f'--{b}\r\nContent-Disposition: form-data; name="input_image_0"; filename="r.jpg"\r\nContent-Type: image/jpeg\r\n\r\n'.encode() + open(ref, "rb").read() + b"\r\n"
    body += f"--{b}--\r\n".encode(); t = time.time()
    try: raw = get(f"https://api.cloudflare.com/client/v4/accounts/{acc}/ai/run/@cf/black-forest-labs/flux-2-klein-4b", {"Authorization": "Bearer " + tok, "Content-Type": "multipart/form-data; boundary=" + b}, body, 120)
    except urllib.error.HTTPError as e: print(name, e.code, e.read()[:300]); return
    except Exception as e: print(name, type(e).__name__); return
    img = base64.b64decode(json.loads(raw)["result"]["image"]) if raw[:1] == b"{" else raw
    open(f"out/draw_{name}.jpg", "wb").write(img); print(name, f"{time.time() - t:.1f}s", len(img), "json" if raw[:1] == b"{" else "bytes")
S = " Photorealistic documentary photograph, natural light, true-to-life colours, no text."
draw("pig", "A black pot-bellied pig lies calmly across the middle of a quiet country road, a car stopped a few metres behind it, a small house at the roadside, wide low shot." + S, 11)
draw("duck", "A mallard duck pulls at the trouser leg of a man with her beak on a city pavement, only the man's legs and shoes are visible, low close shot." + S, 12)
subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", "out/draw_pig.jpg", "-vf", "scale=280:-2", "ref.jpg"])
if os.path.exists("ref.jpg"): draw("pig2", "The same black pot-bellied pig from image 1 pushes open a small wooden garden gate with its snout, medium shot, front garden of a small house." + S, 13, "ref.jpg")
