"""Momaqaldiroq API: ma'lumotni serverda tayyorlab thunder.json yozadi.
Vaqt bo'yicha mustaqil: data.json (yog'in) ga bog'liq emas.
Fayl kecha 00:00 (Toshkent) dan boshlab 3 soatlik kadrlarni saqlaydi;
sahifa o'ziga kerakli qismini vaqt bo'yicha tanlab oladi."""
import json, sys, time, datetime as dt, urllib.request

LAT0, LON0 = 36.99679506289477, 55.998613833203024
LAT1, LON1 = 45.596891962756125, 73.00102100883107
TR, TC = 10, 19                  # index.html dagi tarmoq bilan bir xil
PAST, FUTURE = 1, 5              # kecha + bugun + 4 kun = 6 kun = 48 kadr
API = "https://api.open-meteo.com/v1/forecast"

def get(url, tries=4):
    for i in range(tries):
        try:
            with urllib.request.urlopen(url, timeout=60) as r:
                return json.load(r)
        except Exception as e:
            print("xato:", e)
            time.sleep(5 * (i + 1))
    return None

def main():
    tk = dt.timezone(dt.timedelta(hours=5))               # Toshkent UTC+5
    today = dt.datetime.now(tk).date()
    start = today - dt.timedelta(days=PAST)
    NF = (PAST + FUTURE) * 8
    pts = [[round(LAT0 + i * (LAT1 - LAT0) / (TR - 1), 2),
            round(LON0 + j * (LON1 - LON0) / (TC - 1), 2)]
           for i in range(TR) for j in range(TC)]
    out = [[] for _ in range(NF)]
    for o in range(0, len(pts), 95):
        ch = pts[o:o + 95]
        url = (API + "?latitude=" + ",".join(str(p[0]) for p in ch)
               + "&longitude=" + ",".join(str(p[1]) for p in ch)
               + "&hourly=weather_code,cape&timezone=Asia%2FTashkent"
               + f"&past_days={PAST}&forecast_days={FUTURE}")
        j = get(url)
        if j is None:
            sys.exit("ma'lumot olinmadi; eski thunder.json saqlanadi")
        if not isinstance(j, list):
            j = [j]
        for i, x in enumerate(j):
            h = x.get("hourly")
            if not h:
                continue
            wc, cp = h.get("weather_code") or [], h.get("cape") or []
            for k in range(NF):
                for q in range(3):
                    ix = k * 3 + q
                    if ix >= len(wc):
                        break
                    w = wc[ix]; c = cp[ix] if ix < len(cp) else None
                    if w is not None and (w >= 95 or (c is not None and c >= 1000 and w >= 51)):
                        out[k].append(ch[i]); break
        time.sleep(1)
    with open("thunder.json", "w", encoding="utf-8") as f:
        json.dump({"start": start.isoformat(), "step": 3, "f": out,
                   "saved": int(time.time() * 1000)}, f, separators=(",", ":"))
    print("thunder.json:", start, "kadrlar:", len(out), "nuqtalar:", sum(map(len, out)))

main()
