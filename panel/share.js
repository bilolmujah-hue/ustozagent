/* Ustoz ekranini ulashish: getDisplayMedia → canvas → JPEG → WebSocket (binary, header kind=3).
 *
 * Tezlik (birinchi kadr ~darhol):
 * - start() faqat ekranni oladi (kadr yubormaydi); panel share_start yuboradi va go() ni chaqiradi —
 *   shu zahoti birinchi kadr yuboriladi (avval 500 ms taymer kutilardi).
 * - Har 100 ms da kichik nusxa (192×108) oxirgi YUBORILGAN kadr bilan solishtiriladi:
 *   katta o'zgarish (≥2% piksel — slayd/sahifa almashdi) → darhol; kichik (kursor, yozish) → preset fps bilan;
 *   o'zgarish yo'q → hech narsa yuborilmaydi.
 * - Sifat: "Matn" — 1920 px gacha (matn va kod o'qiladi), JPEG 0.78; "Video" — 1280 px, 5 kadr/s.
 * - Fon tabida ham ishlaydi: taymer Worker ichida, kadr MediaStreamTrackProcessor (Chrome) yoki <video> dan.
 * - Sekin tarmoq: ws.bufferedAmount katta bo'lsa kadr kechiktiriladi; kadr juda katta bo'lsa sifat pasayadi.
 * Hech narsa diskka yozilmaydi.
 */
