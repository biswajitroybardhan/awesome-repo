# Beating Posha (and the 2026 Market) — DIY Counter-Design

## What "beating Posha" means

Posha is a $1,500 (~₹1,25,000) camera-vision cooking robot: it stirs, dispenses, watches the
food with an overhead camera, and adapts heat live. It is single-pan, US-only, needs Wi-Fi,
and costs $14.95/month after 50 recipes.

Our DIY robot doesn't need to copy Posha. For a Bengali household it needs to **win on the
things Posha fundamentally cannot do**:

| Posha's weakness | Our DIY wins with |
|------------------|-------------------|
| Single pan, one dish at a time | **3 simultaneous cooking stations** — dal + rice + bhaji finish together (a real Bengali meal) |
| $14.95/month + cloud recipes, needs Wi-Fi to start | **Fully local, zero subscription, works offline** |
| English-only app and voice | **UI in 13 Indian languages** (see code/i18n.py) |
| Proprietary pan, fixed geometry | **Any pot you own** (kadai, steel bowls) |
| Pre-chopped ingredients only, 4 hoppers | 6 full hoppers + 12 spice cassettes, your choice |
| 50 free recipes, paywalled library | **Unlimited family recipes, free forever** |
| Not sold in India | Built in your kitchen from ₹35,000 |
| 33kg+ / large footprint | Modular, fits on one counter |
| Makes one dish, no breads | **+ Level 6 Flatbread Station: roti, layered parotta, luchi in parallel with the thali** |
| Whole robot cost | **≈ ₹45,000 across Levels 1-6** | 

## The Counter-Design: "Tri-Pot Kitchen Brain" (Level 5)

```
                 [Overhead Raspberry Pi camera + CV]
                                │
   ┌────────────┬───────────────┴──────────────┬────────────┐
   │  Hopper rack (auger steppers)             │            │
   │  6 solids + 12 spice cassettes            │  Touch UI  │
   │  3 peristaltic pumps (oil/water/ghee)     │  (phone /  │
   │  1 load-cell weigh station                │  Telegram) │
   └──────┬─────────────────┬──────────────────┴────────────┘
          │                 │
   ┌──────▼──────┐   ┌──────▼──────┐   ┌──────▼──────┐
   │ Station A   │   │ Station B   │   │ Station C   │
   │ Induction   │   │ Induction   │   │ Induction   │
   │ + stir      │   │ + stir      │   │ + stir      │
   │ + zero-cook │   │ + zero-cook │   │ + zero-cook │   ← "zero-cook" = keep-warm/no-burn
   │ DAL         │   │ RICE        │   │ BHAJI       │
   └─────────────┘   └─────────────┘   └─────────────┘
```

### What each station is (already built in Levels 1-4)
Each station = your existing induction cooktop + DC gear motor stirrer + DS18B20
temperature sensor + relay. A Bengali meal becomes a **parallel recipe file**:

```
BengaliThali: steps that run across 3 stations at once (low-oil version)
  Station A (Dal):   dry-toast spices → water bloom → add dal → pressure cook (20 min, <=2ml oil)
  Station B (Rice):  rinse → boil → steam-no-stir → rest (18 min, 0 oil)
  Station C (Bhaji): water bloom → steam-wilt veg → reduce → ghee finish (15 min, <=4ml oil)
  >>> all three "DONE" together — finished thali in ~20 min
```

Posha cooks one dish in one pot. Our Brains finishes 3. That is the whole pitch.

## New Parts for Level 5 (adds ~₹14,000 → grand total ~₹35,000)

| # | Component | Qty | Est. ₹ | Purpose |
|---|-----------|-----|--------|---------|
| 20 | Induction cooktop (2nd + 3rd) | 2 | 5,000 | You may already have spares or buy 2× ₹2,500 |
| 21 | DC gear motor + L298N + 4ch relay + DS18B20 (per extra station) | 2 sets | 1,400 | Makes stations B & C |
| 22 | NEMA17 stepper motor + A4988 driver | 6 | 2,100 | Auger-feed solid hoppers (rice, dal, veg, paneer) |
| 23 | 12V peristaltic pump (3rd) | 1 | 550 | Ghee/dahi line |
| 24 | HX711 load cell (5kg) + frame | 1 | 350 | Weigh dispensed amounts (Posha charges ₹3,025 extra for this) |
| 25 | Auger tubes + funnels + hopper boxes (food-safe PVC) | 6 | 1,200 | Dispense hoppers |
| 26 | Mini vibratory modules for spice cassettes | 12 | 1,800 | Auto-release pinches of masala (uses 3.3V vibration motor) |
| 27 | Raspberry Pi camera arm (existing L3 camera) | – | – | Reuse |
| 28 | 12V 10A SMPS + wiring + heatshrink | 1 | 800 | Power multiple stations |
| | **Level 5 total** | | **≈ ₹13,200** | |

