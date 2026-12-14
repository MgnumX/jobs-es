# jobs-es

Scraper de ofertas de empleo en España. Reúne anuncios de logística, comercio y fuentes generalistas en un informe HTML autónomo que se puede filtrar sin conexión. El ranking combina salario normalizado y una estimación de coste de habitación; las estimaciones se muestran como aproximadas.

![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Tests](https://github.com/MgnumX/jobs-es/actions/workflows/tests.yml/badge.svg)
![License](https://img.shields.io/badge/license-MIT-blue)

## Probarlo

Requiere Python 3.10+ y [`uv`](https://docs.astral.sh/uv/).

```bash
uv sync --locked
uv run jobs-es
```

El scraping consulta fuentes externas. Para probar una selección pequeña:

```bash
uv run jobs-es --only amazon,lidl --budget 50
```

Para reconstruir el HTML con los datos de la base local, sin hacer peticiones:

```bash
uv run jobs-es --build-only
```

El informe generado es [`jobs_es.html`](jobs_es.html). Las métricas de la última ejecución están en [`data/report.json`](data/report.json). La base de datos local se guarda en `data/jobs.db` y no se incluye en Git.

## Fuentes registradas

| Fuente | Integración |
|---|---|
| Amazon | API pública de Amazon Jobs |
| Correos | SuccessFactors |
| DIA | API Teamtailor `jobs.json` |
| InfoJobs | API oficial; requiere `INFOJOBS_CLIENT_ID` y `INFOJOBS_CLIENT_SECRET` |
| Jobandtalent | API de ofertas |
| Jobeka | Listados de logística |
| Lidl | API del portal de empleo |
| Mercadona | Portal Avature |
| Randstad | Listado web SSR |

Los adaptadores están en `src/jobs_es/sources/`; el registro que usa la CLI está en `src/jobs_es/sources/__init__.py`. InfoJobs se omite con un aviso si faltan credenciales. No guardes credenciales en el repositorio: expórtalas como variables de entorno.

Hay siete adaptadores escritos pero no registrados: Barceló, Fuerte, IMAN, Meliá, Palladium, RIU y Turijobs. Adecco está desactivado porque cambió su endpoint. Estos módulos no se ejecutan al lanzar `jobs-es`.

## Frescura y estado

GitHub Actions ejecuta el scraper una vez al día y también permite iniciarlo manualmente. El HTML y el resumen de ejecución se publican en Git; la base SQLite de Actions se restaura desde caché para conservar `first_seen` y `last_seen` entre ejecuciones habituales. La caché puede caducar o ser desalojada, así que no es un archivo histórico garantizado.

La base marca como recientes las ofertas vistas durante los últimos 14 días. Es una señal de observación del scraper, no una confirmación de que la vacante siga aceptando candidaturas. Comprueba siempre el anuncio en la página del empleador antes de postular.

## Desarrollo

```bash
uv run pytest -q
```

La suite actual cubre la normalización salarial y algunos parsers con fixtures. No todos los adaptadores activos tienen pruebas de contrato todavía.

Para colaborar, abre un issue con la fuente o problema, el resultado esperado y una muestra pública de la respuesta que falla. Antes de añadir un portal nuevo, verifica que sus páginas o API permitan el acceso automatizado y documenta su tasa de consulta.

## Decisiones

- InfoJobs usa su API oficial con credenciales propias. No se intenta eludir el cliente móvil ni los controles de acceso.
- JobToday no se registra como fuente: los detalles devolvían 403 y hubo salarios incoherentes en el origen.
- Los anuncios con salario se normalizan a €/h para comparar; los valores convertidos de mensual/anual no son una tarifa por hora publicada. Revisa `salary_text` para el dato original.

Más contexto: [`README-canales.md`](README-canales.md), [`SPEC.md`](SPEC.md), [`ARCHITECTURE_FOR_REVIEW.md`](ARCHITECTURE_FOR_REVIEW.md) y el [caso de estudio en mgnumx.github.io](https://mgnumx.github.io/work/jobs-es/).
