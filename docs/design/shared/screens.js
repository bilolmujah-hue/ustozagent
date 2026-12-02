/* Sintetik "o'quvchi ekranlari" — canvas'da chiziladi (rasm fayli yo'q, haqiqiy ekran olinmaydi).
 * DEMO_SCREEN(scene, seed, w, h) → dataURL. Sahnalar: code, code2, docs, docs2, slides, scratch, scratch2, word,
 * youtube, telegram, desktop, teacher (ustoz ekrani — slayd + kod). */
window.DEMO_SCREEN = (() => {
  const cache = new Map();
  function rnd(seed) { let x = seed * 9301 + 49297; return () => ((x = (x * 9301 + 49297) % 233280) / 233280); }
  function bar(g, w, color, title, dark) {
    g.fillStyle = color; g.fillRect(0, 0, w, 26);
    ["#FF5F57", "#FEBC2E", "#28C840"].forEach((c, i) => { g.fillStyle = c; g.beginPath(); g.arc(14 + i * 14, 13, 4.5, 0, 7); g.fill(); });
    g.fillStyle = dark ? "rgba(255,255,255,.55)" : "rgba(0,0,0,.5)"; g.font = "600 11px Inter, Arial"; g.fillText(title, 64, 17);
  }
  function taskbar(g, w, h) {
    g.fillStyle = "rgba(20,22,30,.92)"; g.fillRect(0, h - 22, w, 22);
    ["#3B82F6", "#F59E0B", "#10B981", "#EF4444", "#8B5CF6"].forEach((c, i) => { g.fillStyle = c; g.fillRect(w / 2 - 60 + i * 24, h - 16, 12, 10); });
    g.fillStyle = "rgba(255,255,255,.6)"; g.font = "10px Inter, Arial"; g.fillText("09:26", w - 40, h - 7);
  }
  function lines(g, x, y, n, maxW, colors, r, lh = 13, indent = true) {
    for (let i = 0; i < n; i++) {
      const ind = indent ? Math.floor(r() * 3) * 14 : 0;
      let cx = x + ind;
      const parts = 1 + Math.floor(r() * 3);
      for (let p = 0; p < parts; p++) {
        const lw = 14 + r() * (maxW / 3.2);
        g.fillStyle = colors[Math.floor(r() * colors.length)];
        g.fillRect(cx, y + i * lh, Math.min(lw, x + maxW - cx), 6);
        cx += lw + 6;
        if (cx > x + maxW) break;
      }
    }
  }
  const scenes = {
    code(g, w, h, r) {
      g.fillStyle = "#1E1E2E"; g.fillRect(0, 0, w, h); bar(g, w, "#181825", "main.py — Visual Studio Code", true);
      g.fillStyle = "#181825"; g.fillRect(0, 26, 46, h); g.fillStyle = "#11111B"; g.fillRect(46, 26, 120, h);
      lines(g, 56, 40, 12, 100, ["#6C7086", "#585B70"], r, 15, false);
      g.fillStyle = "#313244"; g.fillRect(166, 26, w, 22); g.fillStyle = "#1E1E2E"; g.fillRect(170, 30, 90, 18);
      for (let i = 0; i < 18; i++) { g.fillStyle = "#45475A"; g.fillRect(176, 62 + i * 15, 14, 6); }
      lines(g, 200, 62, 18, w - 230, ["#CBA6F7", "#89B4FA", "#A6E3A1", "#F9E2AF", "#CDD6F4", "#F38BA8"], r, 15);
      g.fillStyle = "#11111B"; g.fillRect(166, h - 96, w, 74); lines(g, 178, h - 84, 4, w - 220, ["#A6E3A1", "#CDD6F4"], r, 13, false);
      taskbar(g, w, h);
    },
    code2(g, w, h, r) {
      g.fillStyle = "#FFFFFF"; g.fillRect(0, 0, w, h); bar(g, w, "#E9ECF1", "IDLE Shell 3.12 — kvadrat.py", false);
      g.fillStyle = "#F6F7F9"; g.fillRect(0, 26, 38, h);
      for (let i = 0; i < 20; i++) { g.fillStyle = "#B5BBC6"; g.fillRect(12, 40 + i * 15, 14, 6); }
      lines(g, 48, 40, 20, w - 80, ["#C2410C", "#1D4ED8", "#15803D", "#7C3AED", "#111827", "#111827"], r, 15);
      taskbar(g, w, h);
    },
    docs(g, w, h, r) {
      g.fillStyle = "#FFFFFF"; g.fillRect(0, 0, w, h); bar(g, w, "#DEE1E6", "Python For Loops — W3Schools", false);
      g.fillStyle = "#F1F3F4"; g.fillRect(0, 26, w, 26); g.fillStyle = "#fff"; g.fillRect(60, 31, w - 120, 16);
      g.fillStyle = "#04AA6D"; g.fillRect(0, 52, w, 34); g.fillStyle = "#fff"; g.font = "700 15px Inter, Arial"; g.fillText("Python For Loops", 24, 75);
      g.fillStyle = "#E7E9EB"; g.fillRect(0, 86, 140, h);
      lines(g, 14, 100, 14, 110, ["#555", "#777"], r, 16, false);
      lines(g, 164, 104, 6, w - 200, ["#333", "#555", "#777"], r, 14, false);
      g.fillStyle = "#E7E9EB"; g.fillRect(164, 200, w - 200, 90); g.fillStyle = "#fff"; g.fillRect(176, 212, w - 224, 66);
      lines(g, 188, 222, 4, w - 260, ["#0000CD", "#A52A2A", "#000"], r, 13);
      lines(g, 164, 306, 3, w - 200, ["#333", "#666"], r, 14, false);
      taskbar(g, w, h);
    },
    docs2(g, w, h, r) {
      scenes.docs(g, w, h, r);
      g.fillStyle = "#282A35"; g.fillRect(0, 52, w, 34); g.fillStyle = "#fff"; g.font = "700 15px Inter, Arial"; g.fillText("Python Lists", 24, 75);
    },
    slides(g, w, h, r) {
      g.fillStyle = "#E8EAED"; g.fillRect(0, 0, w, h); bar(g, w, "#F8F9FA", "Algoritmlar — Google Slides", false);
      g.fillStyle = "#fff"; g.fillRect(0, 26, 110, h);
      for (let i = 0; i < 5; i++) { g.fillStyle = i === 1 ? "#4361EE" : "#D0D4DB"; g.fillRect(14, 40 + i * 56, 82, 46); g.fillStyle = "#fff"; g.fillRect(16, 42 + i * 56, 78, 42); }
      g.fillStyle = "#fff"; g.fillRect(130, 46, w - 150, (w - 150) * 0.5625);
      g.fillStyle = "#4361EE"; g.fillRect(130, 46, w - 150, 40); g.fillStyle = "#fff"; g.font = "700 16px Inter, Arial"; g.fillText("Algoritm nima?", 148, 72);
      lines(g, 150, 108, 5, (w - 150) * 0.55, ["#1F2937", "#4B5563"], r, 18, false);
      g.fillStyle = "#FBBF24"; g.beginPath(); g.arc(w - 90, 170, 36, 0, 7); g.fill();
      taskbar(g, w, h);
    },
    scratch(g, w, h, r) {
      g.fillStyle = "#E5F0FF"; g.fillRect(0, 0, w, h); bar(g, w, "#855CD6", "Scratch 3.0 — Mushuk o'yini", true);
      g.fillStyle = "#fff"; g.fillRect(0, 26, 60, h);
      ["#4C97FF", "#9966FF", "#CF63CF", "#FFBF00", "#FFAB19", "#4CBF56", "#FF8C1A"].forEach((c, i) => { g.fillStyle = c; g.beginPath(); g.arc(30, 46 + i * 30, 9, 0, 7); g.fill(); });
      g.fillStyle = "#F9F9F9"; g.fillRect(60, 26, 150, h);
      ["#4C97FF", "#4C97FF", "#9966FF", "#FFAB19", "#FFAB19"].forEach((c, i) => { g.fillStyle = c; g.fillRect(72, 40 + i * 30, 110, 20); });
      for (let i = 0; i < 6; i++) { g.fillStyle = ["#FFBF00", "#4C97FF", "#FFAB19", "#4C97FF", "#59C059", "#FF8C1A"][i]; g.fillRect(240 + (i % 2) * 14, 60 + i * 24, 140 - (i % 2) * 14, 20); }
      g.fillStyle = "#fff"; g.fillRect(w - 220, 36, 210, 158);
      g.fillStyle = "#FF8C1A"; g.beginPath(); g.arc(w - 115, 120, 22, 0, 7); g.fill();
      g.fillStyle = "#fff"; g.fillRect(w - 220, 204, 210, h - 230);
      taskbar(g, w, h);
    },
    scratch2(g, w, h, r) { scenes.scratch(g, w, h, r); g.fillStyle = "#4CBF56"; g.beginPath(); g.arc(w - 150, 90, 14, 0, 7); g.fill(); },
    word(g, w, h, r) {
      g.fillStyle = "#F3F2F1"; g.fillRect(0, 0, w, h); bar(g, w, "#2B579A", "Referat.docx — Word", true);
      g.fillStyle = "#fff"; g.fillRect(0, 26, w, 48); lines(g, 16, 40, 2, w - 40, ["#605E5C", "#A19F9D"], r, 14, false);
      g.fillStyle = "#fff"; g.fillRect(w * 0.18, 86, w * 0.64, h - 110);
      g.fillStyle = "#1F2937"; g.font = "700 14px Inter, Arial"; g.fillText("Kompyuter tarixi", w * 0.22, 118);
      lines(g, w * 0.22, 134, 14, w * 0.56, ["#374151", "#6B7280"], r, 13, false);
      taskbar(g, w, h);
    },
    youtube(g, w, h, r) {
      g.fillStyle = "#0F0F0F"; g.fillRect(0, 0, w, h); bar(g, w, "#202124", "Minecraft speedrun — YouTube", true);
      g.fillStyle = "#FF0000"; g.fillRect(16, 36, 26, 18); g.fillStyle = "#fff"; g.font = "700 13px Inter, Arial"; g.fillText("YouTube", 48, 50);
      const vw = w * 0.66, vh = vw * 0.5625;
      const grd = g.createLinearGradient(16, 66, 16 + vw, 66 + vh); grd.addColorStop(0, "#3F7D20"); grd.addColorStop(1, "#7EC850");
      g.fillStyle = grd; g.fillRect(16, 66, vw, vh);
      for (let i = 0; i < 9; i++) { g.fillStyle = ["#8B5A2B", "#6B4226", "#9C9C9C"][i % 3]; g.fillRect(30 + i * vw / 9, 66 + vh * 0.62, vw / 9 - 4, vh * 0.38 - 4); }
      g.fillStyle = "#FF0000"; g.fillRect(16, 66 + vh - 4, vw * 0.42, 4);
      for (let i = 0; i < 4; i++) { g.fillStyle = "#272727"; g.fillRect(vw + 30, 66 + i * 64, w - vw - 44, 54); }
      lines(g, 16, 80 + vh, 2, vw, ["#F1F1F1", "#AAAAAA"], r, 16, false);
      taskbar(g, w, h);
    },
    telegram(g, w, h, r) {
      g.fillStyle = "#0E1621"; g.fillRect(0, 0, w, h); bar(g, w, "#17212B", "Telegram", true);
      g.fillStyle = "#17212B"; g.fillRect(0, 26, w * 0.34, h);
      for (let i = 0; i < 7; i++) {
        g.fillStyle = ["#E17076", "#7BC862", "#65AADD", "#A695E7", "#EE7AAE", "#6EC9CB", "#FAA774"][i];
        g.beginPath(); g.arc(26, 52 + i * 42, 15, 0, 7); g.fill();
        lines(g, 50, 44 + i * 42, 2, w * 0.34 - 64, ["#F5F5F5", "#7F91A4"], r, 12, false);
      }
      const bx = w * 0.34;
      for (let i = 0; i < 6; i++) {
        const mine = i % 2 === 1, bw = 90 + r() * 120;
        g.fillStyle = mine ? "#2B5278" : "#182533";
        g.fillRect(mine ? w - bw - 20 : bx + 20, 46 + i * 44, bw, 32);
        lines(g, (mine ? w - bw - 20 : bx + 20) + 10, 56 + i * 44, 1, bw - 20, ["#E9EEF4"], r, 12, false);
      }
      g.fillStyle = "#17212B"; g.fillRect(bx, h - 58, w, 36);
      taskbar(g, w, h);
    },
    desktop(g, w, h) {
      const grd = g.createLinearGradient(0, 0, w, h); grd.addColorStop(0, "#1E3A8A"); grd.addColorStop(1, "#0EA5E9");
      g.fillStyle = grd; g.fillRect(0, 0, w, h);
      for (let i = 0; i < 4; i++) { g.fillStyle = "rgba(255,255,255,.85)"; g.fillRect(18, 18 + i * 52, 30, 26); }
      taskbar(g, w, h);
    },
    teacher(g, w, h, r) {
      g.fillStyle = "#FFFFFF"; g.fillRect(0, 0, w, h);
      g.fillStyle = "#4361EE"; g.fillRect(0, 0, w, h * 0.13);
      g.fillStyle = "#fff"; g.font = `700 ${Math.round(h * 0.055)}px Inter, Arial`; g.fillText("3-dars: for sikli", w * 0.04, h * 0.088);
      g.fillStyle = "#1E1E2E"; g.fillRect(w * 0.04, h * 0.2, w * 0.54, h * 0.7);
      lines(g, w * 0.07, h * 0.26, 12, w * 0.46, ["#CBA6F7", "#89B4FA", "#A6E3A1", "#F9E2AF", "#CDD6F4"], r, h * 0.05);
      g.fillStyle = "#EEF1FD"; g.fillRect(w * 0.62, h * 0.2, w * 0.34, h * 0.42);
      lines(g, w * 0.65, h * 0.26, 6, w * 0.27, ["#1F2937", "#4B5563"], r, h * 0.055, false);
      g.fillStyle = "#FBBF24"; g.beginPath(); g.arc(w * 0.79, h * 0.77, h * 0.1, 0, 7); g.fill();
    },
  };
  return function (scene, seed = 1, w = 640, h = 360) {
    const key = `${scene}|${seed}|${w}|${h}`;
    if (cache.has(key)) return cache.get(key);
    const c = document.createElement("canvas"); c.width = w; c.height = h;
    const g = c.getContext("2d");
    (scenes[scene] || scenes.desktop)(g, w, h, rnd(seed));
    const url = c.toDataURL("image/jpeg", 0.86);
    cache.set(key, url);
    return url;
  };
})();
