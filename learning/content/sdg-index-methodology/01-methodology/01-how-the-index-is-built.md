---
slug: 01-how-the-index-is-built
title: How the index is built
title_id: Bagaimana indeks dibangun
title_es: Cómo se construye el índice
title_pt: Como o índice é construído
title_fr: Comment l'indice est construit
order: 1
minutes: 5
indicator: SDSN.INDEX
quiz: quizzes/01-how-the-index-is-built.yaml
published: true
---

## Four construction choices

A composite index is the result of choices. For the SDG Index, the important
ones are:

1. **Indicator selection.** Which measures represent each goal?
2. **Normalisation.** How is each indicator converted to a common scale?
3. **Weighting.** How much does each indicator or goal contribute?
4. **Aggregation.** How are the pieces combined into a single score?

Change any of these and the ranking can change, even if the underlying world
has not. That does not make the index arbitrary; it makes it a model. A model
is useful when its assumptions are stated and appropriate for the question.

## Normalisation

Indicators arrive in different units: percentages, ratios, dollars, years.
Normalisation maps each one onto a comparable scale, typically 0 to 100, using
a target and a baseline or a minimum and maximum. The choice of baseline
matters. A country's score reflects both its value and the distance the index
uses to define "good".

## Aggregation

The index combines indicators within goals and goals within the overall score.
An arithmetic mean lets a strong indicator offset a weak one. Other aggregation
rules penalise imbalance more strongly. The published methodology documents the
choice; the practical consequence is that a high overall score can coexist with
a low score on one goal.

## What to do with this knowledge

You do not need to reproduce the index to use it well. You need to know that it
is constructed, that its edition matters, and that its components can tell a
different story from the headline. The [methodology page](/methodology/) is the
reference for the edition used here.