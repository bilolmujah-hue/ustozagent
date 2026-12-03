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
  const state = { ready: false, lesson: { active: false }, devices: [], pending: [], groups: [], share: { active: false },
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
      case "activity": {  // faol oyna / ochiq oynalar (faqat dars vaqtida)
        const d = deviceById(msg.device_id);
        if (d) {
          d.activity = { app: msg.app, title: msg.title, windows: msg.windows };
          render();
        }
        break;
      }
      case "state":
        $("conn-banner").hidden = true;
        state.ready = true;
        state.lesson = msg.lesson; state.devices = msg.devices; state.policy = msg.policy;
        state.pending = msg.pending || [];
        state.groups = msg.groups || [];
        state.share = msg.share || { active: false };
        state.serverOffset = msg.server_time - Date.now() / 1000;
        state.me = msg.me || null;
        $("btn-logout").hidden = !(state.me && state.me.via === "browser");
        $("btn-admin").hidden = !isAdmin();
        $("btn-desktop").hidden = !isTelegram;
        if (viewing !== null && !(deviceById(viewing) || {}).in_lesson && msg.lesson.active) closeViewer(false);
    else if (viewing !== null && !deviceById(viewing)) closeViewer(false);
        render();
        if (resendView && viewing !== null) send({ type: "view", device_id: viewing }); // qayta ulanganda big tiklansin
        resendView = false;
        break;
      case "events": events = msg.items.slice(-100); renderFeed(); break;
      case "event": {
        events.push(msg.item); if (events.length > 100) events.shift();
        const feedVisible = openSheetId === "feed" || matchMedia("(min-width: 1280px)").matches;
        if (!feedVisible && msg.item.kind !== "lesson") unseen++;
        if (msg.item.kind === "alert" || msg.item.kind === "offline") { haptic("medium"); toast(splitText(msg.item).core, "warn"); }
        else if (msg.item.kind === "pending") toast(stripEmoji(msg.item.text), "info");
        renderFeed();
        break;
      }
      case "frames_clear": clearThumbs(msg.device_ids); render(); break;
      case "done": toast(msg.message, "ok"); break;
      case "error":
        if (msg.fatal) showFatal(msg.reason === "logout" ? "logout" : "denied");
        else toast(msg.message, "error");
        if (screenShare && screenShare.active && !(state.share.active && state.share.mine)) screenShare.stop("rejected");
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
  function clearThumbs(ids) {
    for (const [id, url] of [...thumbUrls]) {
      if (ids && !ids.includes(id)) continue;
      URL.revokeObjectURL(url);
      thumbUrls.delete(id);
      const c = cards.get(id); if (c) { c.img.removeAttribute("src"); c.img.classList.remove("has"); c.key = ""; }
    }
    if (ids && viewing !== null && !ids.includes(viewing)) return;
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
    $("lesson-label").textContent = active ? "Dars" + (state.lesson.title ? " · " + state.lesson.title : "") : "Dars boshlanmagan";
    $("lesson-count").textContent = active ? `${state.lesson.members} o'quvchi` : "";
    const lb = $("btn-lesson");
    setBtn(lb, active ? "stop" : "play", active ? "Darsni tugatish" : "Dars boshlash");
    lb.className = "btn " + (active ? "btn-danger" : "btn-primary");
    const members = devs.filter((d) => d.in_lesson);
    $("btn-lock-all").disabled = !active || !members.length;
    $("btn-unlock-all").disabled = !active || !members.some((d) => d.locked);
    $("empty").hidden = !(devs.length === 0 && state.pending.length === 0);
    $("idle").hidden = active || devs.length === 0;
    $("grid").hidden = !active;
    $("sec-in-head").hidden = !active || members.length === devs.length;
    $("sec-in-count").textContent = members.length;
    $("sec-out").hidden = !active || members.length === devs.length;
    $("sec-out-count").textContent = devs.length - members.length;
    $("btn-select").hidden = !active || !devs.length;
    if (!active && isSelecting()) { selected.clear(); selectMode = false; }
    renderPending(); renderIdle(); renderSelection(); renderViewer(); renderTimer(); renderShare(); renderFeed();
    if (openSheetId === "settings") { renderPolicy(); renderStudents(); renderGroups(); }
    if (openSheetId === "admin") scheduleAdminReload();
    if (openSheetId === "lesson-sheet") renderLessonSheet(false);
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
      const cur = deviceById(d.id);
      if (cur && cur.in_lesson) openViewer(d.id);
      else openCardMenu(d.id, c_more(d.id));
    });
    check.addEventListener("click", (e) => { e.stopPropagation(); if (e.shiftKey) selectRange(d.id); else toggleSelect(d.id); });
    longPress(media, () => { toggleSelect(d.id, true); haptic("medium"); });
    const foot = el("div", "card-foot");
    const who = el("div", "card-who");
    const name = el("span", "card-name"), sub = el("span", "card-sub");
    who.append(name, sub);
    const lock = el("button", "card-lock");
    lock.type = "button";
    lock.addEventListener("click", (e) => {
      e.stopPropagation();
      const cur = deviceById(d.id);
      if (cur && !cur.in_lesson) send({ type: "lesson_add", device_ids: [d.id] }); else toggleLock(d.id);
    });
    const more = el("button", "card-more"); more.type = "button"; more.append(icon("more"));
    more.setAttribute("aria-haspopup", "menu");
    more.addEventListener("click", (e) => { e.stopPropagation(); openCardMenu(d.id, more); });
    foot.append(who, more, lock);
    root.append(media, check, foot);
    return { root, media, img, ph, status, veil, name, sub, lock, more, check, key: "" };
  }

  function badge(cls, iconName, text) {
    const b = el("span", "badge " + cls);
    if (iconName) b.append(icon(iconName));
    b.append(document.createTextNode(text));
    return b;
  }

  function renderGrid() {
    const grid = $("grid"), out = $("grid-out");
    grid.querySelectorAll(".skeleton").forEach((n) => n.remove());
    const seen = new Set();
    const active = state.lesson.active;
    const pos = { grid: 0, out: 0 };
    state.devices.forEach((d, i) => {
      let c = cards.get(d.id);
      if (!c) { c = makeCard(d); c.root.style.animationDelay = Math.min(i, 12) * 25 + "ms"; cards.set(d.id, c); }
      seen.add(d.id);
      const inLesson = !active || d.in_lesson;
      if (!inLesson && thumbUrls.has(d.id)) { URL.revokeObjectURL(thumbUrls.get(d.id)); thumbUrls.delete(d.id); c.img.removeAttribute("src"); }
      const alert = inLesson ? alertOf(d) : null;
      const hasImg = thumbUrls.has(d.id);
      const group = d.group_id != null ? (state.groups.find((g) => g.id === d.group_id) || {}).name : "";
      const app = inLesson && active && d.online ? appLabel(d.activity) : "";
      const key = [d.name, d.online, d.locked, alert && alert.label, active, hasImg, inLesson, group, app].join("|");
      if (c.key !== key) {
        c.key = key;
        c.root.classList.toggle("is-locked", d.locked);
        c.root.classList.toggle("is-offline", !d.online);
        c.root.classList.toggle("is-alert", !!alert);
        c.root.classList.toggle("is-out", !inLesson);
        c.name.textContent = d.name; c.name.title = d.name;
        const base = alert ? "Taqiqlangan ilova: " + alert.label
          : !inLesson ? "Darsda emas" + (d.online ? "" : " · offline")
          : d.locked ? "Bloklangan" + (d.online ? "" : " · offline") : app ? app : d.online ? "Online" : "Offline";
        c.sub.textContent = group && !alert && !app ? `${group} · ${base}` : base;  // faol oyna bo'lsa — faqat u
        c.sub.title = app && d.activity ? (d.activity.title || "") : "";
        const st = [];
        if (d.locked) st.push(badge("badge-locked", "lock", "Bloklangan"));
        if (alert) st.push(badge("badge-alert", "alert", alert.label));
        if (!d.locked && !alert && inLesson) st.push(d.online ? badge("badge-online", null, "Online") : badge("", "wifi-off", "Offline"));
        c.status.replaceChildren(...st);
        c.veil.hidden = !d.locked;
        c.media.setAttribute("aria-label", inLesson ? `${d.name} — katta ko'rinish` : `${d.name} — darsda emas`);
        c.lock.replaceChildren(icon(!inLesson ? "plus" : d.locked ? "unlock" : "lock"));
        c.lock.title = !inLesson ? "Darsga qo'shish" : d.locked ? "Ochish" : "Bloklash";
        c.lock.setAttribute("aria-label", `${d.name} — ${c.lock.title.toLowerCase()}`);
        c.lock.classList.toggle("is-add", !inLesson);
        c.lock.disabled = !active;
        c.more.setAttribute("aria-label", `${d.name} — amallar`);
        c.more.title = "Amallar";
        c.ph.hidden = hasImg && d.online;
        c.ph.className = "card-ph" + (d.online && !hasImg && inLesson ? " is-loading" : "");
        c.ph.replaceChildren();
        if (!inLesson) c.ph.append(icon("user-plus"), el("span", null, "Darsda emas"));
        else if (!d.online) c.ph.append(icon("wifi-off"), el("span", null, "Offline"));
        if (!hasImg) { c.img.classList.remove("has"); }
      }
      const sel = selected.has(d.id);
      c.root.classList.toggle("is-selected", sel);
      c.check.setAttribute("aria-checked", String(sel));
      c.check.setAttribute("aria-label", `${d.name} — tanlash`);
      const box = inLesson ? grid : out, k = inLesson ? "grid" : "out";
      if (box.children[pos[k]] !== c.root) box.insertBefore(c.root, box.children[pos[k]] || null);  // tartib
      pos[k]++;
    });
    grid.classList.toggle("is-selecting", isSelecting());
    out.classList.toggle("is-selecting", isSelecting());
    for (const id of [...selected]) if (!seen.has(id)) selected.delete(id);
    for (const [id, c] of cards) {
      if (!seen.has(id)) {
        c.root.remove(); cards.delete(id);
        const u = thumbUrls.get(id); if (u) { URL.revokeObjectURL(u); thumbUrls.delete(id); }
      }
    }
  }
  const c_more = (id) => { const c = cards.get(id); return c ? c.more : null; };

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
  const viewable = () => state.devices.filter((d) => d.in_lesson);
  function stepViewer(dir) {
    const list = viewable();
    if (viewing === null || !list.length) return;
    const i = list.findIndex((d) => d.id === viewing);
    const next = list[(i + dir + list.length) % list.length];
    if (next && next.id !== viewing) openViewer(next.id);
  }
  // "chrome.exe" + "YouTube — Google Chrome" → "Chrome · YouTube"; full=true — to'liq sarlavha
  function appLabel(a, full = false) {
    if (!a || (!a.app && !a.title)) return "";
    const app = (a.app || "").replace(/\.exe$/i, "");
    const nice = app ? app.charAt(0).toUpperCase() + app.slice(1) : "";
    let title = (a.title || "").trim();
    if (!full) title = title.replace(/\s+[-—–]\s+[^-—–]*$/, "");  // " — Google Chrome" kabi oxirini olib tashlaymiz
    if (!title || title.toLowerCase() === app.toLowerCase()) return nice;
    return nice ? `${nice} · ${title}` : title;
  }
  function renderViewer() {
    if (viewing === null) return;
    const d = deviceById(viewing);
    if (!d) return;
    const list = viewable();
    const i = list.indexOf(d);
    $("viewer-name").textContent = d.name;
    const act = state.lesson.active && d.in_lesson && d.online ? d.activity : null;
    $("viewer-app").textContent = act ? appLabel(act, true) : "";
    const wins = act && act.windows && act.windows.length ? act.windows : null;
    $("viewer-windows").hidden = !wins;
    $("viewer-windows").textContent = wins ? "Ochiq oynalar: " + wins.join(" · ") : "";
    $("viewer-windows").title = wins ? wins.join("\n") : "";
    $("viewer-dot").className = "dot " + (d.online ? "dot-online" : "dot-offline");
    $("viewer-pos").textContent = `${i + 1} / ${list.length}`;
    const alert = alertOf(d);
    const b = $("viewer-badge");
    b.className = "badge " + (d.locked ? "badge-locked" : alert ? "badge-alert" : d.online ? "badge-online" : "");
    b.textContent = d.locked ? "Bloklangan" : alert ? alert.label : d.online ? "Online" : "Offline";
    const lb = $("viewer-lock-btn");
    setBtn(lb, d.locked ? "unlock" : "lock", d.locked ? "Ochish" : "Bloklash");
    lb.className = "btn " + (d.locked ? "btn-primary" : "btn-danger");
    lb.disabled = !state.lesson.active;
    $("viewer-prev").disabled = $("viewer-next").disabled = list.length < 2;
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
      openSheet("lesson-sheet");
    }
  }
  $("btn-lesson").addEventListener("click", lessonToggle);
  $("btn-lesson-empty").addEventListener("click", lessonToggle);
  $("btn-lock-all").addEventListener("click", async () => {
    const n = state.devices.filter((d) => d.in_lesson).length;
    if (await confirmBox(`${n} ta notebook bloklansinmi?`)) { send({ type: "lock_all", confirm: true }); haptic("heavy"); }
  });
  $("btn-unlock-all").addEventListener("click", async () => {
    const n = state.devices.filter((d) => d.in_lesson && d.locked).length;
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
      if (menuEl) closeMenu();
      else if (viewing !== null) closeViewer();
      else if (openSheetId) closeSheets();
      else if (isSelecting()) clearSelection();
      else if (screenShare && screenShare.active) stopShare();  // Esc — ulashishni to'xtatish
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
  const visibleOrder = () => [...$("grid").children, ...$("grid-out").children]
    .map((n) => [...cards].find(([, c]) => c.root === n)).filter(Boolean).map(([id]) => id);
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
    $("sel-share").disabled = !devs.some((d) => d.in_lesson) || (state.share.active && !state.share.mine);
    $("sel-add").disabled = !devs.some((d) => !d.in_lesson);
    $("sel-remove").disabled = !devs.some((d) => d.in_lesson);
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
    const ids = selectedDevices().filter((d) => d.in_lesson && d.locked !== locked).map((d) => d.id);
    if (!ids.length) return;
    haptic(locked ? "heavy" : "light");
    send({ type: locked ? "lock" : "unlock", device_ids: ids });
  }
  $("sel-lock").addEventListener("click", () => lockSelected(true));
  $("sel-unlock").addEventListener("click", () => lockSelected(false));
  $("sel-clear").addEventListener("click", clearSelection);
  $("sel-all").addEventListener("click", () => (selected.size === state.devices.length ? clearSelection() : selectAll()));
  $("btn-select").addEventListener("click", () => { if (isSelecting()) clearSelection(); else { selectMode = true; renderSelection(); } });
  $("sel-share").addEventListener("click", () => {
    const ids = selectedDevices().filter((d) => d.in_lesson).map((d) => d.id);
    if (ids.length) startShare(ids);
  });
  $("sel-add").addEventListener("click", () => {
    const ids = selectedDevices().filter((d) => !d.in_lesson).map((d) => d.id);
    if (ids.length) send({ type: "lesson_add", device_ids: ids });
  });
  $("sel-remove").addEventListener("click", async () => {
    const ids = selectedDevices().filter((d) => d.in_lesson).map((d) => d.id);
    if (ids.length && await confirmBox(`${ids.length} ta o'quvchi darsdan chiqarilsinmi? Ularning ekrani ko'rinmaydi, bloklash ochiladi.`)) {
      send({ type: "lesson_remove", device_ids: ids });
    }
  });

  // ------------------------------------------------------------ karta menyusi (popover)
  let menuEl = null;
  function closeMenu() { if (menuEl) { menuEl.remove(); menuEl = null; document.removeEventListener("pointerdown", menuOutside, true); } }
  function menuOutside(e) { if (menuEl && !menuEl.contains(e.target)) closeMenu(); }
  function showMenu(anchor, items) {
    closeMenu();
    const m = el("div", "menu"); m.setAttribute("role", "menu");
    for (const it of items) {
      if (it === "-") { m.append(el("div", "menu-sep")); continue; }
      if (it.label && !it.run) { m.append(el("div", "menu-label", it.label)); continue; }
      const b = el("button", "menu-item" + (it.danger ? " is-danger" : "")); b.type = "button"; b.setAttribute("role", "menuitem");
      b.append(icon(it.icon || "dot"), el("span", "grow", it.text));
      if (it.checked) b.append(icon("check", "i i-sm c-accent"));
      b.disabled = !!it.disabled;
      b.addEventListener("click", () => { closeMenu(); it.run(); });
      m.append(b);
    }
    document.body.append(m);
    const r = anchor.getBoundingClientRect(), mw = m.offsetWidth, mh = m.offsetHeight;
    const left = Math.min(Math.max(8, r.right - mw), innerWidth - mw - 8);
    const top = r.bottom + 6 + mh > innerHeight - 8 ? Math.max(8, r.top - mh - 6) : r.bottom + 6;
    m.style.left = left + "px"; m.style.top = top + "px";
    menuEl = m;
    setTimeout(() => document.addEventListener("pointerdown", menuOutside, true));
    const first = m.querySelector(".menu-item:not(:disabled)"); if (first) first.focus({ preventScroll: true });
    m.addEventListener("keydown", (e) => {
      const btns = [...m.querySelectorAll(".menu-item:not(:disabled)")], i = btns.indexOf(document.activeElement);
      if (e.key === "ArrowDown") { e.preventDefault(); (btns[i + 1] || btns[0]).focus(); }
      else if (e.key === "ArrowUp") { e.preventDefault(); (btns[i - 1] || btns[btns.length - 1]).focus(); }
      else if (e.key === "Escape") { e.stopPropagation(); closeMenu(); anchor.focus(); }
    });
  }
  function openCardMenu(id, anchor) {
    const d = deviceById(id); if (!d || !anchor) return;
    const active = state.lesson.active;
    const items = [];
    if (active && d.in_lesson) {
      items.push({ icon: "monitor", text: "Katta ko'rinish", run: () => openViewer(id) });
      items.push({ icon: d.locked ? "unlock" : "lock", text: d.locked ? "Ochish" : "Bloklash", run: () => toggleLock(id) });
      items.push({ icon: "user-minus", text: "Darsdan chiqarish", run: () => send({ type: "lesson_remove", device_ids: [id] }) });
    } else if (active) {
      items.push({ icon: "user-plus", text: "Darsga qo'shish", run: () => send({ type: "lesson_add", device_ids: [id] }) });
    }
    items.push({ icon: "check-all", text: selected.has(id) ? "Tanlovdan olish" : "Tanlash", run: () => toggleSelect(id) });
    items.push("-", { label: "Sinf" });
    for (const g of state.groups) {
      items.push({ icon: "users", text: g.name, checked: d.group_id === g.id, run: () => setGroup([id], g.id) });
    }
    items.push({ icon: "plus", text: "Yangi sinf…", run: () => newGroup([id]) });
    showMenu(anchor, items);
  }
  async function setGroup(ids, gid) {
    try { await api("PUT", "/api/device-group", { device_ids: ids, group_id: gid }); }
    catch (e) { toast(e.message, "error"); }
  }
  async function newGroup(ids) {
    const name = (window.prompt("Yangi sinf nomi (masalan, 7A):") || "").trim();
    if (!name) return;
    try {
      const g = await api("POST", "/api/groups", { name });
      if (ids && ids.length) await setGroup(ids, g.id);
      toast(`«${g.name}» sinfi yaratildi`, "ok");
    } catch (e) { toast(e.message, "error"); }
  }
  $("sel-group").addEventListener("click", (e) => {
    const ids = [...selected]; if (!ids.length) return;
    const items = [{ label: `${ids.length} ta o'quvchini sinfga` }];
    for (const g of state.groups) items.push({ icon: "users", text: g.name, run: () => setGroup(ids, g.id) });
    items.push({ icon: "plus", text: "Yangi sinf…", run: () => newGroup(ids) });
    showMenu(e.currentTarget, items);
  });

  // ------------------------------------------------------------ lenta
  // Bir xil voqealar guruhlanadi: "Firdavs: Telegram ochdi ×4 (09:24–09:26)". Filtr: hammasi / ilovalar / tizim.
  const FEED_ICON = { alert: "alert", offline: "wifi-off", online: "wifi", lesson: "clock", pending: "inbox",
    enroll: "check", revoke: "trash", share: "cast" };
  const FEED_FILTERS = { all: () => true, apps: (e) => e.kind === "alert", system: (e) => e.kind !== "alert" };
  const GROUP_GAP_S = 600;  // 10 daqiqadan uzoq tanaffus bo'lsa — yangi guruh
  let feedFilter = "all";
  try { if (FEED_FILTERS[localStorage.getItem("sn-feed")]) feedFilter = localStorage.getItem("sn-feed"); } catch (_) {}
  const stripEmoji = (t) => String(t || "").replace(/[\p{Extended_Pictographic}\uFE0F\u200D]+\s*/gu, "").trim();
  function splitText(ev) {
    // "Ism: YouTube ochdi — «Cats - YouTube»" → asosiy + tafsilot; oxiridagi "(10:42)" vaqt olib tashlanadi
    let t = stripEmoji(ev.text), detail = "";
    const m = t.match(/^(.*?) — «(.*)»$/);
    if (m) { t = m[1]; detail = m[2]; }
    if (ev.kind === "offline" || ev.kind === "online" || ev.kind === "pending") t = t.replace(/\s*\(\d{1,2}:\d{2}\)$/, "");
    return { core: t, detail };
  }
  function groupEvents(list) {
    const groups = [], open = new Map();
    for (const ev of list) {  // xronologik tartibda
      const { core, detail } = splitText(ev);
      const key = `${ev.kind}|${ev.device_id == null ? "" : ev.device_id}|${core}`;
      const g = open.get(key);
      if (g && ev.kind !== "lesson" && ev.ts - g.last <= GROUP_GAP_S) {
        g.count++; g.last = ev.ts; g.ev = ev; if (detail) g.detail = detail;
        continue;
      }
      const ng = { key, ev, core, detail, first: ev.ts, last: ev.ts, count: 1 };
      groups.push(ng); open.set(key, ng);
    }
    return groups.sort((a, b) => b.last - a.last);
  }
  function renderFeed() {
    const ul = $("feed-list"); ul.replaceChildren();
    const counts = { all: events.length, apps: events.filter(FEED_FILTERS.apps).length };
    counts.system = counts.all - counts.apps;
    document.querySelectorAll("input[name=feed-filter]").forEach((r) => {
      r.checked = r.value === feedFilter;
      const c = r.parentElement.querySelector(".seg-count"); if (c) c.textContent = counts[r.value] || "";
    });
    const groups = groupEvents(events.filter(FEED_FILTERS[feedFilter]));
    for (const g of groups) {
      const ev = g.ev, d = ev.device_id != null ? deviceById(ev.device_id) : null;
      const li = el("li", "feed-item k-" + ev.kind);
      const row = el(d ? "button" : "div", "feed-row");
      if (d) {
        row.type = "button";
        row.title = d.in_lesson ? `${d.name} — ekranini ochish` : `${d.name} — kartasini ko'rsatish`;
        row.addEventListener("click", () => openFromFeed(d.id));
      }
      const ic = el("span", "feed-ic"); ic.append(icon(FEED_ICON[ev.kind] || "bell"));
      const body = el("div", "feed-body");
      const line = el("div", "feed-text");
      line.append(document.createTextNode(g.core));
      if (g.count > 1) line.append(el("span", "feed-x", "×" + g.count));
      body.append(line);
      if (g.detail) body.append(el("div", "feed-detail", g.detail));
      const time = g.count > 1 && hm(g.first) !== hm(g.last) ? `${hm(g.first)}–${hm(g.last)}` : hm(g.last);
      body.append(el("time", "feed-time", time));
      row.append(ic, body);
      li.append(row);
      if (d && ev.kind === "alert" && state.lesson.active && d.in_lesson) {  // tezkor: shu yerdan bloklash
        const b = el("button", "feed-lock" + (d.locked ? " is-locked" : "")); b.type = "button";
        b.append(icon(d.locked ? "unlock" : "lock"));
        b.title = d.locked ? "Ochish" : "Bloklash"; b.setAttribute("aria-label", `${d.name} — ${b.title.toLowerCase()}`);
        b.addEventListener("click", () => toggleLock(d.id));
        li.append(b);
      }
      ul.appendChild(li);
    }
    if (!groups.length) ul.appendChild(el("li", "feed-empty", feedFilter === "apps" ? "Taqiqlangan ilova ochilmagan" : "Hozircha voqea yo'q"));
    const cnt = $("feed-count"); cnt.textContent = unseen > 9 ? "9+" : String(unseen);
    cnt.hidden = unseen === 0;
  }
  function openFromFeed(id) {
    const d = deviceById(id); if (!d) return;
    if (openSheetId === "feed") closeSheets();
    if (state.lesson.active && d.in_lesson) { openViewer(id); return; }
    const c = cards.get(id);
    if (c && !c.root.closest("[hidden]")) {
      c.root.scrollIntoView({ block: "center", behavior: "smooth" });
      c.root.classList.remove("flash"); void c.root.offsetWidth; c.root.classList.add("flash");
    } else toast(`${d.name}: dars boshlanmagan yoki darsda emas`, "info");
  }
  document.querySelectorAll("input[name=feed-filter]").forEach((r) => r.addEventListener("change", () => {
    feedFilter = r.value;
    try { localStorage.setItem("sn-feed", feedFilter); } catch (_) {}
    renderFeed();
  }));

  // ------------------------------------------------------------ varaqlar (sheet)
  function openSheet(id) {
    closeSheets(true);
    openSheetId = id;
    const node = $(id);
    if (id === "feed") { node.classList.add("as-sheet"); unseen = 0; renderFeed(); }
    node.hidden = false;
    $("backdrop").hidden = false;
    if (id === "settings") { draftPolicy = null; renderPolicy(); renderStudents(true); renderGroups(true); }
    if (id === "lesson-sheet") renderLessonSheet(true);
    if (id === "invite") loadInvite();
    if (id === "admin") loadAdmin();
    const focusable = node.querySelector(".panel-head .icon-btn");
    if (focusable) focusable.focus({ preventScroll: true });
    if (isTelegram && tg.BackButton) tg.BackButton.show();
  }
  function closeSheets(silent) {
    for (const id of ["invite", "settings", "share-sheet", "lesson-sheet", "admin"]) $(id).hidden = true;
    $("feed").classList.remove("as-sheet");
    $("backdrop").hidden = true;
    openSheetId = null;
    if (!silent && isTelegram && tg.BackButton && viewing === null) tg.BackButton.hide();
  }
  $("backdrop").addEventListener("click", () => closeSheets());
  $("btn-feed").addEventListener("click", () => openSheet("feed"));
  $("btn-settings").addEventListener("click", () => openSheet("settings"));
  $("btn-admin").addEventListener("click", () => openSheet("admin"));
  $("btn-invite").addEventListener("click", () => openSheet("invite"));
  $("btn-invite-empty").addEventListener("click", () => openSheet("invite"));
  document.querySelectorAll("[data-close]").forEach((b) => b.addEventListener("click", () => closeSheets()));
  document.querySelectorAll(".tab").forEach((t) => t.addEventListener("click", () => {
    const root = t.closest(".sheet") || document;  // har varaqning o'z tablari
    root.querySelectorAll(".tab").forEach((x) => x.setAttribute("aria-selected", String(x === t)));
    root.querySelectorAll("[role=tabpanel]").forEach((b) => { b.hidden = b.id !== t.dataset.tab; });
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
      const sel = el("select", "select"); sel.setAttribute("aria-label", `${d.name} — sinf`);
      for (const g of state.groups) sel.append(new Option(g.name, String(g.id), false, d.group_id === g.id));
      sel.addEventListener("change", () => setGroup([d.id], Number(sel.value)));
      li.append(el("i", "dot " + (d.online ? "dot-online" : "dot-offline")), input, sel, save, del);
      ul.appendChild(li);
    }
  }

  // ------------------------------------------------------------ sozlamalar: sinflar
  function classUrl(g) { return location.origin + "/d/" + g.code; }
  async function copyText(text, okMsg) {
    try { await navigator.clipboard.writeText(text); }
    catch (_) { const t = el("textarea"); t.value = text; document.body.append(t); t.select(); document.execCommand("copy"); t.remove(); }
    toast(okMsg, "ok");
  }
  function renderGroups(force = false) {
    const ul = $("group-list");
    if (!force && ul.contains(document.activeElement)) return;
    ul.replaceChildren();
    if (!state.groups.length) ul.appendChild(el("li", "muted small", "Hali sinf yo'q. Masalan: 7A, 9B. Yarating — har biriga ulanish havolasi beriladi."));
    for (const g of state.groups) {
      const li = el("li");
      const input = el("input", "input"); input.value = g.name; input.maxLength = 32; input.setAttribute("aria-label", "Sinf nomi");
      const cnt = el("span", "badge", `${g.count} noutbuk`);
      const save = el("button", "icon-btn"); save.append(icon("check")); save.title = "Saqlash"; save.setAttribute("aria-label", `${g.name} — nomini saqlash`);
      save.addEventListener("click", async () => {
        const name = input.value.trim(); if (!name || name === g.name) return;
        try { await api("PATCH", "/api/groups/" + g.id, { name }); toast("Sinf nomi o'zgartirildi", "ok"); } catch (e) { toast(e.message, "error"); }
      });
      input.addEventListener("keydown", (e) => { if (e.key === "Enter") save.click(); });
      li.append(el("span", "group-ic", null), input, cnt, save);
      li.firstChild.append(icon("users"));
      if (!g.is_default) {
        const del = el("button", "icon-btn"); del.append(icon("trash")); del.title = "O'chirish"; del.setAttribute("aria-label", `${g.name} — sinfni o'chirish`);
        del.addEventListener("click", async () => {
          if (!(await confirmBox(`«${g.name}» sinfini o'chirasizmi? Noutbuklar o'chirilmaydi — «Default» sinfga (bosh admin) o'tadi.`))) return;
          try { await api("DELETE", "/api/groups/" + g.id); } catch (e) { toast(e.message, "error"); }
        });
        li.append(del);
      }
      // ulanish kodi va havolasi
      const code = el("div", "class-code");
      code.append(el("span", null, "Kod:"), el("b", null, g.code));
      const cp = el("button", "btn btn-sm"); cp.type = "button"; cp.append(icon("copy"), el("span", null, "Havola"));
      cp.title = classUrl(g);
      cp.addEventListener("click", () => copyText(classUrl(g), `«${g.name}» havolasi nusxalandi`));
      const inv = el("button", "btn btn-sm"); inv.type = "button"; inv.append(icon("user-plus"), el("span", null, "QR"));
      inv.addEventListener("click", () => { inviteClass = g.id; openSheet("invite"); });
      const rg = el("button", "btn btn-sm"); rg.type = "button"; rg.append(el("span", null, "Yangi kod"));
      rg.title = "Eski kod va havola ishlamay qoladi (ulangan noutbuklar qoladi)";
      rg.addEventListener("click", async () => {
        if (!(await confirmBox(`«${g.name}» uchun yangi kod yaratilsinmi? Eski havola endi ishlamaydi; ulangan noutbuklar sinfda qoladi.`))) return;
        try { const r = await api("POST", `/api/groups/${g.id}/code`); toast(`Yangi kod: ${r.code}`, "ok"); } catch (e) { toast(e.message, "error"); }
      });
      code.append(cp, inv, rg);
      li.append(code);
      ul.appendChild(li);
    }
  }
  $("group-add").addEventListener("submit", async (e) => {
    e.preventDefault();
    const input = $("group-add").querySelector("input"), name = input.value.trim();
    if (!name) return;
    try { await api("POST", "/api/groups", { name }); input.value = ""; toast(`«${name}» sinfi yaratildi`, "ok"); }
    catch (err) { toast(err.message, "error"); }
  });

  // ------------------------------------------------------------ bosh admin
  function isAdmin() { return !!(state.me && state.me.role === "admin"); }
  let adminData = null, adminTimer = null;
  function scheduleAdminReload() {  // state tez-tez keladi — 1.5 s da bir marta yangilaymiz
    if (adminTimer) return;
    adminTimer = setTimeout(() => { adminTimer = null; if (openSheetId === "admin") loadAdmin(true); }, 1500);
  }
  async function loadAdmin(quiet) {
    if (!isAdmin()) return;
    try { adminData = await api("GET", "/api/admin/overview"); renderAdmin(); }
    catch (e) { if (!quiet) toast(e.message, "error"); }
  }
  async function adminCall(method, path, body, okMsg) {
    try { await api(method, path, body); if (okMsg) toast(okMsg, "ok"); }
    catch (e) { toast(e.message, "error"); }
    loadAdmin(true);
  }
  function renderAdmin() {
    const a = adminData; if (!a) return;
    const st = $("admin-stats"); st.replaceChildren();
    for (const [v, label] of [[a.stats.teachers, "ustoz"], [a.stats.classes, "sinf"], [a.stats.devices, "noutbuk"],
      [a.stats.online, "online"], [a.stats.lessons, "faol dars"], [a.stats.pending, "kutmoqda"], [a.stats.alerts_24h, "ogohlantirish (24 soat)"]]) {
      const t = el("div", "stat-tile"); t.append(el("b", null, String(v)), el("span", null, label)); st.append(t);
    }
    // ustozlar
    const tl = $("admin-teachers"); tl.replaceChildren();
    for (const ad of a.admins) {
      const li = el("li"), txt = el("div", "grow-text");
      txt.append(el("b", null, ad.name), el("small", "mono", `ID ${ad.id} · TEACHER_IDS`));
      li.append(el("span", "group-ic", null), txt, el("span", "badge badge-accent", "bosh admin"));
      li.firstChild.append(icon("shield")); tl.append(li);
    }
    for (const t of a.teachers) {
      const li = el("li"), txt = el("div", "grow-text");
      const blocked = t.status === "blocked";
      txt.append(el("b", null, t.name), el("small", null, `ID ${t.id} · ${t.classes} sinf · ${t.devices} noutbuk (${t.online} online)` + (t.lesson ? " · darsda" : "")));
      const badge = el("span", "badge " + (blocked ? "badge-locked" : (t.connected ? "badge-online" : "badge-muted")), blocked ? "bloklangan" : (t.connected ? "panelda" : "faol"));
      const blk = el("button", "btn btn-sm"); blk.type = "button";
      blk.append(icon(blocked ? "unlock" : "lock"), el("span", null, blocked ? "Blokdan chiqarish" : "Bloklash"));
      blk.addEventListener("click", async () => {
        if (!blocked && !(await confirmBox(`${t.name} bloklansinmi? Paneli darhol yopiladi, darsi tugaydi (o'quvchilar ochiladi).`))) return;
        adminCall("PATCH", "/api/admin/teachers/" + t.id, { status: blocked ? "active" : "blocked" }, blocked ? "Blokdan chiqarildi" : "Bloklandi");
      });
      const del = el("button", "icon-btn"); del.append(icon("trash")); del.title = "O'chirish"; del.setAttribute("aria-label", `${t.name} — ustozni o'chirish`);
      del.addEventListener("click", async () => {
        if (!(await confirmBox(`${t.name} o'chirilsinmi? Uning sinflari va noutbuklari sizga (bosh admin) o'tadi — hech narsa yo'qolmaydi.`))) return;
        adminCall("DELETE", "/api/admin/teachers/" + t.id, undefined, "Ustoz o'chirildi");
      });
      li.append(el("span", "group-ic", null), txt, badge, blk, del);
      li.firstChild.append(icon("users")); tl.append(li);
    }
    if (!a.teachers.length) tl.append(el("li", "muted small", "Hali ustoz qo'shilmagan."));
    // sinflar
    const cl = $("admin-classes"); cl.replaceChildren();
    for (const c of a.classes) {
      const li = el("li"), txt = el("div", "grow-text");
      txt.append(el("b", null, c.name), el("small", null, `${c.count} noutbuk (${c.online} online) · kod ${c.code}`));
      const sel = el("select", "select"); sel.setAttribute("aria-label", `${c.name} — ustoz`);
      sel.append(new Option("Bosh admin", "", false, c.teacher_id == null));
      for (const t of a.teachers) sel.append(new Option(t.name, String(t.id), false, c.teacher_id === t.id));
      sel.disabled = c.is_default;
      sel.addEventListener("change", () => adminCall("PATCH", "/api/admin/classes/" + c.id, { teacher_id: sel.value ? Number(sel.value) : null }, "Sinf biriktirildi"));
      const cp = el("button", "icon-btn"); cp.append(icon("copy")); cp.title = "Havolani nusxalash"; cp.setAttribute("aria-label", `${c.name} — havola`);
      cp.addEventListener("click", () => copyText(classUrl(c), `«${c.name}» havolasi nusxalandi`));
      li.append(el("span", "group-ic", null), txt, sel, cp);
      li.firstChild.append(icon("users")); cl.append(li);
    }
    // noutbuklar
    const dl = $("admin-devices"); dl.replaceChildren();
    if (!a.devices.length) dl.append(el("li", "muted small", "Noutbuk yo'q."));
    for (const d of a.devices) {
      const li = el("li"), txt = el("div", "grow-text");
      const cls = a.classes.find((c) => c.id === d.group_id);
      txt.append(el("b", null, d.name), el("small", null, (cls ? `${cls.name} · ${cls.teacher_name}` : "—") + (d.in_lesson ? " · darsda" : "")));
      const sel = el("select", "select"); sel.setAttribute("aria-label", `${d.name} — sinf`);
      for (const c of a.classes) sel.append(new Option(c.teacher_id == null ? c.name : `${c.name} (${c.teacher_name})`, String(c.id), false, d.group_id === c.id));
      sel.addEventListener("change", () => adminCall("PUT", "/api/device-group", { device_ids: [d.id], group_id: Number(sel.value) }, "Ko'chirildi"));
      const del = el("button", "icon-btn"); del.append(icon("trash")); del.title = "O'chirish"; del.setAttribute("aria-label", `${d.name} — o'chirish`);
      del.addEventListener("click", async () => {
        if (!(await confirmBox(`"${d.name}" o'chirilsinmi? Agent qayta ro'yxatdan o'tishi kerak bo'ladi.`))) return;
        adminCall("DELETE", "/api/devices/" + d.id, undefined, "Noutbuk o'chirildi");
      });
      li.append(el("i", "dot " + (d.online ? "dot-online" : "dot-offline")), txt, sel, del);
      dl.append(li);
    }
  }
  $("teacher-add").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = $("teacher-add"), id = Number(f.elements.id.value.trim()), name = f.elements.name.value.trim();
    if (!id || !name) return;
    try {
      await api("POST", "/api/admin/teachers", { id, name });
      f.reset(); toast(`${name} ustoz sifatida qo'shildi`, "ok");
    } catch (err) { toast(err.message, "error"); }
    loadAdmin(true);
  });

  // ------------------------------------------------------------ darsni boshlash oynasi
  let lessonPick = null;  // {mode: all|group|pick, group, ids:Set}
  function loadLessonChoice() {
    try { const j = JSON.parse(localStorage.getItem("sn-lesson") || "null"); if (j) return j; } catch (_) {}
    return { mode: "all", group: null, ids: [] };
  }
  function lessonIds() {
    if (lessonPick.mode === "all") return state.devices.map((d) => d.id);
    if (lessonPick.mode === "group") return state.devices.filter((d) => d.group_id === lessonPick.group).map((d) => d.id);
    return state.devices.filter((d) => lessonPick.ids.has(d.id)).map((d) => d.id);
  }
  function renderLessonSheet(reset) {
    if (reset || !lessonPick) {
      const saved = loadLessonChoice();
      lessonPick = { mode: saved.mode, group: saved.group, ids: new Set(saved.ids || []) };
      if (lessonPick.mode === "group" && !state.groups.some((g) => g.id === lessonPick.group)) lessonPick.mode = "all";
    }
    document.querySelectorAll("input[name=lesson-to]").forEach((r) => { r.checked = r.value === lessonPick.mode; });
    $("lesson-groups").hidden = lessonPick.mode !== "group";
    $("lesson-pick-wrap").hidden = lessonPick.mode !== "pick";
    // guruhlar
    const gl = $("lesson-groups"); gl.replaceChildren();
    if (!state.groups.length) gl.append(el("p", "muted small", "Sinf yo'q. Sozlamalar → Sinflar bo'limida yarating (masalan, 7A)."));
    for (const g of state.groups) {
      const lab = el("label", "choice");
      const r = el("input"); r.type = "radio"; r.name = "lesson-group"; r.value = g.id; r.checked = lessonPick.group === g.id;
      r.addEventListener("change", () => { lessonPick.group = g.id; renderLessonSheet(false); });
      const span = el("span"); span.append(el("b", null, g.name), el("small", "muted", `${g.count} o'quvchi`));
      lab.append(r, span); gl.append(lab);
    }
    // tanlash ro'yxati + guruh tezkor tugmalari
    const chips = $("lesson-quick"); chips.replaceChildren();
    for (const g of state.groups) {
      const b = el("button", "chip-btn", `+ ${g.name}`); b.type = "button";
      b.addEventListener("click", () => { state.devices.filter((d) => d.group_id === g.id).forEach((d) => lessonPick.ids.add(d.id)); renderLessonSheet(false); });
      chips.append(b);
    }
    const allB = el("button", "chip-btn", "Hammasi"); allB.type = "button";
    allB.addEventListener("click", () => { state.devices.forEach((d) => lessonPick.ids.add(d.id)); renderLessonSheet(false); });
    const noneB = el("button", "chip-btn", "Tozalash"); noneB.type = "button";
    noneB.addEventListener("click", () => { lessonPick.ids.clear(); renderLessonSheet(false); });
    chips.append(allB, noneB);
    const ul = $("lesson-pick"); ul.replaceChildren();
    for (const d of state.devices) {
      const li = el("li"), lab = el("label");
      const cb = el("input"); cb.type = "checkbox"; cb.checked = lessonPick.ids.has(d.id);
      cb.addEventListener("change", () => { if (cb.checked) lessonPick.ids.add(d.id); else lessonPick.ids.delete(d.id); renderLessonSheet(false); });
      const g = state.groups.find((x) => x.id === d.group_id);
      lab.append(cb, el("i", "dot " + (d.online ? "dot-online" : "dot-offline")), el("span", "grow", d.name));
      if (g) lab.append(el("span", "muted small", g.name));
      li.append(lab); ul.append(li);
    }
    const ids = lessonIds(), online = state.devices.filter((d) => ids.includes(d.id) && d.online).length;
    setBtn($("lesson-go"), "play", ids.length ? `Darsni boshlash · ${ids.length} o'quvchi` : "Darsni boshlash");
    $("lesson-go").disabled = !ids.length;
    $("lesson-summary").textContent = ids.length ? `${online} tasi hozir online. Darsga kirmaganlar to'liq jim qoladi: ekrani olinmaydi, belgi chiqmaydi.` : "Kamida bitta o'quvchini tanlang.";
  }
  document.querySelectorAll("input[name=lesson-to]").forEach((r) => r.addEventListener("change", () => {
    lessonPick.mode = r.value;
    if (r.value === "group" && lessonPick.group == null && state.groups.length) lessonPick.group = state.groups[0].id;
    renderLessonSheet(false);
  }));
  $("lesson-go").addEventListener("click", () => {
    const ids = lessonIds(); if (!ids.length) return;
    const msg = { type: "lesson_start" };
    if (lessonPick.mode === "all") msg.members = "all";
    else if (lessonPick.mode === "group") msg.group_id = lessonPick.group;
    else msg.members = ids;
    try { localStorage.setItem("sn-lesson", JSON.stringify({ mode: lessonPick.mode, group: lessonPick.group, ids: [...lessonPick.ids] })); } catch (_) {}
    if (send(msg)) { haptic("medium"); closeSheets(); }
  });
  $("btn-sec-out").addEventListener("click", () => {
    const sec = $("sec-out"); const open = sec.classList.toggle("is-collapsed");
    $("btn-sec-out").setAttribute("aria-expanded", String(!open));
  });

  // ------------------------------------------------------------ o'quvchi qo'shish (havola + QR)
  let invite = null, inviteClass = null;
  async function loadInvite() {
    $("invite-status").textContent = "Yuklanmoqda…";
    try {
      invite = await api("GET", "/api/invite" + (inviteClass != null ? "?group_id=" + inviteClass : ""));
      inviteClass = invite.group_id;
      const sel = $("invite-class"); sel.replaceChildren();
      if (invite.group_id == null) sel.append(new Option("Umumiy havola (bosh admin tasdig'i bilan)", "", true, true));
      for (const c of invite.classes) sel.append(new Option(c.name, String(c.id), false, c.id === invite.group_id));
      sel.hidden = !invite.classes.length;
      $("invite-code").textContent = invite.code ? `Sinf kodi: ${invite.code} — o'quvchi kod so'ralsa shuni yozadi.`
        : (invite.classes.length ? "" : "Avval Sozlamalar → Sinflar bo'limida sinf yarating.");
      $("invite-qr").src = invite.qr;
      const a = $("invite-url"); a.href = invite.url; a.textContent = invite.url;
      $("invite-text").value = invite.text;
      $("invite-status").textContent = invite.ready ? `Dastur versiyasi: ${invite.version}`
        : (!invite.configured ? "Serverda GITHUB_TOKEN yo'q — havola hozircha fayl bermaydi."
          : "Dastur fayli hali tayyor emas" + (invite.error ? ` (${invite.error})` : ""));
    } catch (e) { $("invite-status").textContent = e.message; }
  }
  $("invite-class").addEventListener("change", (e) => {
    inviteClass = e.target.value ? Number(e.target.value) : null; loadInvite();
  });
  $("invite-copy").addEventListener("click", async () => {
    const text = $("invite-text").value; if (!text) return;
    try { await navigator.clipboard.writeText(text); }
    catch (_) { $("invite-text").select(); document.execCommand("copy"); }
    toast("Nusxalandi — sinf guruhiga yuboring", "ok");
  });
  $("invite-share").addEventListener("click", () => {
    if (!invite) return;
    const link = "https://t.me/share/url?url=" + encodeURIComponent(invite.url) + "&text=" + encodeURIComponent(invite.text);
    if (isTelegram && tg.openTelegramLink) tg.openTelegramLink(link); else window.open(link, "_blank", "noopener");
  });

  // ------------------------------------------------------------ ekranni ulashish
  // Bir bosish: brauzer ekran tanlashni so'raydi → share_start → birinchi kadr darhol (oraliq oyna yo'q).
  const screenShare = window.ScreenShare ? new window.ScreenShare({
    getSocket: () => ws,
    onStop: (reason) => {
      if (reason !== "server" && reason !== "rejected") send({ type: "share_stop" }, true);
      if (reason === "ended") toast("Ulashish to'xtatildi", "info");
      renderShare();
    },
    onStats: () => renderShareStats(),
  }) : null;
  const canShare = !isTelegram && !!window.ScreenShare && window.ScreenShare.supported();
  let sharePreset = "text", shareStarting = false;
  try { if (localStorage.getItem("sn-share-preset") === "video") sharePreset = "video"; } catch (_) {}

  async function startShare(targets) {
    if (!canShare) { openShareSheet(); return; }
    if (!state.lesson.active) { toast("Avval darsni boshlang", "warn"); return; }
    const sh = state.share;
    if (sh.active && !sh.mine) { toast(`${sh.owner} ekranini ulashmoqda`, "warn"); return; }
    if (sh.active && sh.mine && screenShare.active) {  // davom etmoqda — faqat kimga ko'rsatilishini yangilash
      send({ type: "share_start", targets, thumbs: !!sh.thumbs });
      toast(targets === "all" ? "Endi darsdagilarning hammasiga" : `Endi ${targets.length} ta o'quvchiga ko'rsatilmoqda`, "ok");
      return;
    }
    if (shareStarting) return;
    shareStarting = true;
    try {
      await screenShare.start(sharePreset);
    } catch (e) {
      console.warn("getDisplayMedia", e && e.name, e && e.message);
      if (!(e && e.name === "NotAllowedError" && /denied|cancel/i.test(e.message || ""))) {
        toast(e && e.name === "NotAllowedError" ? "Ulashishga ruxsat berilmadi" : "Ekranni olib bo'lmadi", "error");
      }
      return;
    } finally {
      shareStarting = false;
    }
    if (!send({ type: "share_start", targets, thumbs: false })) { screenShare.stop("rejected"); return; }
    screenShare.go();  // birinchi kadr shu zahoti (server share_start ni allaqachon navbatda oldi)
    renderShare();
  }
  function stopShare() {
    if (screenShare && screenShare.active) screenShare.stop("user");
    else send({ type: "share_stop" });
  }

  function fmtDur(s) {
    s = Math.max(0, Math.floor(s));
    const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
    return (h ? h + ":" + String(m).padStart(2, "0") : String(m).padStart(2, "0")) + ":" + String(sec).padStart(2, "0");
  }
  function renderShare() {
    const sh = state.share || { active: false };
    const btn = $("btn-share");
    const mineLocal = !!(screenShare && screenShare.active);
    btn.hidden = (sh.active && sh.mine) || mineLocal;
    btn.disabled = !state.lesson.active || (sh.active && !sh.mine);
    btn.title = !state.lesson.active ? "Avval darsni boshlang" : canShare ? "Darsdagilarning hammasiga ko'rsatish" : "";
    const show = sh.active || mineLocal;
    $("share-bar").hidden = !show;
    document.body.classList.toggle("is-sharing", show && (sh.mine || mineLocal));
    if (!sh.active) {
      // server to'xtatdi (bot, dars tugadi, rad etildi). Yangi boshlangan ulashishga 3 s imkon — state hali kelmagan bo'lishi mumkin
      if (mineLocal && screenShare.live && performance.now() - screenShare.liveAt > 3000) screenShare.stop("server");
      if (!mineLocal) return;
    }
    const mine = sh.mine || mineLocal;
    if (mine) {
      const who = !sh.active || sh.targets === "all" ? "darsdagilarning hammasiga" : `${sh.targets.length} ta o'quvchiga`;
      $("share-title").textContent = "Ekraningiz " + who + " ko'rsatilmoqda";
    } else {
      $("share-title").textContent = `${sh.owner} ekranini ulashmoqda`;
    }
    const viewers = sh.viewers || 0, online = sh.online || 0;
    setBtn($("share-viewers"), "users", `${viewers}/${online} ko'rmoqda`);
    $("share-viewers").classList.toggle("is-partial", online > 0 && viewers < online);
    $("share-thumbs").checked = !!sh.thumbs;
    for (const id of ["share-thumbs-wrap", "share-preset", "share-stop"]) $(id).hidden = !mine;
    document.querySelectorAll("input[name=share-preset]").forEach((r) => { r.checked = r.value === sharePreset; });
    renderShareStats();
    renderShareTime();
  }
  function renderShareStats() {
    const sh = state.share || {};
    const live = screenShare && screenShare.active ? screenShare.stats : null;
    const parts = [];
    if (sh.latency_ms != null) parts.push(`1-kadr ${(sh.latency_ms / 1000).toFixed(1)} s`);
    if (live && live.frames) parts.push(`${live.width}×${live.height}`, `~${live.kbps} KB/s`);
    else if (live && live.active !== false && sh.active) parts.push("birinchi kadr yuborilmoqda…");
    $("share-meta").textContent = parts.join(" · ");
  }
  function renderShareTime() {
    const sh = state.share || {};
    $("share-time").textContent = sh.active && sh.started_at ? fmtDur(now() - sh.started_at) : "00:00";
  }
  setInterval(() => { if (!$("share-bar").hidden) renderShareTime(); }, 1000);

  $("btn-share").addEventListener("click", () => startShare("all"));
  $("share-stop").addEventListener("click", stopShare);
  $("share-thumbs").addEventListener("change", (e) => send({ type: "share_thumbs", on: e.target.checked }));
  document.querySelectorAll("input[name=share-preset]").forEach((r) => r.addEventListener("change", () => {
    sharePreset = r.value;
    try { localStorage.setItem("sn-share-preset", sharePreset); } catch (_) {}
    if (screenShare && screenShare.active) screenShare.setPreset(sharePreset);
  }));
  $("share-viewers").addEventListener("click", (e) => {
    const sh = state.share || {};
    const watching = new Set(sh.viewer_ids || []);
    const items = [{ label: "Kim ko'rmoqda" }];
    for (const id of sh.target_ids || []) {
      const d = deviceById(id); if (!d) continue;
      items.push({ icon: watching.has(id) ? "check" : "clock", text: d.name + (watching.has(id) ? "" : " — yuklanmoqda"), run: () => {}, disabled: true });
    }
    const offline = state.devices.filter((d) => d.in_lesson && !d.online && (sh.targets === "all" || (sh.targets || []).includes(d.id)));
    for (const d of offline) items.push({ icon: "wifi-off", text: d.name + " — offline", run: () => {}, disabled: true });
    if (items.length === 1) items.push({ label: "Hali hech kim yo'q" });
    showMenu(e.currentTarget, items);
  });
  function openShareSheet() {
    openSheet("share-sheet");
    if (!isTelegram) {
      $("share-tg-text").textContent = "Bu brauzer ekran ulashishni qo'llamaydi. Panelni kompyuterda Chrome yoki Edge'da oching.";
      $("share-open-desktop").hidden = true;
    }
  }
  $("share-open-desktop").addEventListener("click", () => openDesktop());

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
