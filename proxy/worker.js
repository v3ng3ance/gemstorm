// Proxy HLS pentru TV România Live + subtitrări YouTube pentru Visualizer Studio — Cloudflare Worker (gratuit)
//   ?url=...            -> proxy pentru stream-uri TV
//   ?yt=ID_VIDEO&lang=ro -> subtitrările videoclipului YouTube (JSON), folosite ca versuri sincronizate
//   ?ytaudio=ID_VIDEO    -> sunetul videoclipului (fără partajarea tabului în browser)
// Rezolvă: CORS, stream-uri http pe pagini https, Referer / User-Agent cerute de unele canale.
//
// IMPORTANT: pune aici adresa site-ului tău, ca proxy-ul să nu poată fi folosit de alții.
// "null" = fișierul deschis local de pe calculator (file://).
const ALLOWED_ORIGINS = [
  "https://v3ng3ance.github.io",
  "null",
];

const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "*",
  "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
  "Access-Control-Expose-Headers": "*",
};

const DEFAULT_UA =
  "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36";

export default {
  async fetch(req) {
    if (req.method === "OPTIONS") return new Response(null, { headers: CORS });

    const origin = req.headers.get("Origin");
    if (origin && !ALLOWED_ORIGINS.includes(origin)) {
      return new Response("Origin nepermis", { status: 403, headers: CORS });
    }

    const self = new URL(req.url);
    const yt = self.searchParams.get("yt");
    if (yt) return ytCaptions(yt, self.searchParams.get("lang"));
    const ya = self.searchParams.get("ytaudio");
    if (ya) return ytAudio(ya, req);
    const target = self.searchParams.get("url");
    if (!target) return new Response("Proxy TV funcționează", { headers: CORS });

    let t;
    try { t = new URL(target); } catch { return new Response("URL invalid", { status: 400, headers: CORS }); }
    if (t.protocol !== "http:" && t.protocol !== "https:") {
      return new Response("Protocol nepermis", { status: 400, headers: CORS });
    }

    const ref = self.searchParams.get("ref");
    const ua = self.searchParams.get("ua");
    const h = new Headers({ "User-Agent": ua || DEFAULT_UA, "Accept": "*/*" });
    if (ref) {
      h.set("Referer", ref);
      try { h.set("Origin", new URL(ref).origin); } catch {}
    }
    const range = req.headers.get("Range");
    if (range) h.set("Range", range);

    let r;
    try {
      r = await fetch(t.href, { headers: h, redirect: "follow" });
    } catch (e) {
      return new Response("Sursa nu răspunde: " + e.message, { status: 502, headers: CORS });
    }

    const ct = r.headers.get("content-type") || "";
    const path = new URL(r.url).pathname;
    const isMedia = /^(video|audio|image)\//i.test(ct) || /\.(ts|aac|mp4|m4s|m4a|m4v|vtt|key)$/i.test(path);
    const len = +(r.headers.get("content-length") || 0);
    // Unele canale (ex. PRO TV) au linkuri fără .m3u8 și content-type greșit:
    // tot ce nu e clar media și e mic îl verificăm după conținut (#EXTM3U).
    const looksPlaylist = /mpegurl/i.test(ct) || /\.m3u8?$/i.test(path) || (!isMedia && (!len || len < 2_000_000));

    if (looksPlaylist && r.ok) {
      const bytes = await r.arrayBuffer();
      const text = new TextDecoder().decode(bytes);
      if (text.replace(/^﻿/, "").trimStart().startsWith("#EXTM3U")) {
        const base = r.url;
        const wrap = (s) => {
          let p = self.origin + "/?url=" + encodeURIComponent(new URL(s, base).href);
          if (ref) p += "&ref=" + encodeURIComponent(ref);
          if (ua) p += "&ua=" + encodeURIComponent(ua);
          return p;
        };
        const out = text.split(/\r?\n/).map((line) => {
          const l = line.trim();
          if (!l) return line;
          if (l.startsWith("#")) return line.replace(/URI="([^"]+)"/g, (_, s) => `URI="${wrap(s)}"`);
          return wrap(l);
        }).join("\n");
        return new Response(out, {
          status: r.status,
          headers: { ...CORS, "Content-Type": "application/vnd.apple.mpegurl", "Cache-Control": "no-cache" },
        });
      }
      // nu e playlist: trimitem octeții originali, neatinși
      const out = new Headers(r.headers);
      for (const [k, v] of Object.entries(CORS)) out.set(k, v);
      out.delete("set-cookie"); out.delete("content-encoding"); out.delete("content-length");
      return new Response(bytes, { status: r.status, headers: out });
    }

    const out = new Headers(r.headers);
    for (const [k, v] of Object.entries(CORS)) out.set(k, v);
    out.delete("set-cookie");
    return new Response(r.body, { status: r.status, headers: out });
  },
};

