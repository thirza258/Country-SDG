# SDG Country Profiles

A Django site that answers one question for every country in the dataset: **how is it doing on
each of the 17 Sustainable Development Goals?**

Country scores come from the bundled Sustainable Development Report datasets. The landing page
also refreshes selected UN SDG indicators from World Bank Data360 and recent resources from
SDG.org. It keeps the sources, units and observation years distinct.

## What the site shows

**Home** — a UN-blue world map, country search, 17-goal directory and filterable report rankings.
The map switches between the historical 2023 SDG Index and three live Goal 2 measures: child
wasting, sustainable agriculture and local livestock breeds at risk. Each country shows its
latest available observation year. Source checks and saved-data fallback are labelled.

**Country page** (`/country/<name>/`) — the headline score with global and regional rank, change
since 2015 and since 2000, and the regional average; a 2000–2022 trend chart of the country
against its region and the world; the goals it is closest to and furthest from; where it has
gained and lost ground since 2015; and a card for each of the 17 goals carrying the score, its
rank among the countries assessed, its quartile position, the change since 2015, comparison marks
for the regional and all-country averages, and a sparkline of the full series.

**Goal page** (`/goal/<1-17>/`) — one goal across every country: the world score and its trend,
regional averages, the distribution of scores, the biggest gains and falls since 2015, the full
ranked table, and the list of countries not assessed on that goal.

**About the data** (`/about/`) — what a score means, how the published index handles missing
goals, why regional averages appear twice, and what the site deliberately does not claim.

**JSON** (`/api/country/<name>/`) — the same profile the page is built from.
`/api/sources/` returns the live landing-page sources and their freshness status.

Search accepts everyday names: `south korea`, `turkey`, `ivory coast`, `USA`, `DR Congo` and ISO
codes such as `IDN` all resolve to the right profile.

## Search engines

`/sitemap.xml` lists every page — home, about, the 17 goals, the 166 countries, the regional
and income aggregates, and every published course and lesson. `/robots.txt` points crawlers at it
and keeps them out of `/search/`, `/api/`, `/healthz`, `/admin/`, certificate verification and
the learner account pages. Behind the TLS-terminating proxy both advertise `https://` URLs
automatically.

## Handling of the data

Two details in these files will produce wrong pages if they are taken at face value.

**Missing is not zero.** The 2000–2022 file has no empty cells: it writes `0.0` where a goal is
not assessed. The 2023 file leaves those cells blank. For the 166 countries the 2023 blanks decide
the question. Reading "all zeros" as "missing" instead would be wrong, because the report also
contains five genuine zero scores, two of which sit on a series that is zero throughout (Burundi
on Goal 1, Qatar on Goal 13). Those are real results and the site shows them as `0.0`. Aggregates
have no 2023 row, so there the all-zero test is used as a fallback. Nothing that is not assessed
is ever plotted, ranked or averaged as a zero.

**The 17 goals do not average to the headline.** The published overall score fills each missing
goal with that country's regional average for that goal before averaging. Reproducing that
matches every published score to within 6×10⁻⁹; a plain average of the goals present diverges by
up to 3.46 points. The site therefore displays the published score and never recomputes it.

Both points, and the rest of the method, are on the `/about/` page.

See [`IMPLEMENTATION.md`](IMPLEMENTATION.md) for the PRD-to-code map, route inventory and deliberate boundaries.

## Development intelligence expansion

The original country/goal pages remain, and a second layer now turns the site into a
research platform. The expansion is implemented in the `intelligence` Django app and keeps
the published SDSN scores and the official UN indicator framework distinguishable.

**Global overview** (`/overview/`) — country, indicator, target and observation counts; a
selectable world map (SDG Index, individual goals, indicators, data availability, freshness,
regional and income-group performance); score distribution; regional and income-group tables;
a regional goal heatmap; largest movers; and links into every other area.

**Country intelligence** (`/countries/` and `/country/<name>/`) — the existing SDG profile is
unchanged and now has section tabs: Economy, Demographics, Social development, Environment,
Governance, Indicators, Historical trends, 2030 progress and Research. Each theme page shows
latest values, units, observation years, status, trend, source and coverage, with missing
values explicitly distinguished from zero.

