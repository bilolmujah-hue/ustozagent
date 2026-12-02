/* Dizayn konsepsiyalari uchun soxta, lekin haqiqatga o'xshash ma'lumot (20 ta o'quvchi, 2 guruh). */
window.DEMO = (() => {
  const S = (name, group, scene, extra = {}) => Object.assign({ name, group, scene, online: true }, extra);
  const students = [
    S("Aliyev Vali", "7-A", "code"),
    S("Karimova Zuhra", "7-A", "docs"),
    S("Toshmatov Sardor", "7-A", "youtube", { alert: "YouTube", alertTitle: "Minecraft speedrun — YouTube" }),
    S("Rahimova Malika", "7-A", "scratch"),
    S("Yusupov Bekzod", "7-A", "code2"),
    S("Qodirova Nilufar", "7-A", "slides"),
    S("Ergashev Jasur", "7-A", "code", { locked: true }),
    S("Saidova Madina", "7-A", "word"),
    S("Nazarov Otabek", "7-A", "docs2"),
    S("Xolmatova Dilnoza", "7-A", "scratch2"),
    S("Hakimov Firdavs", "7-A", "telegram", { alert: "Telegram", alertTitle: "Telegram", count: 4 }),
    S("Usmonova Shahnoza", "7-A", "code2"),
    S("Abdullayev Temur", "7-A", "slides", { online: false }),
    S("Mirzayeva Gulnoza", "7-A", "word", { locked: true }),
    S("Rashidov Doniyor", "7-A", "docs"),
    S("Sobirova Laylo", "7-A", "code"),
    S("Islomov Asadbek", "7-A", "scratch", { online: false }),
    S("Tursunova Sevara", "7-B", "desktop", { out: true }),
    S("Qosimov Javohir", "7-B", "desktop", { out: true }),
    S("Ahmedova Kamola", "7-B", "desktop", { out: true, online: false }),
  ].map((s, i) => Object.assign(s, { id: i + 1 }));
  const inLesson = students.filter((s) => !s.out);
  const events = [
    { kind: "alert", who: "Hakimov Firdavs", text: "Telegram ochdi", count: 4, time: "09:24–09:26", detail: "Telegram" },
    { kind: "alert", who: "Toshmatov Sardor", text: "YouTube ochdi", count: 1, time: "09:25", detail: "Minecraft speedrun — YouTube" },
    { kind: "offline", who: "Islomov Asadbek", text: "aloqa uzildi", count: 1, time: "09:21" },
    { kind: "lock", who: "Ergashev Jasur", text: "bloklandi", count: 1, time: "09:19" },
    { kind: "share", who: "", text: "Ekran ulashish tugadi — 6 daq.", count: 1, time: "09:17" },
    { kind: "lesson", who: "", text: "Dars boshlandi · 7-A · 17 o'quvchi", count: 1, time: "09:12" },
  ];
  return {
    students, inLesson, events,
    lesson: { title: "7-A", timer: "12:34", members: inLesson.length },
    lastLesson: { title: "7-A · Informatika", date: "Kecha, 10:20–11:05", duration: "45 daq", students: 17, alerts: 6, locks: 2, shareMin: 14 },
    groups: [{ name: "7-A", count: 17 }, { name: "7-B", count: 3 }],
    selected: new Set([2, 4, 5, 9]),
  };
})();
