# The "Lakhs Recipes" — Showpiece Menu (Bengali Festival + International Gourmet)

This is the collection that makes the robot feel worth ₹1.25 lakh (Posha) and beyond.
These are the restaurant/banquet dishes that — at home, cooked by a DIY machine on a kitchen
counter — are the whole point of the "beats the lakh-rupee machines" pitch.

**House rules still apply:** every recipe stays ≤5ml oil/dish unless flagged
`FESTIVAL` (polao/biryani's ghee, kosha's final deglaze). The deep-fry module (L6-C) remains
the only flagged exception. Everything below compiles against the Level 5 `RecipeStep` struct
(9 fields: `desc, targetTemp, durationSeconds, stirSpeed, clockwise, oilMl, waterMl, gheeMl,
solidGrams`) — copy the arrays into your own recipe file.

## Why these are "lakh-worthy"

| Dish | At a restaurant | On the ₹1.25L machines | On OUR robot |
|------|----------|------------------------|--------------|
| Bhapa Ilish (steamed hilsa) | ₹700-1,200 | not available (no steam) | 0ml oil, steam technique |
| Kolkata-style Biryani | ₹500-900 | single-dish, one pot | dum-steam, low-oil |
| Mushroom Risotto | ₹600-900 | imported menus | **perfect fit** — slow stir + pump-fed stock |
| Payesh / Misti Doi | ₹200-400 | not available (no dairy hold) | precise temp-hold |
| Kosha Mangsho | ₹800-1,400 | browning nuance weaker | braise + low-oil finish |

## A. Bengali Showcase

### A1. Bhapa Ilish (steamed hilsa in mustard) — 0 ml oil
The robot's steam technique (covered pot, small water) is exactly how this is made — and no
lakh-rupee machine can steam. Only the cleaning is manual.

```
steps:  (pre-step manual: clean fish, marinate in mustard paste + turmeric)
  {"Marinade rest    ", 25, 600, 0, true, 0, 0, 0, 0},    // rest in fridge (manual timing)
  {"Steam 12 min     ", 100, 720, 0, true, 0, 150, 0, 0},  // covered pot, steam
  {"Mustard bloom    ", 100, 60, 0, true, 0, 50, 0, 3},    // hot-liquid bloom
  {"Rest + set       ", 55, 300, 0, true, 0, 0, 0, 0},
  {"DONE             ", 0, 0, 0, true, 0, 0, 0, 0},
```

### A2. Kosha Mangsho (mutton slow-cook) — ≤5 ml, braise-don't-fry
Tradition fries 150ml of onion in oil. We braise instead: onions soften in their own water at
low heat (20 min), giving the same sweet brown base with 5g of oil at the end.

```
steps:  (pre-step manual: chop 400g onion, 800g mutton)
  {"Dry-toast garam  ", 130, 90, 0, true, 0, 0, 2, 0},     // whole garam masala
  {"Braise onions    ", 95, 1200, 60, true, 0, 200, 0, 0},  // 20 min, low, one-way stir
  {"Add mutton       ", 95, 300, 120, true, 0, 100, 0, 800},
  {"Braise covered   ", 90, 2400, 60, true, 0, 100, 0, 0},  // 40 min slow braise
  {"Reduce + spice   ", 85, 900, 120, true, 0, 0, 5, 4},    // tighten, 5g finish
  {"Rest             ", 55, 600, 0, true, 0, 0, 0, 0},      // leaves-the-pan rest
  {"DONE             ", 0, 0, 0, true, 0, 0, 0, 0},
```

### A3. Kolkata-style Chicken Biryani — FESTIVAL (ghee ≤5ml OK)
The biryani needs **dum** (sealed steam). Our stations lack sealing — so it's a
"covered-pot dum" version: layered rice + marinated chicken, low flame, 25 min. Flagged
FESTIVAL because it earns a little ghee and ends oil-light.

```
steps:  (pre-step manual: basmati soak, marinade, layer into pot)
  {"Bloom saffron    ", 80, 120, 0, true, 0, 100, 0, 0},    // saffron milk via water pump
  {"Steam-lower     ", 95, 300, 0, true, 0, 50, 0, 0},      // rice par-cook
  {"Dum              ", 100, 1500, 0, true, 0, 0, 5, 0},    // 25 min sealed steam, no stir
  {"Rest             ", 55, 900, 0, true, 0, 0, 0, 0},      // critical: never open early
  {"DONE             ", 0, 0, 0, true, 0, 0, 0, 0},
```

