# ENVIRONMENT DESIGN BIBLE
## Show Setting: Baridih, Jamshedpur
*Joint family slice-of-life · Green town + Steel heart*

> **Era note:** Jamshedpur was in Bihar until 2000, then Jharkhand. If your show is set in the 1990s (CRT TV, no phones, Ambassador cars) "Bihar" is accurate and gives you built-in nostalgia charm. For modern day, it's Jharkhand. Pick one — it changes props, vehicles, and clothes.

---

## 1. VISUAL IDENTITY

**One-line look:** A lush green residential town wrapped around a glowing steel giant.

| Element | Rule |
|---|---|
| Characters | Flat colors, bold outlines, simple shapes |
| Backgrounds | Realistic painted, soft edges, atmospheric depth |
| Signature contrast | Green canopy + gray smokestacks + orange furnace glow |

**Master palette**
- Foliage greens: `#4A7C3A`, `#6FA845`, `#8FCB6B`
- Steel/concrete grays: `#7A8087`, `#9AA3AB`, `#4A5058`
- Warm wall tones (houses): `#E8D5A3`, `#D9A05B`, faded blue `#7BA7BC`
- Furnace glow accent (used sparingly): `#FF8C42`
- Sky: dusty daylight `#CFE3EC` → golden hour `#F2C879`

---

## 2. LOCATION LIST (paint in this order)

| ID | Location | Priority | Episodes used |
|---|---|---|---|
| LOC-01 | Home interior (1 BHK) | ★★★ HERO BG | Almost every |
| LOC-02 | Street outside home, Baridih lane | ★★★ HERO BG | Very often |
| LOC-03 | City vista (green + steel skyline) | ★★ Establishing | Every episode open/close |
| LOC-04 | Schools ×2 | ★★ | Often |
| LOC-05 | Steel plant gates / view | ★★ | Regular |
| LOC-06 | Market/bazaar street | ★ | Sometimes |
| LOC-07 | Park & lake (Jubilee Park inspired) | ★ | Special moments |

---

## 3. LOCATION SHEETS

### LOC-01 · HOME INTERIOR — "The 1 BHK"
*The heart of the show. Must feel small, warm, lived-in — never poor, always happy.*

**Layout (single open plan):**
```
┌────────────┬──────────┬─────────┐
│  BEDROOM   │ BATHROOM │ KITCHEN │
│ (Leela,    │  (tiny)  │ (corner │
│  Pisi)     │          │ alcove) │
├────────────┴──────────┴─────────┤
│            HALL                 │
│  sleeping mats at night for     │
│  Maa, Baba, Dada, Raj           │
│  + study table + old TV         │
├─────────────────────────────────┤
│ VERANDA / AANGAN (potted plants)│
└─────────────────────────────────┘
```

**Must-have details (draw once, reuse forever):**
- Faded paint walls, one framed family photo
- Ceiling fan (always slightly spinning = life)
- Steel tumblers + steel plates (nod to the steel town)
- Tulsi plant in veranda, cycle leaning on wall
- Almirah that barely closes (too many folded clothes)
- Wall calendar with god photo, radio or CRT TV
- String for drying clothes crossing the aangan

**Camera anchors:** kitchen doorway (Maa shots), veranda threshold (Leela wisdom shots), study table (homework scenes)

---

### LOC-02 · STREET OUTSIDE — Baridih Lane
- Narrow paved lane, low boundary walls painted in faded pastels
- Heavy tree canopy arching over road (dappled light = signature look)
- Neighbors' homes with different door colors, hanging laundry lines between houses
- Roadside chai stall corner, cycle-rickshaw parked
- Distant view down the lane ending at steel plant silhouette

### LOC-03 · CITY VISTA (Establishing Shot)
*The money shot — appears every episode.*
- Foreground: dense green treetops
- Midground: low-rise houses, water tanks, temple shikhara peeking through canopy
- Background: steel plant — 3–4 tall stacks, one with gentle smoke, faint orange glow at furnaces
- Composition rule: stacks always sit center-right, sun/glow behind them
- Variants needed: morning haze / bright noon / golden hour / monsoon clouds / night glow

### LOC-04 · SCHOOLS
- **Jamshedpur Private School (Dada):** bigger gate, uniform = white shirt/dark pants, concrete building 2 floors, basketball-ish courtyard, name board in English serif
- **Rabindra Academy (Raj):** smaller, warmer, yellow-cream walls, red border trim, more trees inside campus, kids playing in courtyard, name board bilingual

### LOC-05 · STEEL PLANT EDGE
- Never enter the plant — always viewed from outside: main gate with guard, workers cycling out in shifts, cooling towers, rail tracks with ore wagons passing
- Night version: stacks lit by work lights, orange underglow, sparks visible far away

### LOC-06 · MARKET STREET
- Vegetable carts with striped canopies, sweet shop glass counter, tailor shop, cycle repair
- Overhead: tangled wires + cloth banners strung across street
- Best drawn as one wide shot + reusable prop cutouts (carts, stalls)

### LOC-07 · PARK & LAKE (Jubilee Park / Dimna inspired)
- Rose garden rows, fountain centerpiece, marble Gandhi statue optional
- Lake version: calm water, hills silhouette far shore (Dalma hills), boats at rest
- Use for emotional beats — the "breathing space" of the show

---

## 4. LIGHTING & MOOD GUIDE

| Time/Mood | Sky | Light behavior | Use for |
|---|---|---|---|
| Morning | Pale haze `#D8E4E0` | Soft, misty, cool shadows | Episode openings, school rush |
| Noon | Bright `#BFDCED` | Harsh top light, short shadows | Comedy beats |
| Golden hour | Amber `#F2C879` | Long shadows, warm rim light | Family moments, endings |
| Monsoon | Slate blue-green | Wet reflective roads, umbrella colors pop | Drama/melody episodes |
| Night | Deep indigo `#1F2A44` | Furnace orange horizon glow + warm window lights | Heart-to-heart scenes |

**Monsoon is your secret weapon** — Jamshedpur rain = romance, nostalgia, free drama.

---

## 5. REUSABLE ASSET LIBRARY (draw once, save separately)
- Trees: neem canopy, palm, banana cluster, flowering gulmohar
- Props: cycles, rickshaw, steel tumbler set, school bags ×2 designs, lunch tiffin carrier
- Vehicles: auto, scooter, water tanker, ore wagon
- People silhouettes (background crowd, no faces needed at distance)

---

## 6. CLIP STUDIO PAINT PRODUCTION SPECS
- **BG canvas:** 3840×2160 @300dpi (2× resolution = room for camera moves/crops)
- **Layer stack per BG:** sky → far BG → midground → foreground → lighting overlay → FX (rain/dust)
- Save each location as master `.clip`; export flattened PNG to `/exports/bg/`
- Paint value sketch first (grayscale), add color after composition is locked

## 7. SUGGESTED FOLDER STRUCTURE
```
/cartoon-series
├── /design-bible        ← this file
├── /characters          ← turnarounds, expressions
├── /backgrounds
│   ├── /masters         ← .clip files
│   └── /exports         ← PNG sequences
├── /storyboards
├── /animatics
└── /episodes
    └── /ep01
```
