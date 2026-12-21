#!/usr/bin/env python3
"""Sayt papkasidan (index.html, data.json, temp.json, regions.json, yogin.mp3, harorat.mp3) yog'in va harorat
MP4 larini MUSIQA BILAN tayyorlab out/ ga yozadi. Audiosiz video HECH QACHON chiqarilmaydi:
musiqa kodlanmasa yoki tekshiruvdan o'tmasa skript xato bilan to'xtaydi va out/ ga hech narsa yozmaydi.

Ishlatish (sayt reposi ildizida):  python make_videos.py
Natija: out/yogin.mp4, out/harorat.mp4, out/meta.json  (keyin workflow ularni video repoga yuklaydi)
"""
import array, base64, functools, http.server, json, os, shutil, statistics, subprocess, sys, threading, time

ROOT = os.environ.get("SITE_DIR", ".")
OUT = os.environ.get("OUT_DIR", "out")
MM, AREA, FRAMES = 0.5, 0.01, 24  # >=0.5 mm/3 soat, hududning 1% i, dastlabki 72 soat (yog'in bor/yo'q belgisi)

# Serverdagi Chrome (Linux) AAC kodlay olmaydi. Sayt AudioEncoder(mp4a) ni so'raganda PCM ni yig'ib,
# ffmpeg ga beramiz va tayyor AAC kadrlarini saytga qaytaramiz. Video kodlash o'zgarmaydi.
AAC_SHIM = r"""
(() => {
  const Native = window.AudioEncoder;
  const isAac = c => c && /^mp4a/i.test(c.codec || "");
  class AacShim {
    constructor(init) { this._i = init; this._state = "unconfigured"; this._cfg = null; this._ch = null; this._t0 = null; this._sr = 48000; this.encodeQueueSize = 0; }
    get state() { return this._state; }
    configure(cfg) { this._cfg = cfg; this._state = "configured"; }
    encode(ad) {
      const n = ad.numberOfChannels, f = ad.numberOfFrames;
      if (this._t0 === null) { this._t0 = ad.timestamp; this._ch = Array.from({length: n}, () => []); }
      for (let c = 0; c < n; c++) {
        const a = new Float32Array(f);
        ad.copyTo(a, {planeIndex: c, format: "f32-planar"});
        this._ch[c].push(a);
      }
      this._sr = ad.sampleRate;
    }
    async flush() {
      if (!this._ch || !this._ch[0].length) return;
      const nch = this._cfg.numberOfChannels || this._ch.length;
      const outSr = this._cfg.sampleRate || this._sr;
      const len = this._ch[0].reduce((s, a) => s + a.length, 0);
      const inter = new Float32Array(len * nch);
      for (let c = 0; c < nch; c++) {
        const src = this._ch[Math.min(c, this._ch.length - 1)];
        let k = 0;
        for (const a of src) for (let i = 0; i < a.length; i++) inter[(k++) * nch + c] = a[i];
      }
      const bytes = new Uint8Array(inter.buffer);
      let bin = "";
      for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
      const b64 = await window.__aac(btoa(bin), this._sr, outSr, nch, this._cfg.bitrate || 128000);
      const raw = atob(b64), d = new Uint8Array(raw.length);
      for (let i = 0; i < raw.length; i++) d[i] = raw.charCodeAt(i);
      const frames = []; let pos = 0, asc = null;
      while (pos + 7 <= d.length) {
        if (d[pos] !== 0xFF || (d[pos + 1] & 0xF0) !== 0xF0) { pos++; continue; }
        const hdr = (d[pos + 1] & 1) ? 7 : 9;
        const fl = ((d[pos + 3] & 3) << 11) | (d[pos + 4] << 3) | (d[pos + 5] >> 5);
        if (fl < hdr || pos + fl > d.length) break;
        if (!asc) {
          const obj = (d[pos + 2] >> 6) + 1, fi = (d[pos + 2] >> 2) & 15, cc = ((d[pos + 2] & 1) << 2) | (d[pos + 3] >> 6);
          asc = new Uint8Array([(obj << 3) | (fi >> 1), ((fi & 1) << 7) | (cc << 3)]);
        }
        frames.push(d.slice(pos + hdr, pos + fl));
        pos += fl;
      }
      if (!frames.length) throw new Error("ffmpeg AAC kadrlari chiqarmadi");
      const step = 1024 * 1e6 / outSr;
      frames.forEach((fr, i) => {
        const chunk = new EncodedAudioChunk({type: "key", timestamp: this._t0 + Math.round(i * step), duration: Math.round(step), data: fr});
        const meta = i === 0 ? {decoderConfig: {codec: this._cfg.codec, sampleRate: outSr, numberOfChannels: nch, description: asc}} : undefined;
        this._i.output(chunk, meta);
      });
      this._ch = null; this._t0 = null;
    }
    close() { this._state = "closed"; }
    reset() { this._ch = null; this._t0 = null; this._state = "unconfigured"; }
  }
  class AE {
    constructor(init) { this._init = init; this._impl = null; }
    configure(cfg) { this._impl = isAac(cfg) ? new AacShim(this._init) : new Native(this._init); this._impl.configure(cfg); }
    encode(x) { this._impl.encode(x); }
    flush() { return this._impl ? this._impl.flush() : Promise.resolve(); }
    reset() { if (this._impl) this._impl.reset(); }
    close() { if (this._impl) this._impl.close(); }
    get state() { return this._impl ? this._impl.state : "unconfigured"; }
    get encodeQueueSize() { return this._impl ? this._impl.encodeQueueSize : 0; }
    static isConfigSupported(cfg) {
      if (isAac(cfg)) return Promise.resolve({supported: true, config: {codec: cfg.codec, sampleRate: cfg.sampleRate, numberOfChannels: cfg.numberOfChannels, bitrate: cfg.bitrate}});
      return Native.isConfigSupported(cfg);
    }
  }
  window.AudioEncoder = AE;
})();
"""