(() => {
  "use strict";

  const KIND_SHARE = 3;
  const HEADER = 10;
  const MAX_BYTES = 560 * 1024;          // server chegarasi 600 KB (header bilan)
  const MAX_BUFFERED = 1.5 * 1024 * 1024;
  const DIFF_W = 192, DIFF_H = 108;      // o'zgarishni aniqlash uchun kichik nusxa
  const TICK_MS = 100;                   // o'zgarishni tekshirish oralig'i
  const BIG_CHANGE = 0.02;               // kichik nusxa piksellarining 2% i o'zgarsa — "sahifa almashdi"
  const BIG_GAP_MS = 120;                // katta o'zgarishlar orasidagi eng kichik oraliq

  const PRESETS = {
    // matn/kod/slayd: tiniq (1920 px gacha), kam fps
    text: { maxWidth: 1920, maxHeight: 1200, quality: 0.78, fps: 2 },
    // video/animatsiya: silliqroq, kichikroq
    video: { maxWidth: 1280, maxHeight: 800, quality: 0.6, fps: 5 },
  };

  function tickerWorker() {
    const src = "let t=null;onmessage=e=>{clearInterval(t);t=null;if(e.data>0)t=setInterval(()=>postMessage(0),e.data)}";
    return new Worker(URL.createObjectURL(new Blob([src], { type: "text/javascript" })));
  }

  class ScreenShare {
    constructor({ getSocket, onStop, onStats }) {
      this.getSocket = getSocket;          // () => WebSocket
      this.onStop = onStop || (() => {});  // (reason) => void
      this.onStats = onStats || (() => {});
      this.active = false;                 // ekran olinmoqda
      this.live = false;                   // kadrlar yuborilmoqda (server share_start ni olgandan keyin)
      this.stats = { frames: 0, bytes: 0, skipped: 0, kbps: 0, width: 0, height: 0, firstMs: null };
    }

    static supported() {
      return !!(navigator.mediaDevices && navigator.mediaDevices.getDisplayMedia);
    }

    /** Foydalanuvchi bosishi ichida chaqirilishi shart (brauzer ruxsat oynasi). Kadr yubormaydi — go() kerak. */
    async start(presetName = "text") {
      if (this.active) return;
      this.presetName = PRESETS[presetName] ? presetName : "text";
      this.preset = Object.assign({}, PRESETS[this.presetName]);
      this.quality = this.preset.quality;
      const stream = await navigator.mediaDevices.getDisplayMedia({
        video: { frameRate: { ideal: 15, max: 30 }, cursor: "always" },
        audio: false, selfBrowserSurface: "exclude", surfaceSwitching: "include",
      });
      this.stream = stream;
      this.track = stream.getVideoTracks()[0];
      this.track.addEventListener("ended", () => this.stop("ended"));  // brauzerning "Ulashishni to'xtatish"
      try { this.track.contentHint = this.presetName === "video" ? "motion" : "detail"; } catch (_) {}
      this.canvas = document.createElement("canvas");
      this.ctx = this.canvas.getContext("2d", { alpha: false });
      this.small = document.createElement("canvas");
      this.small.width = DIFF_W; this.small.height = DIFF_H;
      this.sctx = this.small.getContext("2d", { willReadFrequently: true, alpha: false });
      this.sentPx = null;
      this.latest = null;
      this.lastSentAt = 0;
      this.active = true;
      this.live = false;
      this.busy = false;
      this.startedAt = performance.now();
      this.stats = { frames: 0, bytes: 0, skipped: 0, kbps: 0, width: 0, height: 0, firstMs: null };
      this._window = [];
      this._openSource();
      this.ticker = tickerWorker();
      this.ticker.onmessage = () => this._tick();
      this.ticker.postMessage(TICK_MS);
    }

    /** Server share_start ni oldi — birinchi kadr darhol yuboriladi. */
    go() {
      if (!this.active) return;
      this.live = true;
      this.liveAt = performance.now();
      this.sentPx = null;
      this._tick();
    }

    setPreset(name) {
      if (!PRESETS[name] || name === this.presetName) return;
      this.presetName = name;
      this.preset = Object.assign({}, PRESETS[name]);
      this.quality = this.preset.quality;
      try { this.track.contentHint = name === "video" ? "motion" : "detail"; } catch (_) {}
      this.sentPx = null;  // yangi sifatda darhol bitta kadr
      this._tick();
    }

    _openSource() {
      if (window.MediaStreamTrackProcessor) {
        // Chrome: kadrlar to'g'ridan-to'g'ri trekdan — tab ko'rinmasa ham keladi
        this.reader = new MediaStreamTrackProcessor({ track: this.track }).readable.getReader();
        const pump = async () => {
          try {
            for (;;) {
              const { value, done } = await this.reader.read();
              if (done) break;
              const first = !this.latest;
              if (this.latest) this.latest.close();
              this.latest = value;
              if (first) this._tick();  // birinchi kadr — taymerni kutmasdan
            }
          } catch (_) { /* to'xtatildi */ }
        };
        pump();
        return;
      }
      this.video = document.createElement("video");
      this.video.muted = true; this.video.playsInline = true;
      this.video.srcObject = this.stream;
      this.video.addEventListener("loadeddata", () => this._tick(), { once: true });
      this.video.play().catch(() => {});
    }

    _source() {
      if (this.reader) {
        const f = this.latest;
        return f ? { img: f, w: f.displayWidth, h: f.displayHeight } : null;
      }
      const v = this.video;
      return v && v.videoWidth ? { img: v, w: v.videoWidth, h: v.videoHeight } : null;
    }

    async _tick() {
      if (!this.active || !this.live || this.busy) return;
      const ws = this.getSocket();
      if (!ws || ws.readyState !== WebSocket.OPEN) return;
      if (ws.bufferedAmount > MAX_BUFFERED) { this.stats.skipped++; return; }  // tarmoq sekin — keyingi tikda
      const src = this._source();
      if (!src) return;
      this.busy = true;
      try {
        // 1) o'zgarganmi? (oxirgi YUBORILGAN kadrga nisbatan — kechiktirilgan kichik o'zgarish ham yetib boradi)
        this.sctx.drawImage(src.img, 0, 0, DIFF_W, DIFF_H);
        const px = this.sctx.getImageData(0, 0, DIFF_W, DIFF_H).data;
        const now = performance.now();
        if (this.sentPx) {
          const ratio = changedRatio(this.sentPx, px);
          if (ratio === 0) return;                         // harakat yo'q — kadr yuborilmaydi
          const gap = now - this.lastSentAt;
          const big = ratio >= BIG_CHANGE && gap >= BIG_GAP_MS;
          if (!big && gap < 1000 / this.preset.fps) return; // kichik o'zgarish — fps chegarasi
        }
        // 2) to'liq kadr: kenglik ≤ maxWidth, balandlik ≤ maxHeight (kattalashtirilmaydi)
        const k = Math.min(1, this.preset.maxWidth / src.w, this.preset.maxHeight / src.h);
        const w = Math.max(2, Math.round(src.w * k)), h = Math.max(2, Math.round(src.h * k));
        if (this.canvas.width !== w || this.canvas.height !== h) { this.canvas.width = w; this.canvas.height = h; }
        this.ctx.imageSmoothingQuality = "high";
        this.ctx.drawImage(src.img, 0, 0, w, h);
        let blob = await toJpeg(this.canvas, this.quality);
        while (blob.size > MAX_BYTES && this.quality > 0.35) {
          this.quality = Math.max(0.35, this.quality - 0.1);
          blob = await toJpeg(this.canvas, this.quality);
        }
        if (blob.size > MAX_BYTES) { this.stats.skipped++; return; }
        if (blob.size < MAX_BYTES / 3 && this.quality < this.preset.quality) {
          this.quality = Math.min(this.preset.quality, this.quality + 0.05);  // sifat asta-sekin tiklanadi
        }
        const jpeg = new Uint8Array(await blob.arrayBuffer());
        const msg = new Uint8Array(HEADER + jpeg.length);
        const dv = new DataView(msg.buffer);
        dv.setUint8(0, 1); dv.setUint8(1, KIND_SHARE); dv.setUint32(2, 0); dv.setUint16(6, w); dv.setUint16(8, h);
        msg.set(jpeg, HEADER);
        if (!this.active || !this.live) return;
        ws.send(msg);
        this.sentPx = px;
        this.lastSentAt = now;
        if (this.stats.firstMs === null) this.stats.firstMs = Math.round(performance.now() - this.liveAt);
        this._count(msg.length, w, h);
      } catch (e) {
        console.warn("share tick", e);
      } finally {
        this.busy = false;
      }
    }

    _count(bytes, w, h) {
      const now = performance.now();
      this.stats.frames++; this.stats.bytes += bytes; this.stats.width = w; this.stats.height = h;
      this._window.push([now, bytes]);
      while (this._window.length && now - this._window[0][0] > 5000) this._window.shift();
      const sum = this._window.reduce((a, x) => a + x[1], 0);
      this.stats.kbps = Math.round(sum / 5 / 1024);  // KB/s, oxirgi 5 soniya
      this.onStats(this.stats);
    }

    stop(reason = "user") {
      if (!this.active) return;
      this.active = false;
      this.live = false;
      try { this.ticker && this.ticker.terminate(); } catch (_) {}
      try { this.reader && this.reader.cancel(); } catch (_) {}
      try { this.latest && this.latest.close(); } catch (_) {}
      try { this.stream && this.stream.getTracks().forEach((t) => t.stop()); } catch (_) {}
      if (this.video) { this.video.srcObject = null; this.video = null; }
      this.reader = this.latest = this.stream = this.track = this.sentPx = null;
      this.onStop(reason);
    }
  }

  function changedRatio(a, b) {
    // RGBA: sezilarli farq qilgan piksellar ulushi (kursor harakati ham hisoblanadi: >0)
    let n = 0;
    for (let i = 0; i < a.length; i += 4) {
      if (Math.abs(a[i] - b[i]) + Math.abs(a[i + 1] - b[i + 1]) + Math.abs(a[i + 2] - b[i + 2]) > 12) n++;
    }
    return n / (a.length / 4);
  }

  function toJpeg(canvas, q) {
    return new Promise((res, rej) => canvas.toBlob((b) => (b ? res(b) : rej(new Error("toBlob"))), "image/jpeg", q));
  }

  window.ScreenShare = ScreenShare;
})();
