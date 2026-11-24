# Level 6: Flatbread Station — Roti / Parotta / Luchi Maker

Make roti, layered parotta/paratha and luchi fully automatically, integrated with the
Tri-Pot Brain (Level 5). Runs alongside the other stations — **rotis come out while dal,
rice and bhaji cook simultaneously.**

## Why this design (and why not "buy a Rotimatic")

| Option | Price | Verdict |
|--------|-------|---------|
| Wonderchef Roti Magic (fully auto) | ₹59,999 (MRP ₹1,02,000) | Makes roti only, standalone, no luchi/parotta |
| Rotimatic Plus / NEXT | ₹1,25,000+ | Roti + many modes but costly, single-purpose |
| Press-style roti maker (Bajaj, Libra) | ₹2,000–3,200 | **Our base hardware** — cooks both sides at once, no flip mechanism needed |
| **DIY Level 6 (this design)** | **≈ ₹10,000 (roti+parotta), +₹6,000 (luchi)** | Roti + parotta + luchi, integrated with the whole robot, works while other pots cook |

**Key trick:** press-style roti makers have TWO heated non-stick plates. Both sides cook
simultaneously → **no flipping mechanism required** (the hardest part of roti automation).
We purchase one (~₹2,200), then motorize the press lever with a linear actuator and wire it
into our ESP32 + Pi brain.

## Architecture

```
              [RASPBERRY PI CAMERA → golden-brown doneness check]
                                │
  ┌─────────────┬───────────────┴───────────────────────┐
  │ L6-A ROTI   │ L6-B PAROTTA (same machine + folders) │ L6-C LUCHI (optional)
  │             │                                       │
  │ Dough hopper│  adds: ghee/oil mist (pump)           │  thin-press disc →
  │ extrude ball│  scraper folds disc into layers       │  oil bath 175-180°C
  │ press+cook  │  re-press → flaky layers              │  dip basket puffs+lifts
  │ eject       │                                       │  drain → serve
  └─────────────┴───────────────────────────────────────┘
```

## Core Module (shared): Motorized Press Maker

Buy a press-style electric roti maker (~8 inch, ₹1,500–3,200). Brands: BAJAJ VACCO Go-Ezzee
MC-02 ₹2,552, C-02 ₹2,579, CMM-01 multipurpose ₹3,212, Libra 950W ₹1,900–2,300, Prestige PRM 5.0.

Remove/gut the manual lever and drive it with:

| Part | Est. ₹ | Purpose |
|------|--------|---------|
| 12V linear actuator, 100mm stroke, ~188N (Probots PA-T8-12-100-188 ₹3,199;  cheap generic 12V 100N 100mm ~₹1,200 on Amazon) | ₹1,200–3,200 | Presses top plate down/up automatically |
| 2-channel relay (reuse from Level 2) | ₹100 | Extend/retract actuator + plate heater on/off |
| DS18B20 (reuse) | – | Plate/surface temperature monitor |
| K-type thermocouple + MAX6675 breakout (₹350) | ₹350 | For luchi oil temperature (needs >200°C range) |

## Module A: Roti (fully automatic)

```
Dough hopper tube ── piston (NEMA17 + lead screw) pushes ~40g out ── cutter wire
(servo) slices ball ── ball drops on centre of bottom plate ── actuator presses both
plates (2mm) ── cook 45-60s (plate thermostat + relay) ── camera confirms golden-brown
── top plate opens ── ejector arm slides roti into keeper basket ── NEXT
```

| New part | Est. ₹ | Purpose |
|----------|--------|---------|
| NEMA17 stepper + A4988 (reuse from L5, or N20 lead-screw motor ₹549) | ₹0-550 | Piston extrusion |
| Food-safe PVC tube ø50mm + piston disc | ₹300 | Dough hopper |
| SG90 servo + wire cutter | ₹200 | Slice dough balls |
| Ejector: servo + long silicone spatula | ₹200 | Push roti off plate |
| Slide/bed: PTFE sheet on press maker base | ₹150 | Non-stick ejection |