### A4. Bhoger Khichuri (festival khichuri) — ≤2 ml
The monsoon-festival staple; low-oil by design.

```
steps:  (pre-step manual: wash 1c rice + 1c moong dal)
  {"Dry-toast         ", 85, 120, 0, true, 0, 0, 2, 0},     // dal toast, no oil
  {"Bloom spices      ", 100, 60, 0, true, 0, 200, 0, 3},
  {"Pressure cook     ", 100, 1500, 60, true, 0, 500, 0, 0}, // 25 min
  {"Finish 2ml ghee   ", 60, 60, 40, true, 0, 0, 2, 0},
  {"DONE              ", 0, 0, 0, true, 0, 0, 0, 0},
```

### A5. Payesh (rice pudding) — 0 ml
Pure temperature patience — exactly what the robot holds best. 2L milk reducing at 90°C with
slow stir for ~80 min → add rice, 20 min → sugar/saffron → cool.

```
steps:  (pre-step manual: 2L full-cream milk)
  {"Reduce milk      ", 90, 4800, 60, true, 0, 0, 0, 0},     // 80 min slow reduce
  {"Add rice         ", 90, 300, 60, true, 0, 50, 0, 100},   // small-batch rice
  {"Thicken          ", 90, 1200, 40, true, 0, 0, 0, 0},     // 20 min
  {"Finish sweet+svn ", 60, 60, 20, true, 0, 100, 0, 3},     // sugar-water via pump
  {"Cool             ", 25, 1800, 0, true, 0, 0, 0, 0},
  {"DONE             ", 0, 0, 0, true, 0, 0, 0, 0},
```

### A6. Misti Doi (set yogurt, Bengal-style) — 0 ml
The one recipe NO imported robot attempts: a 40°C temp-hold for 8 hours. Our thermostat hold
is built for it.

```
steps:  (pre-step manual: add culture to cooled milk at 40°C)
  {"Hold 40C 8 hours  ", 40, 28800, 0, true, 0, 0, 0, 0},    // enzyme set
  {"Slow cool         ", 25, 3600, 0, true, 0, 0, 0, 0},
  {"DONE (chill)      ", 0, 0, 0, true, 0, 0, 0, 0},          // move to fridge (manual)
```

## B. International Gourmet

### B1. Mushroom Risotto — the robot's signature dish (≤5 ml)
Risotto is stock-in-little-bits + constant stirring at ~80°C. That is LITERALLY the robot's
two best abilities (pumps + stir paddle). This is the dish that shames a ₹1.25L machine.

```
steps:  (pre-step manual: 300g arborio, 1L stock in a reservoir, grated cheese at end)
  {"Bloom shallot    ", 80, 120, 120, true, 0, 100, 0, 0},
  {"Toast rice       ", 80, 180, 60, true, 5, 0, 0, 300},     // 5ml, nutty toast
  {"Add stock 100ml  ", 80, 120, 120, true, 0, 100, 0, 0},    // × repeat
  {"Add stock 100ml  ", 80, 120, 120, true, 0, 100, 0, 0},
  {"Add stock 100ml  ", 80, 120, 120, true, 0, 100, 0, 0},
  {"Add stock 100ml  ", 80, 120, 120, true, 0, 100, 0, 0},
  {"Add stock 100ml  ", 80, 120, 120, true, 0, 100, 0, 0},
  {"Add stock 100ml  ", 80, 120, 120, true, 0, 100, 0, 0},
  {"Rest + finish    ", 55, 300, 20, true, 0, 0, 5, 0},       // last 5g ghee/cheese (manual grate)
  {"DONE             ", 0, 0, 0, true, 0, 0, 0, 0},
```

### B2. Dal Makhani (restaurant-slow) — ≤5 ml
The week-night "restaurant" dal: black urad soaked overnight, simmered 45+ minutes at ~88°C,
finished with a tiny butter/ghee bloom.

