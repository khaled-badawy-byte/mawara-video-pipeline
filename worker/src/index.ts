/**
 * Telegram -> video bot (Cloudflare Worker).
 * Accepts an idea as text or voice note from one Telegram id, turns it into a
 * job JSON (story + script + scene plan) with Gemini, then dispatches a GitHub
 * Actions workflow that renders the video with ffmpeg and sends it back.
 *
 * The Worker never runs ffmpeg: Workers cannot. The render happens on a free
 * GitHub Actions runner, which has ffmpeg preinstalled.
 */

export interface Env {
  TELEGRAM_BOT_TOKEN: string;
  TELEGRAM_WEBHOOK_SECRET: string;
  GITHUB_TOKEN: string;
  GEMINI_API_KEY: string;
  ALLOWED_CHAT_ID: string;
  SITE_ORIGIN: string;
  QUOTA: KVNamespace;
  RENDER_DAILY: string;
  RENDER_MONTHLY: string;
  TTS_DAILY?: string;
  SITE_SIGNING_SECRET: string;
  REQUIRE_CODE: string;
  OWNER_CHAT_ID: string;
  GITHUB_OWNER: string;
  GITHUB_REPO: string;
  WORKFLOW_FILE: string;
  VS_BASE: string;
}

const TG = "https://api.telegram.org";

const SYSTEM_PROMPT = `You write episodes for an Arabic YouTube channel called "ما وراء الحكاية".
Return ONLY valid JSON, no prose, no markdown fences. Shape:
{"title":"<Arabic title>","scenes":[{"i":1,"text":"<Arabic narration>","query":"<2-4 English words for stock footage>","card":"<short Arabic on-screen card or null>"}]}
Rules:
- 12 to 14 scenes, 130-170 spoken words total. Egyptian Arabic, colloquial, written to be spoken aloud.
- Scene 1 is the hook, under 20 seconds: a date, a place, one concrete detail, then the unexplained thing.
  It must make someone stop scrolling: no "في الفيديو هنحكي", no channel intro before the hook.
- Every scene ends on a small open loop that the next scene answers. Vary sentence length; short sentences land harder.
- Concrete over abstract: a name, a number, a street, a time. Hedge anything unproven ("التقديرات بتقول", "مفيش دليل قاطع").
- Never invent a name, a date or a number. If a fact is uncertain, say so inside the narration.
- query must describe one real, filmable shot in English (a place, an object, hands, a vehicle, weather, documents).
  Prefer shots that a stock library actually has: no named people, no text-heavy screens, no illustrations, no charts.
- card: a date, a name or a number, at most 5 words, only where it adds information; null otherwise.
- The last scene asks for a comment and a subscribe, in one short sentence, no begging.
- No scene may describe or require a woman alone on screen; use men, hands, objects, places, weather.`;

const SYSTEM_PROMPT_LONG = SYSTEM_PROMPT.replace(
  "- 12 to 14 scenes, 130-170 spoken words total.",
  "- 40 to 46 scenes, 500-560 spoken words total: a 4:34 episode, the length of the channel's own long-form, told in acts that each end on a turn."
).replace(
  "Scene 1 is the hook",
  "Scene 1 is the hook (the same hook rule applies to a long episode: it must work on its own)"
);



async function tg(env: Env, method: string, body: Record<string, unknown>) {
  const r = await fetch(`${TG}/bot${env.TELEGRAM_BOT_TOKEN}/${method}`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });
  const j: any = await r.json().catch(() => ({}));
  console.log("tg", method, "ok=" + j?.ok, "msg_id=" + (j?.result?.message_id ?? "-"), "err=" + (j?.description ?? "-"));
  return j;
}

async function send(env: Env, chat_id: number, text: string) {
  return tg(env, "sendMessage", { chat_id, text, parse_mode: "HTML", disable_web_page_preview: true });
}

// Model-written text goes out as plain text: no stray < > breaking Telegram's HTML parse.
async function sendPlain(env: Env, chat_id: number, text: string) {
  return tg(env, "sendMessage", { chat_id, text: clean(text), disable_web_page_preview: true });
}

function clean(t: string): string {
  return String(t || "").replace(/[<>]/g, "").replace(/\s*\.\.\.\s*$/,"").trim();
}

