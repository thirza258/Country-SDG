---
slug: 08-using-the-public-api
title: Using the public API
title_id: Menggunakan API publik
title_es: Usar la API pública
title_pt: Usar a API pública
title_fr: Utiliser l'API publique
order: 2
minutes: 5
goal: 17
quiz: quizzes/08-using-the-public-api.yaml
published: true
---

## The API is the same data, in JSON

The public API exposes read-only endpoints under `/api/v1/`. The documentation
page lists every endpoint, its parameters and its pagination rules. The learning
API adds `/api/v1/courses/`, `/api/v1/courses/{slug}/`,
`/api/v1/lessons/{course}/{module}/{lesson}/` and
`/api/v1/certificates/{uuid}/verify/`.

A request for a country returns the same profile the page uses. A request for an
indicator returns its definition, unit, source and observations. The fields are
named, so you can build a chart or a report without scraping the HTML.

## Rules that matter in code

- **Missing is omitted.** A missing observation is not returned as zero.
- **Read the status.** Observations carry a status field; estimates and modelled
  values are flagged.
- **Paginate.** List endpoints accept `page` and `page_size`; the response
  includes the page metadata.
- **Respect the rate limit.** Read-only requests are rate-limited per IP. Build
  in a delay or a cache rather than retrying immediately.
- **No answers in quiz payloads.** The public API does not expose quiz answer
  keys. Grading happens on the server.

## A small example

```text
GET /api/v1/courses/sdg-data-literacy/
GET /api/v1/lessons/sdg-data-literacy/01-foundations/01-what-the-index-measures/
GET /api/v1/certificates/<uuid>/verify/
```

The first returns the course outline, the second returns a lesson and its
metadata, and the third confirms whether a certificate is valid. None of them
requires an account.

For progress, the endpoint `/api/v1/me/progress/` requires an authenticated
session. It accepts GET to read your progress and POST to mark a lesson
complete. Keep the session cookie and the CSRF token together; the write is a
state-changing request.