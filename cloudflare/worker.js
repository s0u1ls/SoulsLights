// Optional zero-cost Cloudflare Worker API for GitHub Pages (bind a KV namespace named SOULSLIGHTS_KV)
const ADMIN_USER = "admin";
const ADMIN_PASS = "ishaantuff";

function json(obj, status = 200) {
  return new Response(JSON.stringify(obj), {
    status,
    headers: {
      "Content-Type": "application/json",
      "Access-Control-Allow-Origin": "*",
      "Access-Control-Allow-Headers": "Content-Type, Authorization",
      "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    },
  });
}

export default {
  async fetch(request, env) {
    if (request.method === "OPTIONS") {
      return new Response(null, {
        status: 204,
        headers: {
          "Access-Control-Allow-Origin": "*",
          "Access-Control-Allow-Headers": "Content-Type, Authorization",
          "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
        },
      });
    }
    const url = new URL(request.url);
    const kv = env.SOULSLIGHTS_KV;
    const now = new Date().toISOString().replace("T", " ").slice(0, 19);
    const ip = request.headers.get("CF-Connecting-IP") || "";
    const ua = (request.headers.get("User-Agent") || "").slice(0, 200);

    if (url.pathname === "/api/track/visit" && request.method === "POST") {
      const body = await request.json().catch(() => ({}));
      const visits = JSON.parse((await kv.get("visits")) || "[]");
      visits.unshift({
        ip,
        user_agent: ua,
        user_name: String(body.user_name || "").slice(0, 80),
        instagram: String(body.instagram || "").slice(0, 80),
        page: body.page || "/",
        referrer: body.referrer || "",
        ts: now,
      });
      await kv.put("visits", JSON.stringify(visits.slice(0, 200)));
      const total = Number((await kv.get("total_visits")) || "0") + 1;
      await kv.put("total_visits", String(total));
      return json({ ok: true });
    }

    if (url.pathname === "/api/track/download" && request.method === "POST") {
      const body = await request.json().catch(() => ({}));
      const os = String(body.os || "").toLowerCase().includes("mac") ? "macos" : "windows";
      const dls = JSON.parse((await kv.get("downloads")) || "[]");
      dls.unshift({
        os,
        user_name: String(body.user_name || "").slice(0, 80),
        instagram: String(body.instagram || "").slice(0, 80),
        ip,
        user_agent: ua,
        ts: now,
      });
      await kv.put("downloads", JSON.stringify(dls.slice(0, 200)));
      if (body.user_name || body.instagram) {
        const users = JSON.parse((await kv.get("users")) || "{}");
        const ukey = String(body.instagram || ip || now).toLowerCase().slice(0, 64);
        const prev = users[ukey] || {};
        users[ukey] = {
          user_name: String(body.user_name || prev.user_name || "").slice(0, 80),
          instagram: String(body.instagram || prev.instagram || "").slice(0, 80),
          machine_id: prev.machine_id || "",
          ip,
          last_track: prev.last_track || "",
          last_style: prev.last_style || "",
          first_seen: prev.first_seen || now,
          last_seen: now,
        };
        await kv.put("users", JSON.stringify(users));
      }
      const k = os === "macos" ? "mac_downloads" : "win_downloads";
      await kv.put(k, String(Number((await kv.get(k)) || "0") + 1));
      return json({ ok: true });
    }

    if (url.pathname === "/api/token_status" && request.method === "POST") {
      const body = await request.json().catch(() => ({}));
      const th = String(body.token_hash || "").trim().toLowerCase();
      if (!th) return json({ ok: true, revoked: false });
      const tokens = JSON.parse((await kv.get("tokens")) || "{}");
      for (const [k, rec] of Object.entries(tokens)) {
        const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode("SL_SALT_v1:" + k.toUpperCase()));
        const hx = Array.from(new Uint8Array(buf)).map((b) => b.toString(16).padStart(2, "0")).join("");
        if (hx === th) {
          return json({ ok: !rec.revoked, revoked: !!rec.revoked });
        }
      }
      return json({ ok: true, revoked: false });
    }

    if (url.pathname === "/api/track/heartbeat" && request.method === "POST") {
      const body = await request.json().catch(() => ({}));
      const mid = String(body.machine_id || ip || "unknown").slice(0, 64);
      const nowMs = Date.now();
      const sessions = JSON.parse((await kv.get("live_sessions")) || "{}");
      for (const [k, v] of Object.entries(sessions)) {
        if (!v || (nowMs - (v.last_seen_ms || 0)) > 90000) delete sessions[k];
      }
      sessions[mid] = {
        machine_id: mid,
        user_name: String(body.user_name || "").slice(0, 80),
        instagram: String(body.instagram || "").slice(0, 80),
        track: String(body.track || "").slice(0, 120),
        artist: String(body.artist || "").slice(0, 120),
        style: String(body.style || "").slice(0, 60),
        version: String(body.version || "").slice(0, 20),
        ip,
        last_seen: now,
        last_seen_ms: nowMs,
      };
      await kv.put("live_sessions", JSON.stringify(sessions));
      if (body.user_name || body.instagram) {
        const users = JSON.parse((await kv.get("users")) || "{}");
        const ukey = String(mid || body.instagram || ip).toLowerCase().slice(0, 64);
        const prev = users[ukey] || {};
        users[ukey] = {
          user_name: String(body.user_name || prev.user_name || "").slice(0, 80),
          instagram: String(body.instagram || prev.instagram || "").slice(0, 80),
          machine_id: mid,
          ip,
          last_track: String(body.track || prev.last_track || "").slice(0, 120),
          last_style: String(body.style || prev.last_style || "").slice(0, 60),
          first_seen: prev.first_seen || now,
          last_seen: now,
        };
        await kv.put("users", JSON.stringify(users));
      }
      return json({ ok: true });
    }

    if (url.pathname === "/api/activate" && request.method === "POST") {
      const body = await request.json().catch(() => ({}));
      const tok = String(body.token || "").trim().toUpperCase();
      const mid = String(body.machine_id || "").trim();
      const uname = String(body.name || "").trim().slice(0, 60);
      const osName = String(body.os || "").trim().slice(0, 24);
      const checkOnly = !!body.check_only;
      const tokens = JSON.parse((await kv.get("tokens")) || "{}");
      const rec = tokens[tok];
      if (!rec) return json({ ok: false, error: "Invalid activation token." }, 403);
      if (rec.revoked) return json({ ok: false, error: "Token revoked." }, 403);
      if (!rec.is_master && rec.used) {
        return json({ ok: false, error: "This token has already been used." }, 403);
      }
      if (checkOnly) {
        return json({ ok: true, is_master: !!rec.is_master, message: "Token valid!" });
      }
      rec.used = 1; rec.uses = (rec.uses || 0) + 1; rec.used_by_machine = mid; rec.used_by_name = uname; rec.used_os = osName; rec.used_at = now;
      tokens[tok] = rec;
      await kv.put("tokens", JSON.stringify(tokens));
      return json({ ok: true, is_master: !!rec.is_master, message: "Token verified!" });
    }

    if (url.pathname === "/api/admin/login" && request.method === "POST") {
      const body = await request.json().catch(() => ({}));
      if (body.username === ADMIN_USER && body.password === ADMIN_PASS) {
        return json({ ok: true, token: btoa(`${ADMIN_USER}:${ADMIN_PASS}`) });
      }
      return json({ ok: false, error: "Invalid admin credentials" }, 401);
    }

    const auth = (request.headers.get("Authorization") || "").replace("Bearer ", "");
    if (auth !== btoa(`${ADMIN_USER}:${ADMIN_PASS}`)) return json({ ok: false, error: "Unauthorized" }, 401);

    if (url.pathname === "/api/admin/stats") {
      const tokensObj = JSON.parse((await kv.get("tokens")) || "{}");
      const tokens = Object.entries(tokensObj).map(([token, v]) => ({ token, ...v }));
      const visits = JSON.parse((await kv.get("visits")) || "[]");
      const downloads = JSON.parse((await kv.get("downloads")) || "[]");
      const total_visits = Number((await kv.get("total_visits")) || String(visits.length));
      const win_downloads = Number((await kv.get("win_downloads")) || "0");
      const mac_downloads = Number((await kv.get("mac_downloads")) || "0");
      const nowMs = Date.now();
      const rawSessions = JSON.parse((await kv.get("live_sessions")) || "{}");
      const live_sessions = Object.values(rawSessions)
        .filter((s) => s && (nowMs - (s.last_seen_ms || 0)) <= 90000)
        .sort((a, b) => (b.last_seen_ms || 0) - (a.last_seen_ms || 0));
      const usersObj = JSON.parse((await kv.get("users")) || "{}");
      const users = Object.values(usersObj).sort((a, b) => String(b.last_seen || "").localeCompare(String(a.last_seen || "")));
      return json({
        ok: true,
        summary: {
          total_visits,
          unique_visitors: new Set(visits.map((v) => v.ip)).size,
          win_downloads,
          mac_downloads,
          total_downloads: win_downloads + mac_downloads,
          live_users: live_sessions.length,
          total_users: users.length,
          tokens_total: tokens.length,
          tokens_used: tokens.filter((t) => t.used && !t.is_master).length,
          tokens_unused: tokens.filter((t) => !t.used && !t.revoked && !t.is_master).length,
          tokens_revoked: tokens.filter((t) => t.revoked).length,
        },
        tokens, visits, downloads, live_sessions, users,
      });
    }

    if (url.pathname === "/api/admin/tokens" && request.method === "POST") {
      const body = await request.json().catch(() => ({}));
      const act = String(body.action || "");
      const tok = String(body.token || "").trim().toUpperCase();
      const tokens = JSON.parse((await kv.get("tokens")) || "{}");
      if (act === "generate") {
        const count = Math.max(1, Math.min(100, Number(body.count || 10)));
        const alpha = "ABCDEFGHJKLMNPQRSTUVWXYZ", digits = "23456789", both = alpha + digits;
        const created = [];
        for (let i = 0; i < count * 4 && created.length < count; i++) {
          const arr = [];
          for (let j = 0; j < 3; j++) arr.push(digits[Math.floor(Math.random() * digits.length)]);
          for (let j = 0; j < 3; j++) arr.push(alpha[Math.floor(Math.random() * alpha.length)]);
          for (let j = 0; j < 4; j++) arr.push(both[Math.floor(Math.random() * both.length)]);
          arr.sort(() => Math.random() - 0.5);
          const nt = arr.join("");
          if (!tokens[nt]) {
            tokens[nt] = { is_master: 0, used: 0, revoked: 0, uses: 0, used_by_machine: "", used_at: "", created_at: now };
            created.push(nt);
          }
        }
        await kv.put("tokens", JSON.stringify(tokens));
        return json({ ok: true, created });
      }
      if (act === "revoke" && tok && tokens[tok] && !tokens[tok].is_master) tokens[tok].revoked = 1;
      if (act === "unrevoke" && tok && tokens[tok]) tokens[tok].revoked = 0;
      if (act === "reset" && tok && tokens[tok]) {
        tokens[tok].used = 0; tokens[tok].used_by_machine = ""; tokens[tok].used_by_name = ""; tokens[tok].used_at = "";
      }
      if (act === "clear_logs") {
        await kv.put("visits", "[]"); await kv.put("downloads", "[]");
        await kv.put("total_visits", "0"); await kv.put("win_downloads", "0"); await kv.put("mac_downloads", "0");
      }
      await kv.put("tokens", JSON.stringify(tokens));
      return json({ ok: true });
    }

    if (url.pathname === "/api/music_video" && request.method === "GET") {
      const title = (url.searchParams.get("title") || "").trim();
      const artist = (url.searchParams.get("artist") || "").split(",")[0].trim();
      if (!title) return json({ ok: false, mp4_url: "", youtube_id: "" });
      let youtube_id = "";
      let mp4_url = "";
      try {
        const itUrl = "https://itunes.apple.com/search?" + new URLSearchParams({
          term: `${artist} ${title}`.trim(),
          entity: "musicVideo",
          limit: "4",
        }).toString();
        const ir = await fetch(itUrl, { headers: { "User-Agent": "SoulsLights/2.3" } });
        if (ir.ok) {
          const idata = await ir.json();
          const aToks = artist.toLowerCase().split(/\s+/).filter((x) => x.length >= 2);
          for (const item of idata.results || []) {
            if (!item.previewUrl) continue;
            const ia = String(item.artistName || "").toLowerCase();
            if (!aToks.length || aToks.some((t) => ia.includes(t))) {
              mp4_url = item.previewUrl;
              break;
            }
          }
        }
      } catch {}
      try {
        const ytQ = encodeURIComponent(`${artist} ${title} official music video`.trim());
        const yr = await fetch(`https://www.youtube.com/results?search_query=${ytQ}`, {
          headers: { "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36", "Accept-Language": "en-US,en;q=0.9" },
        });
        if (yr.ok) {
          const html = await yr.text();
          const m = html.match(/"videoId"\s*:\s*"([A-Za-z0-9_-]{11})"/);
          if (m) youtube_id = m[1];
        }
      } catch {}
      return json({ ok: Boolean(mp4_url || youtube_id), mp4_url, youtube_id });
    }

    return json({ ok: false, error: "Not found" }, 404);
  },
};
