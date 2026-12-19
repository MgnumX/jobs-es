"""Integridad de la importación por lotes (upsert_many): no duplica ofertas, no altera salarios.

El cuello de botella de importación se optimizó con db.upsert_many (1 SELECT por
chunk + executemany en vez de N SELECTs + N INSERTs). Estas pruebas garantizan
que la optimización NO cambió resultados:

1. paridad total old/new sobre el mismo conjunto fijo (columna por columna),
2. idempotencia: el mismo conjunto importado dos veces no duplica filas,
3. salarios: hourly y salary_text quedan EXACTAMENTE como entraron
   (ni redondeo, ni None convertido en 0, ni re-escritura en reimport),
4. la regla de evidencia de feinaactiva/amazon sigue funcionando.
"""
import pytest

from benchmarks.fixed_set import build_jobs
from jobs_es import db as dbmod

NOW = "2026-12-18T12:00:00"  # now inyectado para comparación estricta


@pytest.fixture
def fresh_db(tmp_path, monkeypatch):
    db_path = tmp_path / "jobs_test.db"
    monkeypatch.setattr(dbmod, "DB_PATH", db_path)
    con = dbmod.connect()
    yield con
    con.close()


def _conn_at(db_path, monkeypatch):
    monkeypatch.setattr(dbmod, "DB_PATH", db_path)
    return dbmod.connect()


def _rows(n=300, seed=99):
    return [j.row() for j in build_jobs(n, seed=seed)]


def _all(con) -> dict:
    return {r["id"]: dict(r) for r in con.execute("SELECT * FROM jobs ORDER BY id")}


def _count(con):
    return con.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]


def test_parity_old_vs_new(tmp_path, monkeypatch):
    """Mismo conjunto fijo por las dos rutas => DB final idéntica, celda por celda."""
    rows = _rows()
    con_old = _conn_at(tmp_path / "old.db", monkeypatch)
    for r in rows:
        dbmod.upsert(con_old, r, now=NOW)
    con_old.commit()

    con_new = _conn_at(tmp_path / "new.db", monkeypatch)
    inserted, existing = dbmod.upsert_many(con_new, rows, now=NOW)
    con_new.commit()

    a, b = _all(con_old), _all(con_new)
    assert set(a) == set(b), "ids divergentes entre rutas"
    for i in a:
        for col in a[i]:
            assert a[i][col] == b[i][col], f"divergencia id={i} col={col}: {a[i][col]!r} vs {b[i][col]!r}"
    unique = len({r["id"] for r in rows})
    assert inserted == unique
    assert existing == len(rows) - unique
    con_old.close()
    con_new.close()


def test_no_duplicates_imported_twice(fresh_db):
    """Importar el mismo conjunto fijo dos veces no duplica ofertas."""
    rows = _rows()
    ins1, ex1 = dbmod.upsert_many(fresh_db, rows)
    fresh_db.commit()
    n1 = _count(fresh_db)
    ins2, ex2 = dbmod.upsert_many(fresh_db, rows)
    fresh_db.commit()
    n2 = _count(fresh_db)
    assert n1 == n2 == ins1, f"filas duplicadas: {n1} -> {n2}"
    assert ins2 == 0 and ex2 == len(rows), "la segunda pasada debe ser 100% existing"


def test_mixed_paths_no_duplicates(fresh_db):
    """Primera pasada por fila (old), segunda por lote (new): sin duplicados."""
    rows = _rows()
    for r in rows:
        dbmod.upsert(fresh_db, r)
    fresh_db.commit()
    n1 = _count(fresh_db)
    ins, ex = dbmod.upsert_many(fresh_db, rows)
    fresh_db.commit()
    assert _count(fresh_db) == n1
    assert ins == 0 and ex == len(rows)


def test_salaries_untouched(fresh_db):
    """hourly/salary_text de la DB SIEMPRE fueron provistos exactos en la entrada:
    sin redondeo, sin None->0, sin invención de valores, y el reimport no drifa.

    (Con duplicados intra-lote el merge legítimo puede elegir una ocurrencia
    posterior —regla de evidencia—; la garantía correcta es: todo valor en DB
    proviene 1:1 de alguna entrada de ese mismo id, y reimportar no cambia nada.)"""
    rows = _rows()
    dbmod.upsert_many(fresh_db, rows)
    fresh_db.commit()
    first_pass = _all(fresh_db)

    by_id = {}
    for r in rows:
        by_id.setdefault(r["id"], []).append(r)

    # 1) cada valor en DB fue proveído exactamente así en la entrada de ese id
    for i, dbrow in first_pass.items():
        inputs_h = {r["hourly"] for r in by_id[i]}
        inputs_t = {(r["salary_text"] or "") for r in by_id[i]}
        assert dbrow["hourly"] in inputs_h, (
            f"id={i}: hourly en DB {dbrow['hourly']!r} no fue proveído; entradas={inputs_h}")
        assert dbrow["salary_text"] in inputs_t, (
            f"id={i}: salary_text {dbrow['salary_text']!r} no fue proveído; entradas={inputs_t}")

    # 2) None nunca se convierte en 0 (ni en ningún número)
    for i, rs in by_id.items():
        if all(r["hourly"] is None for r in rs):
            assert first_pass[i]["hourly"] is None, f"id={i}: None viró a {first_pass[i]['hourly']!r}"

    # 3) el reimport es un fixed-point: la DB no drifa entre pasadas
    dbmod.upsert_many(fresh_db, rows)
    fresh_db.commit()
    assert first_pass == _all(fresh_db), "el reimport alteró la DB (drift)"


