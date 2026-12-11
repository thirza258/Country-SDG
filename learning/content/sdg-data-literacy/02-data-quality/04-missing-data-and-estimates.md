---
slug: 04-missing-data-and-estimates
title: Missing data, zeros and estimates
title_id: Data hilang, nol, dan estimasi
title_es: Datos faltantes, ceros y estimaciones
title_pt: Dados ausentes, zeros e estimativas
title_fr: Données manquantes, zéros et estimations
order: 2
minutes: 7
goal: 3
indicator: SH.STA.MMRT
quiz: quizzes/04-missing-data-and-estimates.yaml
published: true
---

## The most important distinction on this site

A missing value and a zero are different claims.

- **Zero** means the source published a value of zero.
- **Missing** means no comparable observation was published for that country,
  indicator and year.

The site never fills a missing value with zero. It omits the row or shows the
country as not assessed. This rule is stated in the methodology and enforced in
the data model. It exists because the opposite mistake is so easy to make and so
damaging: a country with no reported data would look like a country with no
progress.

## Estimates are not gaps

Some series are estimated or modelled even when a value exists. Maternal
mortality, for example, is often produced through a modelled estimate because
civil registration is incomplete in many countries. The number is still useful,
but it should be described with its status. The site flags estimates and
modelled values in the observation record.

## Coverage changes the comparison

A goal score may cover 166 countries, or 151, depending on the goal. The goal
page states how many countries were assessed and lists the countries that were
not. If you compare a country with the world average, check that both are based
on the same coverage.

The same caution applies to time. An indicator may have a different latest year
in different countries. A table that sorts by "latest value" can therefore mix
years without saying so. Read the year column, not just the value column.

## What to do when data is missing

1. Say that it is missing.
2. Say which definition or coverage rule produces the gap, if the source
   explains it.
3. Use a different indicator only if you can explain why it is a fair
   substitute.
4. Do not interpolate silently. If you model a gap yourself, label it as your
   estimate.

Missing data is information. It tells you where the measurement system is
thin, and that is often part of the development story.