function goodReply(t: string): boolean {
  const x = clean(t);
  if (x.length < 12 || x.length > 400) return false;
  if (/\.\.\.$|…$/.test(x)) return false;
  return /[.!؟]$/.test(x);
}

async function transcribe(env: Env, file_id: string): Promise<string> {
  const info: any = await tg(env, "getFile", { file_id });
  if (!info.ok) throw new Error("getFile failed: " + JSON.stringify(info));
  const url = `${TG}/file/bot${env.TELEGRAM_BOT_TOKEN}/${info.result.file_path}`;
  const audio = await fetch(url);
  const bytes = new Uint8Array(await audio.arrayBuffer());
  // Workers AI Whisper: free allowance on the Workers plan, no extra account.
  const res: any = await (env as any).AI.run("@cf/openai/whisper", { audio: [...bytes] });
  return (res?.text || "").trim();
}

async function gemini(env: Env, sys: string, text: string, temperature: number): Promise<string> {
  const body = {
    contents: [{ role: "user", parts: [{ text }] }],
    systemInstruction: { parts: [{ text: sys }] },
    generationConfig: { temperature, responseMimeType: "application/json" },
  };
  let last = "";
  for (let attempt = 0; attempt < 4; attempt++) {
    if (attempt) await new Promise((r) => setTimeout(r, [2000, 5000, 10000][attempt - 1] ?? 10000));
    try {
      const r = await fetch(
        `https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key=${env.GEMINI_API_KEY}`,
        { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) }
      );
      if (!r.ok) { last = `http ${r.status}`; console.log("gemini retry", attempt, last); continue; }
      const j: any = await r.json();
      const out = j?.candidates?.[0]?.content?.parts?.map((p: any) => p.text).join("") ?? "";
      if (!out.trim()) { last = "empty"; console.log("gemini retry", attempt, last); continue; }
      return out;
    } catch (e: any) {
      last = String(e?.message || e); console.log("gemini retry", attempt, last);
    }
  }
  throw new Error("gemini unavailable: " + last);
}

const CHAT_PROMPT = `أنت مساعد خالد على تليجرام، تابع لقناته "ما وراء الحكاية".
بتكلمه بالمصري، قريب وبسيط، ردودك جملة أو جملتين كاملين، مفيهاش مبالغة، ومفيهاش نقط كتير ولا "..." ولا رموز زي < أو >.
كل رد لازم يبقى جملة مكتملة تنتهي بنقطة أو علامة سؤال.
وظيفتك الأساسية: لو بعتلك فكرة قصة أو طلب يعمل فيديو، ترد إنك فهمت وتبدأ.
لو سألك سؤال أو بيتكلم عادي، تجاوب على السؤال وتذكّره بلطف إنه يقدر يبعتلك فكرة فيديو.
الرد JSON فقط بالشكل ده: {"intent":"chat"|"idea","reply":"<الرد اللي هيتبعتله>"}
intent = "idea" فقط لو كان عايز فيديو أو قصة تتحكي أو بيقول فكرة قصة.
غير كده intent = "chat".`;

async function classify(env: Env, text: string): Promise<{ intent: string; reply: string }> {
  const out = await gemini(env, CHAT_PROMPT, text, 0.7);
  const parsed = JSON.parse(out.replace(/^```json\s*|```$/g, "").trim());
  return { intent: String(parsed.intent || "chat"), reply: clean(String(parsed.reply || "")) };
}

// Long form is the channel's default: his template is a 4:34 episode and the 2-minute
// cut got 2 views and 0. A short is only written when he asks for one.
function wantsEpisode(text: string): boolean {
  const t = String(text || "");
  if (/شورت|قصير|سريع|\bshort\b|\bquick\b|\bclip\b/i.test(t)) return false;
  return true;
}

// The model occasionally returns JSON that is cut off or has one broken property, and a
// single bad answer used to end the whole request with an error message instead of a
// video. Ask again instead of failing: the same idea almost always comes back clean.
const REPAIR_NOTE =
  "\n\nمهم: رجّع JSON صحيح ومكتمل، من غير أي كلام حواليه، وكل مشهد جملة واحدة قصيرة والـ query تلات كلمات إنجليزي.";
