import json
import sqlite3
from datetime import datetime
from pathlib import Path

DB_PATH = Path(__file__).resolve().parents[2] / "data" / "jobs.db"

_COLS = ("id source title company city province sector url salary_text hourly "
         "salary_kind gross_status salary_basis hiring_channel "
         "housing food direct urgent posted_at first_seen last_seen hourly_est est_src "
         "active canonical_url dedupe_key hourly_low hourly_high eff_hourly score score_src est_conf hours_to_rent").split()

# Pre-construido una vez: antes se formateaba este string en cada fila insertada.
_INSERT_SQL = (f"INSERT INTO jobs ({','.join(_COLS)}) "
               f"VALUES ({','.join('?' * len(_COLS))})")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY, source TEXT, title TEXT, company TEXT,
    city TEXT DEFAULT '', province TEXT DEFAULT '', sector TEXT DEFAULT '',
    url TEXT UNIQUE, salary_text TEXT DEFAULT '', hourly REAL,
    salary_kind TEXT DEFAULT '', gross_status TEXT DEFAULT '', salary_basis TEXT DEFAULT '', hiring_channel TEXT DEFAULT '',
    housing INTEGER DEFAULT 0, food INTEGER DEFAULT 0, direct INTEGER DEFAULT 0,
    urgent INTEGER DEFAULT 0,
    posted_at TEXT DEFAULT '', first_seen TEXT DEFAULT '', last_seen TEXT DEFAULT '',
    hourly_est REAL, est_src TEXT DEFAULT '',
    active INTEGER NOT NULL DEFAULT 1,
    canonical_url TEXT,
    dedupe_key TEXT,
    hourly_low REAL, hourly_high REAL,
    eff_hourly REAL, score REAL, score_src TEXT, est_conf REAL, hours_to_rent REAL
);
CREATE INDEX IF NOT EXISTS idx_jobs_sector ON jobs(sector);
"""


def _migrate(con: sqlite3.Connection):
    stmts = [
        "ALTER TABLE jobs ADD COLUMN active INTEGER NOT NULL DEFAULT 1",
        "ALTER TABLE jobs ADD COLUMN canonical_url TEXT",
        "ALTER TABLE jobs ADD COLUMN dedupe_key TEXT",
        "ALTER TABLE jobs ADD COLUMN hourly_low REAL",
        "ALTER TABLE jobs ADD COLUMN hourly_high REAL",
        "ALTER TABLE jobs ADD COLUMN eff_hourly REAL",
        "ALTER TABLE jobs ADD COLUMN score REAL",
        "ALTER TABLE jobs ADD COLUMN score_src TEXT",
        "ALTER TABLE jobs ADD COLUMN est_conf REAL",
        "ALTER TABLE jobs ADD COLUMN hours_to_rent REAL",
        # legacy est columns for compat
        "ALTER TABLE jobs ADD COLUMN hourly_est REAL",
        "ALTER TABLE jobs ADD COLUMN est_src TEXT DEFAULT ''",
        "ALTER TABLE jobs ADD COLUMN urgent INTEGER DEFAULT 0",
        "ALTER TABLE jobs ADD COLUMN salary_kind TEXT DEFAULT ''",
        "ALTER TABLE jobs ADD COLUMN gross_status TEXT DEFAULT ''",
        "ALTER TABLE jobs ADD COLUMN salary_basis TEXT DEFAULT ''",
        "ALTER TABLE jobs ADD COLUMN hiring_channel TEXT DEFAULT ''",
    ]
    for stmt in stmts:
        try:
            con.execute(stmt)
        except sqlite3.OperationalError as e:
            if "duplicate column name" not in str(e).lower():
                raise
    try:
        con.executescript("CREATE INDEX IF NOT EXISTS idx_jobs_active ON jobs(active); CREATE INDEX IF NOT EXISTS idx_jobs_score ON jobs(score);")
    except sqlite3.OperationalError:
        pass
    con.commit()


def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.executescript(_SCHEMA)
    _migrate(con)
    return con


def refresh_active(con: sqlite3.Connection, days: int = 14, *, anchor_to_latest: bool = False):
    if anchor_to_latest:
        latest = con.execute("SELECT MAX(substr(last_seen, 1, 10)) FROM jobs").fetchone()[0]
        if latest:
            con.execute(
                """
                UPDATE jobs
                SET active = CASE
                    WHEN substr(last_seen, 1, 10) >= date(?, ?)
                    THEN 1 ELSE 0
                END
                """,
                (latest, f"-{days} days"),
            )
            con.commit()
        return
    con.execute(
        """
        UPDATE jobs
        SET active = CASE
            WHEN last_seen >= date('now', ?)
            THEN 1 ELSE 0
        END
        """,
        (f"-{days} days",),
    )
    con.commit()


def _merge_updates(row: dict, old, now: str) -> dict:
    """Merge de fila existente: rellena huecos, aplica la regla de evidencia de
    feinaactiva/amazon, marca last_seen/active. Extraída verbatim del cuerpo de
    upsert() para que la ruta por lotes comparta EXACTAMENTE la misma semántica.
    `old` puede ser sqlite3.Row o dict (ambos soportan old[cols])."""
    updates = {}
    for c in _COLS:
        nv = row.get(c)
        if nv and c not in ("id", "first_seen") and not old[c]:
            updates[c] = nv
    if row.get("source") in {"feinaactiva", "amazon"} or row.get("salary_kind") or row.get("salary_basis"):
        # Replace prior assumption-based hourly conversions with current evidence, including NULL.
        updates["hourly"] = row.get("hourly")
        updates["salary_text"] = row.get("salary_text") or ""
        for k in ("salary_kind", "gross_status", "salary_basis", "hiring_channel"):
            if row.get(k):
                updates[k] = row.get(k)
    updates["last_seen"] = now
    updates["active"] = 1
    return updates


def _existing_map(con: sqlite3.Connection, ids) -> dict:
    """SELECT * por chunks de 500 (mismo patrón que known_ids): 1 consulta por
    chunk en vez de N SELECTs por fila."""
    out = {}
    id_list = list(ids)
    for i in range(0, len(id_list), 500):
        chunk = id_list[i:i + 500]
        q = ",".join("?" * len(chunk))
        for r in con.execute(f"SELECT * FROM jobs WHERE id IN ({q})", chunk):
            out[r["id"]] = r
    return out


def upsert(con: sqlite3.Connection, row: dict, *, now: str | None = None) -> bool:
    """True si es nueva. Actualiza last_seen y enriquece campos vacíos, mantiene active=1.
    `now` inyectable solo para tests de paridad; por defecto igual que siempre."""
    cur = con.execute("SELECT * FROM jobs WHERE id=?", (row["id"],))
    old = cur.fetchone()
    if now is None:
        now = datetime.now().isoformat(timespec="seconds")
    if not old:
        row = {**row, "first_seen": now, "last_seen": now, "active": 1}
        # ensure all cols present
        con.execute(_INSERT_SQL, [row.get(c) for c in _COLS])
        return True
    updates = _merge_updates(row, old, now)
    if updates:
        sets = ",".join(f"{c}=?" for c in updates)
        con.execute(f"UPDATE jobs SET {sets} WHERE id=?",
                    [*updates.values(), row["id"]])
    return False


def upsert_many(con: sqlite3.Connection, rows: list, *, now: str | None = None) -> tuple:
    """Importación por lotes. Devuelve (insertadas, existentes).

    Misma semántica que upsert() fila a fila (mismo _merge_updates, mismo INSERT
    pre-construido, duplicates intra-lote incluidos), pero:
    - 1 SELECT por chunk de 500 ids en vez de N SELECTs;
    - INSERT de nuevas vía executemany (1 statement);
    - `now` se calcula una vez por lote.
    No hace commit: el llamador conserva el control de la transacción (como antes).
    """
    if not rows:
        return (0, 0)
    if now is None:
        now = datetime.now().isoformat(timespec="seconds")
    old = _existing_map(con, (r["id"] for r in rows))
    queued = {}
    updated_in_batch = set()
    n_existing = 0
    for row in rows:
        rid = row["id"]
        cur_old = old.get(rid)
        if cur_old is not None and rid in updated_in_batch:
            # F1 (revisión ciega 2026-12-19): ocurrencia posterior de un id ya
            # UPDATEado en este lote — el merge debe contra el estado ACTUAL, no
            # el snapshot pre-loop (la ruta por fila re-SELECTea siempre y ve el
            # efecto de la UPDATE anterior). Duplicados son raros: el SELECT
            # extra no cuesta nada en la ruta común.
            cur_old = con.execute("SELECT * FROM jobs WHERE id=?", (rid,)).fetchone()
        if cur_old is not None:
            n_existing += 1
            updates = _merge_updates(row, cur_old, now)
            if updates:
                sets = ",".join(f"{c}=?" for c in updates)
                con.execute(f"UPDATE jobs SET {sets} WHERE id=?",
                            [*updates.values(), rid])
                updated_in_batch.add(rid)
        elif rid in queued:
            # duplicado intra-lote: la ruta por fila lo vería como existing;
            # se mergea en la fila encolada para que el INSERT final coincida.
            n_existing += 1
            q = queued[rid]
            for c, v in _merge_updates(row, q, now).items():
                q[c] = v
        else:
            q = {c: row.get(c) for c in _COLS}
            q["first_seen"] = now
            q["last_seen"] = now
            q["active"] = 1
            queued[rid] = q
    new_rows = list(queued.values())
    if new_rows:
        con.executemany(_INSERT_SQL, [[r.get(c) for c in _COLS] for r in new_rows])
    return (len(new_rows), n_existing)


def invalidate_unverified_legacy(con: sqlite3.Connection) -> int:
    """Amendment 5: Invalidate legacy hourly values lacking verified salary_kind; never upgrade legacy rows."""
    cur = con.execute(
        """
        UPDATE jobs
        SET hourly = NULL,
            salary_kind = CASE WHEN COALESCE(TRIM(salary_text), '') != '' THEN 'estimated' ELSE 'unknown' END,
            salary_basis = 'legacy_invalidated_missing_evidence'
        WHERE hourly IS NOT NULL
          AND COALESCE(salary_kind, '') NOT IN ('published_hourly', 'calculated_verified')
        """
    )
    con.commit()
    return cur.rowcount


def score_rows(con: sqlite3.Connection):
    """Calcula buckets y persiste eff_hourly/score en DB (solo vista, no fuentes)."""
    from .normalize import build_salary_buckets, eff_score
    rows = all_rows(con, only_active=True)
    buckets = build_salary_buckets(rows)
    for r in rows:
        s = eff_score(r, buckets)
        con.execute(
            """
            UPDATE jobs SET eff_hourly=?, score=?, score_src=?, est_conf=?, hours_to_rent=?, hourly_est=?, hourly_low=?, hourly_high=?
            WHERE id=?
            """,
            (s["eff_hourly"], s["score"], s["est_src"], s["est_conf"], s["hours_to_rent"], s["hourly_est"], s.get("hourly_low"), s.get("hourly_high"), r["id"]),
        )
    con.commit()


def all_rows(con: sqlite3.Connection, only_active: bool = False) -> list[dict]:
    if only_active:
        cur = con.execute("SELECT * FROM jobs WHERE active = 1 ORDER BY first_seen DESC")
    else:
        cur = con.execute("SELECT * FROM jobs ORDER BY first_seen DESC")
    cols = [c[0] for c in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


def known_ids(con: sqlite3.Connection, ids: set[str]) -> set[str]:
    if con is None or not ids:
        return set()
    out = set()
    id_list = list(ids)
    for i in range(0, len(id_list), 500):
        chunk = id_list[i:i + 500]
        q = ",".join("?" * len(chunk))
        out |= {
            r["id"] for r in con.execute(
                f"""
                SELECT id FROM jobs
                WHERE id IN ({q})
                  AND COALESCE(salary_basis, '') != 'legacy_invalidated_missing_evidence'
                  AND COALESCE(salary_kind, '') != ''
                """,
                chunk,
            )
        }
    return out


def pending_revalidation_rows(con: sqlite3.Connection, source: str, limit: int = 80) -> list[dict]:
    """Return active invalidated legacy rows for a source, prioritizing preserved hourly texts."""
    if con is None or limit <= 0:
        return []
    cur = con.execute(
        """
        SELECT * FROM jobs
        WHERE source = ?
          AND active = 1
          AND salary_basis = 'legacy_invalidated_missing_evidence'
        ORDER BY
          CASE WHEN salary_text LIKE '%/h%' OR LOWER(salary_text) LIKE '%hora%' THEN 0 ELSE 1 END,
          last_seen DESC
        LIMIT ?
        """,
        (source, limit),
    )
    cols = [c[0] for c in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


def mark_revalidation_checked(con: sqlite3.Connection, job_id: str, basis: str) -> None:
    if con is None:
        return
    con.execute("UPDATE jobs SET salary_basis = ? WHERE id = ?", (basis, job_id))
    con.commit()


def dump_json(rows: list[dict]) -> str:
    return json.dumps(rows, ensure_ascii=False)
