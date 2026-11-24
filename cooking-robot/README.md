# DIY Cooking Robot — Complete Project

Build a fully automatic cooking robot at home, from zero electronics experience.
Replaces a house cook for rice, dal, jhol, bhaji, roti, parotta and luchi — with DIY
electronics at ~₹45,000 total.

## Budget
- **Total cost:** approx ₹45,000 for all 6 levels
- Comparables: Roti Magic ₹59,999 (roti only) · Rotimatic ~₹1.25L (roti only) · Posha ~₹1.25L +
  $14.95/mo (US only, single dish) · Nosh ₹89,999 (single pot, no roti)
- Our robot cooks the whole Bengali thali **and** rotis in parallel — none of the above do

## Project Structure
```
cooking-robot/
├── README.md              ← This file (start here)
├── appliance-research-2026.md  ← Full 2026 market report
├── beating-posha.md       ← Counter-design that beats Posha
├── flatbread-station.md   ← Level 6: roti/parotta/luchi design
├── shopping-list.md       ← Part 1: All parts + links
├── level1-build-guide.md  ← Part 2: Step-by-step Level 1 build
├── video-tutorials.md     ← Part 3: English + Hindi learning resources
├── bengali-recipes.md     ← Part 4: Bengali recipes as code
    ├── lakhs-recipes.md       ← Showpiece menu: Bengali festival + international gourmet (worth ₹1.25L)
├── next-steps.md          ← Part 5: Execution order + recommendations
├── wiring-diagram.md      ← Pin-by-pin wiring reference
└── code/
    ├── level1-basic.ino     ← Arduino: stir + heat (Level 1)
    ├── level2-pumps.ino     ← Arduino: pumps + Pi serial link (Level 2/3)
    ├── level5-tripot.ino    ← Arduino: 3-station parallel scheduler (Level 5)
    ├── level3-doneness.py   ← Python: camera AI doneness detection (Level 3)
    ├── level4-webapp.py     ← Python: Flask web app + phone control (Level 4)
    ├── i18n.py              ← Multilingual UI: 13 Indian languages + English (Localization: বাংলা, हिन्दी, தமிழ், తెలుగు, ಕನ್ನಡ, മലയാളം, मराठी, ગુજરાતી, ਪੰਜਾਬੀ, ଓଡ଼ିଆ, অসমীয়া, اردو)
    └── level6-flatbread.ino ← Arduino: roti/parotta/luchi FSM (Level 6)
```

## The 6 Levels
| Level | What It Does | Cost |
|-------|--------------|------|
| 1 | Auto-stir + auto-heat + follows recipes | ₹4,550 |
| 2 | Auto-dispenses oil/water/spice via pumps — low-oil house rule (≤5ml/dish clamp in code) | + ₹2,300 |
| 3 | Camera AI detects food doneness | + ₹13,200 |
| 4 | Phone app control + voice | + ₹0 |
| 5 | Tri-Pot Kitchen Brain: 3 pots cook a full Bengali thali simultaneously (beats Posha) | + ₹13,200 |
| 6 | Flatbread Station: motorized press maker → roti (~1/min), parotta lamination, optional luchi fry bath | + ₹9,600 |

## Main recipes
- `bengali-recipes.md` — daily Bengali meals, low-oil (≤5ml).
- `lakhs-recipes.md` — the showpiece menu: Bhapa Ilish, Kosha Mangsho, Kolkata Biryani,
  Bhoger Khichuri, Payesh, Misti Doi, Mushroom Risotto, Dal Makhani, Tomato Soup, Paneer
  Tikka Masala — the dishes a ₹1.25L robot *can't* make (steam, dairy-hold, pump-fed risotto).

## Low-Oil Cooking Focus
Every recipe cooks **≤5ml oil per dish** (clamped to `MAX_OIL_ML` in firmware). Techniques:
dry-toast whole spices, water-bloom ground spices, steam-finish (bhapa), and a low-oil
finish at the end so the last drops carry the flavour. Rice = 0ml, bhapa begun = 0ml,
roti = 0ml. The **one flagged exception** is festival luchi (Level 6-C deep-fry module), which
prints `FESTIVAL ONLY` when loaded. Recipes: `bengali-recipes.md`.

## Multilingual UI (all project files)
The robot's human-facing messages (web app, phone alerts, camera overlay) come in
**13 Indian languages + English** — বাংলা, हिन्दी, தமிழ், తెలుగు, ಕನ್ನಡ, മലയാളം, मराठी,
ગુજરાતી, ਪੰਜਾਬੀ, ଓଡ଼ିଆ, অসমীয়া, اردو. Pick your language once in the web app; the robot
remembers it (`lang.json`). Add more languages in `code/i18n.py` — the serial protocol to the
Arduino stays in English on purpose (machine contract).

## What the Robot Handles vs. Stays Manual
| Task | Robot? | Why |
|------|--------|-----|
| Rice | ✅ Full auto | Simplest recipe |
| Dal (pre-mixed masala) | ✅ Full auto | Structure works |
| Jhol (pre-cut veg) | ✅ Full auto | Stir + heat |
| Bhaji (pre-cut veg) | ✅ Full auto | Stir + heat |
| Roti (chapati) | ✅ Full auto | Level 6-A press maker |
| Paratha / layered parotta | ✅ Full auto | Level 6-B mechanical lamination |
| Luchi / poori | ✅ Full auto (advanced) | Level 6-C fry bath, supervised first runs |
| Masala grinding | ⚠️ Semi | Needs mixer grinder scooping |
| Veg/fish cutting | ❌ No | No machine exists at home price |
| Dough kneading | ⚠️ Semi | Mixer dough hook + robot rests |

## Timeline
| Phase | Duration | Cost |
|-------|----------|------|
| Learn Arduino basics | 2 weeks | ₹2,399 (starter kit) |
| Build Level 1 | 2 weeks | ₹4,550 |
| Build Level 2 | 2 weeks | +₹2,300 |
| Camera AI (Level 3) | 4 weeks | +₹13,200 |
| App control (Level 4) | 4 weeks | +₹0 |
| Multi-station Tri-Pot (Level 5) | 4-6 weeks | +₹13,200 |
| Flatbread Station (Level 6: A roti → B parotta → C luchi) | 4-6 weeks | +₹9,600 |
| **Total** | **5-7 months** | **≈ ₹45,000** |

## ⚠️ Safety First
1. Never touch wiring while power/heat is on
2. 230V mains into the relay is the most dangerous part — heat-shrink all joints, add a thermal fuse
3. Keep electronics 50cm+ from heat and steam
4. First 10 runs: supervise start to finish