def aac_encode(b64, in_sr, out_sr, nch, bitrate):
    """Brauzerdan kelgan float32 PCM (interleaved) -> ffmpeg -> AAC-LC (ADTS), base64."""
    pcm = base64.b64decode(b64)
    p = subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "f32le", "-ar", str(int(in_sr)), "-ac", str(int(nch)), "-i", "pipe:0",
         "-ar", str(int(out_sr)), "-c:a", "aac", "-b:a", str(int(bitrate)), "-f", "adts", "pipe:1"],
        input=pcm, capture_output=True, timeout=300)
    if p.returncode != 0:
        raise RuntimeError("ffmpeg xatosi: " + p.stderr.decode("utf-8", "ignore")[-300:])
    print(f"Audio AAC ga o'girildi: {len(p.stdout) / 1024:.0f} KB", flush=True)
    return base64.b64encode(p.stdout).decode()


def inside(x, y, geom):
    polys = [geom["coordinates"]] if geom["type"] == "Polygon" else geom["coordinates"]
    c = False
    for ring in (r for p in polys for r in p):
        for a, b in zip(ring, ring[1:]):
            if (a[1] > y) != (b[1] > y) and x < (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]) + a[0]:
                c = not c
    return c


def has_rain(d, regions):
    """Yog'inli hudud ulushi >= AREA bo'lsa True (yog'in videosini kanalga yuborish kerak)."""
    R, C, NF = d["R"], d["C"], d["NF"]
    lat0, lon0, lat1, lon1 = 36.99679506289477, 55.998613833203024, 45.596891962756125, 73.00102100883107
    pts = [i * C + j for i in range(R) for j in range(C)
           if any(inside(lon0 + j * (lon1 - lon0) / (C - 1), lat0 + i * (lat1 - lat0) / (R - 1), f["geometry"])
                  for f in regions["features"])]
    models = [array.array("H", base64.b64decode(s)) for s in d["d"]]
    best = 0
    for k in range(min(FRAMES, NF)):
        wet = 0
        for p in pts:
            v = [m[p * NF + k] for m in models if m[p * NF + k] != 65535]
            wet += bool(v) and statistics.median(v) / 100 >= MM
        best = max(best, wet / len(pts))
    print(f"Yog'inli hudud (eng yuqori): {best:.1%}", flush=True)
    return best >= AREA