**Complete SDG framework** (`/goals/`, `/targets/`, `/target/<code>/`, `/indicators/`,
`/indicator/<code>/`) — all 17 goals, 169 official targets and 251 official indicators from the
UN SDG Global Database, plus World Bank and SDSN indicators. Indicator pages include definition,
unit, direction, frequency, custodian, official metadata link, historical series, country and
regional comparison, distribution, source conflicts, approved corrections and downloads.

**Comparison, regions and income groups** (`/compare/`, `/regions/`, `/income-groups/`) — compare
up to five countries with raw or documented normalised values, radar and time-series charts, and
regional/income-group benchmarking. The engine never substitutes absolute values for per-capita
values.

**Data explorer and exports** (`/explorer/`) — filter by country, region, income group, goal,
target, indicator, year, source and status; customise columns; chart a series; export CSV, Excel
(.xlsx), JSON or PDF. Every export preserves source, unit, year and observation status.

**Research and 2030 tracker** (`/research/`, `/2030/`) — a retrieval-grounded assistant with
citations and a deterministic evidence-brief fallback, cross-SDG correlation/scatter/regression
pages, an official research library, report builder/workspaces, and transparent 2030 projections
kept separate from observations.

**Public API v1** (`/api/v1/`) — read-only, CORS-enabled, paginated JSON for countries, goals,
targets, indicators, observations, comparisons, regions, income groups, data sources, data
quality, forecasts, reports, search and the assistant. Rate-limited per IP.

**Transparency** (`/methodology/`, `/sources/`, `/data-quality/`, `/downloads/`) — measurement
systems, missing-value rules, source precedence, coverage, freshness, ingestion runs, licences
and downloadable snapshots.

## Normalised data foundation

The new layer uses Django models for countries, goals, targets, indicators, sources,
observations, ingestion runs, corrections, forecasts, research documents, saved reports and AI
query logs. Every observation retains its source, source record identifier, unit, year, status,
estimation flag, retrieval time and quality notes. Missing is an absent row, never zero. A
correction is stored in a separate audit table and never overwrites the original observation.

The bundled snapshots under `data/reference/` and `data/observations/` are generated from the
official APIs and committed so the site, tests and first deployment work offline. Observation
snapshots are gzip-compressed CSV; the download centre serves them decompressed as `.csv`.

| Snapshot | Contents |
| --- | --- |
| `data/reference/sdg_framework.json` | 17 goals, 169 targets, 251 official indicators |
| `data/reference/countries.json` | 166 countries, ISO/M49 codes, region, income group, capital, coordinates, languages, currency, flag, population metadata |
| `data/reference/indicators.json` | 380 indicator definitions and provenance |
| `data/reference/sources.json` | source registry with licences, attribution, retrieval method and limitations |
| `data/observations/world_bank.csv.gz` | 145,605 WDI observations with status and units (gzip CSV) |
| `data/observations/un_sdg.csv.gz` | 37,835 official UN SDG observations (gzip CSV) |
| `data/observations/sdsn.csv.gz` | 69,984 published SDSN index/goal observations (gzip CSV) |

Build or refresh the snapshots from the official APIs:

```bash
.venv/bin/python scripts/build_platform_data.py   # network required
python manage.py seed_platform                    # load snapshots into the DB
python manage.py ingest_data --source world_bank   # live refresh (optional)
python manage.py ingest_data --source un_sdg       # live refresh (optional)
python manage.py build_forecasts                   # persist 2030 projections
```

`ingest_data --all` refreshes every enabled adapter independently. A failed source records a
failed `DataIngestionRun`, opens a circuit breaker after repeated failures, and leaves all
existing observations and pages available. Ingestion never runs during a page render.

## Self-hosted learning layer

The `learning` app adds original SDG courses to the same site and design
system. It is not a link-out to an external course provider.

**Routes**

- `/learn/` — published course catalogue with progress.
- `/learn/<course>/` — course outline, progress, final assessment and certificate.
- `/learn/<course>/<module>/<lesson>/` — Markdown lesson, optional quiz, and
  "Mark complete".
- `/learn/<course>/assessment/` — final assessment, unlocked when every lesson
  is complete.