```
steps:  (pre-step manual: soak 400g black urad overnight)
  {"Dry-toast         ", 85, 120, 0, true, 0, 0, 3, 0},
  {"Bloom             ", 100, 60, 0, true, 0, 200, 0, 0},
  {"Simmer 45 min     ", 88, 2700, 60, true, 0, 150, 0, 0},
  {"Temper            ", 80, 60, 0, true, 0, 50, 5, 4},       // cream-less; ghee finish
  {"Rest              ", 55, 600, 0, true, 0, 0, 0, 0},
  {"DONE              ", 0, 0, 0, true, 0, 0, 0, 0},
```

### B3. Tomato Basil Soup — 0 ml
Steam-soften tomatoes, simmer, then a 20-second hand-blend step (mixer grinder) — the only
manual link, same as masala grinding.

```
steps:  (pre-step manual: 500g chopped ripe tomatoes)
  {"Steam-soften      ", 100, 480, 0, true, 0, 100, 0, 0},    // 8 min covered
  {"Simmer + basil    ", 85, 900, 80, true, 0, 100, 0, 2},
  {"Blend (manual)    ", 25, 60, 0, true, 0, 0, 0, 0},         // mixer grinder, 20s
  {"Finish            ", 60, 300, 40, true, 0, 50, 0, 0},
  {"DONE              ", 0, 0, 0, true, 0, 0, 0, 0},
```

### B4. Paneer Tikka Masala (tawa-style) — ≤5 ml, honest note
Real tandoor-charr needs a grill no home robot has. The robot makes the **gravy version** —
marinated paneer seared in the pot in 5ml ghee, then simmered in tomato-butter sauce.

```
steps:  (pre-step manual: marinate paneer 30 min)
  {"Bloom masala      ", 100, 60, 0, true, 0, 100, 0, 4},
  {"Sear paneer 5g    ", 140, 180, 0, true, 5, 0, 0, 300},     // shallow sear, no stir
  {"Tomato sauce      ", 90, 900, 100, true, 0, 200, 0, 200},
  {"Finish 3g ghee    ", 60, 60, 40, true, 0, 0, 3, 0},
  {"DONE              ", 0, 0, 0, true, 0, 0, 0, 0},
```

### B5. Veg Biryani / Polao-adjacent Pilaf (gourmet basmati) — FESTIVAL
Same dum structure as A3, vegetarian, saffron-bloomed.

```
steps:  (pre-step manual: soak basmati, chop veg, layer)
  {"Bloom saffron     ", 80, 120, 0, true, 0, 100, 0, 0},
  {"Par-cook rice     ", 95, 300, 0, true, 0, 50, 0, 0},
  {"Dum               ", 100, 1500, 0, true, 0, 0, 5, 0},
  {"Rest              ", 55, 900, 0, true, 0, 0, 0, 0},
  {"DONE              ", 0, 0, 0, true, 0, 0, 0, 0},
```

## A Lakh-Worthy Feast (one robot, one afternoon)

| Course | Recipe | Station/Module | Oil |
|--------|--------|----------------|-----|
| Starter | Tomato Basil Soup (B3) | Station C | 0 |
| Main 1 | Bhapa Ilish (A1) | Station A (steam) | 0 |
| Main 2 | Bhoger Khichuri (A4) | Station B | ≤2ml |
| Side | Sabji Polao / Veg Biryani (B5) | after mains | festival |
| Flatbread | Ros-ti from press maker (L6-A) | Level 6 | 0 |
| Dessert | Payesh (A5) or Misthi Doi (A6) | third slot / fridge | 0 |

Estimated restaurant bill for this menu in Kolkata: ₹2,500-4,000. Machine bill for the same
"recipes available": only the ~₹1.25L ones and they can't do the hilsa, payesh or misti doi.

## Notes / honesty
- Biryani/polao **dum** here = covered-pot sealed steam, not authentic sealed-dough dum.
  It's close and crossover-good; the difference is honesty, not flavour.
- Paneer tikka = gravy, not tandoor (no grill).
- All `FESTIVAL` flags print in the app/LCD so the low-oil house rule is never silently broken.
- Recipe arrays assume your calibrated pumps; adjust stock amounts to your pot sizes.