// Проверка браузерной версии (web/localapi.js) — те же случаи, что в test_moodle.py.
// Запуск: node test_localapi.mjs
import assert from "node:assert/strict";
import fs from "node:fs";
import vm from "node:vm";

// объекты из vm-контекста — из другого «мира», сравниваем их как обычный JSON
const same = (actual, expected) => assert.deepEqual(JSON.parse(JSON.stringify(actual)), expected);

function load(fetchImpl) {
  const store = new Map();
  const ctx = vm.createContext({
    localStorage: { getItem: (k) => store.get(k) ?? null, setItem: (k, v) => store.set(k, String(v)) },
    fetch: fetchImpl, Intl, Date, JSON, Math, Object, Array, String, Number, Boolean, Error, Map, Promise, console,
  });
  vm.runInContext(fs.readFileSync(new URL("./web/localapi.js", import.meta.url), "utf8") + "\nthis.LocalAPI = LocalAPI;", ctx);
  return ctx.LocalAPI;
}

const ICS = [
  "BEGIN:VCALENDAR",
  "BEGIN:VEVENT", "UID:1@ecourse.auca.kg", "SUMMARY:Attendance C21C",
  "CATEGORIES:2026_Fall_HUM/SS260(Ivanova)", "DTSTART:20991123T045000Z", "END:VEVENT",
  "BEGIN:VEVENT", "UID:2@ecourse.auca.kg", "SUMMARY:WF 11 Science Fiction is due",
  "DESCRIPTION:If machines become more intelligent than humans\\, what should b",
  "\te our role?\\nYour initial post should be 300 words",
  "CATEGORIES:2026_Fall_HUM/SS260(Ivanova)_2", "DTSTART:20991123T150000Z", "END:VEVENT",
  "BEGIN:VEVENT", "UID:3@ecourse.auca.kg", "SUMMARY:Quiz 3 opens", "CATEGORIES:MATH 120", "DTSTART:20991121T030000Z", "END:VEVENT",
  "BEGIN:VEVENT", "UID:4@ecourse.auca.kg", "SUMMARY:Quiz 3 closes", "CATEGORIES:MATH 120", "DTSTART:20991122T175900Z", "END:VEVENT",
  "BEGIN:VEVENT", "UID:5@ecourse.auca.kg", "SUMMARY:Old homework is due", "CATEGORIES:CS-110", "DTSTART:20201001T175900Z", "END:VEVENT",
  "END:VCALENDAR",
].join("\r\n");

let calls = 0;
const api = load(async (path, opts) => {
  calls++;
  assert.equal(path, "/api/ical");
  assert.equal(opts.method, "POST");
  return { ok: true, text: async () => ICS };
});
const t = api._test;

// разбор
const evs = t.parseIcal(ICS);
same(evs.map((e) => e.uid), ["2@ecourse.auca.kg", "4@ecourse.auca.kg", "5@ecourse.auca.kg"]);
const wf = evs[0];
assert.equal(wf.title, "WF 11 Science Fiction");
assert.ok(wf.description.startsWith("If machines become more intelligent than humans, what should be our role?"));
same([wf.due.date, wf.due.time], ["2099-11-23", "21:00"]); // UTC → Бишкек (+6)
assert.equal(evs[1].kind, "exam");
same(t.courseName("2026_Fall_HUM/SS260(Ivanova)_2"), ["SS260_Ivanova", ["SS260", "Ivanova"]]);
same(t.courseName("ENG-101"), ["ENG-101", ["ENG-101"]]);

// неверная ссылка — без запроса в сеть
await assert.rejects(api.call("POST", "/api/settings", { moodle_url: "https://ecourse.auca.kg/my/" }), /не ссылка экспорта/);
assert.equal(calls, 0);

// подключение: задания импортируются сразу, старьё нет
const URL_OK = "https://ecourse.auca.kg/calendar/export_execute.php?userid=1&authtoken=x&preset_what=all";
let r = await api.call("POST", "/api/settings", { moodle_url: URL_OK });
same(r.synced, { new: 2, updated: 0 });
assert.equal(r.tasks.length, 2);
same(r.subjects.map((s) => s.name).sort(), ["MATH120", "SS260_Ivanova"]);
assert.equal(r.settings.moodle_set, true);
assert.ok(!JSON.stringify(r).includes("authtoken")); // ссылку целиком приложению не показываем

// повтор без дублей; заметки и «сделано» сохраняются; удаление moodle-задания = закрытие
const wfTask = r.tasks.find((x) => x.uid === "2@ecourse.auca.kg");
assert.ok(wfTask.link.startsWith("https://ecourse.auca.kg/calendar/view.php?view=day&time="));
await api.call("POST", `/api/tasks/${wfTask.id}/notes`, { notes: "мой план" });
r = await api.call("POST", "/api/sync");
same(r.synced, { new: 0, updated: 0 });
assert.equal(r.tasks.find((x) => x.id === wfTask.id).notes, "мой план");
r = await api.call("DELETE", `/api/tasks/${wfTask.id}`);
assert.equal(r.tasks.length, 1);
r = await api.call("POST", "/api/sync");
assert.equal(r.tasks.length, 1);

// переименованный предмет продолжает получать задания своего курса
const ss = r.subjects.find((s) => s.name === "SS260_Ivanova");
await api.call("POST", `/api/subjects/${ss.id}/rename`, { name: "Challenges 21" });
assert.equal(t.syncEvents(t.parseIcal(ICS.replace("UID:2@", "UID:9@"))).new, 1);
r = await api.call("GET", "/api/state");
assert.equal(r.tasks.find((x) => x.uid === "9@ecourse.auca.kg").subject, "Challenges_21");

// свои предметы, пары, задания; резервная копия
r = await api.call("POST", "/api/subjects", { name: "Ethics" });
const eth = r.subjects.find((s) => s.name === "Ethics").id;
await assert.rejects(api.call("POST", "/api/subjects", { name: "ethics" }), /уже есть/);
await api.call("POST", "/api/classes", { subject_id: eth, weekday: 1, time: "12:45", room: "NC/309V" });
r = await api.call("POST", "/api/tasks", { subject_id: eth, kind: "hw", due: "2099-12-01", text: "Journal" });
assert.equal(r.classes[0].subject, "Ethics");
const backup = api.exportJSON();
api.reset();
assert.equal((await api.call("GET", "/api/state")).tasks.length, 0);
api.importJSON(backup);
assert.equal((await api.call("GET", "/api/state")).tasks.length, 3);
assert.throws(() => api.importJSON('{"hello":1}'), /не файл резервной копии/);
r = await api.call("DELETE", `/api/subjects/${eth}`);
assert.ok(!r.classes.length && !r.tasks.some((x) => x.subject_id === eth));

console.log("localapi: all checks passed");