**Cycle target:** ~1 roti/minute (matches Wonderchef Roti Magic's 15-in-13-min).

**Sticky-dough handling:** extrude with a piston (NOT a screw auger — sticky dough gums
augers). Dust the tube exit with dry flour via a tiny vibratory feeder (reuse L5 spice
vibrator) before each ball.

## Module B: Parotta / Layered Paratha

Same machine, extra steps between press cycles (low-oil version):

1. First press → thin disc (soft dough, crepe-thin may tear; 1.5mm is fine)
2. **Optional** 2g ghee/oil mist from the L2 peristaltic pump through a flat nozzle —
   skip for a fully dry lachha paratha (the crisp kid-version)
3. Scraper blade (SG90 on a rail, ~₹150) folds disc into thirds → envelope fold
4. Re-press → layers merge, cook 25s
5. Repeat fold→press once more for extra layers → final cook

| New part | Est. ₹ | Purpose |
|----------|--------|---------|
| Scraper fold assembly (servo + arm + PTFE blade) | ₹400 | Lamination folds |

**Honest note:** this produces a flaky layered paratha — NOT the spiral-stranded
restaurant Kerala porotta, which needs hand-stretching. For authentic porotta strands,
add Module B+ later (rotating sheeter arm) — planned, not in v1.

## Module C: Luchi / Poori (deep fry) — FESTIVAL ONLY, the oil exception

The kitchen's low-oil house rule (≤5ml/dish, see `bengali-recipes.md`) has **one deliberate
exception**: deep-fried luchi/beguni, run only on festivals in this module. The fry bath stays
cold the rest of the time, and loading a luchi recipe prints `FESTIVAL ONLY — DEEP FRY` in the
app and on the LCD.

| New part | Est. ₹ | Purpose |
|----------|--------|---------|
| Small SS kadai / frying vessel | ₹300 | Oil bath |
| K-type thermocouple + MAX6675 | ₹350 | Oil at 175–180°C (luchi MUST be hot or it won't puff) |
| Dip/lift basket on NEMA17 lead-screw OR 2nd linear actuator | ₹1,200 | Submerge → hold 20s (puffs) → lift → drain |
| Tilt-dump servo | ₹200 | Tip fried luchi into keeper |
| SS fry basket mesh | ₹150 | Luchi holder |
| Induction cooktop (reuse) or SS electric kadhai | ₹2,500 / ₹0 | Heat the oil |

**Flow:** thin-press a disc (thinner setting, 1mm) → slide disc into basket dome
-> basket lowers into 180°C oil → luchi puffs in ~20s → basket lifts → tilt-dump into
keeping tray → next.

**Deep-frying is the ONE genuinely risky module.** Hot oil + moving metal. Strict rules:
supervised first 20 runs, oil temp verified, no water anywhere near the oil, fire extinguisher
in the room, auto-shutoff if oil > 200°C, thermal fuse on the kadai heater. Festival-only:
if the household prefers a zero-oil celebration, use bhapa pitha or dhoka (steamed) instead —
both run on the regular steam technique.

## Parts & Cost Summary

| Module | Est. ₹ |
|--------|--------|
| Press roti maker (base) | ₹2,200 |
| Actuator + relay + sensors (reuse) | ₹1,400 |
| Module A roti (portioner + ejector + slide) | ₹900 |
| Module B parotta (fold assembly) | ₹400 |
| Module C luchi (fry bath + basket + thermocouple) | ₹4,700 |
| **Level 6 total** | **≈ ₹9,600** (roti+parotta alone ≈ ₹4,900) |

**Cumulative project:** Levels 1-5 (≈ ₹35,000) + Level 6 (≈ ₹9,600) = **≈ ₹45,000**
vs Rotimatic ₹1,25,000 or Wonderchef Roti Magic ₹59,999 — and ours also cooks the
entire Bengali thali at the same time.

## Wiring (see wiring-diagram.md for base map)

```
ESP32 additions:
GPIO 26/27 (stepper DIR/STEP)   → NEMA17 portioner (share A4988 bus w/ L5 or its own)
GPIO 32                          → actuator relay (DOWN=press)
GPIO 33                          → actuator relay (UP=release)
GPIO 14 (relay, reuse)           → press maker plate heater power
GPIO 25                          → SG90 cutter servo (PWM)
GPIO 18                          → SG90 ejector servo (PWM)
MAX6675: CS→GPIO 15, SO→GPIO 19, SCK→GPIO 18 (luchi module, k-type probe in oil)
```

Full code: `code/level6-flatbread.ino`

## Camera doneness for roti (reuse Level 3)

Golden-brown detection is pure color-histogram CV — exactly what `code/level3-doneness.py`
already does. Add three bands to the classifier: `RAW-ATTADOUGH (cream)`,
`BAKING (pale)`, `READY (golden-brown speckled → eject)`. The camera is mounted above the
press maker plates.

## Timeline to add
- Module A (roti): +2-3 weeks after Level 5
- Module B (parotta): +1 week
- Module C (luchi): +2-3 weeks, only after A & B each ran 10+ clean cycles

## Division of labour — updated
| Task | Now handled by |
|------|----------------|
| Rice, dal, jhol, bhaji | Level 5 Tri-Pot (3 stations) |
| Roti | Module A on the press maker (no oil) |
| Paratha / layered parotta | Module B (ghee optional, dry lamination ok) |
| Luchi / poori | Module C — **festival only**, deep-fry exception |
| Masala grinding, veg/fish cutting, dough kneading | Still human (whole market does) |