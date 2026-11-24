# PRODUCTION ACTION PLAN
## Concrete Steps · Solo Pipeline · Clip Studio Paint
*Check these off as you go. Don't skip ahead.*

---

## PHASE 0 — SETUP (Day 1 · ~2 hours)

- [x] **Step 0.1** — Create folder structure ✓ (created on disk)
```
cartoon-series/
├── design-bible/          (already done ✓)
├── characters/silhouettes/
├── characters/turnarounds/
├── characters/expressions/
├── backgrounds/masters/
├── backgrounds/exports/
├── storyboards/
└── episodes/ep01/
```
- [ ] **Step 0.2** — CSP: `Window > Workspace > Animation`, pin Timeline palette
- [ ] **Step 0.3** — Create BG template: `File > New` → 3840×2160 px, 300dpi → make layer set: `[sky] [far] [mid] [near] [lighting] [fx]` → `File > Register > As Material` → name "BG_TEMPLATE"
- [ ] **Step 0.4** — Create character template: 2480×3508 px (A4 portrait), register grid ruler + 6 columns labeled head/chest/waist/knees
- [ ] **Step 0.5** — Set up 3 brushes only (don't hoard): Pencil rough (pencil, 40% opacity), Ink line (mapping pen, stabilization 12), Paint soft (opaque watercolor)

**Definition of done:** templates registered, brushes pinned to one toolbar.

---

## PHASE 1 — CHARACTER SILHOUETTES (Days 2–3 · 1–2 hr/session)

- [ ] **Step 1.1** — Raj first: new file → black fill brush → draw 10 tiny full-body shapes (~200px tall each). Rule: no interior lines, no details.
- [ ] **Step 1.2** — Test: zoom out to 25%. If you can tell it's "small kid with big head" instantly → winner. Mark top 3.
- [ ] **Step 1.3** — Repeat ×10 silhouettes each for Leela, Dada, Maa, Baba, Pisi (one character per session)
- [ ] **Step 1.4** — Lineup test: place all six winners side by side at correct relative heights (use height chart from characters-bible). No two silhouettes should be confusable.
- [ ] **DELIVERABLE:** `characters/silhouettes/cast-lineup.png`

**Definition of done:** 6 readable silhouettes + lineup image saved.

---

## PHASE 2 — TURNAROUNDS (Days 4–9 · one character per day)

Per character (repeat exactly):
- [ ] **a)** Open character template → paste winning silhouette on layer 1, lock it, 30% opacity
- [ ] **b)** Draw front view over it (rough pencil layer)
- [ ] **c)** Add horizontal eye-line ruler (`Layer > Ruler`) — every view must share this line
- [ ] **d)** Draw ¾ view → side → back on same ruler
- [ ] **e)** Ink pass on separate layer (only after ALL 4 views roughed)
- [ ] **f)** Flat color fill per palette hex codes from bible (bucket tool, closed gaps = 8px expand)
- [ ] **g)** Export PNG → `/characters/turnarounds/`

Order: Raj → Leela → Dada → Maa → Baba → Pisi

**Definition of done:** 4 views inked + colored, eye-lines match across all views.

---

## PHASE 3 — EXPRESSIONS (Days 10–11)

- [ ] **Step 3.1** — Copy face region of each turnaround (¾ view) onto new sheet
- [ ] **Step 3.2** — Draw 6 faces minimum: happy · angry · shocked · smug · sad · scheming
- [ ] **Step 3.3** — Priority order if time is short: Raj, Leela, Maa (they carry most comedy)

**Definition of done:** 6 expressions × top-3 characters minimum.

---

## PHASE 4 — HERO BACKGROUND #1: HOME INTERIOR (Days 12–16)

- [ ] **Step 4.1** — Load BG_TEMPLATE → `[far]` layer: grayscale value sketch, 30–45 min max, composition only (door left third, kitchen alcove right, veranda foreground bottom). Zoom out constantly.
- [ ] **Step 4.2** — Perspective: `Layer > Ruler > Perspective` → 2-point, vanishing points outside canvas edges
- [ ] **Step 4.3** — Block geometry on `[mid]`: walls, door, window, fan ceiling mount — straight lines ONLY via ruler snap
- [ ] **Step 4.4** — Props pass on `[near]`: pull from bible list (almirah, calendar, steel tumblers, tulsi, cycle outside door)
- [ ] **Step 4.5** — Color: grayscale → overlay color layers (`Layer > New Layer > Color Overlay` per material zone) → then paint lighting on `[lighting]` at 50% opacity, ONE light source (window, morning haze mood)
- [ ] **Step 4.6** — Detail last, only where camera will point (kitchen doorway + study table get detail; ceiling stays simple)
- [ ] **Step 4.7** — Flatten copy → export PNG 3840×2160 → `/backgrounds/exports/LOC-01_home.png`

**Definition of done:** reads clearly at phone-screen size; warm; lived-in.

---

## PHASE 5 — STYLE TEST GATE ⚠️ DO NOT SKIP (Day 17)

- [ ] **Step 5.1** — New canvas 1920×1080 → drop LOC-01 BG
- [ ] **Step 5.2** — Drop Raj turnaround (¾ view) on top → scale so he's ~40% frame height standing near door
- [ ] **Step 5.3** — Ask brutally:
  - Does he pop against the painted BG?
  - Do his flat colors clash with BG lighting? (Fix: subtle rim-light layer on character, NOT more BG detail)
  - Does scale feel right vs door?
- [ ] **Step 5.4** — Fix issues → re-test. Only when it looks like a screenshot from a real show → LOCK STYLE.
- [ ] **DELIVERABLE:** `storyboards/style-test.png` ← this is your north star forever

---

## PHASE 5B — REMAINING BACKGROUNDS (Weeks 4–5)

Repeat Phase 4 workflow per location, in this order:
- [ ] LOC-02 street exterior (reuse tree canopy technique from home veranda)
- [ ] LOC-03 city vista (paint once, then make 5 lighting variants by changing sky+overlay layers only)
- [ ] LOC-04 both schools (share courtyard template, swap signage/building colors)
- [ ] LOC-05 plant gates (mostly silhouette work — cheapest BG, do at dusk for drama)
- [ ] LOC-06 market, LOC-07 park/lake

---

## PHASE 6 — FIRST MOTION TEST (after style gate)

- [ ] **Step 6.1** — Raj walk cycle: timeline 24fps × 24 frames (1 sec loop) — contact/down/pass/up keys
- [ ] **Step 6.2** — Export MP4, watch 10× — fix weight before pride
- [ ] **Step 6.3** — Cut-out rig test: separate Raj's limbs into layers, parent hierarchy in timeline, animate a wave — this decides if series animation is rigged (fast) or frame-by-frame (slow)

---

## WEEKLY RHYTHM (ongoing)
| Session | Length | Task |
|---|---|---|
| Daily | 1–2 hr | One checklist item above |
| Sunday | 2 hr | Review week's output vs design bible · fix inconsistencies |

## RULES
1. Finish ugly > perfect unfinished. Ship each phase.
2. Never redesign after style gate without writing WHY in this file.
3. If stuck >30 min on anything → simplify the drawing, not the plan.