// ---------------- Subtitrări YouTube (Visualizer Studio) ----------------
const json = (o, st = 200) => new Response(JSON.stringify(o), {
  status: st,
  headers: { ...CORS, "Content-Type": "application/json; charset=utf-8", "Cache-Control": st === 200 ? "public, max-age=3600" : "no-store" },
});

// Mai mulți clienți YouTube: dacă unul e refuzat, încercăm următorul.
const YT_CLIENTS = [
  { name: "ANDROID_VR", id: 28, version: "1.65.10",
    ua: "com.google.android.apps.youtube.vr.oculus/1.65.10 (Linux; U; Android 12L; eureka-user Build/SQ3A.220605.009.A1) gzip",
    extra: { androidSdkVersion: 32, osName: "Android", osVersion: "12L", deviceMake: "Oculus", deviceModel: "Quest 3" } },
  { name: "IOS", id: 5, version: "20.10.4",
    ua: "com.google.ios.youtube/20.10.4 (iPhone16,2; U; CPU iOS 18_3_2 like Mac OS X;)",
    extra: { deviceMake: "Apple", deviceModel: "iPhone16,2", osName: "iPhone", osVersion: "18.3.2.22D82" } },
  { name: "TVHTML5", id: 7, version: "7.20250312.16.00", ua: "Mozilla/5.0 (ChromiumStylePlatform) Cobalt/Version", extra: {} },
  { name: "WEB", id: 1, version: "2.20250312.04.00", ua: DEFAULT_UA, extra: {} },
];

function orderTracks(tracks, lang) {
  const pref = [lang, "ro", "en"].filter(Boolean);
  const score = (t) => { const i = pref.findIndex((p) => t.languageCode === p || t.languageCode.split("-")[0] === p); return i < 0 ? 99 : i; };
  const manual = tracks.filter((t) => t.kind !== "asr").sort((a, b) => score(a) - score(b));
  const asr = tracks.filter((t) => t.kind === "asr");
  return [...manual, ...asr]; // întâi cele puse de autor (de obicei versurile), apoi cele automate
}

