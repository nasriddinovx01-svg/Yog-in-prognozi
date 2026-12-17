"""data.json, temp.json, regions.json, districts.json. Limit tugasa cache.json dan davom etadi."""
import json, os, time, base64, array, urllib.request, urllib.error
from datetime import datetime, timezone, timedelta
R, C, NF, MISS = 35, 69, 24, 65535
LAT0, LON0, LAT1, LON1 = 36.99679506289477, 55.998613833203024, 45.596891962756125, 73.00102100883107
IDS = ["ecmwf_ifs025", "ecmwf_aifs025_single", "icon_global", "gfs_global"]
PTS = [(round(LAT0+i*(LAT1-LAT0)/(R-1), 3), round(LON0+j*(LON1-LON0)/(C-1), 3)) for i in range(R) for j in range(C)]
CHUNK = 100
# OpenWeatherMap (bepul reja: 60 so'rov/daqiqa, 5 kunlik / 3 soatlik prognoz)
OWM_KEY = os.environ.get("OWM_KEY", "").strip()
OWM_ID = "openweather"
OWM_STEP = 2       # har 2-tugun olinadi (630 so'rov, ~12 daqiqa), qolgani interpolyatsiya
OWM_PAUSE = 1.1    # so'rovlar orasi, soniya

def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; MeteoMap/1.0)"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.load(r)

def dump(name, obj):
    with open(name, "w", encoding="utf-8") as f:
        json.dump(obj, f, separators=(",", ":"))

for name, lvl in (("regions.json", "ADM1"), ("districts.json", "ADM2")):
    if not os.path.exists(name):
        meta = get(f"https://www.geoboundaries.org/api/current/gbOpen/UZB/{lvl}/")
        dump(name, get(meta["simplifiedGeometryGeoJSON"]))

def rings(g):
    return g["coordinates"] if g["type"] == "Polygon" else [r for p in g["coordinates"] for r in p]

def inside(x, y, rs):
    c = False
    for r in rs:
        for a, b in zip(r, r[1:]):
            if (a[1] > y) != (b[1] > y) and x < (b[0]-a[0])*(y-a[1])/(b[1]-a[1]) + a[0]:
                c = not c
    return c