**Grand total all 5 levels: ≈ ₹35,000** vs Posha ~₹1,25,000 + subscription.

## Level 5 Software Plan (modify existing files)

### 1. Multi-station scheduler (replace single-recipe loop in loop())
Add a `Station` struct array. `loop()` round-robins: advance each station's recipe step
independently. All existing `executeStep`, pump, and STOP handling just move into a
per-station context. **Implemented in `code/level5-tripot.ino`** (non-blocking per-station
state machine: DISPENSE → HEAT → HOLD → DONE, with DS18B20 multi-drop on one bus).

```cpp
struct Station {
  RecipeStep* steps;   // pointer to its recipe array
  int stepCount;
  int currentStep;
  float temp;          // its own DS18B20 reading / motor / relay pins
  bool active;
};
Station stations[3];
void loop() {
  for (int s = 0; s < 3; s++) {
    if (stations[s].active) runStation(stations[s]);
  }
  checkForCommands();
}
```

Concretely: store pin numbers + recipe per station; `runStation()` is your existing
`executeStep()` but parameterized by pins. ~60 lines of refactor.

### 2. Hopper auger dispensing (solids)
Same pattern as pumps: turn NEMA17 by N steps ≈ X grams, calibrated with the load cell.

```cpp
void dispenseSolid(int grams) {
  int steps = grams * STEPS_PER_GRAM;    // calibrate: run 200 steps, weigh, adjust
  for (int i = 0; i < steps && !stopRequested; i += 200) {
    runAuger(200);                       // 200 steps = 1 full turn of a proper thread
    delay(15);
  }
}
```

### 3. Camera vision upgrades (already have L3 doneness.py)
Add **per-pot region AI**: split the Pi camera frame into 3 roof-CV windows (one per
station). Classify each region (raw/cooking/done + steam). Reuse the existing
`get_doneness_score()`; call it per window, then send `STOP/START` per station.

That is exactly Posha's one-pan vision, done locally, for 3 pots, free.

### 4. Free phone control via Telegram (replaces paid apps)
Telegram bot is free, no cloud, no subscription:

```python
# minimal - full version in code/level4-webapp.py pattern
from telegram.ext import Application
async def cmd_start(update, ctx):
    await update.message.reply_text("Dahl on Station A. Rice on B. Start? (y/n)")
    ...
bot = Application.builder().token("YOUR_BOT_TOKEN").build()
```

Flow: your phone → "start thali" → robot allocates stations → Telegram sends
"Dal DONE @ 7:42 PM" → photo from Pi camera. Push notifs on done = keeps you out of kitchen.

## Honest Limits (we don't fake these)
1. **Vision quality.** Posha trained on tens of millions of cooking images. Our CV
   heuristics (histogram/steam/edge) work for color-change cues (bhuna, simmer, steam) but
   won't match its caramelization nuance. Accept: good-enough for "done/not-done".
2. **Build reliability.** Posha is industrial, tested 40,000+ cycles. Our first build is a
   hobby machine — supervise the first 10 runs, thermal-fuse everything.
3. **Still can't chop/fish-cut/deep-fry** — matches the ENTIRE market (even Posha can't).
4. **Watch & learn AI like Nosh's voice/YouTube-recipe AI** — skip; not needed, "your 50
   family recipes" > "1,000 generic recipes".

## Verdict
For the stated goal — replace a Bengali house cook — the DIY Tri-Pot build genuinely beats
Posha: it makes the full meal (not one dish), costs ~₹35K (not ₹1.25L+subscription), works
offline, and cooks your family's recipes forever. Posha wins only on polish and prepackaged
recipe variety.

- **Wants everything this weekend, no soldering?** Buy Nosh AI Robot ₹89,999.
- **Wants max capability for the Bengali kitchen, enjoys building?** Build Levels 1→5.