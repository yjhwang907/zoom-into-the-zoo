# Labelling Protocol — animal–question table (workbook D1)

This protocol describes how the team labels the workbook, as it is set up in the workbook's own instruction sheets (`읽어 주세요`, `애매한 칸 확인`, `뺀 질문`, `1단계 구분 확인`). Items not yet done are marked **[NOT DONE]**, so the report does not claim them.

## 1. Unit of labelling

- One cell = one representative animal × one question.
  - Stage 1: 23 animals × 71 questions.
  - Stage 2: species × 43 questions.
- The question is about what a child can **see** at the enclosure. Examples: size compared with the child, number of legs, fur or scales, colour and pattern.

## 2. Allowed values

| Value | Meaning | How the model uses it |
|---|---|---|
| `예` (yes) | Clearly true when the animal is seen | Expected answer = yes |
| `아니요` (no) | Clearly false | Expected answer = no |
| `애매` (ambiguous) | Hard to judge by eye, or depends on viewing | Not used to separate animals (every answer equally likely) |
| `종마다 다름` (differs by species) | True for some species of this representative animal, false for others | Not used in Stage 1; Stage 2 uses species-level values |
| Option name (3-choice / colour / pattern) | Which option a child would pick | Expected option(s) |

## 3. Rules

1. **Observable only.** Knowledge questions such as "Is it a mammal?" are removed from the game. They become fun facts after the answer (sheet `뺀 질문`).
2. **Observation difficulty** is set per question:
   - easy: children rarely get it wrong; the model trusts the answer about 95%;
   - normal: about 85%;
   - hard: easily missed; about 72%.
   The model's tolerance for wrong answers follows this difficulty.
3. **If in doubt, mark `애매`** and add the cell to the sheet `애매한 칸 확인` with the reason and what to check. Do not force a yes/no.
4. **Site-dependent questions must be checked on site.** Examples: D05 "indoor exhibit" and E08 "several animals".
5. **Separability check.** Sheet `1단계 구분 확인` counts, for the most confusable pair of animals, how many questions tell them apart. The target is 3 or more questions for every pair.
6. **Team check column.** Each Stage 1 row has a "팀 확인" value: confirmed / site check needed / keeper check needed / needs fixing.

## 4. Current status (from the workbook, 11 Dec 2026)

- Ambiguous or species-dependent cells listed for checking: 114 (108 in Stage 1, 6 in Stage 2). Recorded check results: 0.
- Team check column, Stage 1:
  - 4 rows: site check needed
  - 2 rows: keeper check needed
  - 3 rows: needs fixing
  - 62 rows: no status yet
  - 0 rows: confirmed
- **[NOT DONE]** Double labelling of at least 10% of cells by a second person.
- **[NOT DONE]** Agreement statistic (Cohen's kappa).
- **[NOT DONE]** Adjudication record.

## 5. To finish before claiming label quality (suggested procedure)

1. Two team members independently label a random 10% sample of Stage 1 cells: 164 of the 1,633 cells (71 questions × 23 animals). They must not see the existing values.
2. Compute Cohen's kappa over the yes / no / ambiguous categories.
3. Resolve disagreements together and write each decision in the sheet `애매한 칸 확인`, column "확인 결과".
4. Update the team-check column and report the counts.