# tumanlar ro'yxati: bir marta yaratiladi, nomlarni qo'lda tuzatish mumkin
if not os.path.exists("tumanlar.json"):
    regions = json.load(open("regions.json", encoding="utf-8"))["features"]
    out = {}
    for f in json.load(open("districts.json", encoding="utf-8"))["features"]:
        r = max(rings(f["geometry"]), key=len)
        x, y = sum(p[0] for p in r)/len(r), sum(p[1] for p in r)/len(r)
        reg = next((g["properties"]["shapeName"] for g in regions if inside(x, y, rings(g["geometry"]))), "Boshqa")
        out.setdefault(reg, {})[f["properties"]["shapeID"]] = f["properties"]["shapeName"]
    with open("tumanlar.json", "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)

# viloyat chegarasi tuzatishi: markaz nuqtasi noto'g'ri viloyatga tushgan tumanlar (har safar tekshiriladi)
def _n(t):
    return t.lower().replace("'", "").replace("\u2018", "").replace("\u2019", "").replace("`", "")
FIX = {"bulung": "samar"}  # tuman nomi boshlanishi -> to'g'ri viloyat nomi boshlanishi
_td = json.load(open("tumanlar.json", encoding="utf-8"))
_changed = False
for _frag, _reg in FIX.items():
    _target = next((k for k in _td if _n(k).startswith(_reg)), None)
    if not _target:
        continue
    for _k in list(_td):
        if _k == _target:
            continue
        for _id, _name in list(_td[_k].items()):
            if _n(_name).startswith(_frag):
                _td[_target][_id] = _td[_k].pop(_id)
                _changed = True
        if not _td[_k]:
            del _td[_k]
if _changed:
    with open("tumanlar.json", "w", encoding="utf-8") as fh:
        json.dump(_td, fh, ensure_ascii=False, indent=1)

now = datetime.now(timezone.utc)
run = f"{now:%Y-%m-%d}-{now.hour // 12}"
try:
    cache = json.load(open("cache.json"))
except Exception:
    cache = {}
def fresh():
    t = now + timedelta(hours=5)  # Toshkent vaqti
    # h0: prognoz yangilanish soatidan boshlanadi (00:00 dan emas)
    return {"run": run, "day": f"{t:%Y-%m-%d}", "h0": t.hour, "parts": {}, "done": False}
if cache.get("run") != run:
    cache = fresh()
if cache["done"]:
    # har ishga tushganda (qo'lda ham, avtomatik ham) ma'lumot qaytadan yangilanadi
    cache = fresh()
cache.setdefault("h0", 0)  # eski cache (h0 yo'q) 00:00 dan olingan edi
h0 = cache["h0"]
day = datetime.strptime(cache["day"], "%Y-%m-%d")

def val(h, name, i):
    a = h.get(name) or []
    return a[i] if i < len(a) else None

def enc(v, off=0):
    return MISS if v is None else max(0, min(65534, round((v + off) * 100)))

def point(h, h0=0):
    out = {"p": [], "r": [], "s": [], "t": []}
    for m in IDS:
        row = {k: [] for k in out}
        for k in range(NF):
            def total(var):
                x = [val(h, f"{var}_{m}", i) for i in range(h0+k*3+1, h0+k*3+4)]
                return None if None in x else sum(x)
            p, s = total("precipitation"), total("snowfall")
            sw = None if s is None else s / 0.7
            t = [val(h, f"temperature_2m_{m}", i) for i in range(h0+k*3, h0+k*3+3)]
            row["p"].append(enc(p))
            row["s"].append(enc(sw))
            row["r"].append(enc(None if p is None or sw is None else max(0, p - sw)))
            row["t"].append(enc(None if None in t else sum(t) / 3, 80))
        for k in out:
            out[k].append(row[k])
    return out

for a in range(0, len(PTS), CHUNK):
    if str(a) in cache["parts"]:
        continue
    part = PTS[a:a+CHUNK]
    url = ("https://api.open-meteo.com/v1/forecast?latitude=" + ",".join(str(p[0]) for p in part)
           + "&longitude=" + ",".join(str(p[1]) for p in part)
           + "&hourly=precipitation,snowfall,temperature_2m&models=" + ",".join(IDS)
           + f"&timezone=Asia%2FTashkent&start_date={day:%Y-%m-%d}&end_date={day + timedelta(days=3):%Y-%m-%d}")
    try:
        res = get(url)
    except OSError as e:
        dump("cache.json", cache)
        print("Open-Meteo to'xtadi:", e, "- qolgan zonalar OpenWeather bilan to'ldiriladi")
        break
    cache["parts"][str(a)] = [point(x["hourly"], h0) for x in res]
    dump("cache.json", cache)
    print(a + len(part), "/", len(PTS), flush=True)
    time.sleep(20)

def empty_point():
    return {k: [[MISS]*NF for _ in IDS] for k in ("p", "r", "s", "t")}

pts, partial = [], False
for a in range(0, len(PTS), CHUNK):
    if str(a) in cache["parts"]:
        # nusxa olinadi: to'ldirilgan qiymatlar cache'ga yozilib qolmasin
        pts += [{k: [list(row) for row in p[k]] for k in p} for p in cache["parts"][str(a)]]
    else:
        partial = True
        pts += [empty_point() for _ in PTS[a:a+CHUNK]]

def axis(n):
    idx = list(range(0, n, OWM_STEP))
    if idx[-1] != n - 1:
        idx.append(n - 1)
    return idx

def owm_fetch():
    """Siyrak to'r nuqtalarini yuklaydi. To'liq bo'lmasa None qaytaradi."""
    if not OWM_KEY:
        print("OWM_KEY yo'q - OpenWeather o'tkazib yuborildi")
        return None
    store = cache.setdefault("owm", {})
    nodes = [i*C + j for i in axis(R) for j in axis(C)]
    for n, i in enumerate(nodes, 1):
        if str(i) in store:
            continue
        url = (f"https://api.openweathermap.org/data/2.5/forecast?lat={PTS[i][0]}&lon={PTS[i][1]}"
               f"&units=metric&appid={OWM_KEY}")
        for attempt in range(3):
            time.sleep(OWM_PAUSE)
            try:
                res = get(url)
                store[str(i)] = [[e["dt"], e["main"]["temp"], e.get("rain", {}).get("3h", 0),
                                  e.get("snow", {}).get("3h", 0)] for e in res["list"]]
                break
            except (OSError, ValueError, KeyError) as e:
                code = getattr(e, "code", None)
                if code == 401 or attempt == 2:
                    dump("cache.json", cache)
                    print("OpenWeather xatosi:", code or type(e).__name__, "- bu safar qo'shilmaydi")
                    return None
                time.sleep(60 if code == 429 else 5)
        if n % 50 == 0 or n == len(nodes):
            dump("cache.json", cache)
            print("OWM", n, "/", len(nodes), flush=True)
    return store

def owm_point(entries):
    """3 soatlik OWM qatorini boshqa modellar oynalariga (NF x 3 soat) o'tkazadi."""
    base_ts = day.replace(tzinfo=timezone(timedelta(hours=5))).timestamp() + h0*3600
    out = {"p": [], "r": [], "s": [], "t": []}

    def temp_at(ts):
        if entries[0][0] - 10800 <= ts <= entries[0][0]:
            return entries[0][1]
        for a, b in zip(entries, entries[1:]):
            if a[0] <= ts <= b[0]:
                return a[1] + (b[1] - a[1]) * (ts - a[0]) / (b[0] - a[0])
        return None

    for k in range(NF):
        start = base_ts + k*10800
        end = start + 10800
        rain = snow = covered = 0
        for dt, _, r, sn in entries:  # har yozuv (dt-3h, dt] yig'indisi
            w = max(0, min(end, dt) - max(start, dt - 10800)) / 10800
            rain += r*w
            snow += sn*w
            covered += w
        ok = covered > 0.999
        t = [temp_at(start + h*3600) for h in range(3)]
        out["r"].append(rain if ok else None)
        out["s"].append(snow if ok else None)  # OWM qor: mm suv ekvivalenti
        out["p"].append(rain + snow if ok else None)
        out["t"].append(None if None in t else sum(t) / 3)
    return out

def owm_grid(store):
    """Siyrak to'rdan to'liq R x C to'rga bilinear interpolyatsiya."""
    nodes = {int(i): owm_point(v) for i, v in store.items()}

    def around(x, idx):
        for a, b in zip(idx, idx[1:]):
            if a <= x <= b:
                f = (x - a) / (b - a)
                return [(a, 1 - f), (b, f)]

    rows, cols = axis(R), axis(C)
    grid = []
    for i in range(R):
        for j in range(C):
            near = [(a*C + b, wa*wb) for a, wa in around(i, rows) for b, wb in around(j, cols) if wa*wb > 0]
            point_out = {}
            for key in ("p", "r", "s", "t"):
                row = []
                for k in range(NF):
                    vals = [(nodes[n][key][k], w) for n, w in near]
                    v = None if any(x is None for x, _ in vals) else sum(x*w for x, w in vals)
                    row.append(enc(v, 80 if key == "t" else 0))
                point_out[key] = row
            grid.append(point_out)
    return grid

def fill_gaps(p, o):
    """Bitta nuqtadagi bo'sh (MISS) qiymatlarni OWM bilan to'ldiradi, sonini qaytaradi."""
    count = 0
    for m in range(len(IDS)):
        for k in range(NF):
            if p["t"][m][k] == MISS and o["t"][k] != MISS:
                p["t"][m][k] = o["t"][k]
                count += 1
            total = p["p"][m][k]
            if total == MISS:
                # yog'in yo'q: jami, yomg'ir va qor birga olinadi (o'zaro mos bo'lsin)
                if o["p"][k] != MISS:
                    for key in ("p", "r", "s"):
                        p[key][m][k] = o[key][k]
                    count += 1
            elif p["s"][m][k] == MISS:
                # jami bor, qor ulushi yo'q: model miqdori saqlanadi, nisbat OWM'dan
                if o["p"][k] not in (MISS, 0):
                    share = o["s"][k] / o["p"][k]
                elif p["t"][m][k] != MISS:
                    share = 1 if p["t"][m][k] <= 8050 else 0  # <= 0.5 C: qor
                else:
                    continue
                p["s"][m][k] = round(total * min(1, share))
                p["r"][m][k] = total - p["s"][m][k]
                count += 1
    return count

ids = list(IDS)
filled = 0
owm = owm_fetch()
if partial and not (owm and cache["parts"]):
    dump("cache.json", cache)
    print("Ma'lumot to'liq emas - eski fayllar qoldirildi, keyingi safar davom etadi")
    raise SystemExit(0)
if owm:
    for p, extra in zip(pts, owm_grid(owm)):
        filled += fill_gaps(p, extra)
        for key in p:
            p[key].append(extra[key])
    ids.append(OWM_ID)
    print("OpenWeather bilan to'ldirildi:", filled, "ta katak")

def pack(key):
    return [base64.b64encode(array.array("H", [v for p in pts for v in p[key][m]]).tobytes()).decode() for m in range(len(ids))]
base = {"R": R, "C": C, "NF": NF, "ids": ids, "t0": cache["day"], "h0": h0, "saved": int(time.time()*1000), "slot": 0, "filled": filled, "partial": partial}
dump("data.json", {**base, "d": pack("p"), "r": pack("r"), "s": pack("s")})
dump("temp.json", {**base, "d": pack("t")})
if not partial:
    cache.update(done=True, parts={}, owm={})
dump("cache.json", cache)
