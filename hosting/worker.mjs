import { createHmac, timingSafeEqual } from "node:crypto";
import tree from "../tree/index.html";

const sessionSeconds = 7 * 24 * 60 * 60;
const cookieName = "__Host-family-tree";
const codePattern = /^[0-9a-f]{32}$/;
const invitePattern = /^[0-9a-f]{32}:[0-9]{4}$/;
// Document crops (P-05_A-02.webp) and family photos (P-05_foto-1.webp). Both need a session.
const cropPattern = /^\/crops(\/P-[0-9]{2}_(?:A-[0-9]{2,3}(?:_[0-9])?|foto-[0-9]{1,2})\.webp)$/;
const inviteScript = `<script>
const form = document.querySelector('form');
const pin = document.querySelector('#code');
const message = document.querySelector('[role=alert]');
const submit = form.querySelector('button');
const key = location.hash.slice(1);
if (!/^[0-9a-f]{32}$/.test(key)) {
  message.textContent = 'Открой личную ссылку целиком.';
  submit.disabled = true;
}
form.addEventListener('submit', async event => {
  event.preventDefault();
  if (submit.disabled) return;
  submit.disabled = true;
  message.textContent = '';
  try {
    const response = await fetch('/family', {
      method: 'POST',
      body: new URLSearchParams({ code: key + ':' + pin.value }),
    });
    if (response.status === 204) {
      location.assign('/');
      return;
    }
    message.textContent = response.status === 401 ? 'Проверь PIN и личную ссылку.'
      : response.status === 429 ? 'Слишком много попыток. Попробуй через минуту.'
      : 'Вход недоступен. Попробуй ещё раз.';
  } catch {
    message.textContent = 'Не удалось подключиться. Попробуй ещё раз.';
  } finally {
    submit.disabled = false;
  }
});
</script>`;
const responseHeaders = {
  "Content-Type": "text/html; charset=utf-8",
  "Cache-Control": "private, no-store",
  "Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; img-src 'self' data:; form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
  "Referrer-Policy": "no-referrer",
  "X-Content-Type-Options": "nosniff",
  "X-Robots-Tag": "noindex, noarchive",
};

function respond(body, status = 200, headers = {}) {
  return new Response(body, { status, headers: { ...responseHeaders, ...headers } });
}

function login(message = "", status = 200, headers = {}, family = false) {
  return respond(`<!doctype html>
<html lang="ru">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Семейное древо</title>
<style>
*{box-sizing:border-box}body{margin:0;min-height:100vh;display:grid;place-items:center;padding:24px;background:#f6f2e9;color:#242e29;font:1rem/1.5 system-ui,sans-serif}
main{width:min(100%,420px);background:#fffdf8;border:1px solid #dcd5c9;border-radius:14px;padding:28px}
h1{font:700 2rem/1.1 Georgia,serif;margin:0 0 20px}label{display:block;font-weight:600}
input,button{width:100%;min-height:46px;padding:10px 12px;border-radius:6px;font:inherit}
input{margin:6px 0 14px;border:1px solid #7d847d}button{background:#285745;color:#fff;border:0;font-weight:600;cursor:pointer}p{color:#792e19}
</style>
<main><h1>Семейное древо</h1>
<form action="${family ? "/family" : "/login"}" method="post">
<label for="code">${family ? "Код из четырёх цифр" : "Общий код доступа"}</label>
<input id="code" name="code" type="password" maxlength="${family ? 4 : 32}" required autocomplete="current-password" autocapitalize="none" spellcheck="false"${family ? ' inputmode="numeric" pattern="[0-9]{4}"' : ""}>
${family || message ? `<p role="alert">${message}</p>` : ""}
<button type="submit">Открыть древо</button>
</form>${family ? "<noscript>Включи JavaScript, чтобы войти по личной ссылке.</noscript>" : ""}</main>${family ? inviteScript : ""}</html>`, status, { ...headers,
    // A same-origin form POST needs its Origin header for the login check.
    "Referrer-Policy": "same-origin",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'" +
      (family ? "; script-src 'unsafe-inline'; connect-src 'self'" : ""),
  });
}