- `/learn/verify/<uuid>/` — public certificate verification.
- `/learn/certificate/<uuid>/pdf/` — certificate download for the owner.
- `/accounts/login/`, `/accounts/signup/`, `/accounts/logout/` — learner accounts.
- `/api/v1/courses/`, `/api/v1/courses/<slug>/`,
  `/api/v1/lessons/<course>/<module>/<lesson>/`,
  `/api/v1/certificates/<uuid>/verify/` — public read-only learning API.
- `/api/v1/me/progress/` — authenticated progress read/write.

**Authoring**

Course content lives in `learning/content/<course>/<module>/<lesson>.md` with
YAML front matter (`title`, `order`, `minutes`, `goal`, `indicator`, `quiz`,
`draft`) and quiz YAML beside it. After editing or adding content:

```bash
python manage.py seed_courses
```

The command is idempotent; `--prune` removes rows whose source files have
disappeared. Markdown supports headings, paragraphs, emphasis, links, lists,
blockquotes, fenced code and pipe tables. Raw HTML is escaped.

**Progress and certificates**

Anonymous progress is stored in `localStorage` under a client-generated UUID.
Signed-in learners have `Enrollment` and `Progress` rows; the course page offers
to merge browser progress into the account. Completing every lesson and passing
the final assessment records course completion and generates a PDF certificate
with a UUID and a public verification URL. Certificate generation failure never
blocks completion and is retried on download.

**Localisation**

The site shell and learning UI are translated into Indonesian, Spanish,
Portuguese and French, with a language selector in the header. Course, module
and lesson titles and descriptions are translated in front matter
(`title_id`, `title_es`, `title_pt`, `title_fr`, and the same for descriptions).
A lesson body can be translated by adding a sibling
`<lesson>.<lang>.md` file; untranslated bodies fall back to English with a
visible notice.

## Public API quick reference

```text
GET /api/v1/countries?region=Sub-Saharan+Africa&page=1&page_size=50
GET /api/v1/countries/{iso3}
GET /api/v1/countries/{iso3}/economy
GET /api/v1/goals/{number}/targets
GET /api/v1/indicators/{code}/observations?country=IDN&year_from=2015
GET /api/v1/comparisons?countries=IDN,MYS&dimension=sdg&year=2023
GET /api/v1/data-quality
GET /api/v1/forecasts?indicator=3.1.1&country=IDN
POST /api/v1/assistant   {"question": "...", "country": "IDN"}
```

The API documentation is served at `/api/v1/`; exports and the downloadable snapshots are
listed at `/downloads/`. Observation status is always preserved; projections are never returned
as observations.

## Running it locally

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                 # optional, see below
python manage.py migrate
python manage.py collectstatic --noinput
python manage.py runserver
```

Then open <http://127.0.0.1:8000/>.

## Running it with Docker

```bash
docker compose up --build
```

The site is on <http://localhost:9011/>. To change the port, set `HOST_PORT`.

Or without Compose:

```bash
docker build -t sdg-country-profiles .
docker run --rm -p 9011:9011 \
  -e SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(50))')" \
  -e DJANGO_ALLOWED_HOSTS=sdg.nevatal.id,localhost,127.0.0.1 \
  sdg-country-profiles
```

The image is a two-stage build on `python:3.12-slim`. It runs as a non-root user, collects static
files at build time, serves them through WhiteNoise, runs `migrate` on start, and exposes a
liveness endpoint at `/healthz` that reports how many countries and years parsed.

## Configuration

| Variable | Default | Notes |
| --- | --- | --- |
| `SECRET_KEY` | insecure dev key | **Set this in production.** |
| `DJANGO_DEBUG` | `True` | Set to `False` when deployed. |
| `DJANGO_ALLOWED_HOSTS` | `127.0.0.1,localhost` | Comma separated. |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | empty | Comma separated, with scheme. |
| `DJANGO_BEHIND_PROXY` | unset | Set to `1` behind a TLS-terminating proxy: enables the forwarded-proto header, HTTPS redirect and secure cookies. |
| `DJANGO_DB_PATH` | `db.sqlite3` | Django administration/session tables **and** the normalised development catalogue. The data migration seeds the catalogue from the bundled snapshots. In Docker this lives on the `sdg-db` volume. |
| `DATABASE_URL` | unset | Optional PostgreSQL/MySQL URL. Install the matching driver (`psycopg[binary]` for PostgreSQL) in that environment. When set, it overrides `DJANGO_DB_PATH`. |

> The normalised catalogue contains ~253,000 observations. Running `migrate` therefore grows the
> SQLite file to roughly 128 MB. `db.sqlite3` is a disposable local development file: do not
> commit it after migrating. Use a path outside version control via `DJANGO_DB_PATH`, or switch
> to PostgreSQL with `DATABASE_URL` for shared or production deployments. |
| `WEB_CONCURRENCY` | `3` | Gunicorn workers. |
| `PORT` | `9011` | Port gunicorn binds. |
| `OPENROUTER_API_KEY` | unset | Optional, see below. |
| `OPENROUTER_BASE_URL` | `https://openrouter.ai/api/v1` | Optional, custom OpenAI/OpenRouter endpoint. |
| `OPENROUTER_MODEL` | `google/gemini-2.0-flash-001` | Optional, model to request via OpenRouter. |
| `NEWS_API_KEY` | unset | Optional, see below. |
| `SDG_REFRESH_SECONDS` | `86400` | Refresh expired public sources on the next visit; minimum 300 seconds. |
| `SDG_CACHE_DIR` | `var/sdg-cache` | Writable persistent directory for live source snapshots. |