def check_audio(path):
    """Videoda haqiqiy ovoz bo'lmasa xato beradi (audiosiz video chiqmasin)."""
    data = open(path, "rb").read()
    if b"avc1" not in data or b"mp4a" not in data:
        raise RuntimeError(f"{path}: video yoki AAC audio trek yo'q")
    if shutil.which("ffprobe"):
        info = json.loads(subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,duration", "-of", "json", path],
            capture_output=True, text=True, check=True).stdout)
        kinds = {s["codec_type"]: float(s.get("duration") or 0) for s in info["streams"]}
        if "audio" not in kinds or "video" not in kinds:
            raise RuntimeError(f"{path}: audio yoki video oqimi topilmadi ({list(kinds)})")
        if kinds["audio"] < 5:
            raise RuntimeError(f"{path}: audio juda qisqa ({kinds['audio']:.1f} s)")
    if shutil.which("ffmpeg"):
        r = subprocess.run(["ffmpeg", "-v", "info", "-i", path, "-vn", "-af", "volumedetect", "-f", "null", "-"],
                           capture_output=True, text=True)
        tail = r.stderr.split("mean_volume:")
        if len(tail) > 1:
            mean = float(tail[1].split("dB")[0])
            if mean < -70:
                raise RuntimeError(f"{path}: audio jim (o'rtacha {mean} dB)")
            print(f"{path}: ovoz {mean} dB", flush=True)


def serve(root):
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=root))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_port}/index.html"


def render(url, tmp):
    from playwright.sync_api import sync_playwright
    out = {}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        page = browser.new_page(accept_downloads=True, timezone_id="Asia/Tashkent",
                                viewport={"width": 1200, "height": 900})
        page.on("console", lambda m: m.type in ("error", "warning") and print("sayt:", m.text, flush=True))
        page.on("pageerror", lambda e: print("sayt JS xatosi:", e, flush=True))
        page.expose_function("__aac", aac_encode)
        page.add_init_script(AAC_SHIM)
        page.add_init_script("window.__NO_READY = true")  # saytning tayyor-video yo'li o'chiriladi: har doim yangidan yoziladi
        page.goto(url, wait_until="load", timeout=120000)
        page.wait_for_function(
            "() => typeof D !== 'undefined' && D && "
            "document.getElementById('tstatus') && document.getElementById('tstatus').textContent.trim().length > 0",
            timeout=180000)
        page.wait_for_timeout(10000)  # xarita qatlamlari va momaqaldiroq yuklansin
        for kind, button, menu, msg in (("yogin", "#vid", "#pMenu", "#vmsg"), ("harorat", "#tvid", "#tMenu", "#tvmsg")):
            try:
                with page.expect_download(timeout=900000) as dl:
                    page.locator(button).evaluate("e => e.click()")
                    page.locator(f'{menu} [data-action="general"]').evaluate("e => e.click()")
            except Exception:
                print("Sayt xabari:", page.locator(msg).text_content(), flush=True)
                raise
            if not dl.value.suggested_filename.endswith(".mp4"):
                sys.exit(f"MP4 o'rniga {dl.value.suggested_filename} chiqdi")
            path = os.path.join(tmp, f"{kind}.mp4")
            dl.value.save_as(path)
            print(f"{kind}: {os.path.getsize(path) / 1048576:.1f} MB", flush=True)
            out[kind] = path
        browser.close()
    return out


def main():
    if not shutil.which("ffmpeg"):
        sys.exit("ffmpeg topilmadi: audio kodlab bo'lmaydi, audiosiz video tayyorlanmaydi")
    for f in ("index.html", "data.json", "temp.json", "regions.json", "yogin.mp3", "harorat.mp3"):
        if not os.path.exists(os.path.join(ROOT, f)):
            sys.exit(f"{f} topilmadi ({os.path.abspath(ROOT)})")
    d = json.load(open(os.path.join(ROOT, "data.json"), encoding="utf-8"))
    t = json.load(open(os.path.join(ROOT, "temp.json"), encoding="utf-8"))
    regions = json.load(open(os.path.join(ROOT, "regions.json"), encoding="utf-8"))
    rain = has_rain(d, regions)

    tmp = os.path.join(OUT + "_tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    srv, url = serve(ROOT)
    try:
        videos = render(url, tmp)
    finally:
        srv.shutdown()

    meta = {"made": int(time.time() * 1000), "rain": rain}
    for kind, saved in (("yogin", d["saved"]), ("harorat", t["saved"])):
        size = os.path.getsize(videos[kind])
        if size > 49 * 1048576:
            sys.exit(f"{kind}: video 50 MB cheklovidan katta")
        check_audio(videos[kind])
        meta[kind] = {"file": f"{kind}.mp4", "saved": saved, "size": size, "audio": True}

    # hammasi tekshiruvdan o'tdi: out/ ni almashtiramiz
    shutil.rmtree(OUT, ignore_errors=True)
    shutil.move(tmp, OUT)
    with open(os.path.join(OUT, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, separators=(",", ":"))
    print("Tayyor:", json.dumps(meta), flush=True)


if __name__ == "__main__":
    main()