function signature(secret, expires) {
  return createHmac("sha256", secret).update(`family-tree-session:${expires}`).digest();
}

function hasSession(request, sharedSecret, familySecret) {
  const cookie = (request.headers.get("Cookie") ?? "").split(";")
    .map(part => part.trim()).find(part => part.startsWith(`${cookieName}=`));
  const match = /^(family\.)?([0-9]{10})\.([0-9a-f]{64})$/.exec(cookie?.slice(cookieName.length + 1) ?? "");
  if (!match) return false;
  const [, family, expires, mac] = match;
  const secret = family ? familySecret : sharedSecret;
  return Boolean(secret && Number(expires) > Date.now() / 1000 &&
    timingSafeEqual(Buffer.from(mac, "hex"), signature(secret, expires)));
}

async function readCode(request) {
  if (!request.headers.get("Content-Type")?.startsWith("application/x-www-form-urlencoded")) return "";
  const reader = request.body?.getReader();
  if (!reader) return "";
  const body = new Uint8Array(128);
  let offset = 0;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    if (offset + value.length > body.length) {
      await reader.cancel();
      return "";
    }
    body.set(value, offset);
    offset += value.length;
  }
  return new URLSearchParams(new TextDecoder().decode(body.subarray(0, offset))).get("code") ?? "";
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const secret = env.TREE_ACCESS_CODE;
    if (!codePattern.test(secret ?? "")) return respond("Доступ пока не настроен.", 503);

    const family = url.pathname === "/family";
    const invite = invitePattern.test(env.TREE_FAMILY_INVITE ?? "") ? env.TREE_FAMILY_INVITE : null;
    if (family && !invite) return respond("Приглашение пока не настроено.", 404);
    if ((family || url.pathname === "/login") && request.method === "POST") {
      if (request.headers.get("Origin") !== url.origin) return respond("Вход отклонён.", 403);
      const { success } = await env.LOGIN_LIMIT.limit({ key: request.headers.get("CF-Connecting-IP") ?? "local" });
      if (!success) return login("Слишком много попыток. Попробуйте через минуту.", 429, { "Retry-After": "60" }, family);
      const code = await readCode(request);
      const expected = family ? invite : secret;
      if (!(family ? invitePattern : codePattern).test(code) || !timingSafeEqual(Buffer.from(code), Buffer.from(expected))) {
        return login("Неверный код доступа.", 401, {}, family);
      }
      const expires = String(Math.floor(Date.now() / 1000) + sessionSeconds);
      const token = `${family ? "family." : ""}${expires}.${signature(expected, expires).toString("hex")}`;
      return respond(null, family ? 204 : 303, {
        ...(!family && { "Location": "/" }),
        "Set-Cookie": `${cookieName}=${token}; Path=/; Max-Age=${sessionSeconds}; Secure; HttpOnly; SameSite=Lax`,
      });
    }

    if (!["GET", "HEAD"].includes(request.method)) return respond(null, 405, { "Allow": "GET, HEAD" });
    // Without a session a crop answers 404, the same as a file that does not exist.
    const crop = cropPattern.exec(url.pathname);
    if (crop) {
      if (!hasSession(request, secret, invite)) return respond(null, 404);
      const file = await env.ASSETS.fetch(new URL(crop[1], url.origin));
      return file.status === 200
        ? respond(request.method === "HEAD" ? null : file.body, 200, { "Content-Type": "image/webp" })
        : respond(null, 404);
    }
    if (!family && url.pathname !== "/" && url.pathname !== "/index.html") return respond(null, 404);
    if (request.method === "HEAD") return respond(null);
    const authorized = hasSession(request, secret, invite);
    if (family) return authorized ? respond(null, 303, { "Location": "/#" }) : login("", 200, {}, true);
    return authorized ? respond(tree) : login();
  },
};