const LONG_COUNT_NOTE =
  "\n\nمهم جداً: الحلقة طويلة، فلازم من ٤٠ إلى ٤٦ مشهد، وكل مشهد جملة واحدة، ومجموع الكلام من ٥٠٠ إلى ٥٦٠ كلمة. ماينفعش تقل عن ٤٠ مشهد.";

async function makeJob(env: Env, idea: string, long = false) {
  const sys = long ? SYSTEM_PROMPT_LONG : SYSTEM_PROMPT;
  let last = "";
  for (let attempt = 0; attempt < 3; attempt++) {
    const note = (attempt ? (long ? LONG_COUNT_NOTE : "") + REPAIR_NOTE : "");
    const out = await gemini(env, sys + note, `Idea: ${idea}`, attempt ? 0.4 : 0.8);
    let job: any = null;
    try {
      job = JSON.parse(out.replace(/^```json\s*|```$/g, "").trim());
    } catch (e: any) {
      last = "json: " + String(e?.message || e);
      console.log("makeJob retry", attempt, last);
      continue;
    }
    if (!Array.isArray(job?.scenes) || job.scenes.length < 5) {
      last = "bad job: scenes=" + (Array.isArray(job?.scenes) ? job.scenes.length : "none");
      console.log("makeJob retry", attempt, last);
      continue;
    }
    // A long episode that comes back short is the wrong product: the channel's own
    // template is 40-46 scenes, and a 23-scene "episode" is just a long short.
    if (long && job.scenes.length < 30) {
      last = "too short for an episode: scenes=" + job.scenes.length;
      console.log("makeJob retry", attempt, last);
      continue;
    }
    job.scenes = job.scenes.map((s: any, n: number) => ({
      i: n + 1,
      text: String(s.text || "").trim(),
      query: String(s.query || "dark ocean night").trim(),
      card: s.card ? String(s.card).trim() : null,
    }));
    return job;
  }
  throw new Error("model returned a bad job: " + last);
}

async function dispatch(env: Env, job: any, chat_id: number | string) {
  const r = await fetch(
    `https://api.github.com/repos/${env.GITHUB_OWNER}/${env.GITHUB_REPO}/actions/workflows/${env.WORKFLOW_FILE}/dispatches`,
    {
      method: "POST",
      headers: {
        authorization: `Bearer ${env.GITHUB_TOKEN}`,
        accept: "application/vnd.github+json",
        "content-type": "application/json",
        "user-agent": "mawara-video-bot",
      },
      body: JSON.stringify({
        ref: "main",
        inputs: { job_json: JSON.stringify(job), chat_id: String(chat_id) },
      }),
    }
  );
  if (!r.ok) throw new Error(`dispatch ${r.status}: ${await r.text()}`);
}

async function ghJson(env: Env, path: string) {
  const r = await fetch(`https://api.github.com/repos/${env.GITHUB_OWNER}/${env.GITHUB_REPO}${path}`, {
    headers: {
      authorization: `Bearer ${env.GITHUB_TOKEN}`,
      accept: "application/vnd.github+json",
      "user-agent": "mawara-video-bot",
    },
  });
  if (!r.ok) throw new Error(`github ${path} ${r.status}`);
  return r.json() as Promise<any>;
}

async function newestRenderRun(env: Env, after: number, seen: Set<number>): Promise<number | null> {
  const data = await ghJson(env, "/actions/runs?per_page=20");
  for (const run of data.workflow_runs || []) {
    if (seen.has(run.id)) continue;
    if (String(run.name || "") !== "render") continue;
    if (new Date(run.created_at).getTime() + 5000 < after) continue;
    return run.id;
  }
  return null;
}

