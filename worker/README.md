# jobs-es-refresh — Cloudflare Worker (free tier)

Botón "↻ Actualizar ahora" de la página de jobs-es (Fase 2 de frescura instantánea).
El visitante nunca scrapear nada ni sostiene secretos: el Worker es el único que
habla con GitHub (token en `secret`) y throttlea globalmente a **1 scrape/hora**
vía KV — el mismo techo que ya impone el cron horario, así que el peor abuso
posible es "el scrape que ya ocurre cada hora".

## Endpoints

| Método | Ruta | Respuesta |
|---|---|---|
| GET | `/status` | `{ ok, last_refresh, cooldown_remaining_ms }` |
| POST | `/refresh` | 202 `{ ok, queued, last_refresh }` · 429 `{ ok, throttled, retry_after_ms }` |
| OPTIONS | `*` | 204 (CORS preflight; allow-origin por defecto `https://mgnumx.github.io`) |

## Modelo de seguridad

- `GH_TOKEN` vive solo en el `secret` del Worker. El browser nunca lo ve.
- Throttle KV (`last_refresh`, TTL = cooldown + 60 s): segundo click dentro de la
  hora recibe 429 con `retry_after_ms`.
- CORS restringido al origen de GitHub Pages; `Cache-Control: no-store`.
- El dispatch usa `workflow_dispatch` con `ref: master` — el mismo workflow que
  el cron, sin permisos extra sobre el repo.

## Deploy (requiere cuenta Cloudflare + PAT de GitHub — decisiones de cuenta del operador)

```bash
cd worker
bunx wrangler login                      # abre browser; cuenta CF gratis
bunx wrangler kv namespace create REFRESH   # pega el id devuelto en wrangler.toml
bunx wrangler secret put GH_TOKEN        # PAT fine-grained: repo MgnumX/jobs-es, permisos Actions: Read and write
bunx wrangler deploy                     # -> https://jobs-es-refresh.<tu-subdominio>.workers.dev
```

Después del deploy, llena el meta en `src/jobs_es/html.py`:

```python
"<meta name=\"refresh-worker\" content=\"https://jobs-es-refresh.<tu-subdominio>.workers.dev\">"
```

(hasta entonces el botón queda oculto: degradación elegante testeada en
`tests/test_freshness.py::test_refresh_worker_wiring_degrades_gracefully`).

## Dev local

```bash
bunx wrangler dev    # KV local embebido
curl -X POST http://localhost:8787/refresh   # 202 la primera vez, 429 en la siguiente hora
curl http://localhost:8787/status
bun test             # 7 tests de throttle (pura)
bun check            # type check (TS 7.1 parity, todos los cores)
```

## Toolchain

El Worker corre en isolates V8 de Cloudflare: **no** se ejecuta como binario AOT.
Bun es la dev-toolchain aquí (`bun check`, `bun test`, `bun install`); el deploy
es `wrangler`. CI: job `worker` en `.github/workflows/tests.yml`.
