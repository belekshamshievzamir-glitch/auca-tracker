"use strict";
// Режим «сайт» (Netlify): тот же API, что у server.py, но данные живут в браузере (localStorage).
// Календарь e-Course забирает функция Netlify /api/ical (браузеру напрямую не даёт CORS).
// Логика повторяет moodle.py и db.py — при изменениях там поправь и здесь.

const LocalAPI = (() => {
  const KEY = "auca-data-v1";
  const TZ = "Asia/Bishkek";
  const SYNC_EVERY_MS = 3 * 3600 * 1000;

  // ---------- хранилище ----------
  const empty = () => ({ nextId: 1, subjects: [], codes: [], classes: [], tasks: [], settings: {} });
  let D = null;
  function data() {
    if (D) return D;
    try { D = JSON.parse(localStorage.getItem(KEY)) || empty(); } catch { D = empty(); }
    for (const k of Object.keys(empty())) if (D[k] === undefined) D[k] = empty()[k];
    return D;
  }
  function save() {
    try { localStorage.setItem(KEY, JSON.stringify(D)); }
    catch { throw new Error("Браузер не дал сохранить данные (приватный режим или нет места)"); }
  }
  const newId = () => data().nextId++;

  // ---------- время в Бишкеке ----------
  const FMT = new Intl.DateTimeFormat("en-CA", {
    timeZone: TZ, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
  });
  function inTz(d) {
    const p = Object.fromEntries(FMT.formatToParts(d).map((x) => [x.type, x.value]));
    return { date: `${p.year}-${p.month}-${p.day}`, time: `${p.hour}:${p.minute}` };
  }
  const today = () => inTz(new Date()).date;
  function shiftDate(iso, days) {
    const [y, m, d] = iso.split("-").map(Number);
    const x = new Date(Date.UTC(y, m - 1, d + days));
    return x.toISOString().slice(0, 10);
  }

  // ---------- база ----------
  const normCode = (s) => s.toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");
  const byName = (name) => data().subjects.find((s) => s.name.toLowerCase() === name.toLowerCase());
  const subjName = (id) => (data().subjects.find((s) => s.id === id) || {}).name || "";

  function addSubject(name) {
    if (byName(name)) return null;
    const s = { id: newId(), name };
    data().subjects.push(s);
    return s;
  }
  function addCode(subjectId, code) {
    const c = normCode(code);
    if (c && !data().codes.some((x) => x.code === c)) data().codes.push({ subject_id: subjectId, code: c });
  }
  function subjectByCourse(course) {
    const n = normCode(course);
    let best = null;
    for (const r of data().codes) if (r.code && n.includes(r.code) && (!best || r.code.length > best.code.length)) best = r;
    return best ? best.subject_id : null;
  }
  function deleteSubject(id) {
    const d = data();
    d.subjects = d.subjects.filter((s) => s.id !== id);
    d.codes = d.codes.filter((c) => c.subject_id !== id);
    d.classes = d.classes.filter((c) => c.subject_id !== id);
    d.tasks = d.tasks.filter((t) => t.subject_id !== id);
  }
  const task = (id) => data().tasks.find((t) => t.id === id);

  function upsertExternal(uid, subjectId, kind, due, text, extra) {
    const t = data().tasks.find((x) => x.uid === uid);
    if (!t) {
      data().tasks.push({ id: newId(), subject_id: subjectId, kind, due, text, done: 0, uid, notes: null, ...extra });
      return "new";
    }
    for (const [k, v] of Object.entries(extra)) if (v != null) t[k] = v;
    if (t.due !== due || t.text !== text) { t.due = due; t.text = text; return "updated"; }
    return "same";
  }

  function state() {
    const d = data();
    const url = d.settings.moodle_url || "";
    const host = (url.match(/^https:\/\/([^/]+)/) || [])[1] || "";
    const sorted = (a, f) => [...a].sort(f);
    return {
      today: today(),
      subjects: sorted(d.subjects, (a, b) => a.name.localeCompare(b.name)).map((s) => ({ ...s })),
      classes: sorted(d.classes, (a, b) => a.weekday - b.weekday || a.time.localeCompare(b.time))
        .map((c) => ({ ...c, subject: subjName(c.subject_id) })),
      tasks: sorted(d.tasks.filter((t) => !t.done), (a, b) => a.due.localeCompare(b.due) || a.id - b.id)
        .map((t) => ({ ...t, subject: subjName(t.subject_id) })),
      moodle: Boolean(url),
      settings: {
        local: true, moodle_set: Boolean(url), moodle_host: host,
        last_sync: d.settings.last_sync || null,
      },
    };
  }

  // ---------- e-Course (iCal) ----------
  const EXAM_WORDS = /quiz|exam|midterm|\bfinal\s+(test|exam|presentation)|\btest\b|тест|экзамен|квиз|контрольн/i;
  const OPENS = /(\bopens|открывается|начинается)\s*$/i;
  const NOT_TASK = /^\s*(attendance|посещаемость)/i;
  const DUE_SUFFIX = /\s*(is due|closes|должно быть выполнено|закрывается|срок сдачи)\s*$/i;

  function unfold(text) {
    const lines = [];
    for (const raw of text.split(/\r?\n/)) {
      if ((raw.startsWith(" ") || raw.startsWith("\t")) && lines.length) lines[lines.length - 1] += raw.slice(1);
      else lines.push(raw);
    }
    return lines;
  }
  const unescape = (v) => v.replaceAll("\\n", "\n").replaceAll("\\N", "\n").replaceAll("\\,", ",")
    .replaceAll("\\;", ";").replaceAll("\\\\", "\\");

  function parseDt(value, params) {
    value = value.trim();
    let m;
    if (/VALUE=DATE/i.test(params) || /^\d{8}$/.test(value)) {
      m = value.match(/^(\d{4})(\d\d)(\d\d)/);
      if (!m) return null;
      const date = `${m[1]}-${m[2]}-${m[3]}`;
      return { date, time: "23:59", ts: Math.floor(Date.UTC(+m[1], m[2] - 1, +m[3], 23, 59) / 1000) - 6 * 3600 };
    }
    m = value.match(/^(\d{4})(\d\d)(\d\d)T(\d\d)(\d\d)(\d\d)(Z?)$/);
    if (!m) return null;
    const utc = Date.UTC(+m[1], m[2] - 1, +m[3], +m[4], +m[5], +m[6]);
    if (m[7] === "Z") return { ...inTz(new Date(utc)), ts: Math.floor(utc / 1000) };
    // время без Z считаем бишкекским (Moodle AUCA так и экспортирует)
    return { date: `${m[1]}-${m[2]}-${m[3]}`, time: `${m[4]}:${m[5]}`, ts: Math.floor(utc / 1000) - 6 * 3600 };
  }

  function parseIcal(text) {
    const events = [];
    let cur = null;
    for (const line of unfold(text)) {
      if (line === "BEGIN:VEVENT") cur = {};
      else if (line === "END:VEVENT") { if (cur) events.push(cur); cur = null; }
      else if (cur && line.includes(":")) {
        const i = line.indexOf(":");
        const head = line.slice(0, i), value = line.slice(i + 1);
        const j = head.indexOf(";");
        const name = (j < 0 ? head : head.slice(0, j)).toUpperCase();
        cur[name] = [j < 0 ? "" : head.slice(j + 1), value];
      }
    }
    const out = [];
    for (const e of events) {
      const get = (k) => (e[k] || ["", ""])[1];
      const uid = get("UID").trim();
      const summary = unescape(get("SUMMARY")).trim();
      if (!uid || !summary || OPENS.test(summary) || NOT_TASK.test(summary)) continue;
      const due = e.DTSTART ? parseDt(e.DTSTART[1], e.DTSTART[0]) : null;
      if (!due) continue;
      const course = unescape(get("CATEGORIES")).split(",")[0].trim();
      out.push({
        uid,
        title: summary.replace(DUE_SUFFIX, "") || summary,
        description: unescape(get("DESCRIPTION")).trim(),
        course: course || "Moodle",
        due,
        kind: EXAM_WORDS.test(summary) ? "exam" : "hw",
      });
    }
    return out;
  }

  function courseName(category) {
    const s = category.trim().replace(/^\d{4}_(fall|spring|summer|winter)_/i, "").replace(/_\d+$/, "");
    const m = s.match(/\(([^)]+)\)/);
    const teacher = m ? m[1].replace(/[^\p{L}\p{N}_]+/gu, "") : "";
    const code = s.replace(/\(.*?\)/g, "").split("/").pop().replace(/[^\p{L}\p{N}_-]+/gu, "");
    const parts = [code, teacher].filter(Boolean);
    return [parts.join("_") || "Moodle", parts];
  }

  function syncEvents(events) {
    const cutoff = shiftDate(today(), -1);
    const res = { new: 0, updated: 0 };
    for (const ev of events) {
      if (ev.due.date < cutoff) continue;
      let sid = subjectByCourse(ev.course);
      if (sid == null) {
        const [name, codes] = courseName(ev.course);
        sid = (byName(name) || addSubject(name)).id;
        codes.forEach((c) => addCode(sid, c));
      }
      const host = ev.uid.includes("@") ? ev.uid.split("@")[1] : "";
      const status = upsertExternal(ev.uid, sid, ev.kind, ev.due.date, ev.title, {
        details: ev.description || "", due_time: ev.due.time, source: "moodle",
        link: host ? `https://${host}/calendar/view.php?view=day&time=${ev.due.ts}` : null,
      });
      if (status !== "same") res[status]++;
    }
    return res;
  }

  function checkUrl(url) {
    url = (url || "").trim();
    if (!url.startsWith("https://")) throw new Error("Ссылка должна начинаться с https://");
    if (!url.includes("export_execute.php") || !url.includes("authtoken=")) {
      throw new Error("Это не ссылка экспорта календаря. Нужна ссылка вида …/calendar/export_execute.php?…authtoken=…");
    }
    return url;
  }

  async function fetchIcal(url) {
    let r;
    try {
      r = await fetch("/api/ical", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ url }),
      });
    } catch { throw new Error("Нет интернета — попробуй ещё раз"); }
    const text = await r.text();
    if (!r.ok || !text.includes("BEGIN:VCALENDAR")) {
      let msg = "Не получилось открыть ссылку — проверь, что скопировал её целиком";
      try { msg = JSON.parse(text).error || msg; } catch { /* не JSON */ }
      throw new Error(msg);
    }
    return text;
  }

  async function syncNow() {
    const url = data().settings.moodle_url;
    if (!url) throw new Error("e-Course не подключён: вставь ссылку в Настройках");
    const res = syncEvents(parseIcal(await fetchIcal(url)));
    data().settings.last_sync = Date.now();
    save();
    return res;
  }

  // ---------- маршруты (как в server.py) ----------
  function need(body, key) {
    const v = String(body[key] ?? "").trim();
    if (!v) throw new Error(`Не заполнено поле: ${key}`);
    return v;
  }

  async function call(method, path, body = {}) {
    data();
    let m;
    const done = () => { save(); return state(); };

    if (method === "GET" && path === "/api/state") return state();

    if (method === "POST" && path === "/api/subjects") {
      if (!addSubject(need(body, "name").replace(/\s+/g, "_"))) throw new Error("Такой предмет уже есть");
      return done();
    }
    if ((m = path.match(/^\/api\/subjects\/(\d+)$/)) && method === "DELETE") { deleteSubject(+m[1]); return done(); }
    if ((m = path.match(/^\/api\/subjects\/(\d+)\/rename$/)) && method === "POST") {
      const name = need(body, "name").replace(/\s+/g, "_");
      const other = byName(name);
      if (other && other.id !== +m[1]) throw new Error("Предмет с таким названием уже есть");
      const s = data().subjects.find((x) => x.id === +m[1]);
      if (s) s.name = name;
      return done();
    }
    if (method === "POST" && path === "/api/classes") {
      const weekday = Number(need(body, "weekday")), time = need(body, "time");
      if (!(weekday >= 0 && weekday <= 6) || !/^\d\d:\d\d$/.test(time)) throw new Error("Неверный день или время");
      data().classes.push({ id: newId(), subject_id: Number(need(body, "subject_id")), weekday, time, room: String(body.room || "").trim() });
      return done();
    }
    if ((m = path.match(/^\/api\/classes\/(\d+)$/)) && method === "DELETE") {
      data().classes = data().classes.filter((c) => c.id !== +m[1]);
      return done();
    }
    if (method === "POST" && path === "/api/tasks") {
      const kind = need(body, "kind"), due = need(body, "due");
      if (!["hw", "exam"].includes(kind) || !/^\d{4}-\d\d-\d\d$/.test(due)) throw new Error("Неверные данные задания");
      data().tasks.push({ id: newId(), subject_id: Number(need(body, "subject_id")), kind, due, text: need(body, "text"), done: 0, uid: null });
      return done();
    }
    if ((m = path.match(/^\/api\/tasks\/(\d+)\/(done|undone)$/)) && method === "POST") {
      const t = task(+m[1]);
      if (t) t.done = m[2] === "done" ? 1 : 0;
      return done();
    }
    if ((m = path.match(/^\/api\/tasks\/(\d+)\/notes$/)) && method === "POST") {
      const t = task(+m[1]);
      if (t) t.notes = String(body.notes || "").slice(0, 5000);
      return done();
    }
    if ((m = path.match(/^\/api\/tasks\/(\d+)$/)) && method === "DELETE") {
      const t = task(+m[1]);
      // задания из e-Course закрываем, а не удаляем — иначе синхронизация вернёт их
      if (t && t.uid) t.done = 1;
      else data().tasks = data().tasks.filter((x) => x.id !== +m[1]);
      return done();
    }
    if (method === "POST" && path === "/api/settings") {
      const extra = {};
      if ("moodle_url" in body) {
        const url = String(body.moodle_url || "").trim();
        if (url) {
          const text = await fetchIcal(checkUrl(url));
          data().settings.moodle_url = url;
          extra.synced = syncEvents(parseIcal(text));
          data().settings.last_sync = Date.now();
        } else {
          delete data().settings.moodle_url;
        }
      }
      return { ...done(), ...extra };
    }
    if (method === "POST" && path === "/api/sync") {
      const synced = await syncNow();
      return { ...state(), synced };
    }
    throw new Error("Нет такого метода");
  }

  // При открытии приложения: если e-Course подключён и давно не обновлялся — обновить в фоне.
  async function autoSync() {
    const s = data().settings;
    if (!s.moodle_url || Date.now() - (s.last_sync || 0) < SYNC_EVERY_MS) return false;
    try { const r = await syncNow(); return r.new + r.updated > 0; }
    catch { return false; }
  }

  function exportJSON() { return JSON.stringify({ app: "auca-tracker", version: 1, data: data() }, null, 1); }
  function importJSON(text) {
    const obj = JSON.parse(text);
    const d = obj && obj.app === "auca-tracker" ? obj.data : null;
    if (!d || !Array.isArray(d.subjects) || !Array.isArray(d.tasks)) throw new Error("Это не файл резервной копии AUCA Tracker");
    D = { ...empty(), ...d };
    save();
  }
  function reset() { D = empty(); save(); }

  return { call, autoSync, exportJSON, importJSON, reset, _test: { parseIcal, courseName, syncEvents, state, data } };
})();