// Split the script into chunks that each fit one TTS request, run each as its own
// film, then hand the run ids to the concat workflow. A failed chunk can be re-run
// on its own instead of losing the whole episode.
async function dispatchEpisode(env: Env, job: any, chat_id: number | string) {
  const chunks: any[] = [];
  let cur: any[] = [], chars = 0;
  for (const s of job.scenes) {
    const n = String(s.text || "").trim().length;
    if (cur.length && chars + n > CHUNK_CHARS) { chunks.push(cur); cur = []; chars = 0; }
    cur.push(s); chars += n + 1;
  }
  if (cur.length) chunks.push(cur);
  const episode_id = `ep${Date.now().toString(36)}`;
  const seen = new Set<number>();
  const ids: number[] = [];
  for (let i = 0; i < chunks.length; i++) {
    const part = { title: `${job.title} [${i + 1}/${chunks.length}]`, scenes: chunks[i].map((s: any, n: number) => ({ ...s, i: n + 1 })) };
    const started = Date.now();
    await dispatch(env, part, "none");
    let id: number | null = null;
    for (let t = 0; t < 20 && !id; t++) {
      await new Promise((r) => setTimeout(r, 3000));
      id = await newestRenderRun(env, started - 10000, seen);
    }
    if (!id) throw new Error(`chunk ${i + 1}: no run id after dispatch`);
    seen.add(id);
    ids.push(id);
  }
  const r = await fetch(
    `https://api.github.com/repos/${env.GITHUB_OWNER}/${env.GITHUB_REPO}/actions/workflows/episode.yml/dispatches`,
    {
      method: "POST",
      headers: {
        authorization: `Bearer ${env.GITHUB_TOKEN}`,
        accept: "application/vnd.github+json",
        "content-type": "application/json",
        "user-agent": "mawara-video-bot",
      },
      body: JSON.stringify({ ref: "main", inputs: { episode_id, run_ids: ids.join(","), chat_id: String(chat_id) } }),
    }
  );
  if (!r.ok) throw new Error(`episode dispatch ${r.status}: ${await r.text()}`);
  return { episode_id, runs: ids };
}

async function dispatchEdit(env: Env, src: { file_id?: string; video_url?: string }, chat_id: number, lang = "ar") {
  const r = await fetch(
    `https://api.github.com/repos/${env.GITHUB_OWNER}/${env.GITHUB_REPO}/actions/workflows/edit.yml/dispatches`,
    {
      method: "POST",
      headers: {
        authorization: `Bearer ${env.GITHUB_TOKEN}`,
        accept: "application/vnd.github+json",
        "content-type": "application/json",
        "user-agent": "mawara-video-bot",
      },
      body: JSON.stringify({ ref: "main", inputs: { file_id: src.file_id || "", video_url: src.video_url || "", chat_id: String(chat_id), lang } }),
    }
  );
  if (!r.ok) throw new Error(`edit dispatch ${r.status}: ${await r.text()}`);
}

const GREETING = "أهلاً بيك 👋\nأنا بوت «ما وراء الحكاية». ابعتلي فكرة قصة وأنا أكتبها وأطلعلك فيديو كامل بترجمة عربية.";


// ---------- site subscription codes (contract agreed with the site agent) ----------
// Worker-to-Worker fetch on the same zone returns Cloudflare error 1042, so route
// through a service binding when one is configured.
async function siteFetch(env: Env, path: string, init: RequestInit): Promise<Response> {
  const url = `${env.SITE_ORIGIN}${path}`;
  const svc: any = (env as any).SITE;
  if (svc && typeof svc.fetch === "function") return svc.fetch(new Request(url, init));
  return fetch(url, init);
}

