# 2026 Cooking Robot & Appliance Market — Research Report

Research compiled Sep 2026. Prices in INR (or USD where noted). This is the competitive landscape our DIY robot must beat.

## The Market in 4 Tiers

| Tier | Price | What you get | Examples |
|------|-------|--------------|----------|
| T1. Assisted cooktop | ₹20K–35K | Heats + stirs/blends in one bowl. You still add ingredients by hand. Not autonomous. | Upliance, Wonderchef Chef Magic |
| T2. Heat-only all-in-one | ₹20K | Air-fry/steam/bake, NO stirring blade | Philips OneChef |
| T3. Autonomous Indian cookbot | ₹70K–1.1L | Camera AI + auto-dispense + stir. Load ingredients, walk away. | Nosh AI Robot, Nosh One |
| T4. Premium global | ₹1.15L–2.2L | Guided, blade-based, weighed cooking. Not camera-autonomous. | Thermomix TM6/TM9/TM7, TOKIT, Bosch Cookit |
| T4+. Vision-autonomous (not in India) | ~₹1.25L+ | Camera CV steers cooking stage-by-stage, auto-dispense | Posha ($1,500, USA only, subscription) |

## Detailed Specs

### Posha (the benchmark) — $1,500 / ~₹1,25,000 [US only]
- 1800W induction + robotic stirring arm (3 swappable spatulas)
- **Overhead camera running computer-vision**: watches onions caramelize, sauce reduce, protein browning, rice boil→simmer. Adapts heat timing live.
- 4 ingredient hoppers (pre-chopped solids), motorized spice tray (20 pods), oil + water dispensers
- Temperature + viscosity sensing; automatic heat management
- 50 recipes free, then **$14.95/month subscription** for 1,000+ (Posha Circle)
- **Requires Wi-Fi/cloud to start recipes** (local fallback model while cooking)
- Proprietary pan (geo fixed for vision), single pan at a time; dishwasher-safe
- Ships USA only. Next batch Sept 2026. (Sources: Posha.com, The Verge, TechTimes)

### Nosh AI Robot (India) — ₹89,999 (was ₹1,09,999; offers from ~₹74,999)
- 2000W induction + auto-stir arm + camera AI doneness
- 900ml oil + 1800ml water + 8-compartment spice rack, auto-dispense
- 500+ recipes, app control/scheduling, OTA updates, 2-yr warranty
- ~33 kg, 4 servings. Dishwasher-safe pan + self-clean
- Nosh Robotics also launched **Nosh One at $1,499 (Kickstarter)** — autonomous cooking incl. ingredient portioning; can't bake, sear, deep-fry (CNET).

### Wonderchef Chef Magic K7 (India) — ₹32,999 (MRP ₹1,00,800)
- 4.7L 304-SS jar, motorized blade: chop/stir/sauté/bhuna/knead/steam
- 1800W, built-in weighing scale, 7" touchscreen, IoT app
- 200+ (some claim 500+) Sanjeev Kapoor recipes over Wi-Fi
- NOT autonomous: you add ingredients; it cannot see food or dispense.

### Upliance 1.0 / 2.0+ (India) — ₹25,999–₹39,999
- 2L jar, omni-blade, HeatCore heating, 750+ guided recipes in 9 Indian languages incl. Bengali
- Semi-automated: guides you step by step; you add ingredients
- 2.0+: 160°C, weighing scale + macro tracking, offline recipes once synced
- Subscription creep: new recipes/AI after Jan 2027/2028 → ₹149/mo

### Philips OneChef (India) — ₹19,995
- 6L, 33 heat functions, air-fry, 2280W AmbiHeat. No blade, no stir, no vision.

### Thermomix (India) — TM6 ₹1,15,000–1,95,000; TM9 ~₹1,35,000; TM7 (global) $1,699
- 2.2L bowl, guided via Cookidoo (subscription ~$65/yr), built-in scale, multilayer steaming
- Not autonomous; you load everything.

### Others (global)
- TOKIT Omni Cook C2: ~$500 (21 functions, free recipe app) — cheaper TM clone
- Bosch Cookit: €1,400–1,500, no-subscription, up to 200°C (rated above TM6 by Stiftung Warentest)
- Rotimatic (roti only): ~₹1.25L+ — out of scope for dal/jhol
- Commercial: Nymble Julia (>$80K, pilots only), Moley (£100K+, never shipped) — not consumer

## Key Market Facts
1. **No affordable home machine does camera-visual cooking in India.** Only Posha (US) and Nosh's camera AI really try; Nosh's camera is doneness-only, not stage-switching vision.
2. **Every Indian "robot" under ₹40K is semi-automatic** — YOU add each ingredient.
3. **Subscriptions are creeping in everywhere** (Posha $14.95/mo, Cookidoo, Upliance ₹149/mo after 2027).
4. **All premium machines are single-pot.** A Bengali meal (dal + rice + bhaji + jhol) needs 3-4 pots simultaneously — no commercial product does this.
5. **Prep (chopping) is universally still manual** — even Posha admits it.

## Why This Matters for Our DIY
The gaps left open by every product on this list are exactly where a DIY build wins:
- **Multi-pot simultaneously** (nobody does it)
- **Zero subscription, works offline**
- **Your family's recipes, unlimited, no paywall**
- **Works with cookware you already own**

See `beating-posha.md` for the counter-design.