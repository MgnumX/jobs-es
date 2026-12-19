/**
 * jobs-es-refresh — Cloudflare Worker (free tier).
 *
 * Phase 2 de "instant freshness": botón "Actualizar ahora" en la página estática.
 * El visitante NO scrapear nada ni sostiene secretos: el Worker es el único que
 * habla con GitHub (token en secret) y throttlea globalmente a 1 scrape/hora
 * vía KV — el mismo techo que ya impone el cron horario, así que el peor abuso
 * posible es "el scrape que ya ocurre cada hora".
 *
 * Endpoints:
 *   GET  /status   -> { ok, last_refresh, cooldown_remaining_ms }
 *   POST /refresh  -> 202 { ok, queued, last_refresh } | 429 { ok, throttled, retry_after_ms }
 *   OPTIONS *      -> 204 (CORS preflight)
 *
 * Toolchain: bun check / bun test / bunx wrangler (el Worker corre en isolates
 * V8 de Cloudflare; NO se ejecuta como binario AOT — bun es dev-tool aquí).
 */

export interface Env {
  REFRESH_KV: KVNamespace;
  GH_TOKEN: string;
  GH_REPO?: string;
  WORKFLOW?: string;
  ALLOW_ORIGIN?: string;
}

export const KV_KEY = "last_refresh";
export const COOLDOWN_MS = 60 * 60 * 1000; // 1/hora: el mismo techo que el cron

/** Ms restantes de cooldown dado el último refresh (ISO) y el ahora (ms). Pura. */
export function throttleRemaining(lastIso: string | null | undefined, nowMs: number): number {
  if (!lastIso) return 0;
  const last = Date.parse(lastIso);
  if (!Number.isFinite(last)) return 0;
  return Math.max(0, COOLDOWN_MS - (nowMs - last));
}

function corsHeaders(env: Env): Headers {
  const h = new Headers();
  h.set("Access-Control-Allow-Origin", env.ALLOW_ORIGIN || "https://mgnumx.github.io");
  h.set("Access-Control-Allow-Methods", "GET, POST, OPTIONS");
  h.set("Access-Control-Allow-Headers", "Content-Type");
  h.set("Cache-Control", "no-store");
  return h;
}

/** Dispara el workflow de GitHub. Devuelve el status HTTP de GitHub. */
export async function dispatchScrape(env: Env): Promise<number> {
  const repo = env.GH_REPO || "MgnumX/jobs-es";
  const workflow = env.WORKFLOW || "scrape.yml";
  const res = await fetch(
    `https://api.github.com/repos/${repo}/actions/workflows/${workflow}/dispatches`,
    {
      method: "POST",
      headers: {
        Authorization: `Bearer ${env.GH_TOKEN}`,
        Accept: "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ ref: "master" }),
    },
  );
  return res.status;
}

export default {
  async fetch(req: Request, env: Env): Promise<Response> {
    const url = new URL(req.url);
    const cors = corsHeaders(env);
    if (req.method === "OPTIONS") return new Response(null, { status: 204, headers: cors });

    if (req.method === "GET" && url.pathname === "/status") {
      const last = await env.REFRESH_KV.get(KV_KEY);
      return Response.json(
        { ok: true, last_refresh: last, cooldown_remaining_ms: throttleRemaining(last, Date.now()) },
        { headers: cors },
      );
    }

    if (req.method === "POST" && url.pathname === "/refresh") {
      const last = await env.REFRESH_KV.get(KV_KEY);
      const remaining = throttleRemaining(last, Date.now());
      if (remaining > 0) {
        return Response.json(
          { ok: false, throttled: true, retry_after_ms: remaining },
          { status: 429, headers: cors },
        );
      }
      const ghStatus = await dispatchScrape(env);
      if (ghStatus < 200 || ghStatus >= 300) {
        return Response.json({ ok: false, error: `github ${ghStatus}` }, { status: 502, headers: cors });
      }
      const nowIso = new Date().toISOString();
      await env.REFRESH_KV.put(KV_KEY, nowIso, { expirationTtl: COOLDOWN_MS / 1000 + 60 });
      return Response.json({ ok: true, queued: true, last_refresh: nowIso }, { status: 202, headers: cors });
    }

    return new Response(null, { status: 404, headers: cors });
  },
};