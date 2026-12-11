# Country-SDG implementation map

This document maps the PRD to the implementation in this repository and records
the deliberate boundaries. It is a delivery note, not a substitute for the
methodology page at `/methodology/`.

## What was added

### Data foundation

- `intelligence` Django app with normalised models: `Country`, `SDGGoal`,
  `SDGTarget`, `Indicator`, `DataSource`, `Observation`, `DataIngestionRun`,
  `DataCorrection`, `Forecast`, `ResearchDocument`, `SavedReport`,
  `AIQueryLog`.
- Complete official framework: 17 goals, 169 targets, 251 official UN
  indicators, imported from the UN SDG API.
- 380 indicators registered, of which 140 have observations in this release:
  83 World Bank WDI/WGI series, 21 selected official UN SDG indicators and 36
  SDSN index/goal series (the 2023 report edition and the 2000–2022 series are
  separate indicators).
- 253,424 observations with source record id, unit, year, status, estimation
  flag, retrieval metadata and quality notes.
- 166 countries with ISO 3166-1 alpha-2/alpha-3, UN M49 code, region,
  subregion, World Bank income group and classification year, capital,
  coordinates, area, population metadata, languages, currency and flag.
- Source registry with licences, attribution, retrieval method, update
  frequency, status, limitations and last success/attempt dates.
- Idempotent `seed_platform` loader and a data migration that seeds from the
  bundled gzip CSV/JSON snapshots. A clean `migrate` produces a working site
  without network access.
- `scripts/build_platform_data.py` rebuilds the snapshots from the official
  APIs.

### Ingestion

- Source-independent pipeline (`intelligence/ingestion.py`) with validation,
  duplicate detection, anomaly bounds, batching, audit runs, last-known-good
  retention, retry/backoff and a circuit breaker.
- Live adapters for the World Bank Open Data API and the UN SDG API.
- `python manage.py ingest_data <source> [--indicator ...] [--country ...]`
  and `--all`. A failed source records a failed run and never raises into a
  page render.
- Registered but not live in this release: UNDP, WHO, UNESCO UIS, ILOSTAT,
  FAOSTAT, UNEP, UNFCCC, OECD, IMF, UNICEF, UNHCR, OWID and national
  statistical offices. Their registry entries state this limitation rather
  than pretending the data is integrated.

### Country intelligence

- `/countries/` directory with region/income/search filters.
- Existing `/country/<name>/` SDG profile retained and extended with country
  reference facts, source links and section tabs.
- `/country/<name>/economy/|demographics/|social/|environment/|governance/`
  theme profiles with latest value, unit, year, status, trend, source,
  coverage and explicit missing-value handling.
- `/country/<name>/indicators/` searchable indicator table.
- `/country/<name>/history/` SDG and indicator history with change over 5/10
  years and since 2000/2015; descriptive breakpoints are shown on indicator
  pages where the series is long enough.
- `/country/<name>/progress/` 2030 tracker for the country.
- `/country/<name>/research/` official portals, cached news when available and
  the research assistant entry point.

### SDG knowledge base

- Expanded `/goal/<n>/` page with official description, targets and indicators
  in addition to the published SDSN score, rankings, regions and movers.
- `/goals/`, `/targets/`, `/target/<code>/`, `/indicators/` and
  `/indicator/<code>/` with definition, unit, direction, frequency, custodian,
  tier, official metadata link, historical series, regional/global comparison,
  distribution, source table, conflicts, corrections and downloads.
- Measurement systems remain separate: SDSN index, UN SDG observations,
  World Bank WDI/WGI and other registered sources are never silently merged.

### Global analytics

- `/overview/` global dashboard with selectable map layers: SDG Index, all 17
  goal scores, individual indicators, data availability, freshness, regional
  performance and income-group performance.
- Score distribution, regional and income-group tables, region-by-goal
  heatmap, largest movers, world trend and links into every analytics area.
- `/compare/` up to five countries, 17-goal radar, time series, raw and
  documented normalised tables, reference year selection.
- `/regions/` and `/income-groups/` with membership, country lists, goal
  averages, key indicators, history and coverage; group membership records its
  classification year.
- `/2030/` tracker with latest observation, 2015 baseline, reference target
  (only where officially or explicitly defined), required/historical rates,
  transparent projections and scenarios. No-target indicators remain tracked
  but are not assigned invented thresholds.

### Search, explorer, exports and reports

- Multi-entity `/search/`: countries, goals, targets, indicators, regions,
  income groups, sources, research documents and saved reports.
- `/explorer/` filters by country, region, income group, goal, target,
  indicator, year, source and status; custom columns; sorting; pagination;
  chart; CSV/XLSX/JSON/PDF export.
- `/downloads/` bundled snapshots and API quick reference.
- `/reports/` country, goal, comparison, region, indicator, 2030 and data
  quality reports. Configurations are saved per session; reports have a
  private share link and CSV/XLSX/JSON/PDF exports. Sections include executive
  summary, key statistics, tables/charts, methodology, limitations and
  bibliography.
