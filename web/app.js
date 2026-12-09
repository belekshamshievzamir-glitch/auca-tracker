"use strict";

// ---------- storage (может быть недоступно в приватном режиме) ----------
const store = {
  get(k) { try { return localStorage.getItem(k); } catch { return null; } },
  set(k, v) { try { localStorage.setItem(k, v); } catch { /* ignore */ } },
};

// ---------- state ----------
let S = { today: null, subjects: [], classes: [], tasks: [], moodle: false, settings: {} };
let view = store.get("view") || "today";
let loaded = false; // пока данные не пришли, не показываем «Добро пожаловать» — иначе кажется, что всё стёрлось
let weekOffset = 0;

const $ = (s, el = document) => el.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

// ---------- dates ----------
const DOW = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"];
const DOW_FULL = ["Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье"];
const MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря"];
const parse = (s) => { const [y, m, d] = s.split("-").map(Number); return new Date(y, m - 1, d); };
const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const addDays = (d, n) => { const x = new Date(d); x.setDate(x.getDate() + n); return x; };
const wd = (d) => (d.getDay() + 6) % 7; // Пн = 0
const today = () => parse(S.today || iso(new Date()));
const diffDays = (a, b) => Math.round((parse(iso(a)) - parse(iso(b))) / 864e5);
const short = (d) => `${DOW[wd(d)]}, ${String(d.getDate()).padStart(2, "0")}.${String(d.getMonth() + 1).padStart(2, "0")}`;
const long = (d) => `${DOW_FULL[wd(d)]}, ${d.getDate()} ${MONTHS[d.getMonth()]}`;
function plural(n, one, few, many) {
  const m10 = n % 10, m100 = n % 100;
  if (m10 === 1 && m100 !== 11) return one;
  if (m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14)) return few;
  return many;
}
function rel(dueIso) {
  const n = diffDays(parse(dueIso), today());
  if (n < 0) return { text: `просрочено ${-n} ${plural(-n, "день", "дня", "дней")}`, urgent: true };
  if (n === 0) return { text: "сегодня", urgent: true };
  if (n === 1) return { text: "завтра", urgent: true };
  if (n < 7) return { text: `через ${n} ${plural(n, "день", "дня", "дней")}`, urgent: false };
  return { text: short(parse(dueIso)), urgent: false };
}

// ---------- subjects ----------
const COLORS = {
  designthinking: "#e8688a", challenges21: "#3b6fd8", geography: "#1fa4a4", basketball: "#f08a3c",
  ethics: "#d9546b", entrepreneurship: "#8b6fe0", kyrgyz: "#e0b020", sciences: "#46a6e6",
};
const PALETTE = ["#3b6fd8", "#1fa4a4", "#8b6fe0", "#f08a3c", "#e8688a", "#e0b020", "#46a6e6", "#4caf6a"];
const color = (name, id) => COLORS[String(name).toLowerCase()] || PALETTE[(id || 0) % PALETTE.length];
const pretty = (name) => String(name).replace(/([a-zа-яё])([A-ZА-ЯЁ0-9])/g, "$1 $2").replace(/_/g, " ");
const subjById = (id) => S.subjects.find((s) => s.id === id);
const chip = (name, id) => `<span class="chip" style="--c:${color(name, id)}">${esc(pretty(name))}</span>`;
const classesOn = (d) => S.classes.filter((c) => c.weekday === wd(d)).sort((a, b) => a.time.localeCompare(b.time));
const tasksDue = (d) => S.tasks.filter((t) => t.due === iso(d));
const KIND = { hw: "ДЗ", exam: "Экзамен" };

function nextClassDate(subjectId) {
  const t = today();
  for (let i = 1; i <= 7; i++) {
    const d = addDays(t, i);
    if (S.classes.some((c) => c.subject_id === subjectId && c.weekday === wd(d))) return d;
  }
  return null;
}