async function ytCaptions(id, lang) {
  if (!/^[\w-]{11}$/.test(id)) return json({ error: "ID video invalid" }, 400);
  const tried = [];
  for (const c of YT_CLIENTS) {
    try {
      const r = await fetch("https://www.youtube.com/youtubei/v1/player?prettyPrint=false", {
        method: "POST",
        headers: {
          "Content-Type": "application/json", "User-Agent": c.ua, "Origin": "https://www.youtube.com",
          "X-YouTube-Client-Name": String(c.id), "X-YouTube-Client-Version": c.version, "Cookie": "SOCS=CAI; CONSENT=YES+",
        },
        body: JSON.stringify({
          context: { client: { clientName: c.name, clientVersion: c.version, hl: "en", gl: "US", ...c.extra } },
          videoId: id, contentCheckOk: true, racyCheckOk: true,
        }),
      });
      const j = await r.json();
      const tracks = j?.captions?.playerCaptionsTracklistRenderer?.captionTracks || [];
      tried.push(`${c.name}: ${j?.playabilityStatus?.status || r.status}, ${tracks.length} subtitrări`);
      if (!tracks.length) continue;
      for (const t of orderTracks(tracks, lang)) {
        const u = new URL(t.baseUrl, "https://www.youtube.com");
        u.searchParams.set("fmt", "json3");
        const s = await fetch(u.href, { headers: { "User-Agent": c.ua, "Cookie": "SOCS=CAI" } });
        const txt = await s.text();
        if (s.ok && txt.includes('"events"')) {
          return json({
            lang: t.languageCode, auto: t.kind === "asr", client: c.name,
            name: t.name?.simpleText || t.name?.runs?.[0]?.text || t.languageCode,
            title: j?.videoDetails?.title || "", author: j?.videoDetails?.author || "",
            length: +(j?.videoDetails?.lengthSeconds || 0), data: JSON.parse(txt),
          });
        }
        tried.push(`${c.name} ${t.languageCode}: ${s.status}, ${txt.length} octeți`);
      }
    } catch (e) { tried.push(`${c.name}: ${e.message}`); }
  }
  return json({ error: "YouTube nu a dat subtitrările pentru acest videoclip", tried }, 404);
}

async function ytPlayer(id, c) {
  const r = await fetch("https://www.youtube.com/youtubei/v1/player?prettyPrint=false", {
    method: "POST",
    headers: {
      "Content-Type": "application/json", "User-Agent": c.ua, "Origin": "https://www.youtube.com",
      "X-YouTube-Client-Name": String(c.id), "X-YouTube-Client-Version": c.version, "Cookie": "SOCS=CAI; CONSENT=YES+",
    },
    body: JSON.stringify({
      context: { client: { clientName: c.name, clientVersion: c.version, hl: "en", gl: "US", ...c.extra } },
      videoId: id, contentCheckOk: true, racyCheckOk: true,
    }),
  });
  return r.json();
}

// Sunetul videoclipului, ca fișier audio (m4a/webm) cu CORS — aplicația îl tratează ca pe un MP3.
async function ytAudio(id, req) {
  if (!/^[\w-]{11}$/.test(id)) return json({ error: "ID video invalid" }, 400);
  const tried = [];
  for (const c of YT_CLIENTS) {
    if (c.name === "WEB") continue; // linkurile clientului web sunt criptate
    try {
      const j = await ytPlayer(id, c);
      const st = j?.playabilityStatus?.status;
      const fmts = (j?.streamingData?.adaptiveFormats || []).filter((f) => f.url && /^audio\//.test(f.mimeType || ""));
      tried.push(`${c.name}: ${st}, ${fmts.length} formate audio`);
      if (!fmts.length) continue;
      fmts.sort((a, b) => (a.itag === 140 ? -1 : b.itag === 140 ? 1 : (b.bitrate || 0) - (a.bitrate || 0)));
      for (const f of fmts.slice(0, 3)) {
        const h = { "User-Agent": c.ua };
        const range = req.headers.get("Range");
        if (range) h.Range = range;
        const r = await fetch(f.url, { headers: h });
        if (!(r.ok || r.status === 206)) { tried.push(`${c.name} itag ${f.itag}: ${r.status}`); continue; }
        const out = new Headers({ ...CORS, "Content-Type": (f.mimeType || "audio/mp4").split(";")[0], "Accept-Ranges": "bytes", "Cache-Control": "no-store",
          "X-Title": encodeURIComponent(j?.videoDetails?.title || ""), "X-Author": encodeURIComponent(j?.videoDetails?.author || ""),
          "X-Length": String(j?.videoDetails?.lengthSeconds || "") });
        for (const k of ["content-length", "content-range"]) { const v = r.headers.get(k); if (v) out.set(k, v); }
        return new Response(r.body, { status: r.status, headers: out });
      }
    } catch (e) { tried.push(`${c.name}: ${e.message}`); }
  }
  return json({ error: "YouTube nu a dat sunetul pentru acest videoclip", tried }, 404);
}