- `/api/v1/` public read-only API with pagination, filtering, CORS and per-IP
  rate limits; documented at `/api/v1/`.

### Research and AI

- `/research/assistant/` and `POST /api/v1/assistant` retrieve stored evidence
  before answering. The model is instructed to cite evidence ids; numerical
  tokens are checked against retrieved values and unsupported numbers are
  flagged. Without an OpenRouter key the assistant returns a structured,
  extractive evidence brief instead of failing.
- `/research/relationships/` correlation matrix, scatter plots, OLS
  regression and indicator-pair explorer, with explicit correlation-is-not-
  causation language.
- `/research/documents/` official research library with publisher, date, type
  and source link.

### Trust, administration and operations

- `/methodology/` explains calculation and trust rules, including the SDSN
  2023 vs 2000–2022 distinction, missing-is-not-zero, estimation statuses,
  source precedence, normalisation, projections and AI limitations.
- `/sources/` source registry; `/data-quality/` coverage, status, source
  freshness, ingestion runs, goal coverage and a country × goal availability
  matrix.
- Django admin registers every model. Observations are read-only; corrections
  are an audited separate record and never overwrite the source value. Data
  sources can be refreshed from the admin.
- API rate limits, validated external URLs, bounded timeouts/retries, cached
  last-known-good source snapshots, independent ingestion jobs, audit logs and
  a `/healthz` endpoint that also reports catalogue counts.
- `DATABASE_URL` enables PostgreSQL/MySQL; SQLite remains the zero-dependency
  default. Indexes cover country, indicator, year, source and status queries.

### Learning layer

- `learning` Django app with `Course`, `Module`, `Lesson`, `Quiz`, `Question`,
  `Enrollment`, `Progress` and `Certificate` models.
- Markdown lessons under `learning/content/` with YAML front matter and quiz
  YAML. `python manage.py seed_courses` upserts content idempotently, respects
  `draft: true`, and never overwrites progress.
- Native catalogue (`/learn/`), course home, lesson pages, server-side quiz
  grading with per-question explanations, and a final assessment that unlocks
  only when all published lessons are complete.
- Anonymous progress in `localStorage`; registered progress in the database;
  user-confirmed merge of browser progress into an account.
- Dependency-free PDF certificate generation, owner-only download and a public
  `/learn/verify/<uuid>/` page. Generation is retried on download and never
  blocks course completion.
- Read-only course/lesson/certificate API and authenticated progress API under
  `/api/v1/`.
- Course/lesson sitemap entries, schema.org `Course`/`LearningResource` JSON-LD,
  goal-page related-lesson cards, and robots exclusions for verification and
  account pages.
- Localisation into Indonesian, Spanish, Portuguese and French: a header
  language selector, translated site shell and learning UI, translated course
  metadata, and `<lesson>.<lang>.md` body translations with an English fallback.
- Tests cover rendering, quiz scoring, progress and merging, certificates,
  draft permissions, API contracts, sitemap/JSON-LD, the content pipeline and
  localisation.

### Boundaries of the learning release

- Courses are authored in Markdown/YAML and committed to git; there is no web
  WYSIWYG editor.
- Videos, cohorts, forums, payments and SCORM/xAPI are out of scope.
- The public API deliberately omits quiz questions and answer keys; quizzes are
  web-only in this release.
- Lesson body translations are added file by file. Untranslated bodies fall
  back to English and the page says so; course, module and lesson titles are
  translated for all four additional locales.

## Deliberate boundaries

- The full UN indicator hierarchy is present for all 251 indicators, but this
  release ingests observations for 21 selected official indicators. The
  data-quality dashboard exposes the remaining coverage gaps.
- Detailed five-year age-sex population pyramids require UN World Population
  Prospects tables that are not bundled. The demographics page shows the three
  published WDI age bands and labels the limitation.
- No Sankey diagram is fabricated; the imported datasets do not contain a
  reliable, consistently defined flow table.
- Live adapters for the remaining priority providers are catalogued but not
  enabled. They cannot be enabled by a page request; adding one requires an
  adapter, validation and an ingestion run.
- AI-generated answers are not authoritative. They are grounded only in
  retrieved platform evidence and are always accompanied by source and
  limitation sections. Projections are separately labelled and never written
  into the observation table.
- Research document summaries are curated descriptions of the publisher's
  scope. The original publication remains authoritative.

## Verification

```bash
python manage.py check
python manage.py test information intelligence learning
```

The suite covers the legacy SDG Index regressions (published values, missing
vs zero, aliases, source caching, sitemaps and optional services) plus the new
catalogue shape, provenance, country themes, comparison engine, trend and
forecast behaviour, every new page, API contracts, CSV/XLSX/JSON/PDF exports,
report round-trips and ingestion failure isolation. The learning tests add
course/lesson rendering, server-side quiz scoring, anonymous progress merging,
certificates and verification, draft permissions, API contracts, sitemap and
JSON-LD output, the Markdown/YAML content pipeline and the four additional
locales. A clean `migrate` against an empty database is also verified during
delivery.