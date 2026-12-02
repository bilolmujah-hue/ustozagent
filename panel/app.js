/* Sinf nazorat — ustoz paneli. Bitta sahifa ikki joyda: Telegram Web App (initData) va kompyuter brauzeri
 * (HttpOnly cookie sessiya). Frameworksiz. */
(() => {
  "use strict";

  const tg = window.Telegram && window.Telegram.WebApp;
  const initData = (tg && tg.initData) || "";   // brauzerda bo'sh — cookie sessiya (yoki lokal DEV bypass)
  const isTelegram = !!initData;
  if (tg && isTelegram) { tg.ready(); tg.expand(); }

  const HEADER = 10;                            // binary kadr headeri (shared/protocol.py)
  const KIND_THUMB = 1, KIND_BIG = 2;
  const ALERT_SHOW_S = 180;                     // kartada "taqiqlangan ilova" belgisi shuncha turadi

  const $ = (id) => document.getElementById(id);
  const state = { ready: false, lesson: { active: false }, devices: [], pending: [], share: { active: false },
    policy: { mode: "blocklist", blocklist: [], whitelist: [] }, serverOffset: 0, me: null };
  const cards = new Map();      // device_id -> card elementlari
  const thumbUrls = new Map();  // device_id -> objectURL
  let bigUrl = null;
  let viewing = null;           // katta ko'rinishdagi device_id
  let ws = null, retry = 0, pingTimer = null, fatal = false, resendView = false;
  let events = [], unseen = 0;
  let draftPolicy = null;
  let openSheetId = null;
  // tanlash: Ctrl/Shift + bosish, checkbox, telefonda uzoq bosish. Tanlov bo'lsa oddiy bosish ham tanlaydi.
  const selected = new Set();
  let selectMode = false, anchorId = null, suppressClick = false;

  // ------------------------------------------------------------ yordamchilar
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const icon = (name, cls = "i") => {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("class", cls); svg.setAttribute("aria-hidden", "true");
    const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
    use.setAttribute("href", "#i-" + name); svg.appendChild(use); return svg;
  };
  const setBtn = (btn, iconName, label) => { btn.replaceChildren(icon(iconName), el("span", null, label)); };
  const haptic = (t = "light") => { try { isTelegram && tg.HapticFeedback.impactOccurred(t); } catch (_) {} };
  const now = () => Date.now() / 1000 + state.serverOffset;
  const hm = (ts) => new Date(ts * 1000).toLocaleTimeString("uz-UZ", { hour: "2-digit", minute: "2-digit", timeZone: "Asia/Tashkent", hour12: false });
  const deviceById = (id) => state.devices.find((d) => d.id === id);
  const alertOf = (d) => (d.alert && now() - d.alert.ts < ALERT_SHOW_S ? d.alert : null);

  function toast(text, kind = "info") {
    const box = $("toasts");
    const t = el("div", "toast t-" + kind);
    t.setAttribute("role", kind === "error" ? "alert" : "status");
    const ic = { info: "bell", ok: "check", warn: "alert", error: "alert" }[kind] || "bell";
    t.append(icon(ic), el("span", null, text));
    box.appendChild(t);
    while (box.children.length > 3) box.firstChild.remove();
    setTimeout(() => { t.classList.add("out"); setTimeout(() => t.remove(), 220); }, 3200);
  }
  function confirmBox(text) {
    return new Promise((res) => {
      if (isTelegram && tg.showConfirm) tg.showConfirm(text, res);
      else res(window.confirm(text));
    });
  }

  // ------------------------------------------------------------ mavzu
  function applyTheme(theme, persist) {
    document.documentElement.dataset.theme = theme;
    const bg = getComputedStyle(document.documentElement).getPropertyValue("--bg").trim();
    document.querySelector('meta[name="theme-color"]').setAttribute("content", bg);
    if (persist) { try { localStorage.setItem("sn-theme", theme); } catch (_) {} }
    if (isTelegram) { try { tg.setHeaderColor(bg); tg.setBackgroundColor(bg); } catch (_) {} }
  }
  if (isTelegram) {
    applyTheme(tg.colorScheme === "light" ? "light" : "dark");
    tg.onEvent && tg.onEvent("themeChanged", () => applyTheme(tg.colorScheme === "light" ? "light" : "dark"));
  } else {
    $("btn-theme").hidden = false;
    $("btn-theme").addEventListener("click", () => applyTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark", true));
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
      pingTimer = setInterval(() => send({ type: "ping" }, true), 15000);
    };
    ws.onmessage = (e) => (typeof e.data === "string" ? onJson(JSON.parse(e.data)) : onFrame(e.data));
    ws.onclose = () => {
      clearInterval(pingTimer);
      if (screenShare && screenShare.active) screenShare.stop("disconnect");
      if (fatal) return;
      $("conn-banner").hidden = false;
      const delay = Math.min(1000 * 2 ** retry, 5000);
      retry++;
      setTimeout(connect, delay);
    };
    ws.onerror = () => { try { ws.close(); } catch (_) {} };
  }
  function send(msg, quiet = false) {
    if (ws && ws.readyState === WebSocket.OPEN) { ws.send(JSON.stringify(msg)); return true; }
    if (!quiet) toast("Ulanish yo'q", "warn");
    return false;
  }

  function onJson(msg) {
    switch (msg.type) {
      case "state":
        $("conn-banner").hidden = true;
        state.ready = true;
        state.lesson = msg.lesson; state.devices = msg.devices; state.policy = msg.policy;
        state.pending = msg.pending || [];
        state.share = msg.share || { active: false };
        state.serverOffset = msg.server_time - Date.now() / 1000;
        state.me = msg.me || null;
        $("btn-logout").hidden = !(state.me && state.me.via === "browser");
        $("btn-desktop").hidden = !isTelegram;
        if (viewing !== null && !deviceById(viewing)) closeViewer(false);
        render();
        if (resendView && viewing !== null) send({ type: "view", device_id: viewing }); // qayta ulanganda big tiklansin
        resendView = false;
        break;
      case "events": events = msg.items.slice(-50); renderFeed(); break;
      case "event": {
        events.push(msg.item); if (events.length > 50) events.shift();
        const feedVisible = openSheetId === "feed" || matchMedia("(min-width: 1280px)").matches;
        if (!feedVisible && msg.item.kind !== "lesson") unseen++;
        if (msg.item.kind === "alert" || msg.item.kind === "offline") { haptic("medium"); toast(msg.item.text, "warn"); }
        else if (msg.item.kind === "pending") toast(msg.item.text, "info");
        renderFeed();
        break;
      }
      case "frames_clear": clearThumbs(); render(); break;
      case "done": toast(msg.message, "ok"); break;
      case "error":
        if (msg.fatal) showFatal(msg.reason === "logout" ? "logout" : "denied");
        else toast(msg.message, "error");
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
      const url = URL.createObjectURL(blob);
      const old = thumbUrls.get(id);
      thumbUrls.set(id, url);
      if (c) { c.img.src = url; c.img.classList.add("has"); c.ph.hidden = true; }
      if (old) URL.revokeObjectURL(old);            // xotira oqib ketmasin
      if (viewing === id && !bigUrl) showBig(url, false);  // big kelguncha thumb ko'rinib tursin
    } else if (kind === KIND_BIG && viewing === id) {
      showBig(URL.createObjectURL(blob), true);
    }
  }
  function showBig(url, own) {
    const img = $("viewer-img");
    img.src = url;
    if (bigUrl) URL.revokeObjectURL(bigUrl);
    bigUrl = own ? url : null;
    $("viewer-ph").hidden = true;
  }
  function clearThumbs() {
    for (const [id, url] of thumbUrls) {
      URL.revokeObjectURL(url);
      const c = cards.get(id); if (c) { c.img.removeAttribute("src"); c.img.classList.remove("has"); }
    }
    thumbUrls.clear();
    if (bigUrl) { URL.revokeObjectURL(bigUrl); bigUrl = null; }
    $("viewer-img").removeAttribute("src");
  }

  // ------------------------------------------------------------ render
  function render() {
    const devs = state.devices, active = state.lesson.active;
    const online = devs.filter((d) => d.online).length;
    $("stat-online").textContent = online;
    $("stat-offline").textContent = devs.length - online;
    $("stat-locked").textContent = devs.filter((d) => d.locked).length;
    $("m-online").textContent = online; $("m-offline").textContent = devs.length - online;
    $("m-locked").textContent = devs.filter((d) => d.locked).length;
    $("lesson-pill").classList.toggle("is-live", active);
    $("lesson-label").textContent = active ? "Dars ketmoqda" : "Dars boshlanmagan";
    const lb = $("btn-lesson");
    setBtn(lb, active ? "stop" : "play", active ? "Darsni tugatish" : "Dars boshlash");
    lb.className = "btn " + (active ? "btn-danger" : "btn-primary");
    $("btn-lock-all").disabled = !active || !devs.length;
    $("btn-unlock-all").disabled = !active || !devs.length;
    $("empty").hidden = !(devs.length === 0 && state.pending.length === 0);
    $("idle").hidden = active || devs.length === 0;
    $("grid").hidden = !active;
    $("btn-select").hidden = !active || !devs.length;
    if (!active && isSelecting()) { selected.clear(); selectMode = false; }
    renderPending(); renderIdle(); renderSelection(); renderViewer(); renderTimer(); renderShare();
    if (openSheetId === "settings") { renderPolicy(); renderStudents(); }
    if (openSheetId === "share-sheet") renderSharePick(false);
  }

  function skeleton() {
    const grid = $("grid");
    $("grid").hidden = false;
    for (let i = 0; i < 8; i++) {
      const c = el("div", "card skeleton");
      c.style.animationDelay = i * 30 + "ms";
      const foot = el("div", "card-foot");
      const who = el("div", "card-who");
      const l1 = el("div", "sk-line"); l1.style.width = 50 + (i * 13) % 40 + "%";
      who.append(l1);
      foot.append(who);
      c.append(el("div", "card-media"), foot);
      grid.appendChild(c);
    }
  }

  // ------------------------------------------------------------ kutilayotganlar (ustoz tasdig'i)
  function renderPending() {
    const ul = $("pending-list");
    $("pending").hidden = state.pending.length === 0;
    $("pending-count").textContent = state.pending.length;
    ul.replaceChildren();
    for (const p of state.pending) {
      const li = el("li", "pending-item");
      const who = el("div", "who");
      who.append(el("b", null, p.name),
        el("span", "muted small", (p.platform === "mac" ? "Mac" : p.platform === "sim" ? "Simulyator" : "Windows") + " · " + hm(p.created_at) + (p.online ? " · online" : "")));
      const ok = el("button", "btn btn-primary btn-sm"); setBtn(ok, "check", "Qabul");
      ok.addEventListener("click", () => { haptic("light"); send({ type: "approve", device_id: p.id }); });
      const no = el("button", "icon-btn"); no.append(icon("x")); no.title = "Rad etish"; no.setAttribute("aria-label", `${p.name} — rad etish`);
      no.addEventListener("click", async () => {
        if (await confirmBox(`"${p.name}" so'rovini rad etasizmi?`)) send({ type: "reject", device_id: p.id });
      });
      li.append(el("i", "dot " + (p.online ? "dot-online" : "dot-offline")), who, ok, no);
      ul.appendChild(li);
    }
  }

  function renderIdle() {
    const box = $("idle-roster");
    box.replaceChildren();
    if (state.lesson.active) return;
    for (const d of state.devices) {
      const chip = el("span", "chip-dev");
      chip.append(el("i", "dot " + (d.online ? "dot-online" : "dot-offline")), document.createTextNode(d.name));
      box.appendChild(chip);
    }
  }

  // ------------------------------------------------------------ kartalar
  function makeCard(d) {
    const root = el("article", "card");
    const media = el("button", "card-media");
    media.type = "button";
    const img = el("img"); img.alt = ""; img.decoding = "async";
    const ph = el("div", "card-ph");
    const status = el("div", "card-status");
    const veil = el("div", "lock-veil"); const vs = el("span"); vs.append(icon("lock")); veil.append(vs);
    const check = el("span", "card-check"); check.setAttribute("role", "checkbox"); check.setAttribute("aria-checked", "false");
    check.append(icon("check"));
    media.append(img, ph, veil, status);
    media.addEventListener("click", (e) => {
      if (suppressClick) { suppressClick = false; return; }
      if (e.shiftKey) { e.preventDefault(); selectRange(d.id); return; }
      if (e.ctrlKey || e.metaKey || isSelecting()) { toggleSelect(d.id); return; }
      openViewer(d.id);
    });
    check.addEventListener("click", (e) => { e.stopPropagation(); if (e.shiftKey) selectRange(d.id); else toggleSelect(d.id); });
    longPress(media, () => { toggleSelect(d.id, true); haptic("medium"); });
    const foot = el("div", "card-foot");
    const who = el("div", "card-who");
    const name = el("span", "card-name"), sub = el("span", "card-sub");
    who.append(name, sub);
    const lock = el("button", "card-lock");
    lock.type = "button";
    lock.addEventListener("click", (e) => { e.stopPropagation(); toggleLock(d.id); });
    foot.append(who, lock);
    root.append(media, check, foot);
    return { root, media, img, ph, status, veil, name, sub, lock, check, key: "" };
  }

  function badge(cls, iconName, text) {
    const b = el("span", "badge " + cls);
    if (iconName) b.append(icon(iconName));
    b.append(document.createTextNode(text));
    return b;
  }

  function renderGrid() {
    const grid = $("grid");
    grid.querySelectorAll(".skeleton").forEach((n) => n.remove());
    const seen = new Set();
    const active = state.lesson.active;
    state.devices.forEach((d, i) => {
      let c = cards.get(d.id);
      if (!c) { c = makeCard(d); c.root.style.animationDelay = Math.min(i, 12) * 25 + "ms"; cards.set(d.id, c); }
      seen.add(d.id);
      const alert = alertOf(d);
      const hasImg = thumbUrls.has(d.id);
      const key = [d.name, d.online, d.locked, alert && alert.label, active, hasImg].join("|");
      if (c.key !== key) {
        c.key = key;
        c.root.classList.toggle("is-locked", d.locked);
        c.root.classList.toggle("is-offline", !d.online);
        c.root.classList.toggle("is-alert", !!alert);
        c.name.textContent = d.name; c.name.title = d.name;
        c.sub.textContent = alert ? "Taqiqlangan ilova: " + alert.label
          : d.locked ? "Bloklangan" + (d.online ? "" : " · offline") : d.online ? "Online" : "Offline";
        const st = [];
        if (d.locked) st.push(badge("badge-locked", "lock", "Bloklangan"));
        if (alert) st.push(badge("badge-alert", "alert", alert.label));
        if (!d.locked && !alert) st.push(d.online ? badge("badge-online", null, "Online") : badge("", "wifi-off", "Offline"));
        c.status.replaceChildren(...st);
        c.veil.hidden = !d.locked;
        c.media.setAttribute("aria-label", `${d.name} — katta ko'rinish`);
        c.lock.replaceChildren(icon(d.locked ? "unlock" : "lock"));
        c.lock.title = d.locked ? "Ochish" : "Bloklash";
        c.lock.setAttribute("aria-label", `${d.name} — ${d.locked ? "ochish" : "bloklash"}`);
        c.lock.disabled = !active;
        c.ph.hidden = hasImg && d.online;
        c.ph.className = "card-ph" + (d.online && !hasImg ? " is-loading" : "");
        c.ph.replaceChildren();
        if (!d.online) { c.ph.append(icon("wifi-off"), el("span", null, "Offline")); }
        if (!hasImg) { c.img.classList.remove("has"); }
      }
      const sel = selected.has(d.id);
      c.root.classList.toggle("is-selected", sel);
      c.check.setAttribute("aria-checked", String(sel));
      c.check.setAttribute("aria-label", `${d.name} — tanlash`);
      if (grid.children[i] !== c.root) grid.insertBefore(c.root, grid.children[i] || null);  // tartib
    });
    grid.classList.toggle("is-selecting", isSelecting());
    for (const id of [...selected]) if (!seen.has(id)) selected.delete(id);
    for (const [id, c] of cards) {
      if (!seen.has(id)) {
        c.root.remove(); cards.delete(id);
        const u = thumbUrls.get(id); if (u) { URL.revokeObjectURL(u); thumbUrls.delete(id); }
      }
    }
  }

  function renderTimer() {
    const t = $("lesson-timer");
    if (!state.lesson.active) { t.textContent = ""; $("lesson-pill").title = ""; return; }
    const s = Math.max(0, Math.floor(now() - state.lesson.started_at));
    const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
    t.textContent = (h ? h + ":" + String(m).padStart(2, "0") : String(m).padStart(2, "0")) + ":" + String(sec).padStart(2, "0");
    $("lesson-pill").title = `${hm(state.lesson.started_at)} da boshlandi · ${hm(state.lesson.ends_at)} da avtomatik tugaydi`;
  }
  setInterval(renderTimer, 1000);
  setInterval(() => { if (state.lesson.active) renderGrid(); }, 15000);  // alert belgilari eskirsin

  // ------------------------------------------------------------ katta ko'rinish
  function openViewer(id) {
    const d = deviceById(id); if (!d) return;
    const first = viewing === null;
    viewing = id;
    if (bigUrl) { URL.revokeObjectURL(bigUrl); bigUrl = null; }
    $("viewer-img").removeAttribute("src");
    $("viewer-ph").hidden = false;
    const url = thumbUrls.get(id);
    if (url) showBig(url, false);
    $("viewer").hidden = false;
    if (first) { document.body.style.overflow = "hidden"; $("viewer-close").focus(); }
    if (state.lesson.active) send({ type: "view", device_id: id });
    renderViewer();
    if (isTelegram && tg.BackButton) tg.BackButton.show();
  }
  function closeViewer(notify = true) {
    if (viewing === null) return;
    const id = viewing;
    viewing = null;
    $("viewer").hidden = true;
    document.body.style.overflow = "";
    $("viewer-img").removeAttribute("src");
    if (bigUrl) { URL.revokeObjectURL(bigUrl); bigUrl = null; }
    if (notify) send({ type: "view", device_id: null }, true);
    if (isTelegram && tg.BackButton && !openSheetId) tg.BackButton.hide();
    const c = cards.get(id); if (c) c.media.focus({ preventScroll: true });
  }
  function stepViewer(dir) {
    if (viewing === null || !state.devices.length) return;
    const i = state.devices.findIndex((d) => d.id === viewing);
    const next = state.devices[(i + dir + state.devices.length) % state.devices.length];
    if (next && next.id !== viewing) openViewer(next.id);
  }
  function renderViewer() {
    if (viewing === null) return;
    const d = deviceById(viewing);
    if (!d) return;
    const i = state.devices.indexOf(d);
    $("viewer-name").textContent = d.name;
    $("viewer-dot").className = "dot " + (d.online ? "dot-online" : "dot-offline");
    $("viewer-pos").textContent = `${i + 1} / ${state.devices.length}`;
    const alert = alertOf(d);
    const b = $("viewer-badge");
    b.className = "badge " + (d.locked ? "badge-locked" : alert ? "badge-alert" : d.online ? "badge-online" : "");
    b.textContent = d.locked ? "Bloklangan" : alert ? alert.label : d.online ? "Online" : "Offline";
    const lb = $("viewer-lock-btn");
    setBtn(lb, d.locked ? "unlock" : "lock", d.locked ? "Ochish" : "Bloklash");
    lb.className = "btn " + (d.locked ? "btn-primary" : "btn-danger");
    lb.disabled = !state.lesson.active;
    $("viewer-prev").disabled = $("viewer-next").disabled = state.devices.length < 2;
    $("viewer-ph-text").textContent = !state.lesson.active ? "Dars boshlanmagan" : !d.online ? "Offline" : "Ekran kutilmoqda…";
    $("viewer-ph").querySelector(".spinner").hidden = !state.lesson.active || !d.online;
  }

  // ------------------------------------------------------------ amallar
  function toggleLock(id) {
    const d = deviceById(id); if (!d) return;
    if (!state.lesson.active) { toast("Avval darsni boshlang", "warn"); return; }
    haptic(d.locked ? "light" : "heavy");
    send({ type: d.locked ? "unlock" : "lock", device_ids: [id] });  // faqat shu bitta o'quvchi
  }
  async function lessonToggle() {
    if (state.lesson.active) {
      if (await confirmBox("Darsni tugatasizmi? Kuzatuv o'chadi va hamma notebook ochiladi.")) send({ type: "lesson_stop" });
    } else {
      send({ type: "lesson_start" }); haptic("medium");
    }
  }
  $("btn-lesson").addEventListener("click", lessonToggle);
  $("btn-lesson-empty").addEventListener("click", lessonToggle);
  $("btn-lock-all").addEventListener("click", async () => {
    const n = state.devices.length;
    if (await confirmBox(`${n} ta notebook bloklansinmi?`)) { send({ type: "lock_all", confirm: true }); haptic("heavy"); }
  });
  $("btn-unlock-all").addEventListener("click", async () => {
    const n = state.devices.length;
    if (await confirmBox(`${n} ta notebook ochilsinmi?`)) send({ type: "unlock_all", confirm: true });
  });
  $("viewer-close").addEventListener("click", () => closeViewer());
  $("viewer-prev").addEventListener("click", () => stepViewer(-1));
  $("viewer-next").addEventListener("click", () => stepViewer(1));
  $("viewer").addEventListener("click", (e) => { if (e.target.id === "viewer") closeViewer(); });
  $("viewer-lock-btn").addEventListener("click", () => viewing !== null && toggleLock(viewing));
  document.addEventListener("keydown", (e) => {
    const typing = /^(INPUT|TEXTAREA|SELECT)$/.test((e.target && e.target.tagName) || "");
    if (e.key === "Escape") {
      if (viewing !== null) closeViewer();
      else if (openSheetId) closeSheets();
      else if (isSelecting()) clearSelection();
    }
    else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "a" && !typing && viewing === null && !openSheetId && state.lesson.active) {
      e.preventDefault(); selectAll();
    }
    else if (viewing !== null && e.key === "ArrowLeft") { e.preventDefault(); stepViewer(-1); }
    else if (viewing !== null && e.key === "ArrowRight") { e.preventDefault(); stepViewer(1); }
  });
  if (isTelegram && tg.BackButton) tg.BackButton.onClick(() => { if (viewing !== null) closeViewer(); else closeSheets(); });

  // ------------------------------------------------------------ tanlash
  const isSelecting = () => selectMode || selected.size > 0;
  const visibleOrder = () => state.devices.map((d) => d.id);
  function toggleSelect(id, force) {
    const on = force === undefined ? !selected.has(id) : force;
    if (on) selected.add(id); else selected.delete(id);
    anchorId = id;
    renderSelection();
  }
  function selectRange(id) {
    const order = visibleOrder();
    const a = order.indexOf(anchorId), b = order.indexOf(id);
    if (a < 0 || b < 0) { toggleSelect(id, true); return; }
    for (let i = Math.min(a, b); i <= Math.max(a, b); i++) selected.add(order[i]);
    renderSelection();
  }
  function selectAll() { for (const id of visibleOrder()) selected.add(id); selectMode = true; renderSelection(); }
  function clearSelection() { selected.clear(); selectMode = false; anchorId = null; renderSelection(); }
  function selectedDevices() { return state.devices.filter((d) => selected.has(d.id)); }
  function renderSelection() {
    renderGrid();
    const n = selected.size, bar = $("selbar");
    const show = isSelecting() && state.lesson.active;
    if (bar.hidden === show) bar.hidden = !show;
    document.body.classList.toggle("has-selbar", show);
    $("sel-count").textContent = n;
    const devs = selectedDevices();
    $("sel-lock").disabled = !devs.some((d) => !d.locked);
    $("sel-unlock").disabled = !devs.some((d) => d.locked);
    $("sel-share").disabled = !n || (state.share.active && !state.share.mine);
    const all = n > 0 && n === state.devices.length;
    setBtn($("sel-all"), all ? "x" : "check-all", all ? "Tanlovni bekor qilish" : "Hammasini tanlash");
    $("btn-select").setAttribute("aria-pressed", String(isSelecting()));
  }
  function longPress(node, fn) {
    let timer = null, x = 0, y = 0;
    const cancel = () => { clearTimeout(timer); timer = null; };
    node.addEventListener("pointerdown", (e) => {
      if (e.pointerType === "mouse") return;  // sichqonchada Ctrl/Shift bor
      x = e.clientX; y = e.clientY; cancel();
      timer = setTimeout(() => { timer = null; suppressClick = true; fn(); }, 450);
    });
    node.addEventListener("pointermove", (e) => { if (timer && Math.hypot(e.clientX - x, e.clientY - y) > 10) cancel(); });
    ["pointerup", "pointercancel", "pointerleave"].forEach((t) => node.addEventListener(t, cancel));
    node.addEventListener("contextmenu", (e) => { if (suppressClick) e.preventDefault(); });
  }
  function lockSelected(locked) {
    const ids = selectedDevices().filter((d) => d.locked !== locked).map((d) => d.id);
    if (!ids.length) return;
    haptic(locked ? "heavy" : "light");
    send({ type: locked ? "lock" : "unlock", device_ids: ids });
  }
  $("sel-lock").addEventListener("click", () => lockSelected(true));
  $("sel-unlock").addEventListener("click", () => lockSelected(false));
  $("sel-clear").addEventListener("click", clearSelection);
  $("sel-all").addEventListener("click", () => (selected.size === state.devices.length ? clearSelection() : selectAll()));
  $("btn-select").addEventListener("click", () => { if (isSelecting()) clearSelection(); else { selectMode = true; renderSelection(); } });
  $("sel-share").addEventListener("click", () => openShareSheet([...selected]));

  // ------------------------------------------------------------ lenta
  const FEED_ICON = { alert: "alert", offline: "wifi-off", online: "wifi", lesson: "clock", pending: "inbox",
    enroll: "check", revoke: "trash", share: "cast" };
  function renderFeed() {
    const ul = $("feed-list"); ul.replaceChildren();
    for (const ev of events.slice().reverse()) {
      const li = el("li", "feed-item k-" + ev.kind);
      const ic = el("span", "feed-ic"); ic.append(icon(FEED_ICON[ev.kind] || "bell"));
      const body = el("div");
      body.append(el("div", "feed-text", ev.text), el("time", "feed-time", hm(ev.ts)));
      li.append(ic, body);
      ul.appendChild(li);
    }
    if (!events.length) ul.appendChild(el("li", "feed-empty", "Hozircha voqea yo'q"));
    const cnt = $("feed-count"); cnt.textContent = unseen > 9 ? "9+" : String(unseen);
    cnt.hidden = unseen === 0;
  }

  // ------------------------------------------------------------ varaqlar (sheet)
  function openSheet(id) {
    closeSheets(true);
    openSheetId = id;
    const node = $(id);
    if (id === "feed") { node.classList.add("as-sheet"); unseen = 0; renderFeed(); }
    node.hidden = false;
    $("backdrop").hidden = false;
    if (id === "settings") { draftPolicy = null; renderPolicy(); renderStudents(true); }
    if (id === "invite") loadInvite();
    const focusable = node.querySelector(".panel-head .icon-btn");
    if (focusable) focusable.focus({ preventScroll: true });
    if (isTelegram && tg.BackButton) tg.BackButton.show();
  }
  function closeSheets(silent) {
    for (const id of ["invite", "settings", "share-sheet"]) $(id).hidden = true;
    $("feed").classList.remove("as-sheet");
    $("backdrop").hidden = true;
    openSheetId = null;
    if (!silent && isTelegram && tg.BackButton && viewing === null) tg.BackButton.hide();
  }
  $("backdrop").addEventListener("click", () => closeSheets());
  $("btn-feed").addEventListener("click", () => openSheet("feed"));
  $("btn-settings").addEventListener("click", () => openSheet("settings"));
  $("btn-invite").addEventListener("click", () => openSheet("invite"));
  $("btn-invite-empty").addEventListener("click", () => openSheet("invite"));
  document.querySelectorAll("[data-close]").forEach((b) => b.addEventListener("click", () => closeSheets()));
  document.querySelectorAll(".tab").forEach((t) => t.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((x) => x.setAttribute("aria-selected", String(x === t)));
    document.querySelectorAll("[role=tabpanel]").forEach((b) => { b.hidden = b.id !== t.dataset.tab; });
  }));

  // ------------------------------------------------------------ REST
  async function api(method, path, body) {
    const r = await fetch(path, {
      method, credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-Telegram-Init-Data": initData },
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
    if (!draftPolicy) draftPolicy = JSON.parse(JSON.stringify(state.policy));
    document.querySelectorAll("input[name=pmode]").forEach((r) => { r.checked = r.value === draftPolicy.mode; });
    for (const key of ["blocklist", "whitelist"]) {
      const box = $(key); box.replaceChildren();
      for (const item of draftPolicy[key]) {
        const chip = el("span", "chip", item);
        const x = el("button"); x.type = "button"; x.append(icon("x")); x.setAttribute("aria-label", `«${item}» ni o'chirish`);
        x.addEventListener("click", () => { draftPolicy[key] = draftPolicy[key].filter((v) => v !== item); renderPolicy(); });
        chip.appendChild(x); box.appendChild(chip);
      }
      if (!draftPolicy[key].length) box.appendChild(el("span", "muted small", "Ro'yxat bo'sh"));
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
    input.value = ""; renderPolicy(); input.focus();
  }));
  $("btn-save-policy").addEventListener("click", async () => {
    try {
      if (draftPolicy.mode === "whitelist" && !draftPolicy.whitelist.length &&
          !(await confirmBox("Whitelist bo'sh — tizim ilovalaridan boshqa hamma narsa haqida xabar keladi. Davom etasizmi?"))) return;
      await api("PUT", "/api/policy", draftPolicy);
      draftPolicy = null; toast("Sozlamalar saqlandi", "ok");
    } catch (e) { toast(e.message, "error"); }
  });

  // ------------------------------------------------------------ sozlamalar: o'quvchilar
  function renderStudents(force = false) {
    const ul = $("student-list");
    if (!force && ul.contains(document.activeElement)) return; // tahrir paytida qayta chizmaymiz
    ul.replaceChildren();
    if (!state.devices.length) ul.appendChild(el("li", "muted", "Qurilma yo'q"));
    for (const d of state.devices) {
      const li = el("li");
      const input = el("input", "input"); input.value = d.name; input.maxLength = 64; input.setAttribute("aria-label", "Ism");
      const save = el("button", "icon-btn"); save.append(icon("check")); save.title = "Saqlash"; save.setAttribute("aria-label", `${d.name} — ismni saqlash`);
      save.addEventListener("click", async () => {
        const name = input.value.trim(); if (!name || name === d.name) return;
        try { await api("PATCH", "/api/devices/" + d.id, { name }); toast("Ism o'zgartirildi", "ok"); } catch (e) { toast(e.message, "error"); }
      });
      input.addEventListener("keydown", (e) => { if (e.key === "Enter") save.click(); });
      const del = el("button", "icon-btn"); del.append(icon("trash")); del.title = "O'chirish"; del.setAttribute("aria-label", `${d.name} — qurilmani o'chirish`);
      del.addEventListener("click", async () => {
        if (!(await confirmBox(`"${d.name}" qurilmasini o'chirasizmi? Agent qayta ro'yxatdan o'tishi kerak bo'ladi.`))) return;
        try { await api("DELETE", "/api/devices/" + d.id); toast("Qurilma o'chirildi", "ok"); } catch (e) { toast(e.message, "error"); }
      });
      li.append(el("i", "dot " + (d.online ? "dot-online" : "dot-offline")), input, save, del);
      ul.appendChild(li);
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
        : (!invite.configured ? "Serverda GITHUB_TOKEN yo'q — havola hozircha fayl bermaydi."
          : "Dastur fayli hali tayyor emas" + (invite.error ? ` (${invite.error})` : ""));
    } catch (e) { $("invite-status").textContent = e.message; }
  }
  $("invite-copy").addEventListener("click", async () => {
    const text = $("invite-text").value; if (!text) return;
    try { await navigator.clipboard.writeText(text); }
    catch (_) { $("invite-text").select(); document.execCommand("copy"); }
    toast("Nusxalandi — guruhga yuboring", "ok");
  });
  $("invite-share").addEventListener("click", () => {
    if (!invite) return;
    const link = "https://t.me/share/url?url=" + encodeURIComponent(invite.url) + "&text=" + encodeURIComponent(invite.text);
    if (isTelegram && tg.openTelegramLink) tg.openTelegramLink(link); else window.open(link, "_blank", "noopener");
  });

  // ------------------------------------------------------------ ekranni ulashish
  const screenShare = window.ScreenShare ? new window.ScreenShare({
    getSocket: () => ws,
    onStop: (reason) => { send({ type: "share_stop" }, true); if (reason === "ended") toast("Ulashish to'xtatildi", "info"); renderShare(); },
    onStats: () => renderShare(),
  }) : null;
  const canShare = !isTelegram && !!window.ScreenShare && window.ScreenShare.supported();

  function renderShare() {
    const sh = state.share || { active: false };
    const btn = $("btn-share");
    btn.hidden = sh.active && sh.mine;
    btn.disabled = !state.lesson.active || (sh.active && !sh.mine);
    btn.title = !state.lesson.active ? "Avval darsni boshlang" : "";
    $("share-bar").hidden = !sh.active;
    if (!sh.active) {
      if (screenShare && screenShare.active) screenShare.stop("server");  // server to'xtatdi (bot, dars tugadi)
      return;
    }
    if (sh.mine) {
      const live = screenShare && screenShare.active ? screenShare.stats : null;
      const who = sh.targets === "all" ? "hammaga" : `${sh.targets.length} ta o'quvchiga`;
      $("share-title").textContent = "Ekraningiz ulashilmoqda — " + who;
      $("share-meta").textContent = `${sh.viewers}/${sh.online} notebook ko'rmoqda` +
        (live && live.frames ? ` · ~${live.kbps} KB/s × ${Math.max(1, sh.viewers)} = ${(live.kbps * Math.max(1, sh.viewers) / 1024).toFixed(1)} MB/s` : "");
    } else {
      $("share-title").textContent = `${sh.owner} ekranini ulashmoqda`;
      $("share-meta").textContent = `${sh.viewers}/${sh.online} notebook ko'rmoqda`;
    }
    $("share-thumbs").checked = !!sh.thumbs;
    $("share-thumbs-wrap").hidden = !sh.mine;
    $("share-stop").hidden = !sh.mine;
  }
  function renderSharePick(reset, preset) {
    const ul = $("share-pick");
    const checked = preset ? new Set(preset) : reset ? new Set() : new Set([...ul.querySelectorAll("input:checked")].map((c) => Number(c.value)));
    ul.replaceChildren();
    for (const d of state.devices) {
      const li = el("li");
      const lab = el("label");
      const cb = el("input"); cb.type = "checkbox"; cb.value = d.id; cb.checked = checked.has(d.id);
      lab.append(cb, el("i", "dot " + (d.online ? "dot-online" : "dot-offline")), el("span", "grow", d.name));
      if (!d.online) lab.append(el("span", "muted small", "offline"));
      li.appendChild(lab); ul.appendChild(li);
    }
  }
  $("btn-share").addEventListener("click", () => openShareSheet(null));
  function openShareSheet(ids) {
    openSheet("share-sheet");
    const some = !!(ids && ids.length);
    document.querySelector(`input[name=share-to][value=${some ? "some" : "all"}]`).checked = true;
    $("share-pick").hidden = !some;
    $("share-tg").hidden = canShare;
    $("share-form").hidden = !canShare;
    if (!canShare && !isTelegram) {
      $("share-tg-text").textContent = "Bu brauzer ekran ulashishni qo'llamaydi. Panelni kompyuterda Chrome yoki Edge'da oching.";
      $("share-open-desktop").hidden = true;
    }
    renderSharePick(true, some ? ids : null);
  }
  document.querySelectorAll("input[name=share-to]").forEach((r) => r.addEventListener("change", () => {
    $("share-pick").hidden = document.querySelector("input[name=share-to]:checked").value !== "some";
  }));
  $("share-open-desktop").addEventListener("click", () => openDesktop());
  $("share-start").addEventListener("click", async () => {
    const to = document.querySelector("input[name=share-to]:checked").value;
    const ids = [...$("share-pick").querySelectorAll("input:checked")].map((c) => Number(c.value));
    if (to === "some" && !ids.length) { toast("O'quvchilarni tanlang", "warn"); return; }
    const preset = document.querySelector("input[name=share-preset]:checked").value;
    try {
      await screenShare.start(preset);
    } catch (e) {
      console.warn("getDisplayMedia", e && e.name, e && e.message);
      toast(e && e.name === "NotAllowedError" ? "Ulashishga ruxsat berilmadi" : "Ekranni olib bo'lmadi", "error");
      return;
    }
    send({ type: "share_start", targets: to === "all" ? "all" : ids, thumbs: $("share-thumbs-start").checked });
    closeSheets();
  });
  $("share-stop").addEventListener("click", () => { if (screenShare && screenShare.active) screenShare.stop("user"); else send({ type: "share_stop" }); });
  $("share-thumbs").addEventListener("change", (e) => send({ type: "share_thumbs", on: e.target.checked }));

  // ------------------------------------------------------------ brauzer sessiyasi
  function showFatal(kind) {
    fatal = true;
    if (kind === "logout") {
      $("fatal-title").textContent = "Siz chiqdingiz";
      $("fatal-text").textContent = "Qayta kirish uchun Telegram botda /panel yuboring va «Kompyuterda ochish» ni bosing.";
    }
    $("fatal").hidden = false;
    try { ws && ws.close(); } catch (_) {}
  }
  $("btn-logout").addEventListener("click", async () => {
    if (!(await confirmBox("Bu brauzerdan chiqasizmi?"))) return;
    try { await fetch("/auth/logout", { method: "POST", credentials: "same-origin" }); } catch (_) {}
    showFatal("logout");
  });
  async function openDesktop() {
    try {
      const r = await api("POST", "/api/browser-link");
      if (isTelegram && tg.openLink) tg.openLink(r.url); else window.open(r.url, "_blank", "noopener");
    } catch (e) { toast(e.message, "error"); }
  }
  $("btn-desktop").addEventListener("click", openDesktop);

  // ------------------------------------------------------------ start
  function measureTopbar() {
    document.documentElement.style.setProperty("--topbar-h", document.querySelector(".topbar").offsetHeight + "px");
  }
  new ResizeObserver(measureTopbar).observe(document.querySelector(".topbar"));
  window.addEventListener("beforeunload", () => { if (viewing !== null) send({ type: "view", device_id: null }, true); });
  skeleton();
  renderFeed();
  connect();
})();