async function hmacHex(secret: string, payload: string): Promise<string> {
  const key = await crypto.subtle.importKey("raw", new TextEncoder().encode(secret),
    { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const sig = await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(payload));
  return Array.from(new Uint8Array(sig)).map((b) => b.toString(16).padStart(2, "0")).join("");
}

async function redeemCode(env: Env, code: string, telegram_id: number) {
  const body = JSON.stringify({ code, telegram_id, product: "both" });
  const sig = await hmacHex(env.SITE_SIGNING_SECRET, body);
  const r = await siteFetch(env, "/api/video-code/redeem", {
    method: "POST",
    headers: { "content-type": "application/json", "x-signature": sig },
    body,
  });
  const data: any = await r.json().catch(() => ({}));
  console.log("redeem", r.status, data?.valid ? "valid" : (data?.error || "invalid"));
  return { status: r.status, data };
}

async function codeStatus(env: Env, telegram_id: number) {
  const sig = await hmacHex(env.SITE_SIGNING_SECRET, `status:${telegram_id}`);
  const r = await siteFetch(env, `/api/video-code/status?telegram_id=${telegram_id}`, {
    headers: { "x-signature": sig },
  });
  const data: any = await r.json().catch(() => ({}));
  return { status: r.status, data };
}

const CODE_MSG: Record<string, string> = {
  invalid: "الكود مش صح. راجع الكود اللي وصلك بعد الاشتراك وابعته تاني.",
  already_used: "الكود ده اتستخدم قبل كده على حساب تاني. لو ده حسابك، كلمنا على واتساب.",
  expired: "الكود ده انتهت صلاحيته. اشترك من الموقع وابعت الكود الجديد.",
  wrong_product: "الكود ده مش بيفتح بوت الفيديو.",
  revoked: "الكود ده اتلغى. اشترك من الموقع تاني.",
  rate_limited: "في محاولات كتير على الكود. استنى شوية وابعت تاني.",
  not_configured: "التحقق من الاشتراك واقف دلوقتي. جرب بعد شوية.",
};

function looksLikeCode(t: string): boolean {
  const x = t.trim();
  return /^[A-Za-z0-9_-]{8,64}$/.test(x) && /[0-9]/.test(x) && !/^\d{6,}$/.test(x);
}


// ---------- render quota (one pair of settings: RENDER_DAILY / RENDER_MONTHLY) ----------
function dayKey(id: number | string) {
  const d = new Date(Date.now() + 2 * 3600 * 1000); // Cairo is UTC+2
  return `d:${id}:${d.toISOString().slice(0, 10)}`;
}
function monthKey(id: number | string) {
  const d = new Date(Date.now() + 2 * 3600 * 1000);
  return `m:${id}:${d.toISOString().slice(0, 7)}`;
}
function secondsToCairoMidnight(): number {
  const now = Date.now();
  const cairo = new Date(now + 2 * 3600 * 1000);
  const next = Date.UTC(cairo.getUTCFullYear(), cairo.getUTCMonth(), cairo.getUTCDate() + 1);
  return Math.max(60, Math.round((next - (now + 2 * 3600 * 1000)) / 1000));
}

async function checkQuota(env: Env, chat_id: number) {
  const daily = Number(env.RENDER_DAILY || "5");
  const monthly = Number(env.RENDER_MONTHLY || "150");
  const d = Number((await env.QUOTA.get(dayKey(chat_id))) || "0");
  const m = Number((await env.QUOTA.get(monthKey(chat_id))) || "0");
  if (d >= daily) {
    const mins = Math.ceil(secondsToCairoMidnight() / 60);
    const h = Math.floor(mins / 60), mm = mins % 60;
    const when = h > 0 ? `${h} ساعة و${mm} دقيقة` : `${mm} دقيقة`;
    return { ok: false, msg: `وصلت للحد اليومي: ${daily} فيديو في اليوم. تقدر تطلب تاني بعد ${when}.` };
  }
  if (m >= monthly) {
    return { ok: false, msg: `وصلت للحد الشهري: ${monthly} فيديو في الشهر. الحد يرجع أول الشهر الجاي.` };
  }
  return { ok: true, msg: "" };
}

// ---------- gemini tts budget ----------
// One TTS request per chunk, and the free tier gives 10 requests a day for the
// whole bot. Count them in KV before dispatching, so a retry storm cannot eat
// the day's quota quietly while a render is still running.
const CHUNK_CHARS = 1800; // a 4:34 episode is ~3,300 chars, so two chunks and two TTS requests

function ttsDayKey() {
  const d = new Date(Date.now() + 2 * 3600 * 1000);
  return `tts:${d.toISOString().slice(0, 10)}`;
}
async function ttsUsed(env: Env): Promise<number> {
  return Number((await env.QUOTA.get(ttsDayKey())) || "0");
}
function chunksFor(job: any): number {
  const chars = (job.scenes || []).reduce((n: number, s: any) => n + String(s.text || "").trim().length + 1, 0);
  return Math.max(1, Math.ceil(chars / CHUNK_CHARS));
}
async function checkTtsBudget(env: Env, need: number) {
  const cap = Number(env.TTS_DAILY || "10");
  const used = await ttsUsed(env);
  if (used + need > cap) {
    return { ok: false, msg: `الرصيد اليومي للصوت خلص تقريباً: ${used} من ${cap} طلب. جرب تاني بكرة.` };
  }
  return { ok: true, msg: "" };
}
async function bumpTts(env: Env, n: number) {
  const k = ttsDayKey();
  await env.QUOTA.put(k, String(Number((await env.QUOTA.get(k)) || "0") + n), { expirationTtl: 60 * 60 * 48 });
}

async function bumpQuota(env: Env, chat_id: number) {
  const dk = dayKey(chat_id), mk = monthKey(chat_id);
  await env.QUOTA.put(dk, String(Number((await env.QUOTA.get(dk)) || "0") + 1), { expirationTtl: 60 * 60 * 48 });
  await env.QUOTA.put(mk, String(Number((await env.QUOTA.get(mk)) || "0") + 1), { expirationTtl: 60 * 60 * 24 * 70 });
}

async function handleText(env: Env, chat_id: number, text: string) {
  const isOwner = String(chat_id) === env.OWNER_CHAT_ID;
  if (looksLikeCode(text) && !isOwner && env.SITE_ORIGIN) {
    const { status, data } = await redeemCode(env, text.trim(), chat_id);
    if (status === 200 && data?.valid) {
      await send(env, chat_id, `تم تفعيل اشتراكك ✅\nالاشتراك شغال لحد ${String(data.subscription_end || "").slice(0, 10)}.\nابعتلي فكرة القصة وأنا أعملك الفيديو.`);
      return;
    }
    await send(env, chat_id, CODE_MSG[String(data?.error || "")] || CODE_MSG.invalid);
    return;
  }
  const c = await classify(env, text);
  if (c.intent !== "idea") {
    await sendPlain(env, chat_id, goodReply(c.reply) ? c.reply : "موجود. ابعتلي فكرة قصة وأنا أعملك الفيديو، أو اسألني أي حاجة.");
    return;
  }
  const q = await checkQuota(env, chat_id);
  if (!q.ok) { await send(env, chat_id, q.msg); return; }
  const long = wantsEpisode(text);
  await send(env, chat_id, "فهمت الفكرة 👌 بكتب السيناريو حالاً.");
  const job = await makeJob(env, text, long);
  const chunks = chunksFor(job);
  const budget = await checkTtsBudget(env, chunks);
  if (!budget.ok) { await send(env, chat_id, budget.msg); return; }
  await send(env, chat_id, `العنوان: <b>${job.title}</b>\n${job.scenes.length} مشهد. بدأت المونتاج، هياخد حوالي 5-6 دقايق وهيوصلك هنا.`);
  if (chunks > 1) {
    await send(env, chat_id, `الحلقة طويلة، هعملها ${chunks} أجزاء وأجمعهم في الآخر.`);
    await dispatchEpisode(env, job, chat_id);
  } else {
    await dispatch(env, job, chat_id);
  }
  await bumpTts(env, chunks);
  await bumpQuota(env, chat_id);
}

// ---- video text, through the same worker the scripts page uses -------------------
// One engine, one answer: the bot does not re-implement transcription, it calls the
// page's own API and sends back what the page would show.
async function vsStart(env: Env, url: string): Promise<{ ok: boolean; run_id?: number | null; slug?: string }> {
  try {
    const r = await fetch(`${env.VS_BASE}/api/start`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ url, lang: "ar" }),
    });
    const j: any = await r.json().catch(() => ({}));
    if (!j?.ok) return { ok: false };
    return { ok: true, run_id: j.run_id ?? null, slug: j.slug };
  } catch (e: any) {
    console.log("vsStart failed", String(e?.message || e));
    return { ok: false };
  }
}