// ---------- api ----------
const LOCAL = window.AUCA_MODE === "local"; // сайт на Netlify: данные в браузере (localapi.js)
async function api(method, path, body) {
  if (LOCAL) return LocalAPI.call(method, path, body ? JSON.parse(JSON.stringify(body)) : {});
  const res = await fetch(path, {
    method,
    signal: AbortSignal.timeout ? AbortSignal.timeout(20000) : undefined,
    headers: { "Content-Type": "application/json", "X-PIN": store.get("pin") || "" },
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (res.status === 401) { showPin(); throw new Error("PIN"); }
  if (!res.ok) throw new Error(data.error || `Ошибка ${res.status}`);
  return data;
}
async function load() {
  try {
    S = await api("GET", "/api/state");
    loaded = true;
    render();
    if (LOCAL && (await LocalAPI.autoSync())) { S = await api("GET", "/api/state"); render(); toast("e-Course: появились новые задания"); }
  } catch (e) {
    if (e.message !== "PIN") $("#view").innerHTML = `<div class="card alert"><h3>Нет связи с сервером</h3><p class="muted">Твои данные в сохранности. Проверь, что на телефоне включён Tailscale и есть интернет, и нажми «Повторить».<br>${esc(e.message)}</p><button class=\"btn primary\" onclick=\"location.reload()\">Повторить</button><p></p></div>`;
  }
}
async function mutate(method, path, body) {
  S = { ...S, ...(await api(method, path, body)) };
  render();
}

// ---------- pieces ----------
const CHECK_SVG = `<svg viewBox="0 0 24 24"><path d="m5 12.5 4.5 4.5L19 7.5"/></svg>`;
const X_SVG = `<svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6 6 18"/></svg>`;

function taskRow(t, { showDue = true } = {}) {
  const r = rel(t.due);
  return `<div class="task">
    <button class="check" data-done="${t.id}" aria-label="Отметить сделанным">${CHECK_SVG}</button>
    <div class="task-body" data-open="${t.id}" role="button" tabindex="0" aria-label="Подробнее: ${esc(t.text)}">
      <div class="task-text">${esc(t.text)}${t.due_time ? ` <span class="time-tag">до ${esc(t.due_time)}</span>` : ""}</div>
      <div class="task-meta">
        ${chip(t.subject, t.subject_id)}
        ${t.kind === "exam" ? `<span class="badge exam">${KIND.exam}</span>` : ""}
        ${showDue ? `<span class="due ${r.urgent ? "urgent" : ""}">${esc(r.text)}</span>` : ""}
      </div>
    </div>
    <button class="icon-btn" data-del="${t.id}" aria-label="Удалить">${X_SVG}</button>
  </div>`;
}

function classRow(c, d, { withTasks = true, nowMin = null } = {}) {
  const related = withTasks
    ? S.tasks.filter((t) => t.subject_id === c.subject_id && diffDays(parse(t.due), d) >= 0 && diffDays(parse(t.due), d) <= 7)
    : [];
  const [h, m] = c.time.split(":").map(Number);
  const past = nowMin !== null && h * 60 + m + 75 < nowMin;
  return `<div class="cls">
    <div class="time ${past ? "past" : ""}">${c.time}</div>
    <div class="info ${past ? "past" : ""}">
      <div class="name"><span class="dot" style="--c:${color(c.subject, c.subject_id)}"></span>${esc(pretty(c.subject))}</div>
      ${c.room ? `<div class="room">${esc(c.room)}</div>` : ""}
      ${related.map((t) => `<div class="sub-task link" data-open="${t.id}">↳ <b>${t.kind === "exam" ? "Экзамен: " : ""}${esc(t.text)}</b>, ${esc(rel(t.due).text)}</div>`).join("")}
    </div>
  </div>`;
}

const card = (title, body, cls = "") => `<div class="card ${cls}"><h3>${title}</h3>${body}</div>`;
const list = (items, fn, empty) => (items.length ? items.map(fn).join("") : `<p class="empty">${empty}</p>`);

// ---------- views ----------
function viewWelcome() {
  const st = S.settings || {};
  const step = (done, text, btn) => `<li class="${done ? "ok" : ""}"><span>${text}</span>${done ? "" : btn}</li>`;
  return `<div class="card hero">
    <div class="big"><span class="hl">Добро пожаловать</span></div>
    <p class="where">Здесь будут твои пары, домашки и дедлайны. Настрой за пару минут, всё прямо в приложении:</p>
    <ol class="steps checklist">
      ${step(st.moodle_set, "Подключи e-Course: дедлайны будут появляться сами", `<button class="btn primary" data-view="settings">Подключить</button>`)}
      ${step(S.classes.length > 0, "Добавь предметы и время пар", `<button class="btn" data-view="subjects">Добавить</button>`)}
      ${LOCAL ? "" : step(st.bot_set && st.telegram_linked, "Напоминания в Telegram (по желанию)", `<button class="btn" data-view="settings">Настроить</button>`)}
    </ol>
  </div>`;
}

function viewToday() {
  if (!S.subjects.length && !S.tasks.length) return viewWelcome();
  const t = today(), tm = addDays(t, 1);
  const now = new Date();
  const nowMin = iso(now) === iso(t) ? now.getHours() * 60 + now.getMinutes() : null;

  const overdue = S.tasks.filter((x) => x.due < iso(t));
  const todayCls = classesOn(t);
  const dueToday = tasksDue(t);
  const tmCls = classesOn(tm);
  const dueTm = tasksDue(tm);
  const examsSoon = S.tasks.filter((x) => x.kind === "exam" && diffDays(parse(x.due), t) >= 2 && diffDays(parse(x.due), t) <= 7);

  // ближайшая пара: сегодня (ещё не закончилась) или в следующие дни
  let next = null, nextDay = null;
  for (let i = 0; i < 8 && !next; i++) {
    const d = addDays(t, i);
    next = classesOn(d).find((c) => {
      if (i > 0 || nowMin === null) return true;
      const [h, m] = c.time.split(":").map(Number);
      return h * 60 + m + 75 > nowMin;
    }) || null;
    if (next) nextDay = i;
  }

  const parts = [];
  if (next) {
    const [h, m] = next.time.split(":").map(Number);
    let when;
    if (nextDay === 0) {
      const mins = h * 60 + m - nowMin;
      when = mins <= 0 ? "Идёт сейчас" : `Начнётся через <span class="countdown">${mins >= 60 ? `${Math.floor(mins / 60)} ч ${mins % 60} мин` : `${mins} мин`}</span>`;
    } else {
      const d = addDays(t, nextDay);
      when = nextDay === 1 ? `Завтра в ${next.time}` : `${DOW_FULL[wd(d)]}, ${next.time}`;
    }
    const prep = S.tasks.filter((x) => x.subject_id === next.subject_id && diffDays(parse(x.due), addDays(t, nextDay)) <= 0);
    parts.push(`<div class="card hero">
      <div class="eyebrow">Следующая пара</div>
      <div class="big"><span class="hl">${esc(pretty(next.subject))}</span></div>
      <div class="where">${when}${next.room ? `, аудитория ${esc(next.room)}` : ""}</div>
      ${prep.map((x) => `<div class="sub-task link" data-open="${x.id}">К ней: <b>${esc(x.text)}</b></div>`).join("")}
    </div>`);
  }
  if (overdue.length) parts.push(card("Просрочено", list(overdue, (x) => taskRow(x)), "alert"));

  const todayBody =
    (todayCls.length ? todayCls.map((c) => classRow(c, t, { nowMin })).join("") : `<p class="empty">Сегодня пар нет.</p>`) +
    (dueToday.length ? `<h3 style="margin:14px 0 2px">Сдать сегодня</h3>${dueToday.map((x) => taskRow(x, { showDue: false })).join("")}` : "");
  const tmBody =
    (dueTm.length ? `<h3 style="margin:0 0 2px">Сдать</h3>${dueTm.map((x) => taskRow(x, { showDue: false })).join("")}` : "") +
    (tmCls.length
      ? `<h3 style="margin:${dueTm.length ? "14px" : "0"} 0 2px">Подготовься к парам</h3>${tmCls.map((c) => classRow(c, tm)).join("")}`
      : `<p class="empty">Пар нет, можно отдохнуть.</p>`);

  parts.push(`<div class="grid two">
    ${card(`Сегодня <small>${short(t)}</small>`, todayBody)}
    <div class="grid">
      ${card(`Завтра <small>${short(tm)}</small>`, tmBody)}
      ${examsSoon.length ? card("Скоро экзамены", list(examsSoon, (x) => taskRow(x))) : ""}
    </div>
  </div>`);
  return `<div class="grid">${parts.join("")}</div>`;
}

function viewWeek() {
  const t = today();
  const monday = addDays(t, -wd(t) + weekOffset * 7);
  const days = [...Array(7)].map((_, i) => addDays(monday, i));
  const shown = days.filter((d, i) => i < 5 || classesOn(d).length || tasksDue(d).length);
  const sunday = days[6];
  const label = weekOffset === 0 ? "Эта неделя" : weekOffset === 1 ? "Следующая неделя" : weekOffset === -1 ? "Прошлая неделя" : "";
  return `<div class="week-head">
      <button class="btn" data-week="-1" aria-label="Предыдущая неделя">‹</button>
      <div class="label">${label} <span class="muted">${String(monday.getDate()).padStart(2, "0")}.${String(monday.getMonth() + 1).padStart(2, "0")} – ${String(sunday.getDate()).padStart(2, "0")}.${String(sunday.getMonth() + 1).padStart(2, "0")}</span></div>
      ${weekOffset !== 0 ? `<button class="btn" data-week="0">Сегодня</button>` : ""}
      <button class="btn" data-week="1" aria-label="Следующая неделя">›</button>
    </div>
    <div class="week" style="--cols:${shown.length}">
      ${shown.map((d) => {
        const cls = classesOn(d), due = tasksDue(d);
        return `<div class="day ${iso(d) === iso(t) ? "today" : ""}">
          <div class="day-title">${DOW[wd(d)]} <small>${d.getDate()} ${MONTHS[d.getMonth()].slice(0, 3)}</small></div>
          ${due.map((x) => `<div class="pin-task ${x.kind}" data-open="${x.id}" role="button" tabindex="0">📌 ${esc(pretty(x.subject))}: ${esc(x.text)}</div>`).join("")}
          ${cls.map((c) => `<div class="block" style="--c:${color(c.subject, c.subject_id)}"><div class="t">${c.time}${c.room ? " · " + esc(c.room) : ""}</div><div class="n" lang="en">${esc(pretty(c.subject))}</div></div>`).join("")}
          ${!cls.length && !due.length ? `<p class="empty">Свободно</p>` : ""}
        </div>`;
      }).join("")}
    </div>`;
}

function viewTasks() {
  const t = iso(today()), week = iso(addDays(today(), 7));
  const overdue = S.tasks.filter((x) => x.due < t);
  const soon = S.tasks.filter((x) => x.due >= t && x.due <= week);
  const later = S.tasks.filter((x) => x.due > week);
  if (!S.tasks.length) return card("Всё сделано", `<p class="empty">Новое задание можно добавить кнопкой «+».</p>`);
  return `<div class="grid">
    ${overdue.length ? card("Просрочено", list(overdue, (x) => taskRow(x)), "alert") : ""}
    ${card("Ближайшие 7 дней", list(soon, (x) => taskRow(x), "На этой неделе сдавать нечего."))}
    ${later.length ? card("Позже", list(later, (x) => taskRow(x))) : ""}
  </div>`;
}

function viewSubjects() {
  const byS = (id) => S.classes.filter((c) => c.subject_id === id);
  return `<div class="grid">
    <form class="card add-subject" data-form="subject">
      <input name="name" placeholder="Новый предмет, например Statistics" required autocomplete="off">
      <button class="btn primary">Добавить</button>
    </form>
    <div class="grid two">
    ${S.subjects.map((s) => `<div class="card subj">
      <div class="row">
        <div class="title"><span class="dot" style="--c:${color(s.name, s.id)}"></span>${esc(pretty(s.name))}</div>
        <span class="muted">${S.tasks.filter((x) => x.subject_id === s.id).length} зад.</span>
        <button class="icon-btn" data-rename-subject="${s.id}" aria-label="Переименовать предмет"><svg viewBox="0 0 24 24"><path d="M4 20h4L19 9l-4-4L4 16v4ZM13.5 6.5l4 4"/></svg></button>
        <button class="icon-btn" data-del-subject="${s.id}" aria-label="Удалить предмет"><svg viewBox="0 0 24 24"><path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/></svg></button>
      </div>
      <ul>${byS(s.id).map((c) => `<li><span>${DOW[c.weekday]} ${c.time}${c.room ? " · " + esc(c.room) : ""}</span><button class="icon-btn" data-del-class="${c.id}" aria-label="Удалить пару">${X_SVG}</button></li>`).join("") || `<li><span>Пар нет</span></li>`}</ul>
      <details><summary>+ Пара</summary>
        <form class="inline-form" data-form="class" data-subject="${s.id}">
          <select name="weekday">${DOW.map((d, i) => `<option value="${i}">${DOW_FULL[i]}</option>`).join("")}</select>
          <input name="time" type="time" required value="10:50">
          <input name="room" placeholder="Аудитория" style="grid-column:1/-1">
          <button class="btn">Сохранить</button>
        </form>
      </details>
    </div>`).join("")}
    </div>
  </div>`;
}

function viewSettings() {
  const st = S.settings || {};
  const badge = (on, yes = "подключено", no = "не настроено") => `<span class="badge${on ? " on" : ""}">${on ? yes : no}</span>`;
  const bot = st.bot_username ? `@${esc(st.bot_username)}` : "твой бот";
  const botLink = st.bot_username ? `https://t.me/${encodeURIComponent(st.bot_username)}` : "";
  return `<div class="grid settings">
    <section class="card">
      <h3>e-Course (Moodle) ${badge(st.moodle_set)}</h3>
      <p class="muted">${st.moodle_set
        ? `Дедлайны подтягиваются сами с ${esc(st.moodle_host)} ${LOCAL ? "при открытии приложения (раз в 3 часа)" : "каждые 3 часа"}. Кнопка Moodle сверху — обновить сейчас.`
        : "Вставь ссылку на свой календарь, и все дедлайны из e-Course будут появляться здесь сами."}</p>
      <details${st.moodle_set ? "" : " open"}><summary>Где взять ссылку</summary>
        <ol class="steps">
          <li>Открой в e-Course <a href="https://ecourse.auca.kg/calendar/export.php" target="_blank" rel="noopener">Календарь → Экспорт календаря</a>.</li>
          <li>Выбери <b>«Все курсы»</b> и <b>«Недавние и следующие 60 дней»</b>.</li>
          <li>Нажми <b>«Получить URL календаря»</b> и скопируй ссылку.</li>
          <li>Вставь её сюда. Ссылка личная — никому её не показывай.</li>
        </ol>
      </details>
      <form class="set-form" data-form="moodle">
        <input name="url" type="url" inputmode="url" placeholder="https://ecourse.auca.kg/calendar/export_execute.php?…" autocomplete="off" required>
        <button class="btn primary">${st.moodle_set ? "Заменить" : "Подключить"}</button>
      </form>
      ${st.moodle_set ? `<button class="btn ghost danger" data-off="moodle_url">Отключить e-Course</button>` : ""}
    </section>

    <section class="card">
      <h3>Расписание ${badge(S.classes.length > 0, `${S.classes.length} ${plural(S.classes.length, "пара", "пары", "пар")}`, "пусто")}</h3>
      <p class="muted">Предметы и время пар. Предметы из e-Course появляются сами, тебе остаётся добавить дни и время.</p>
      <div><button class="btn" data-view="subjects">Открыть «Предметы»</button></div>
    </section>

    ${LOCAL ? viewLocalData() : `<section class="card">
      <h3>Telegram ${badge(st.bot_set && st.telegram_linked, "подключено", st.bot_set ? "нажми Start" : "выключено")}</h3>
      ${!st.bot_set ? `<p class="muted">Бот присылает напоминания утром и вечером и пишет, когда появилось новое задание.</p>
        <ol class="steps">
          <li>Открой <a href="https://t.me/BotFather" target="_blank" rel="noopener">@BotFather</a> в Telegram и отправь <b>/newbot</b>.</li>
          <li>Придумай имя и username (должен заканчиваться на <b>bot</b>).</li>
          <li>Скопируй токен из ответа — длинная строка вида <code>1234567890:AAH…</code> — и вставь сюда.</li>
        </ol>`
      : !st.telegram_linked ? `<p class="muted">Последний шаг: открой ${bot} и нажми <b>Start</b>. Бот запомнит тебя как владельца.</p>
        ${botLink ? `<div><a class="btn primary" href="${botLink}" target="_blank" rel="noopener">Открыть ${bot}</a></div>` : ""}`
      : `<p class="muted">Напоминания приходят от ${bot}.</p>
        <div class="row-btns"><button class="btn" data-tg-test>Отправить тест</button>${botLink ? `<a class="btn" href="${botLink}" target="_blank" rel="noopener">Открыть бота</a>` : ""}</div>`}
      ${st.bot_set ? `<details><summary>Заменить токен</summary>` : ""}
      <form class="set-form" data-form="bot">
        <input name="token" placeholder="Токен от @BotFather" autocomplete="off" autocapitalize="off" spellcheck="false" required>
        <button class="btn${st.bot_set ? "" : " primary"}">Сохранить</button>
      </form>
      ${st.bot_set ? `</details><button class="btn ghost danger" data-off="bot_token">Выключить Telegram</button>` : ""}
    </section>

    <section class="card">
      <h3>Напоминания</h3>
      <form class="set-form times" data-form="times">
        <label>Утром — что сегодня<input name="morning" type="time" required value="${esc(st.morning_time || "08:00")}"></label>
        <label>Вечером — что завтра<input name="evening" type="time" required value="${esc(st.evening_time || "20:00")}"></label>
        <button class="btn">Сохранить время</button>
      </form>
    </section>

    <section class="card">
      <h3>PIN для входа ${badge(st.pin_set, "включён", "выключен")}</h3>
      <p class="muted">Спрашивается при входе с нового устройства. Нужен, если приложение открыто в общей Wi-Fi.</p>
      <form class="set-form" data-form="pin">
        <input name="pin" type="password" inputmode="numeric" pattern="[0-9]{4,8}" placeholder="${st.pin_set ? "Новый PIN" : "От 4 до 8 цифр"}" autocomplete="new-password" required>
        <button class="btn">${st.pin_set ? "Сменить" : "Включить"}</button>
      </form>
      ${st.pin_set ? `<button class="btn ghost danger" data-off="app_pin">Убрать PIN</button>` : ""}
    </section>`}
  </div>`;
}

function viewLocalData() {
  return `<section class="card">
      <h3>Твои данные</h3>
      <p class="muted">Всё хранится только в этом браузере на этом устройстве: никто, кроме тебя, их не видит.
        Ссылка e-Course уходит на сервер только чтобы скачать календарь и нигде не сохраняется.</p>
      <p class="muted">Чтобы перенести данные на другое устройство или не потерять их, сохрани копию.</p>
      <div class="row-btns">
        <button class="btn" data-export>Сохранить копию</button>
        <label class="btn file-btn">Загрузить копию<input type="file" accept="application/json,.json" data-import hidden></label>
      </div>
      <button class="btn ghost danger" data-reset>Удалить все данные</button>
    </section>`;
}

// ---------- render ----------
const VIEWS = {
  today: ["Сегодня", () => long(today()), viewToday],
  week: ["Неделя", () => "Расписание и дедлайны", viewWeek],
  tasks: ["Задания", () => `${S.tasks.length} ${plural(S.tasks.length, "незакрытое", "незакрытых", "незакрытых")}`, viewTasks],
  subjects: ["Предметы", () => "Расписание пар", viewSubjects],
  settings: ["Настройки", () => "e-Course, Telegram, напоминания", viewSettings],
};
function render() {
  if (!VIEWS[view]) view = "today";
  const [title, sub, fn] = VIEWS[view];
  $("#title").textContent = title;
  $("#subtitle").textContent = sub();
  $("#view").innerHTML = loaded || view === "settings" ? fn() : `<p class="muted" style="padding:24px 0">Загружаю…</p>`;
  document.querySelectorAll(".nav-btn").forEach((b) => b.classList.toggle("active", b.dataset.view === view));
  $("#syncBtn").hidden = !S.moodle;
  $("#settingsBtn").classList.toggle("active", view === "settings");
  const navBtn = $(`.nav-btn[data-view="${view}"]`);
  drop.classList.toggle("off", !navBtn);
  moveDrop(navBtn);
}

// ---------- Liquid Glass: капля выбора ----------
const nav = $("#nav"), drop = $("#drop");
let dropAt = null;
function moveDrop(btn, { stretch = true } = {}) {
  if (!btn) return;
  const vertical = getComputedStyle(nav).flexDirection === "column";
  const set = (k, v) => drop.style.setProperty(k, v);
  set("--x", btn.offsetLeft + "px");
  set("--y", btn.offsetTop + "px");
  set("--w", btn.offsetWidth + "px");
  set("--h", btn.offsetHeight + "px");
  if (stretch && dropAt && dropAt !== btn) {
    // капля вытягивается по ходу движения и пружинит обратно
    set("--sx", vertical ? "0.96" : "1.18");
    set("--sy", vertical ? "1.15" : "0.9");
    clearTimeout(moveDrop.t);
    moveDrop.t = setTimeout(() => { set("--sx", "1"); set("--sy", "1"); }, 170);
  }
  dropAt = btn;
  requestAnimationFrame(() => drop.classList.add("ready"));
}
window.addEventListener("resize", () => moveDrop(dropAt, { stretch: false }));

// провести пальцем по меню — капля едет за пальцем, отпустил — раздел открылся
let drag = null;
const btnAt = (x, y) => {
  const el = document.elementFromPoint(x, y);
  return el && el.closest(".nav-btn");
};
nav.addEventListener("pointerdown", (e) => {
  if (getComputedStyle(nav).flexDirection === "column") return;
  drag = { moved: false, start: e.clientX };
});
nav.addEventListener("pointermove", (e) => {
  if (!drag) return;
  if (!drag.moved && Math.abs(e.clientX - drag.start) < 8) return;
  drag.moved = true;
  nav.classList.add("dragging");
  const r = nav.getBoundingClientRect();
  const b = btnAt(Math.min(Math.max(e.clientX, r.left + 6), r.right - 6), r.top + r.height / 2);
  if (b && b !== dropAt) moveDrop(b);
});
const endDrag = () => {
  if (!drag) return;
  if (drag.moved && dropAt && dropAt.dataset.view !== view) {
    view = dropAt.dataset.view; store.set("view", view); weekOffset = 0; render(); window.scrollTo(0, 0);
  }
  nav.classList.remove("dragging");
  drag = null;
};
nav.addEventListener("pointerup", endDrag);
nav.addEventListener("pointercancel", endDrag);
nav.addEventListener("pointerleave", endDrag);

// ---------- тема ----------
const SUN = `<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M2 12h2M20 12h2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>`;
const MOON = `<svg viewBox="0 0 24 24"><path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5Z"/></svg>`;
function paintTheme() {
  const dark = document.documentElement.dataset.theme === "dark";
  $("#themeBtn").innerHTML = dark ? SUN : MOON;
  $("#themeBtn").setAttribute("aria-label", dark ? "Светлая тема" : "Тёмная тема");
  document.querySelector('meta[name="theme-color"]').content = dark ? "#232a3d" : "#f6f8fc";
}
$("#themeBtn").addEventListener("click", () => {
  const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = next;
  store.set("theme", next);
  paintTheme();
});
paintTheme();

// ---------- toast ----------
let toastTimer;
function toast(msg, undo) {
  const el = $("#toast");
  el.innerHTML = `<span>${esc(msg)}</span>${undo ? `<button>Отменить</button>` : ""}`;
  el.hidden = false;
  if (undo) el.querySelector("button").onclick = () => { el.hidden = true; undo(); };
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (el.hidden = true), 4000);
}
const fail = (e) => e.message !== "PIN" && toast(e.message);

// ---------- add task sheet ----------
function openSheet() {
  const f = $("#taskForm");
  if (!S.subjects.length) { view = "subjects"; render(); toast("Сначала добавь предмет"); return; }
  f.subject_id.innerHTML = S.subjects.map((s) => `<option value="${s.id}">${esc(pretty(s.name))}</option>`).join("");
  f.text.value = "";
  $("#formError").hidden = true;
  updateQuick();
  const d = $("#sheet");
  d.showModal ? d.showModal() : d.setAttribute("open", "");
  setTimeout(() => f.text.focus(), 50);
}
function updateQuick() {
  const f = $("#taskForm");
  const t = today();
  const opts = [["Завтра", addDays(t, 1)]];
  const nc = nextClassDate(Number(f.subject_id.value));
  if (nc) opts.unshift([`К след. паре (${short(nc)})`, nc]);
  opts.push(["Через неделю", addDays(t, 7)]);
  $("#quickDates").innerHTML = opts.map(([l, d]) => `<button type="button" data-date="${iso(d)}">${l}</button>`).join("");
  f.due.value = iso(opts[0][1]);
}

// ---------- карточка задания ----------
const SOURCE = {
  moodle: ["Открыть в e-Course", "Из Moodle (e-Course)"],
  gmail: ["Открыть письмо", "Из почты"],
};
function richText(s) {
  // текст как есть, ссылки кликабельные, переносы строк сохраняются
  return esc(s)
    .replace(/(https?:\/\/[^\s<]+[^\s<.,;:!?)»"'])/g, '<a href="$1" target="_blank" rel="noopener">$1</a>')
    .replace(/\n/g, "<br>");
}
let detailId = null, notesTimer = null;
function openDetail(id) {
  const t = S.tasks.find((x) => x.id === Number(id));
  if (!t) return;
  detailId = t.id;
  const due = parse(t.due), r = rel(t.due);
  const [btnLabel, srcLabel] = SOURCE[t.source] || ["Открыть ссылку", t.source ? `Источник: ${t.source}` : "Добавлено вручную"];
  $("#detailBody").innerHTML = `
    <div class="sheet-head">
      <div class="task-meta">${chip(t.subject, t.subject_id)}${t.kind === "exam" ? `<span class="badge">Экзамен</span>` : ""}</div>
      <button type="button" class="icon-btn" data-close-detail aria-label="Закрыть">${X_SVG}</button>
    </div>
    <h2 id="detailTitle" class="detail-title">${esc(t.text)}</h2>
    <div class="detail-due">
      <svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>
      <span>${long(due)}${t.due_time ? `, до ${esc(t.due_time)}` : ""}</span>
      <span class="due ${r.urgent ? "urgent" : ""}">${esc(r.text)}</span>
    </div>
    <section>
      <h3>Что нужно сделать</h3>
      ${t.details ? `<div class="detail-text">${richText(t.details)}</div>`
        : `<p class="empty">Подробного описания нет.${t.link ? " Полный текст задания — по ссылке ниже." : ""}</p>`}
    </section>
    ${t.link ? `<a class="btn wide glass" href="${esc(t.link)}" target="_blank" rel="noopener">${btnLabel}</a>` : ""}
    <p class="muted small">${srcLabel}</p>
    <section>
      <h3>Мои заметки <small class="muted" id="notesState"></small></h3>
      <textarea id="notes" rows="4" placeholder="План, вопросы к преподавателю, что уже сделано…">${esc(t.notes || "")}</textarea>
    </section>
    <div class="detail-actions">
      <button class="btn primary wide" data-detail-done="${t.id}">Отметить сделанным</button>
      <button class="btn ghost" data-detail-del="${t.id}">Удалить</button>
    </div>`;
  $("#notes").addEventListener("input", (e) => {
    $("#notesState").textContent = "…";
    clearTimeout(notesTimer);
    const val = e.target.value;
    notesTimer = setTimeout(async () => {
      try {
        await api("POST", `/api/tasks/${t.id}/notes`, { notes: val });
        t.notes = val; // не перерисовываем карточку, чтобы не сбить курсор
        $("#notesState").textContent = "сохранено";
      } catch (err) { $("#notesState").textContent = "не сохранилось"; fail(err); }
    }, 600);
  });
  const d = $("#detail");
  d.showModal ? d.showModal() : d.setAttribute("open", "");
}
$("#detail").addEventListener("close", () => { detailId = null; render(); });
document.addEventListener("keydown", (e) => {
  const el = e.target.closest && e.target.closest("[data-open]");
  if (el && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); openDetail(el.dataset.open); }
});

// ---------- pin ----------
function showPin() { $("#pin").hidden = false; $("#pinForm").pin.focus(); }

// ---------- events ----------
document.addEventListener("click", async (e) => {
  const b = e.target.closest("button, [data-view], [data-open]");
  if (!b) return;
  try {
    if (b.dataset.open) openDetail(b.dataset.open);
    else if (b.hasAttribute("data-close-detail")) $("#detail").close();
    else if (b.dataset.detailDone) {
      $("#detail").close();
      const id = b.dataset.detailDone;
      await mutate("POST", `/api/tasks/${id}/done`);
      toast("Готово ✓", () => mutate("POST", `/api/tasks/${id}/undone`).catch(fail));
    }
    else if (b.dataset.detailDel) {
      const tk = S.tasks.find((x) => String(x.id) === b.dataset.detailDel);
      if (tk && confirm(`Удалить «${tk.text}»?`)) { $("#detail").close(); await mutate("DELETE", `/api/tasks/${tk.id}`); }
    }
    else if (b.dataset.view) { view = b.dataset.view; store.set("view", view); weekOffset = 0; render(); window.scrollTo(0, 0); }
    else if (b.dataset.done) {
      b.classList.add("done");
      const id = b.dataset.done;
      const row = b.closest(".task");
      await new Promise((r) => setTimeout(r, 380));
      if (row) row.classList.add("leaving");
      await new Promise((r) => setTimeout(r, 300));
      await mutate("POST", `/api/tasks/${id}/done`);
      toast("Готово ✓", () => mutate("POST", `/api/tasks/${id}/undone`).catch(fail));
    }
    else if (b.dataset.del) {
      const tk = S.tasks.find((x) => String(x.id) === b.dataset.del);
      if (tk && confirm(`Удалить «${tk.text}»?`)) await mutate("DELETE", `/api/tasks/${b.dataset.del}`);
    }
    else if (b.dataset.delClass) await mutate("DELETE", `/api/classes/${b.dataset.delClass}`);
    else if (b.dataset.delSubject) {
      const s = subjById(Number(b.dataset.delSubject));
      if (s && confirm(`Удалить предмет ${pretty(s.name)} со всеми парами и заданиями?`)) await mutate("DELETE", `/api/subjects/${s.id}`);
    }
    else if (b.dataset.renameSubject) {
      const s = subjById(Number(b.dataset.renameSubject));
      const name = s && prompt("Новое название предмета", pretty(s.name));
      if (name && name.trim() && name.trim() !== pretty(s.name)) {
        await mutate("POST", `/api/subjects/${s.id}/rename`, { name: name.trim() });
        toast("Предмет переименован");
      }
    }
    else if (b.dataset.off) {
      const what = { moodle_url: "e-Course", bot_token: "Telegram", app_pin: "PIN" }[b.dataset.off];
      if (confirm(`Отключить ${what}?`)) {
        await mutate("POST", "/api/settings", { [b.dataset.off]: "" });
        if (b.dataset.off === "app_pin") store.set("pin", "");
        toast(`${what} отключён`);
      }
    }
    else if (b.hasAttribute("data-export")) {
      const url = URL.createObjectURL(new Blob([LocalAPI.exportJSON()], { type: "application/json" }));
      const a = Object.assign(document.createElement("a"), { href: url, download: `auca-tracker-${S.today || "backup"}.json` });
      document.body.append(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    }
    else if (b.hasAttribute("data-reset")) {
      if (confirm("Удалить все предметы, пары, задания и ссылку e-Course с этого устройства? Отменить нельзя.")) {
        LocalAPI.reset(); await load(); toast("Данные удалены");
      }
    }
    else if (b.hasAttribute("data-tg-test")) {
      b.disabled = true;
      try { await api("POST", "/api/settings/telegram-test"); toast("Отправил — проверь Telegram"); }
      finally { b.disabled = false; }
    }
    else if (b.dataset.week !== undefined) { weekOffset = b.dataset.week === "0" ? 0 : weekOffset + Number(b.dataset.week); render(); }
    else if (b.dataset.date) $("#taskForm").due.value = b.dataset.date;
    else if (b.hasAttribute("data-close")) $("#sheet").close();
    else if (b.id === "addFab" || b.id === "addTop") openSheet();
    else if (b.id === "syncBtn") {
      b.disabled = true; b.classList.add("spin");
      try {
        const r = await api("POST", "/api/sync");
        S = r; render();
        toast(r.synced.new || r.synced.updated ? `Moodle: новых ${r.synced.new}, изменено ${r.synced.updated}` : "Moodle: ничего нового");
      } finally { b.disabled = false; b.classList.remove("spin"); }
    }
  } catch (err) { fail(err); }
});

document.addEventListener("change", async (e) => {
  if (!e.target.matches("[data-import]") || !e.target.files[0]) return;
  try {
    if (!confirm("Заменить данные на этом устройстве данными из копии?")) return;
    LocalAPI.importJSON(await e.target.files[0].text());
    await load();
    toast("Копия загружена");
  } catch (err) { fail(err); }
  finally { e.target.value = ""; }
});

$("#taskForm").subject_id.addEventListener("change", updateQuick);
$("#taskForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target;
  try {
    await mutate("POST", "/api/tasks", {
      subject_id: Number(f.subject_id.value), kind: f.kind.value, text: f.text.value.trim(), due: f.due.value,
    });
    $("#sheet").close();
    toast("Задание добавлено");
  } catch (err) {
    $("#formError").textContent = err.message;
    $("#formError").hidden = false;
  }
});

document.addEventListener("submit", async (e) => {
  const f = e.target;
  if (!f.dataset.form) return;
  e.preventDefault();
  const btn = f.querySelector("button");
  if (btn) btn.disabled = true;
  try {
    if (f.dataset.form === "moodle") {
      const r = await api("POST", "/api/settings", { moodle_url: f.url.value.trim() });
      S = r; render();
      toast(`e-Course подключён: новых заданий ${r.synced ? r.synced.new : 0}`);
    }
    if (f.dataset.form === "bot") {
      await mutate("POST", "/api/settings", { bot_token: f.token.value.trim() });
      toast("Бот подключён — открой его и нажми Start");
    }
    if (f.dataset.form === "times") {
      await mutate("POST", "/api/settings", { morning_time: f.morning.value, evening_time: f.evening.value });
      toast("Время напоминаний сохранено");
    }
    if (f.dataset.form === "pin") {
      const pin = f.pin.value.trim();
      await mutate("POST", "/api/settings", { app_pin: pin });
      store.set("pin", pin);
      toast("PIN сохранён");
    }
    if (f.dataset.form === "subject") await mutate("POST", "/api/subjects", { name: f.name.value });
    if (f.dataset.form === "class") {
      await mutate("POST", "/api/classes", {
        subject_id: Number(f.dataset.subject), weekday: Number(f.weekday.value), time: f.time.value, room: f.room.value,
      });
      toast("Пара добавлена");
    }
  } catch (err) { fail(err); }
  finally { if (btn && btn.isConnected) btn.disabled = false; }
});

$("#pinForm").addEventListener("submit", (e) => {
  e.preventDefault();
  store.set("pin", e.target.pin.value);
  $("#pin").hidden = true;
  load();
});

// обновлять при возвращении в приложение и раз в 5 минут
document.addEventListener("visibilitychange", () => document.visibilityState === "visible" && load());
setInterval(load, 5 * 60 * 1000);

if ("serviceWorker" in navigator && window.isSecureContext) {
  navigator.serviceWorker.register("sw.js").catch(() => {});
}

render();
load();
