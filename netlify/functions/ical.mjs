// Забирает календарь e-Course по личной ссылке пользователя и отдаёт его приложению.
// Браузер сам не может (CORS). Ссылку не сохраняем и не логируем.
// Разрешены только ссылки экспорта календаря Moodle — чтобы функция не стала открытым прокси.

const MAX_BYTES = 5 * 1024 * 1024;
const json = (status, obj) => new Response(JSON.stringify(obj), {
  status, headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" },
});

export default async (req) => {
  if (req.method !== "POST") return json(405, { error: "Только POST" });
  let url;
  try {
    url = new URL((await req.json()).url);
  } catch {
    return json(400, { error: "Нужна ссылка календаря" });
  }
  if (url.protocol !== "https:" || !url.pathname.endsWith("/calendar/export_execute.php") || !url.searchParams.get("authtoken")) {
    return json(400, { error: "Это не ссылка экспорта календаря e-Course" });
  }
  let res;
  try {
    res = await fetch(url, { redirect: "follow", signal: AbortSignal.timeout(20000), headers: { "user-agent": "AUCA-Tracker" } });
  } catch {
    return json(502, { error: "e-Course не ответил — попробуй чуть позже" });
  }
  const text = await res.text();
  if (text.length > MAX_BYTES) return json(413, { error: "Календарь слишком большой" });
  if (!res.ok || !text.includes("BEGIN:VCALENDAR")) {
    return json(422, { error: "По ссылке не календарь — возьми ссылку заново в e-Course (старая могла устареть)" });
  }
  return new Response(text, { headers: { "content-type": "text/calendar; charset=utf-8", "cache-control": "no-store" } });
};

export const config = { path: "/api/ical" };