function splitForTelegram(text: string, size = 3500): string[] {
  const out: string[] = [];
  let rest = text;
  while (rest.length > size) {
    let cut = rest.lastIndexOf("\n", size);
    if (cut < size * 0.5) cut = rest.lastIndexOf(" ", size);
    if (cut <= 0) cut = size;
    out.push(rest.slice(0, cut).trim());
    rest = rest.slice(cut).trim();
  }
  if (rest) out.push(rest);
  return out;
}

async function vsDeliver(env: Env, chat_id: number, run_id: number | null, slug: string) {
  const page = `${env.VS_BASE}/?slug=${encodeURIComponent(slug)}`;
  for (let i = 0; i < 12; i++) {
    await new Promise((r) => setTimeout(r, 20000));
    try {
      const q = `${env.VS_BASE}/api/status?run_id=${run_id ?? ""}&slug=${encodeURIComponent(slug)}`;
      const s: any = await (await fetch(q)).json();
      if (s?.transcript_ready) {
        const d: any = await (await fetch(`${env.VS_BASE}/api/result?slug=${encodeURIComponent(slug)}`)).json();
        if (!d?.ok) continue;
        const cor = d.corrected && d.corrected.ok && Array.isArray(d.corrected.paragraphs) ? d.corrected.paragraphs : null;
        let body = "";
        if (cor) body = cor.map((p: any) => `${p.time}  ${p.text}`).join("\n\n");
        else body = String(d.transcript || "").split("\n").filter((l: string) => l && !l.startsWith("#") && !l.startsWith("- ")).join("\n");
        const head = `النص جاهز 👇 ${d.title ? "\n" + d.title + "\n" : ""}`;
        const chunks = splitForTelegram(body);
        await sendPlain(env, chat_id, head);
        for (let k = 0; k < Math.min(chunks.length, 8); k++) await sendPlain(env, chat_id, chunks[k]);
        await sendPlain(env, chat_id, `التحليل الكامل والصفحة: ${page}`);
        return;
      }
      if (s?.run && s.run.status === "completed") {
        await sendPlain(env, chat_id, "التشغيل خلص من غير ما يطلع نص. غالباً اللينك محمي أو مفيش صوت فيه. جرّب لينك تاني.");
        return;
      }
    } catch (e: any) {
      console.log("vsDeliver poll failed", String(e?.message || e));
    }
  }
  await sendPlain(env, chat_id, `النص لسه بيتكتب. تقدر تتابعه من هنا: ${page}`);
}

