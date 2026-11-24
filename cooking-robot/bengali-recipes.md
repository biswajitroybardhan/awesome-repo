# Part 4: Bengali Recipe Programming (Low-Oil Focus)

Program **your** family's recipes exactly. Each recipe is an array of steps the robot executes:
heat → hold temperature → stir at a speed → dispense → next step.

**House rule: ≤ 5 ml oil per dish.** The robot's oil pump is calibrated for tiny bursts.
Deep-fried luchi/beguni is the **one deliberate exception**, flagged FESTIVAL ONLY, run in the
Level 6-C fry module.

## The 4 low-oil techniques the robot uses (no OTG, no air-fryer, no non-stick needed)

| Technique | How the robot does it | Replaces |
|-----------|----------------------|----------|
| **Dry-toast whole spices** | empty pot to 130-140°C for 60s, spices bloom in dry heat | frying spices in oil |
| **Water-bloom ground spices** | splash of hot stock/tomato-water into the pot, spices open up in the liquid | oil bhuna base |
| **Steam-finish (bhapa)** | covered pot, 100-150ml water at 95-100°C | deep/shallow frying veg |
| **Low-oil finish** | the LAST ≤5ml of oil/ghee added at the end, as flavour, not cooking medium | frying the whole dish in oil |

Supporting habits baked into every recipe: **wash first** (drains surface starch → less
sticking → less oil needed), **dry toast**, and **reserve cooking stock** from dal/rice to
use as the jhol/bhaji base.

## Recipe Template

```cpp
struct RecipeStep {
  const char* description;  // Shown on LCD
  float targetTemp;         // °C
  int durationSeconds;
  int stirSpeed;            // 0-255 (0 = no stir, e.g. during steam)
  bool clockwise;           // direction
  int oilMl;                // ≤ 5 ml per dish (clamped in code)
  int waterMl;              // stock/bloom water
  int spiceAmount;          // pump dispense (or dry-toast step)
};
```

## Recipe 1: Musur Dal (≤ 2 ml oil)

```cpp
RecipeStep musurDal[] = {
  // Wash dal separately (manual pre-step)
  {"Dry-toast spices...", 130, 60,  0,   true, 0, 0,   2},   // panch phoron, dry roast
  {"Bloom in stock...  ", 100, 60,  0,   true, 0, 200, 0},   // hot water bloom
  {"Boiling water...   ", 100, 120, 0,   true, 0, 400, 0},
  {"Adding dal...      ", 90,  40,  120, true, 2, 0,   0},   // 2ml only: foam-over stop
  {"Pressure cooking...", 100, 900, 150, true, 0, 100, 0},   // 15 min cook
  {"Ghee finish...     ", 100, 60,  180, true, 3, 0,   1},   // last 3ml, flavour only
  {"Simmering...       ", 60,  60,  100, true, 0, 0,   0},
  {"DONE!              ", 0,   0,   0,   true, 0, 0,   0},
};
```

**Why it works:** dal needs oil only to stop foam-overs (2ml at add time) and for taste.
Dry-toasted phoron + water bloom give the aroma without a 30ml tadka.

## Recipe 2: Aloo Jhol (≤ 5 ml oil)

Jhol stirs **one direction only** early on to keep potatoes whole. The old "fry potatoes in
30ml" step becomes a **water-sear**: potatoes soften in their own starchy water instead.

```cpp
RecipeStep alooJhol[] = {
  {"Dry-toast spices...", 130, 60,  0,   true, 0, 0,   3},
  {"Bloom liquid...    ", 100, 30,  0,   true, 0, 100, 0},   // tomato-water / stock
  {"Water-sear potato..", 120, 240, 60,  true, 0, 150, 0},   // SLOW one-way stir
  {"Add main water...  ", 100, 60,  60,  true, 0, 400, 0},
  {"Simmer 10 min...   ", 90,  600, 120, true, 0, 50,  5},
  {"Oil finish...      ", 60,  30,  80,  true, 5, 0,   0},   // last 5ml, at the end
  {"Reduce/thicken...  ", 60,  300, 80,  true, 0, 0,   0},
  {"DONE!              ", 0,   0,   0,   true, 0, 0,   0},
};
```

## Recipe 3: Bhapa Begun (steamed, 0 ml) — replaces oil-fried Begun Bhaja

Steaming (covered pot, small water) is the authentic low-oil path for eggplant — no non-stick,
no deep fry needed.

