# Image Provenance — `Pick-Your-AI/pick-your-ai-schema`

Recorded per [`pick-your-ai-brand-kit/imagery.md`](https://github.com/Pick-Your-AI/pick-your-ai-brand-kit/blob/main/imagery.md) and `github-showcase-skill` Option A icon workflow.

## `assets/icon.png`

- **Used in:** `docs/images/banner.png`, `docs/images/card.svg`, `assets/social-preview.png` (and repository showcase surfaces)
- **Date (UTC):** `2026-12-18T02:06:53Z`
- **Tool:** `codex exec` (`codex-cli 0.178.0`)
- **Model:** `gpt-6.2-astra` (as reported in Codex session rollout)
- **Seed:** `not supported`
- **Requested:** 1 image per invocation × 4 serial candidate slots (round 1)
- **Selected candidate:** `r1-slot-2` — session `01a286df-3c10-7ae1-b9ae-04afc63ada95`, source `$CODEX_HOME/generated_images/01a286df-3c10-7ae1-b9ae-04afc63ada95/exec-9fb007cb-0a3b-47b0-916c-85c2b9a110a4.png`
- **Selection rationale:** Strongest stroke weight, balanced database cylinder and 3x3 table grid proportions, and most legible amber spark at 48 px (slots 1, 3, and 4 survived with thinner strokes or smaller spark).
- **Post-processing:** `showcase.py 1.0.0` (`ct-std-v1`) `content icon normalize --ground auto --strict --min-contrast 4.5 --ocr` (flat `#F0FDFA` background removed to transparent 1024 × 1024 RGBA, normalized inks `#0F766E` / `#B45309`, strict contrast and OCR verified)
- **Output SHA-256:** `8d4801cb14d6dcd5b2bc2d6b91d44c68e9a0fa81f21110462be5b9275e5f3959`
- **Output size:** `111529 B` (108.9 KB)
- **Alt text:** Illustration: flat geometric teal three-segment database cylinder linked to a three-by-three table grid with a single amber spark dot at the top-right corner.
- **Raw candidates storage:** Local operator scratch workspace outside git (never committed)

### Candidate Evaluation (Round 1)

| Slot | Codex session ID | Source (`$CODEX_HOME`-relative) | Outcome |
| --- | --- | --- | --- |
| r1-slot-1 | `01a286de-d667-7462-99d0-a04fb71b1625` | `$CODEX_HOME/generated_images/01a286de-d667-7462-99d0-a04fb71b1625/exec-88c2889f-c5bb-497b-bcaa-d3156c4e8618.png` | Not selected (`qa=warn`, superseded by slot 2) |
| r1-slot-2 | `01a286df-3c10-7ae1-b9ae-04afc63ada95` | `$CODEX_HOME/generated_images/01a286df-3c10-7ae1-b9ae-04afc63ada95/exec-9fb007cb-0a3b-47b0-916c-85c2b9a110a4.png` | **Selected** (`qa=warn`, `111529 B` normalized) |
| r1-slot-3 | `01a286df-b10a-7451-a843-57c77afdc8bc` | `$CODEX_HOME/generated_images/01a286df-b10a-7451-a843-57c77afdc8bc/exec-89f8e5d7-955d-4325-b3cb-74bda6821d82.png` | Not selected (`qa=warn`, superseded by slot 2) |
| r1-slot-4 | `01a286e0-3adb-77a0-9960-ee6226198a1e` | `$CODEX_HOME/generated_images/01a286e0-3adb-77a0-9960-ee6226198a1e/exec-061c3ab9-a9f6-4b82-865b-96377b66ce0e.png` | Not selected (`qa=warn`, superseded by slot 2) |

### Verbatim Prompt

```text
NEON NIGHT REPO ICON · Pick-Your-AI/pick-your-ai-schema

Create one square 1024 × 1024 px image of a single repository glyph.
Use a simple geometric silhouette with a luminous outline and one accent spark.
Fill the entire background with one perfectly flat #F0FDFA colour: no vignette, texture, gradient, shadow or glow in the background. Keep the glyph inside the central 688 × 688 px square.
Size class WIDE: the glyph spans close to the full 688 px width and is about 430 to 560 px tall.

GLYPH: Database cylinder linked to a table grid. On the left, a database cylinder made of three stacked elliptical segments. On the right, a blank rectangular table grid of three rows and three columns with a slightly thicker header row. One short straight connector line joins the middle segment of the cylinder to the left edge of the grid. Every shape is a thin continuous outline with no writing. Flat geometric shapes, even stroke weight, nothing else.
SPARK PLACEMENT: One small filled round dot at the top-right corner of the table grid.
PALETTE: outline #0F766E, glow #14B8A6; one spark in #B45309.
The spark is the only filled shape and the only element in #B45309; keep the
glyph outline in #0F766E so the spark remains distinct at small sizes.

No text, letters, numbers, words, logos, brand marks, human figures or third-party IP.

Produce one image.
The lock pass renders assets/icon.png as a flat glyph in the family's light-surface
inks, without a tile or glow. Do not render the repository name in the image.
```