export default {
  async fetch(req: Request, env: Env, ctx: any): Promise<Response> {
    const url = new URL(req.url);
    if (url.pathname === "/health") return new Response("ok");
    // internal proof route: runs the episode chain without telegram, same secret as the webhook
    if (url.pathname === "/episode-test" && req.method === "POST") {
      const okSecret = req.headers.get("x-internal-key")
        ? req.headers.get("x-internal-key") === (env as any).INTERNAL_KEY
        : req.headers.get("x-telegram-bot-api-secret-token") === env.TELEGRAM_WEBHOOK_SECRET;
      if (!okSecret) return new Response("forbidden", { status: 403 });
      try {
        const body: any = await req.json();
        const job = body.job || (await makeJob(env, String(body.idea || ""), true));
        const ep = await dispatchEpisode(env, job, "none");
        return Response.json({ ok: true, ...ep, scenes: job.scenes.length });
      } catch (e: any) {
        return Response.json({ ok: false, error: String(e.message || e) }, { status: 500 });
      }
    }
    if (url.pathname !== "/webhook" || req.method !== "POST") return new Response("forbidden", { status: 403 });

    if (req.headers.get("x-telegram-bot-api-secret-token") !== env.TELEGRAM_WEBHOOK_SECRET) {
      return new Response("forbidden", { status: 403 });
    }
    const update: any = await req.json().catch(() => null);

    // the two buttons under a pasted link
    const cb = update?.callback_query;
    if (cb) {
      const cbChat = cb.message?.chat?.id;
      const data = String(cb.data || "");
      await tg(env, "answerCallbackQuery", { callback_query_id: cb.callback_query_id });
      if (cbChat) {
        const link = await env.QUOTA.get("pend:" + cbChat);
        if (!link) {
          await send(env, cbChat, "اللينك مش محفوظ عندي. ابعته تاني وأنا أسألك من جديد.");
          return new Response("ok");
        }
        await env.QUOTA.delete("pend:" + cbChat);
        if (data === "tx") {
          const st = await vsStart(env, link);
          if (!st.ok) {
            await send(env, cbChat, "مش قادر أبدأ التفريغ دلوقتي. جرّب تاني بعد شوية.");
            return new Response("ok");
          }
          await send(env, cbChat, "ماشي. بننزّل الصوت وبنطلع النص. هيوصلك هنا لما يخلص، وممكن ياخد دقايق على قد طول الفيديو.");
          ctx.waitUntil(vsDeliver(env, cbChat, st.run_id, st.slug));
        } else {
          await send(env, cbChat, "ماشي، بنزّل الفيديو وبعدّله. خد شوية دقايق.");
          await dispatchEdit(env, { video_url: link }, cbChat);
        }
      }
      return new Response("ok");
    }
    const msg = update?.message;
    if (!msg) return new Response("ok");
    const chat_id = msg.chat?.id;
    console.log("inbound", "chat_id=" + chat_id, "from=" + (msg.from?.id ?? "-"), "text=" + String(msg.text || "").slice(0, 40));
    const allowed = String(env.ALLOWED_CHAT_ID || "").split(",").map((x) => x.trim()).filter(Boolean);
    if (!allowed.includes("*") && !allowed.includes(String(chat_id))) { console.log("blocked chat_id=" + chat_id); return new Response("ok"); } // "*" = open while we learn his real id

    try {
      const videoFile = msg.video || msg.video_note || (msg.document && String(msg.document.mime_type || "").startsWith("video/") ? msg.document : null);
      if (videoFile) {
        const dur = Number(videoFile.duration || 0);
        const size = Number(videoFile.file_size || 0);
        // telegram bots can only download files up to 20 MB, so a bigger video would
        // fail on the runner with no explanation; say it here instead.
        const MAX_BYTES = 20 * 1024 * 1024;
        if (size > MAX_BYTES) {
          const mb = Math.round(size / (1024 * 1024));
          await send(env, chat_id, `الفيديو ${mb} ميجا، وتليجرام مش بيخلّي البوت ينزّل أكتر من 20 ميجا. ابعتلي نسخة مضغوطة تحت 20 ميجا أو مقطع أقصر، وأنا أعدّله.`);
          return new Response("ok");
        }
        await send(env, chat_id, `استلمت الفيديو${dur ? " (" + Math.round(dur) + " ثانية)" : ""}. بعدّله وأبعتهولك، خد شوية دقايق.`);
        await dispatchEdit(env, { file_id: videoFile.file_id }, chat_id);
        return new Response("ok");
      }
      if (msg.voice || msg.audio) {
        await send(env, chat_id, "سامعك، بحوّل الصوت لكلام...");
        const text = await transcribe(env, msg.voice?.file_id || msg.audio?.file_id);
        if (!text) { await send(env, chat_id, "الصوت مش واضح، ابعته تاني أو اكتب الفكرة."); return new Response("ok"); }
        await handleText(env, chat_id, text);
        return new Response("ok");
      }
      const text: string = (msg.text || "").trim();
      if (!text) return new Response("ok");
      if (text === "/start") {
        await send(env, chat_id, GREETING);
        return new Response("ok");
      }
      // a bare link could be footage he wants edited or a video he wants the text of.
      // Guessing edit was a trap: he would paste a YouTube link and get a re-cut video.
      // So ask once, with two buttons, and remember the link until he taps.
      if (/^https?:\/\/\S+$/i.test(text)) {
        await env.QUOTA.put("pend:" + chat_id, text, { expirationTtl: 60 * 60 * 6 });
        await tg(env, "sendMessage", {
          chat_id,
          text: "استلمت اللينك. تحب أعملك إيه فيه؟",
          reply_markup: {
            inline_keyboard: [[
              { text: "نص الفيديو", callback_data: "tx" },
              { text: "تعديل الفيديو", callback_data: "ed" },
            ]],
          },
        });
        return new Response("ok");
      }
      await handleText(env, chat_id, text);
      return new Response("ok");
    } catch (e: any) {
      console.log("handler failed", String(e?.message || e));
      await send(env, chat_id, "حصلت مشكلة عندي وأنا بجهّز الفيديو. ابعتلي الفكرة تاني حالاً وأنا أبدأ من جديد.");
      return new Response("ok");
    }
  },
};