```cpp
RecipeStep bhapaBegun[] = {
  {"Slice + salt...    ", 25, 300, 0,   true, 0, 0,   0},    // manual: draw out moisture
  {"Steam 8 min...     ", 100, 480, 0,  true, 0, 150, 0},    // covered, steam softens
  {"Mustard bloom...   ", 100, 60,  0,  true, 0, 50,  3},    // mustaard/ground spices in hot liquid
  {"Stir-mash blend... ", 60,  120, 40, true, 0, 0,   0},    // robot mixes; final mash by hand
  {"DONE!              ", 0,   0,   0,   true, 0, 0,   0},
};
```

**Honest note:** true paper-thin bhapa begun mash is a 30-second hand finish — the robot does
the steaming and blending; the final fold-in is human (same for dough).

## Recipe 4: Mixed-Veg Bhaji (≤ 3 ml)

```cpp
RecipeStep bhaji[] = {
  {"Water-bloom spices.", 100, 30,  0,  true, 0, 100, 3},
  {"Steam-wilt veg...  ", 100, 480, 80, true, 0, 50,  0},    // covered pot
  {"Reduce...          ", 80,  300, 100,true, 0, 0,   0},
  {"Ghee finish...     ", 60,  30,  40, true, 3, 0,   0},
  {"DONE!              ", 0,   0,   0,   true, 0, 0,   0},
};
```

## Recipe 5: Rice (Fully Automatic, 0 ml)

Easiest — no stirring, no oil.

```cpp
RecipeStep rice[] = {
  {"Adding water...    ", 25, 5,   0,   true, 0, 500, 0},     // 1:2 ratio
  {"Rinse cycle...     ", 25, 60,  100, true, 0, 0,   0},     // gentle rinse (less starch)
  {"Drain + refill...  ", 25, 5,   0,   true, 0, 400, 0},
  {"Boiling...         ", 100, 300, 0,  true, 0, 0,   0},
  {"Steaming (low)...  ", 60,  900, 0,  true, 0, 0,   0},     // NO STIR
  {"Rest...            ", 40,  300, 0,  true, 0, 0,   0},
  {"DONE!             ", 0,   0,   0,   true, 0, 0,   0},
};
```

## Festival Frying — the ONE exception (Level 6-C luchi module)

Luchi, poori and beguni are deep-fried; that is their definition. The L6-C fry module keeps a
hot-oil bath **only for festival runs**, clearly flagged in the UI and app:

- Recipes for luchi live here but print `FESTIVAL ONLY — DEEP FRY, >5ml/day` when loaded
- The rest of the week the fry bath stays cold/empty
- Thermal safety rules from `flatbread-station.md` apply (oil ≤ 200°C, supervised)

If you ever want a strictly oil-free festival table, swap luchi for **dhoka** (steamed
chickpea squash) or **bhapa pitha** — both run on the steam technique above with 0 ml.

## Division of Labor (Robot vs. Human)

| Task | Robot? | Reason |
|------|--------|--------|
| Dal (pre-mixed masala) | ✅ Auto, ≤2ml | Dry-toast + water bloom |
| Rice | ✅ Auto, 0ml | Simple structure |
| Jhol (pre-cut veg) | ✅ Auto, ≤5ml | Water-sear + simmer |
| Bhaji (pre-cut veg) | ✅ Auto, ≤3ml | Steam-wilt + ghee finish |
| Bhapa begun | ✅ Auto, 0ml | Steam module |
| Roti (chapati) | ✅ Auto, 0ml | Press maker needs no oil |
| Parotta / layered paratha | ✅ Auto, ≤2g ghee (optional skip) | Dry lamination possible |
| Luchi / poori | ⚠️ Festival only, L6-C | Deep fry = deliberate exception |
| Masala grinding | ⚠️ Semi | Needs mixer grinder |
| Veg/fish cutting | ❌ No | No machine at home price |
| Dough kneading | ⚠️ Semi | Mixer dough hook + rest |

**Smart division of labor:** Robot runs rice + dal + jhol/bhaji low-oil while *you* spend only
~20 minutes cutting vegetables. That is the realistic zero-stress setup for a Bengali kitchen.

## Calibration Notes
- Pump dispense rate varies (~2-40 ml/min depending on tube). Before cooking, run each pump
  into a measuring cup for 10 seconds and note exact ml — then adjust the `delay(ml * X)`
  multiplier in code (see `code/level2-pumps.ino`).
- The oil pump now needs a **tiny-burst calibration** (1-5 ml). If your pump delivers more than
  1ml/sec, reduce `MS_PER_ML_OIL` so a 5ml burst is accurate. The code clamps every oil
  amount to `MAX_OIL_ML` (5) as a safety cap.
- Temperature targets assume induction cooktop. Gas burners respond slower — widen the
  hysteresis band if your robot overshoots on gas.