## Automatic source updates

No API keys are needed. HTML renders immediately from a local snapshot, then the browser calls
`/api/sources/`. Sources older than 24 hours refresh independently through the current Data360
`/data360/portal/v1/data` and `/metadata` APIs and the public catalogue group declared by
[SDG.org](https://www.sdg.org/). The browser checks again every five minutes while visible and
when the tab becomes active; fresh server responses are reused without upstream calls.

Data360 currently contains a subset of UN SDG indicators. The selected live observations are
percentages, **not SDG Index scores**. The importer filters exact disaggregations, preserves
zero, skips null and nonnumeric values, rejects conflicting observations, and selects the latest
numeric year for each area. It never averages observations into a world score or rewrites the
historical country rankings. Source coverage can differ between indicators and countries.

A small verified snapshot is bundled in `data/live_sources.json` for first launch or offline use.
New successful responses persist in `SDG_CACHE_DIR` across workers and restarts. Failed refreshes
retain the original retrieval date and data, display a saved-data status, and retry after 15
minutes. Source checks, dataset release dates, observation years and SDG.org page modification
dates have different meanings and are shown separately. SDG.org updates link directly to public
pages from its ArcGIS Hub catalogue; the site does not scrape its rendered HTML at runtime.

Refresh on demand, or run this from your scheduler for updates even without visitors:

```bash
python manage.py refresh_sdg_data
# Example daily cron (use your deployment's absolute paths):
# 0 3 * * * cd /app && /opt/venv/bin/python manage.py refresh_sdg_data
```

The command exits nonzero if a source fails while retaining successful results. Docker Compose
persists the cache in the existing `/app/var` volume. No scheduler is required for visit-triggered
updates, and none is installed automatically.

## Automatically generated sitemap

`/sitemap.xml` is generated on every request from the current profiles and the 17-goal catalogue.
It includes the home and methodology pages, all country and aggregate profiles, and all goals.
`/robots.txt` advertises its absolute URL using the current host and scheme (including the
configured HTTPS proxy headers). No static sitemap file, manual rebuild or domain hardcoding is
needed. API endpoints, search results and old redirect URLs are excluded.

Modification dates come from the relevant report files and page templates. The landing page also
uses the last time source content changed. Checking an unchanged source or requesting the sitemap
does not invent a new modification date. Sitemap requests read local source snapshots and never
wait for third-party APIs. Source refreshes become visible in the next sitemap response.

## Verification

```bash
python manage.py collectstatic --noinput
python manage.py test information intelligence
```

Tests cover report regressions, exact indicator disaggregation, missing and zero observations,
source timeouts, malformed responses, freshness and retry backoff, the normalised catalogue,
indicator/forecast/service contracts, every new page, the API, exports (CSV/XLSX/JSON/PDF),
report round-trips and ingestion failure isolation.

## The optional extras

A country page can also show a one-paragraph summary written via OpenRouter (using the OpenAI client) from that country's own
computed figures, and a few recent news headlines. Both are optional and clearly labelled where
they appear.

Neither produces or influences any score. With no keys set, those two sections do not render and
every other part of the page is identical. Both calls are wrapped so that a missing package, an
expired key, a rate limit or a timeout degrades to "no section" rather than an error page, and
results — including failures — are cached.

## Project layout

```
data/                                CSV sources, map geometry and initial live snapshot
intelligence/
  models.py                          normalised countries, framework, sources, observations, forecasts, reports, audit
  reference.py                       indicator/source definitions used by the build and ingestion layers
  sdg_api.py                         shared UN SDG API validation and canonical-disaggregation logic
  seeding.py                         idempotent snapshot loader (also used by the data migration)
  ingestion.py                       independent per-source refresh pipeline with audit runs
  adapters/                          World Bank and UN SDG source adapters
  services/                          profile, indicator, compare, region, forecast, AI, report and export services
  api/v1.py                          public read-only JSON API
  management/commands/               seed_platform, ingest_data, build_forecasts
  templates/intelligence/            overview, country sections, framework, explorer, research, reports, trust pages
  static/css/portal.css              expanded design system
  static/js/portal.js                dependency-free radar and scatter charts
information/
  analytics.py                       parses both CSVs once, computes every rank and trend
  constant.py                        the 17 goals, regions, name aliases, source credits
  services.py                        the two optional integrations, each fully guarded
  live_data.py                       public source fetching, validation and persistent cache
  maps.py                            bundled boundaries and canonical country links
  sitemaps.py                        automatic canonical URLs and content modification dates
  management/commands/refresh_sdg_data.py  optional scheduled/manual refresh
  views.py                           thin views: look up, render
  templates/                         base, home, country, goal, about, no-match, 404, 500
  static/css/styles.css              shared design system, light and dark
  static/css/home.css                restrained UN-blue landing page
  static/js/home.js                  map, filters and automatic source refresh
  static/js/charts.js                SVG line charts and sparklines, no external library
learning/
  models.py                          Course, Module, Lesson, Quiz, Question, Enrollment, Progress, Certificate
  content/                           Markdown lessons, YAML quizzes and translated bodies
  services/content.py                front-matter parser and idempotent seed_courses loader
  services/grading.py                server-side quiz grading
  services/progress.py               enrolment, completion, anonymous merge
  services/certificates.py           dependency-free PDF certificate writer and verification
  markdown.py                        safe Markdown subset renderer
  yamlmini.py                        dependency-free YAML subset reader
  views/                             catalogue, lesson, assessment, accounts, certificate, API views
  templates/learning/                catalogue, course, lesson, assessment, auth, verify
  static/learning/                   learning design layer and anonymous-progress JavaScript
  management/commands/seed_courses.py  load content into the database
unsdg/                               Django project settings
Dockerfile, docker-compose.yml       container build and local orchestration
docker-entrypoint.sh                 migrate, then gunicorn
```

## Data sources

Sustainable Development Report 2023 and SDG Index 2000–2022, published by the Sustainable
Development Solutions Network (Sachs, J., Lafortune, G., Fuller, G., Drumm, E. et al.).

The Sustainable Development Goals are a United Nations framework. This site is an independent
presentation of published SDG data and is not affiliated with the United Nations. Its SDG Index
rankings are SDSN report scores. The separate live indicators are sourced from the UN SDG dataset
via World Bank Data360.

Live sources: [UN SDG on World Bank Data360](https://data360.worldbank.org/en/dataset/UN_SDG)
and the [SDG Data Alliance](https://www.sdg.org/). Report rankings retain the 2023 edition.

The expanded layer additionally uses the [UN SDG Global Database API](https://unstats.un.org/sdgapi/)
for the official goal/target/indicator framework and selected observations, [World Bank Open
Data](https://data.worldbank.org/) for WDI/WGI observations and country metadata,
[mledoze/countries](https://github.com/mledoze/countries) and the UN M49 country-code mapping
for country reference fields, and the [SDSN Sustainable Development Report](https://www.sdgindex.org/)
for published index scores. Each source's licence and attribution is recorded in `/sources/`.
The platform is independent and is not a United Nations publication.

Map geometry is derived from [Natural Earth 1:110m countries](https://www.naturalearthdata.com/downloads/110m-cultural-vectors/110m-admin-0-countries/),
public domain. It is bundled locally; there is no map SDK, map API key or third-party tile request.
Rebuild it with `python scripts/build_world_map.py`. Small territories may not be visible at this
map scale; all available country profiles remain searchable in the table.