def test_reimport_duplicate_evidence_clear_matches_per_row(tmp_path, monkeypatch):
    """REGRESIÓN F1 (revisión ciega 2026-12-19): reimportar con un duplicado
    intra-lote de un id YA EXISTENTE, donde la 1a ocurrencia (evidence:
    salary_kind set) limpia salary_text y la 2a (sin evidence) lo rellena.

    La ruta por fila re-SELECTea por ocurrencia y ve el texto limpiado ->
    rellena. La ruta por lote NO debe mergear contra el snapshot pre-loop
    (ahí el texto aún aparece truthy -> nunca rellena -> divergencia)."""
    from dataclasses import replace
    base = build_jobs(40, seed=3)[0]
    j1 = replace(base, url="https://x.test/a/?fbclid=1", salary_text="",
                 hourly=13.2, salary_kind="published_hourly",
                 gross_status="confirmed_gross")
    j2 = replace(base, url="https://x.test/a/?fbclid=2",
                 salary_text="13.500€ brutos/año", hourly=None,
                 salary_kind="", gross_status="unspecified")
    r1, r2 = j1.row(), j2.row()
    assert r1["id"] == r2["id"], "fixture rota: misma url canónica => mismo id"
    rid = r1["id"]

    con_ref = _conn_at(tmp_path / "ref.db", monkeypatch)
    con_new = _conn_at(tmp_path / "new.db", monkeypatch)
    # estado inicial compartido: las dos ocurrencias importadas (1a carga)
    for r in (r1, r2):
        dbmod.upsert(con_ref, r, now=NOW)
    con_ref.commit()
    dbmod.upsert_many(con_new, [r1, r2], now=NOW)
    con_new.commit()
    assert _all(con_ref)[rid]["salary_text"] == "13.500€ brutos/año"

    # reimport de [r1, r2]: por fila (referencia) vs por lote
    for r in (r1, r2):
        dbmod.upsert(con_ref, r, now=NOW)
    con_ref.commit()
    dbmod.upsert_many(con_new, [r1, r2], now=NOW)
    con_new.commit()

    ref_row, new_row = _all(con_ref)[rid], _all(con_new)[rid]
    assert new_row["salary_text"] == ref_row["salary_text"], (
        f"F1: lote mergeó contra snapshot viejo — ref={ref_row['salary_text']!r} "
        f"new={new_row['salary_text']!r}")
    assert _all(con_ref) == _all(con_new), "F1: divergencia más allá de salary_text"
    con_ref.close()
    con_new.close()


def test_evidence_rule_preserved(fresh_db):
    """La regla documentada sigue viva: feinaactiva/amazon reemplazan hourly
    anterior (asunción) con la evidencia actual, incluso con reimport."""
    rows = _rows(80, seed=5)
    fa = next(r for r in rows if r["source"] == "feinaactiva")
    dbmod.upsert_many(fresh_db, [fa])
    fresh_db.commit()
    upgraded = dict(fa, hourly=99.0, salary_kind="published_hourly",
                    salary_text="12,00 €/h brutos")
    dbmod.upsert_many(fresh_db, [upgraded])
    fresh_db.commit()
    row = _all(fresh_db)[fa["id"]]
    assert row["hourly"] == 99.0, "la evidencia no reemplazó a la asunción"
    assert row["salary_text"] == "12,00 €/h brutos"


def test_upsert_many_empty_batch(fresh_db):
    assert dbmod.upsert_many(fresh_db, []) == (0, 0)


def test_counts_reported(fresh_db):
    rows = _rows(120)
    ins, ex = dbmod.upsert_many(fresh_db, rows)
    fresh_db.commit()
    unique = len({r["id"] for r in rows})
    assert ins == unique and ex == len(rows) - unique
    assert _count(fresh_db) == unique