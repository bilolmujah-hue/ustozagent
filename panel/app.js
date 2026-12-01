/* Sinf nazorat — ustoz paneli (Telegram Web App, frameworksiz). */
(() => {
  "use strict";

  const tg = window.Telegram && window.Telegram.WebApp;
  if (tg) { tg.ready(); tg.expand(); }
  const initData = (tg && tg.initData) || "";   // brauzerda bo'sh — cookie sessiya (yoki lokal DEV bypass)
  const isTelegram = !!initData;

  const HEADER = 10;                            // binary kadr headeri (shared/protocol.py)
  const KIND_THUMB = 1, KIND_BIG = 2;

  const $ = (id) => document.getElementById(id);
  const state = { lesson: { active: false }, devices: [], pending: [], policy: { mode: "blocklist", blocklist: [], whitelist: [] }, serverOffset: 0 };
  const cards = new Map();      // device_id -> {root, img, ph, name, dot, btn, lockIcon}
  const thumbUrls = new Map();  // device_id -> objectURL
  let bigUrl = null;
  let viewing = null;           // katta ko'rinishdagi device_id
  let ws = null, retry = 0, pingTimer = null, fatal = false, resendView = false;
  let events = [], unseen = 0;
  let draftPolicy = null;

  // ------------------------------------------------------------ yordamchilar
  const haptic = (t = "light") => { try { tg && tg.HapticFeedback.impactOccurred(t); } catch (_) {} };
  function toast(text) {
    const el = $("toast"); el.textContent = text; el.classList.remove("hidden");
    clearTimeout(toast.t); toast.t = setTimeout(() => el.classList.add("hidden"), 2600);
  }
  function confirmBox(text) {
    return new Promise((res) => {
      if (tg && tg.showConfirm && tg.platform !== "unknown") tg.showConfirm(text, res);
      else res(window.confirm(text));
    });
  }
  const hm = (ts) => new Date(ts * 1000).toLocaleTimeString("uz-UZ", { hour: "2-digit", minute: "2-digit", timeZone: "Asia/Tashkent" });
  const deviceById = (id) => state.devices.find((d) => d.id === id);

  function setObjectUrl(img, map, id, blob) {
    const url = URL.createObjectURL(blob);
    const old = map.get(id);
    img.src = url;
    map.set(id, url);
    if (old) URL.revokeObjectURL(old);   // xotira oqib ketmasin
  }
  function clearThumbs() {
    for (const [id, url] of thumbUrls) {
      URL.revokeObjectURL(url);
      const c = cards.get(id); if (c) c.img.removeAttribute("src");
    }
    thumbUrls.clear();
    if (bigUrl) { URL.revokeObjectURL(bigUrl); bigUrl = null; $("viewer-img").removeAttribute("src"); }
  }

  // ------------------------------------------------------------ WebSocket
  function connect() {
    const proto = location.protocol === "https:" ? "wss://" : "ws://";
    ws = new WebSocket(proto + location.host + "/ws/teacher");
    ws.binaryType = "arraybuffer";
    ws.onopen = () => {
      ws.send(JSON.stringify({ type: "auth", init_data: initData }));
      retry = 0;
      resendView = viewing !== null;
      clearInterval(pingTimer);
      pingTimer = setInterval(() => send({ type: "ping" }), 15000);
    };
    ws.onmessage = (e) => (typeof e.data === "string" ? onJson(JSON.parse(e.data)) : onFrame(e.data));
    ws.onclose = () => {
      clearInterval(pingTimer);
      if (screenShare && screenShare.active) screenShare.stop("disconnect");
      if (fatal) return;
      $("conn-banner").classList.remove("hidden");
      const delay = Math.min(1000 * 2 ** retry, 5000);
      retry++;
      setTimeout(connect, delay);
    };
    ws.onerror = () => { try { ws.close(); } catch (_) {} };
  }
  function send(msg) {
    if (ws && ws.readyState === WebSocket.OPEN) { ws.send(JSON.stringify(msg)); return true; }
    toast("Ulanish yo'q"); return false;
  }

  function onJson(msg) {
    switch (msg.type) {
      case "state":
        $("conn-banner").classList.add("hidden");
        state.lesson = msg.lesson; state.devices = msg.devices; state.policy = msg.policy;
        state.pending = msg.pending || [];
        state.share = msg.share || { active: false };
        state.serverOffset = msg.server_time - Date.now() / 1000;
        state.me = msg.me || null;
        $("btn-logout").classList.toggle("hidden", !(state.me && state.me.via === "browser"));
        $("btn-desktop").classList.toggle("hidden", !isTelegram);
        if (viewing !== null && !deviceById(viewing)) closeViewer(false);
        render();
        if (resendView && viewing !== null) send({ type: "view", device_id: viewing }); // qayta ulanganda big tiklansin
        resendView = false;
        break;
      case "events": events = msg.items.slice(-50); renderFeed(); break;
      case "event":
        events.push(msg.item); if (events.length > 50) events.shift();
        if ($("feed").classList.contains("hidden") && msg.item.kind !== "lesson") { unseen++; }
        if (["alert", "offline", "pending"].includes(msg.item.kind)) { haptic("medium"); toast(msg.item.text); }
        renderFeed();
        break;
      case "frames_clear": clearThumbs(); render(); break;
      case "error":
        if (msg.fatal) { showFatal(msg.reason === "logout" ? "Siz chiqdingiz" : "Ruxsat yo'q"); }
        else toast(msg.message);
        break;
    }
  }

  function onFrame(buf) {
    if (buf.byteLength <= HEADER) return;
    const dv = new DataView(buf);
    const kind = dv.getUint8(1), id = dv.getUint32(2);
    const blob = new Blob([new Uint8Array(buf, HEADER)], { type: "image/jpeg" });
    if (kind === KIND_THUMB) {
      const c = cards.get(id);
      if (c) { setObjectUrl(c.img, thumbUrls, id, blob); c.ph.classList.add("hidden"); }
      if (viewing === id && !bigUrl) showBig(blob);   // big kelguncha thumb ko'rinib tursin
    } else if (kind === KIND_BIG && viewing === id) {
      showBig(blob);
    }
  }
  function showBig(blob) {
    const img = $("viewer-img");
    const url = URL.createObjectURL(blob);
    img.src = url;
    if (bigUrl) URL.revokeObjectURL(bigUrl);
    bigUrl = url;
    $("viewer-placeholder").classList.add("hidden");
  }

  // ------------------------------------------------------------ render
  function render() {
    const devs = state.devices, active = state.lesson.active;
    const online = devs.filter((d) => d.online).length;
    $("stat-online").textContent = online;
    $("stat-offline").textContent = devs.length - online;
    $("stat-locked").textContent = devs.filter((d) => d.locked).length;
    const badge = $("lesson-badge");
    badge.textContent = active ? "● Dars ketmoqda" : "Dars yo'q";
    badge.classList.toggle("live", active);
    const lb = $("btn-lesson");
    lb.textContent = active ? "⏹ Dars tugatish" : "▶ Dars boshlash";
    lb.classList.toggle("primary", !active); lb.classList.toggle("stop", active);
    $("btn-lock-all").disabled = !active; $("btn-unlock-all").disabled = !active;
    renderShare();
    $("empty").classList.toggle("hidden", devs.length > 0 || state.pending.length > 0);
    renderPending();
    renderGrid(); renderViewer(); renderTimer(); renderStudents(); renderPolicy();
  }

  // ------------------------------------------------------------ kutilayotganlar (ustoz tasdig'i)
  function renderPending() {
    const box = $("pending"), ul = $("pending-list");
    box.classList.toggle("hidden", state.pending.length === 0);
    $("pending-count").textContent = state.pending.length;
    ul.replaceChildren();
    for (const p of state.pending) {
      const li = document.createElement("li");
      const dot = document.createElement("i"); dot.className = "dot " + (p.online ? "on" : "off");
      const name = document.createElement("span"); name.className = "pending-name"; name.textContent = p.name;
      const meta = document.createElement("span"); meta.className = "muted small";
      meta.textContent = (p.platform === "mac" ? "Mac" : p.platform === "sim" ? "sim" : "Windows") + " · " + hm(p.created_at);
      const ok = document.createElement("button"); ok.className = "btn primary"; ok.textContent = "✅ Qabul";
      ok.addEventListener("click", () => { haptic("light"); send({ type: "approve", device_id: p.id }); });
      const no = document.createElement("button"); no.className = "btn"; no.textContent = "❌ Rad";
      no.addEventListener("click", async () => {
        if (await confirmBox(`"${p.name}" so'rovini rad etasizmi?`)) send({ type: "reject", device_id: p.id });
      });
      const info = document.createElement("div"); info.className = "pending-info"; info.append(dot, name, meta);
      li.append(info, ok, no); ul.appendChild(li);
    }
  }

  function makeCard(d) {
    const root = document.createElement("div"); root.className = "card";
    const thumb = document.createElement("div"); thumb.className = "thumb";
    const img = document.createElement("img"); img.alt = "";
    const ph = document.createElement("div"); ph.className = "placeholder";
    const lockIcon = document.createElement("span"); lockIcon.className = "lock-icon hidden"; lockIcon.textContent = "🔒";
    thumb.append(img, ph, lockIcon);
    thumb.addEventListener("click", () => openViewer(d.id));
    const foot = document.createElement("div"); foot.className = "card-foot";
    const dot = document.createElement("i"); dot.className = "dot";
    const name = document.createElement("span"); name.className = "card-name";
    const btn = document.createElement("button"); btn.className = "btn";
    btn.addEventListener("click", (e) => { e.stopPropagation(); toggleLock(d.id); });
    const row = document.createElement("div"); row.className = "name-row";
    row.append(dot, name);
    foot.append(row, btn);
    root.append(thumb, foot);
    return { root, img, ph, name, dot, btn, lockIcon };
  }

  function renderGrid() {
    const grid = $("grid"), seen = new Set();
    for (const d of state.devices) {
      let c = cards.get(d.id);
      if (!c) { c = makeCard(d); cards.set(d.id, c); }
      seen.add(d.id);
      c.root.classList.toggle("locked", d.locked);
      c.root.classList.toggle("offline", !d.online);
      c.lockIcon.classList.toggle("hidden", !d.locked);
      c.name.textContent = d.name; c.name.title = d.name;
      c.dot.className = "dot " + (d.online ? "on" : "off");
      c.btn.textContent = d.locked ? "🔓 Och" : "🔒 Blokla";
      c.btn.className = "btn" + (d.locked ? "" : " danger");
      c.btn.disabled = !state.lesson.active;
      const hasImg = thumbUrls.has(d.id);
      c.ph.classList.toggle("hidden", hasImg);
      c.ph.textContent = !state.lesson.active ? "Dars boshlanmagan" : (d.online ? "Kutilmoqda…" : "Offline");
      grid.appendChild(c.root);  // tartib bo'yicha joylashtirish (mavjud tugun ko'chiriladi)
    }
    for (const [id, c] of cards) {
      if (!seen.has(id)) {
        c.root.remove(); cards.delete(id);
        const u = thumbUrls.get(id); if (u) { URL.revokeObjectURL(u); thumbUrls.delete(id); }
      }
    }
  }

  function renderTimer() {
    const el = $("lesson-timer");
    if (!state.lesson.active) { el.textContent = ""; return; }
    const now = Date.now() / 1000 + state.serverOffset;
    const passed = Math.max(0, Math.floor((now - state.lesson.started_at) / 60));
    const left = Math.max(0, Math.ceil((state.lesson.ends_at - now) / 60));
    el.textContent = `⏱ ${hm(state.lesson.started_at)} dan · ${passed} daq. · avto-tugash ${left} daq.dan keyin`;
  }
  setInterval(renderTimer, 15000);

  // ------------------------------------------------------------ katta ko'rinish
  function openViewer(id) {
    viewing = id;
    if (bigUrl) { URL.revokeObjectURL(bigUrl); bigUrl = null; }
    $("viewer-img").removeAttribute("src");
    $("viewer-placeholder").classList.remove("hidden");
    const c = cards.get(id), url = thumbUrls.get(id);
    if (c && url) { $("viewer-img").src = url; $("viewer-placeholder").classList.add("hidden"); }
    $("viewer").classList.remove("hidden");
    if (state.lesson.active) send({ type: "view", device_id: id });
    renderViewer();
    if (tg && tg.BackButton) tg.BackButton.show();
  }
  function closeViewer(notify = true) {
    if (viewing === null) return;
    viewing = null;
    $("viewer").classList.add("hidden");
    $("viewer-img").removeAttribute("src");
    if (bigUrl) { URL.revokeObjectURL(bigUrl); bigUrl = null; }
    if (notify) send({ type: "view", device_id: null });
    if (tg && tg.BackButton) tg.BackButton.hide();
  }
  function renderViewer() {
    if (viewing === null) return;
    const d = deviceById(viewing);
    if (!d) return;
    $("viewer-name").textContent = d.name;
    $("viewer-dot").className = "dot " + (d.online ? "on" : "off");
    $("viewer-lock").classList.toggle("hidden", !d.locked);
    const b = $("viewer-lock-btn");
    b.textContent = d.locked ? "🔓 Ochish" : "🔒 Bloklash";
    b.className = "btn " + (d.locked ? "primary" : "danger");
    b.disabled = !state.lesson.active;
    const ph = $("viewer-placeholder");
    if (!state.lesson.active) { ph.textContent = "Dars boshlanmagan"; ph.classList.remove("hidden"); }
    else if (!d.online) { ph.textContent = "Offline"; }
    else { ph.textContent = "Kutilmoqda…"; }
  }

  // ------------------------------------------------------------ amallar
  function toggleLock(id) {
    const d = deviceById(id); if (!d) return;
    if (!state.lesson.active) { toast("Avval darsni boshlang"); return; }
    haptic(d.locked ? "light" : "heavy");
    send({ type: d.locked ? "unlock" : "lock", device_id: id });
  }

  $("btn-lesson").addEventListener("click", async () => {
    if (state.lesson.active) {
      if (await confirmBox("Darsni tugatasizmi? Kuzatuv o'chadi va hamma notebook ochiladi.")) send({ type: "lesson_stop" });
    } else {
      send({ type: "lesson_start" }); haptic("medium");
    }
  });
  $("btn-lock-all").addEventListener("click", async () => {
    if (await confirmBox("Hamma notebookni bloklaysizmi?")) { send({ type: "lock_all" }); haptic("heavy"); }
  });
  $("btn-unlock-all").addEventListener("click", () => send({ type: "unlock_all" }));
  $("viewer-close").addEventListener("click", () => closeViewer());
  $("viewer").addEventListener("click", (e) => { if (e.target.id === "viewer") closeViewer(); });
  $("viewer-lock-btn").addEventListener("click", () => viewing !== null && toggleLock(viewing));
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") { closeViewer(); closeSheets(); } });
  if (tg && tg.BackButton) tg.BackButton.onClick(() => { closeViewer(); closeSheets(); });

  // ------------------------------------------------------------ lenta
  function renderFeed() {
    const ul = $("feed-list"); ul.replaceChildren();
    for (const ev of events.slice().reverse()) {
      const li = document.createElement("li"); li.className = ev.kind;
      const t = document.createElement("time"); t.textContent = hm(ev.ts);
      li.append(t, document.createTextNode(ev.text));
      ul.appendChild(li);
    }
    if (!events.length) { const li = document.createElement("li"); li.className = "muted"; li.textContent = "Hozircha voqea yo'q"; ul.appendChild(li); }
    const cnt = $("feed-count"); cnt.textContent = unseen > 9 ? "9+" : String(unseen);
    cnt.classList.toggle("hidden", unseen === 0);
  }
  function openSheet(id) {
    closeSheets(); $(id).classList.remove("hidden");
    if (id === "feed") { unseen = 0; renderFeed(); }
    if (id === "settings") { draftPolicy = null; renderPolicy(); renderStudents(true); }
    if (id === "invite") loadInvite();
    if (tg && tg.BackButton) tg.BackButton.show();
  }
  function closeSheets() {
    $("feed").classList.add("hidden"); $("settings").classList.add("hidden"); $("invite").classList.add("hidden");
    $("share-sheet").classList.add("hidden");
    if (tg && tg.BackButton && viewing === null) tg.BackButton.hide();
  }
  $("btn-feed").addEventListener("click", () => openSheet("feed"));
  $("btn-settings").addEventListener("click", () => openSheet("settings"));
  $("btn-invite").addEventListener("click", () => openSheet("invite"));
  $("btn-invite-empty").addEventListener("click", () => openSheet("invite"));
  document.querySelectorAll("[data-close]").forEach((b) => b.addEventListener("click", closeSheets));
  document.querySelectorAll(".tab").forEach((t) => t.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((x) => x.classList.toggle("active", x === t));
    document.querySelectorAll(".tab-body").forEach((b) => b.classList.toggle("hidden", b.id !== t.dataset.tab));
  }));

  // ------------------------------------------------------------ REST
  async function api(method, path, body) {
    const r = await fetch(path, {
      method, headers: { "Content-Type": "application/json", "X-Telegram-Init-Data": initData },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    if (!r.ok) {
      let msg = "Xato " + r.status;
      try { const j = await r.json(); if (typeof j.detail === "string") msg = j.detail; } catch (_) {}
      throw new Error(msg);
    }
    return r.json();
  }

  // ------------------------------------------------------------ sozlamalar: ilovalar
  function renderPolicy() {
    if ($("settings").classList.contains("hidden")) return;
    if (!draftPolicy) draftPolicy = JSON.parse(JSON.stringify(state.policy));
    document.querySelectorAll("input[name=pmode]").forEach((r) => { r.checked = r.value === draftPolicy.mode; });
    for (const key of ["blocklist", "whitelist"]) {
      const box = $(key); box.replaceChildren();
      for (const item of draftPolicy[key]) {
        const chip = document.createElement("span"); chip.className = "chip"; chip.textContent = item;
        const x = document.createElement("button"); x.textContent = "×"; x.title = "O'chirish";
        x.addEventListener("click", () => { draftPolicy[key] = draftPolicy[key].filter((v) => v !== item); renderPolicy(); });
        chip.appendChild(x); box.appendChild(chip);
      }
      if (!draftPolicy[key].length) { const s = document.createElement("span"); s.className = "muted small"; s.textContent = "Bo'sh"; box.appendChild(s); }
    }
  }
  document.querySelectorAll("input[name=pmode]").forEach((r) => r.addEventListener("change", () => {
    if (draftPolicy) draftPolicy.mode = r.value;
  }));
  document.querySelectorAll(".add-row").forEach((f) => f.addEventListener("submit", (e) => {
    e.preventDefault();
    const input = f.querySelector("input"), key = f.dataset.list;
    const v = input.value.trim().toLowerCase();
    if (v && draftPolicy && !draftPolicy[key].includes(v)) draftPolicy[key].push(v);
    input.value = ""; renderPolicy();
  }));
  $("btn-save-policy").addEventListener("click", async () => {
    try {
      if (draftPolicy.mode === "whitelist" && !draftPolicy.whitelist.length &&
          !(await confirmBox("Whitelist bo'sh — tizim ilovalaridan boshqa hamma narsa haqida xabar keladi. Davom etasizmi?"))) return;
      await api("PUT", "/api/policy", draftPolicy);
      draftPolicy = null; $("policy-status").textContent = "Saqlandi ✓"; toast("Sozlamalar saqlandi");
    } catch (e) { toast(e.message); }
  });

  // ------------------------------------------------------------ sozlamalar: o'quvchilar
  function renderStudents(force = false) {
    const ul = $("student-list");
    if ($("settings").classList.contains("hidden")) return;
    if (!force && ul.contains(document.activeElement)) return; // tahrir paytida qayta chizmaymiz
    ul.replaceChildren();
    if (!state.devices.length) { const li = document.createElement("li"); li.className = "muted"; li.textContent = "Qurilma yo'q"; ul.appendChild(li); }
    for (const d of state.devices) {
      const li = document.createElement("li");
      const dot = document.createElement("i"); dot.className = "dot " + (d.online ? "on" : "off");
      const input = document.createElement("input"); input.value = d.name; input.maxLength = 64;
      const save = document.createElement("button"); save.className = "btn"; save.textContent = "Saqlash";
      save.addEventListener("click", async () => {
        const name = input.value.trim(); if (!name || name === d.name) return;
        try { await api("PATCH", "/api/devices/" + d.id, { name }); toast("Ism o'zgartirildi"); } catch (e) { toast(e.message); }
      });
      const del = document.createElement("button"); del.className = "btn danger"; del.textContent = "O'chirish";
      del.addEventListener("click", async () => {
        if (!(await confirmBox(`"${d.name}" qurilmasini o'chirasizmi? Agent qayta ro'yxatdan o'tishi kerak bo'ladi.`))) return;
        try { await api("DELETE", "/api/devices/" + d.id); toast("Qurilma o'chirildi"); } catch (e) { toast(e.message); }
      });
      li.append(dot, input, save, del); ul.appendChild(li);
    }
  }

  // ------------------------------------------------------------ o'quvchi qo'shish (havola + QR)
  let invite = null;
  async function loadInvite() {
    $("invite-status").textContent = "Yuklanmoqda…";
    try {
      invite = await api("GET", "/api/invite");
      $("invite-qr").src = invite.qr;
      const a = $("invite-url"); a.href = invite.url; a.textContent = invite.url;
      $("invite-text").value = invite.text;
      $("invite-status").textContent = invite.ready ? `Dastur versiyasi: ${invite.version}`
        : (!invite.configured ? "⚠️ Serverda GITHUB_TOKEN yo'q — havola hozircha fayl bermaydi."
          : "⚠️ Dastur fayli hali tayyor emas" + (invite.error ? ` (${invite.error})` : ""));
    } catch (e) { $("invite-status").textContent = e.message; }
  }
  $("invite-copy").addEventListener("click", async () => {
    const text = $("invite-text").value; if (!text) return;
    try { await navigator.clipboard.writeText(text); }
    catch (_) { $("invite-text").select(); document.execCommand("copy"); }
    toast("Nusxalandi — guruhga yuboring");
  });
  $("invite-share").addEventListener("click", () => {
    if (!invite) return;
    const link = "https://t.me/share/url?url=" + encodeURIComponent(invite.url) + "&text=" + encodeURIComponent(invite.text);
    if (tg && tg.openTelegramLink) tg.openTelegramLink(link); else window.open(link, "_blank");
  });

  // ------------------------------------------------------------ ekranni ulashish
  const screenShare = window.ScreenShare ? new window.ScreenShare({
    getSocket: () => ws,
    onStop: (reason) => { send({ type: "share_stop" }); if (reason === "ended") toast("Ulashish to'xtatildi"); renderShare(); },
    onStats: () => renderShare(),
  }) : null;
  const canShare = !isTelegram && window.ScreenShare && window.ScreenShare.supported();

  function renderShare() {
    const sh = state.share || { active: false };
    $("btn-share").disabled = !state.lesson.active || (sh.active && !sh.mine);
    $("btn-share").classList.toggle("hidden", sh.active && sh.mine);
    const bar = $("share-bar");
    bar.classList.toggle("hidden", !sh.active);
    if (!sh.active) {
      if (screenShare && screenShare.active) screenShare.stop("server");  // server to'xtatdi (bot, dars tugadi)
      return;
    }
    const kb = screenShare && screenShare.active ? ` · ${screenShare.stats.kbps} KB/s` : "";
    $("share-text").textContent = sh.mine
      ? `📺 Ekraningiz ulashilmoqda · ${sh.viewers}/${sh.online} notebook ko'rmoqda${kb}`
      : `📺 ${sh.owner} ekranini ulashmoqda`;
    $("share-thumbs").checked = !!sh.thumbs;
    $("share-thumbs").disabled = !sh.mine;
    $("share-stop").classList.toggle("hidden", !sh.mine);
  }
  function renderSharePick() {
    const ul = $("share-pick"); ul.replaceChildren();
    for (const d of state.devices) {
      const li = document.createElement("li");
      const lab = document.createElement("label"); lab.className = "radio";
      const cb = document.createElement("input"); cb.type = "checkbox"; cb.value = d.id;
      lab.append(cb, document.createTextNode(" " + d.name + (d.online ? "" : " (offline)")));
      li.appendChild(lab); ul.appendChild(li);
    }
  }
  $("btn-share").addEventListener("click", () => {
    openSheet("share-sheet");
    $("share-tg").classList.toggle("hidden", canShare);
    $("share-form").classList.toggle("hidden", !canShare);
    if (!canShare && !isTelegram) {
      $("share-tg").querySelector("p").textContent = "Bu brauzer ekran ulashishni qo'llamaydi. Kompyuterda Chrome yoki Edge'da oching.";
      $("share-open-desktop").classList.add("hidden");
    }
    renderSharePick();
  });
  document.querySelectorAll("input[name=share-to]").forEach((r) => r.addEventListener("change", () => {
    $("share-pick").classList.toggle("hidden", document.querySelector("input[name=share-to]:checked").value !== "some");
  }));
  $("share-open-desktop").addEventListener("click", () => $("btn-desktop").click());
  $("share-start").addEventListener("click", async () => {
    const to = document.querySelector("input[name=share-to]:checked").value;
    const ids = [...$("share-pick").querySelectorAll("input:checked")].map((c) => Number(c.value));
    if (to === "some" && !ids.length) { toast("O'quvchilarni tanlang"); return; }
    const preset = document.querySelector("input[name=share-preset]:checked").value;
    try {
      await screenShare.start(preset);
    } catch (e) {
      console.warn("getDisplayMedia", e && e.name, e && e.message);
      toast(e && e.name === "NotAllowedError" ? "Ulashishga ruxsat berilmadi" : "Ekranni olib bo'lmadi");
      return;
    }
    send({ type: "share_start", targets: to === "all" ? "all" : ids, thumbs: $("share-thumbs-start").checked });
    closeSheets();
  });
  $("share-stop").addEventListener("click", () => { if (screenShare) screenShare.stop("user"); else send({ type: "share_stop" }); });
  $("share-thumbs").addEventListener("change", (e) => send({ type: "share_thumbs", on: e.target.checked }));

  // ------------------------------------------------------------ brauzer sessiyasi
  function showFatal(title) {
    fatal = true;
    $("fatal-title").textContent = title;
    $("fatal").classList.remove("hidden");
    try { ws && ws.close(); } catch (_) {}
  }
  $("btn-logout").addEventListener("click", async () => {
    if (!(await confirmBox("Bu brauzerdan chiqasizmi?"))) return;
    try { await fetch("/auth/logout", { method: "POST" }); } catch (_) {}
    showFatal("Siz chiqdingiz");
  });
  $("btn-desktop").addEventListener("click", async () => {
    try {
      const r = await api("POST", "/api/browser-link");
      if (tg && tg.openLink) tg.openLink(r.url); else window.open(r.url, "_blank");
    } catch (e) { toast(e.message); }
  });

  // ------------------------------------------------------------ start
  window.addEventListener("beforeunload", () => { if (viewing !== null) send({ type: "view", device_id: null }); });
  renderFeed();
  connect();
})();
