"""Momaqaldiroq API: ma'lumotni serverda tayyorlab thunder.json yozadi.
Vaqt bo'yicha mustaqil: data.json (yog'in) ga bog'liq emas.
Prognoz yangilangan soatdan boshlab 3 kun (72 soat) hisoblanadi, sana boshidan emas
(masalan 10:00 da yangilansa: shu kun 10:00 dan 3 kundan keyin 10:00 gacha), update.py bilan bir xil."""
import json, sys, time, datetime as dt, urllib.request

LAT0, LON0 = 36.99679506289477, 55.998613833203024
LAT1, LON1 = 45.596891962756125, 73.00102100883107
TR, TC = 10, 19                  # index.html dagi tarmoq bilan bir xil
NF = 24                          # 24 kadr x 3 soat = 72 soat (3 kun), update.py dagi NF bilan bir xil
MODELS = "best_match,icon_global,gfs_global,ecmwf_ifs025"
PROB_MIN = 0.40                  # modellarning kamida 40% i momaqaldiroq desa, ⚡ qo'yiladi (4 modeldan 2 tasi)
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
    now = dt.datetime.now(tk)
    off = now.hour                                        # bugun 00:00 dan hozirgi soatgacha siljish
    start = now.replace(minute=0, second=0, microsecond=0)
    pts = [[round(LAT0 + i * (LAT1 - LAT0) / (TR - 1), 2),
            round(LON0 + j * (LON1 - LON0) / (TC - 1), 2)]
           for i in range(TR) for j in range(TC)]
    out = [[] for _ in range(NF)]
    for o in range(0, len(pts), 95):
        ch = pts[o:o + 95]
        url = (API + "?latitude=" + ",".join(str(p[0]) for p in ch)
               + "&longitude=" + ",".join(str(p[1]) for p in ch)
               + "&hourly=weather_code&timezone=Asia%2FTashkent"
               + f"&past_days=0&forecast_days=4")
        j = get(url + "&models=" + MODELS) or get(url)
        if j is None:
            sys.exit("ma'lumot olinmadi; eski thunder.json saqlanadi")
        if not isinstance(j, list):
            j = [j]
        for i, x in enumerate(j):
            h = x.get("hourly")
            if not h:
                continue
            series = [v for k, v in h.items() if k.startswith("weather_code") and isinstance(v, list)]
            if not series:
                continue
            for k in range(NF):
                votes = 0
                for wc in series:                      # har bir model: shu 3 soatda momaqaldiroq bormi
                    for q in range(3):
                        ix = off + k * 3 + q
                        if ix < len(wc) and wc[ix] is not None and wc[ix] >= 95:
                            votes += 1; break
                if votes / len(series) >= PROB_MIN:
                    out[k].append(ch[i])
        time.sleep(1)
    with open("thunder.json", "w", encoding="utf-8") as f:
        json.dump({"start": start.strftime("%Y-%m-%dT%H:%M"), "off": off, "step": 3, "f": out,
                   "saved": int(time.time() * 1000)}, f, separators=(",", ":"))
    print("thunder.json:", start, "kadrlar:", len(out), "nuqtalar:", sum(map(len, out)))

main()
