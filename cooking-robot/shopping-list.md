# Part 1: Complete Shopping List

**Prices researched Sep 2026. Amazon links change — if a link fails, search the exact product name given.**

## Level 1 — Core Build

| # | Item | Qty | Price | Link |
|---|------|-----|-------|------|
| 1 | Quad Store ESP32 Starter Kit (board + breadboard + wires + sensors) | 1 | ₹2,399 | [quadstore.in](https://quadstore.in/shop/iot/esp32-iot-kit/) · [Amazon ₹1,999](https://www.amazon.in/ESP32-Beginner-Starter-Kit-V3-1/dp/B09LDFNH7S) |
| 2 | L298N Motor Driver Module | 1 | ₹250 | Search Amazon: `L298N motor driver module` |
| 3 | 12V DC Geared Motor (300 RPM) | 1 | ₹300 | Search Amazon: `12v 300rpm dc geared motor` |
| 4 | DS18B20 Waterproof Temp Sensor | 1 | ₹100 | Search Amazon: `DS18B20 waterproof temperature sensor arduino` |
| 5 | 4-Channel Relay Module (5V) | 1 | ₹250 | Search Amazon: `4 channel relay module 5v arduino` |
| 6 | 16x2 LCD + I2C Adapter | 1 | ₹250 | Search Amazon: `16x2 lcd i2c module blue screen` |
| 7 | 12V 5A SMPS Power Supply | 1 | ₹400 | Search Amazon: `12v 5a smps power supply` |
| 8 | Silicone Stirring Blade | 1 | ₹200 | Search Amazon: `kitchen dough mixer beater silicone` |
| 9 | Steel Cooking Vessel (2-3 Litre) | 1 | ₹400 | Local kitchen shop |
| 10 | Jumper Wire Pack | 1 | – | Included in kit #1 |
| | **Subtotal** | | **₹4,550** | |
| 11 | Induction Cooktop | 1 | ₹2,500 | You already own one |

## Level 2 — Auto-Dispense

| # | Item | Qty | Price | Link |
|---|------|-----|-------|------|
| 12 | 12V Peristaltic Dosing Pump (oil/water/ghee) | 3 | ₹550 ea | [theengineerstore ₹549](https://www.theengineerstore.in/products/12v-5000rpm-peristaltic-dosing-pump) · [engineerstoy ₹533](https://www.engineerstoy.com/product/12v-dc-peristaltic-dosing-pump/) · **oil pump = small-burst ≤5ml/dish**, see bengali-recipes.md |
| 13 | 2-Channel Relay Module (5V) | 1 | ₹100 | Search Amazon: `2 channel relay module` |
| 14 | Silicone Tube 6mm + food-safe containers | – | ₹500 | Search Amazon: `silicone tubing 6mm 10mm food grade` |

## Level 3 — Camera AI

| # | Item | Qty | Price | Link |
|---|------|-----|-------|------|
| 15 | Raspberry Pi 4 Model B 4GB | 1 | ₹11,500–13,000 | [Robocraze ₹11,889](https://robocraze.com/products/raspberry-pi-4-model-b-4gb-ram) · [Aryabot ₹11,470](https://aryabot.in/raspberry-pi-4-model-b-4gb-ram/) |
| 16 | Raspberry Pi Camera Module V2 | 1 | ₹2,200 | Search `raspberry pi camera module v2 official` |
| 17 | MicroSD 32GB Class 10 | 1 | ₹400 | Search `sandisk 32gb microsd class 10` |
| 18 | 5V 3A USB-C Power Supply | 1 | ₹500 | Search `raspberry pi 4 official power supply 5v 3a` |
| 19 | Pi Camera Cable (wide) | 1 | ₹150 | Search `raspberry pi camera ribbon cable 15pin` |

## Level 4 — App + Voice

No extra hardware. Uses ESP32 built-in WiFi.

## Level 5 — "Tri-Pot Kitchen Brain" (beat Posha)

Parallel cooking on 3 stations + hopper dispensing + free phone control. Full rationale in `beating-posha.md`.

| # | Item | Qty | Price | Notes |
|---|------|-----|-------|-------|
| 20 | Induction Cooktop (2nd + 3rd) | 2 | ₹5,000 | ₹2,500 each if buying |
| 21 | DC gear motor + L298N + 4ch relay + DS18B20 (per extra station) | 2 sets | ₹1,400 | Station B & C |
| 22 | NEMA17 stepper + A4988 driver | 6 | ₹2,100 | Auger-feed solids (rice/dal/veg/paneer) |
| 23 | 12V Peristaltic Pump (3rd) | 1 | ₹550 | Ghee/dahi line |
| 24 | HX711 Load Cell 5kg + frame | 1 | ₹350 | Weigh dispensed amounts |
| 25 | Auger tubes + funnels + hopper boxes (food-safe PVC) | 6 | ₹1,200 | Dispense hoppers |
| 26 | Mini vibratory modules (spice cassettes) | 12 | ₹1,800 | Pinch-of-masala release |
| 27 | 12V 10A SMPS + wiring + heatshrink | 1 | ₹800 | Power multiple stations |
| | **Level 5 total** | | **≈ ₹13,200** | |

Reuses: Raspberry Pi camera from Level 3, all pumps from Level 2.

## Level 6 — Flatbread Station (Roti / Parotta / Luchi)

Full design in `flatbread-station.md`. Base = press-style electric roti maker motorized by our actuators.

| # | Item | Qty | Price | Notes |
|---|------|-----|-------|-------|
| 29 | Press-style electric roti maker 8" (BAJAJ VACCO Go-Ezzee MC-02 / Libra / Prestige PRM 5.0) | 1 | ₹2,200 | Two heated plates cook both sides — no flip mechanism needed |
| 30 | 12V linear actuator 100mm (~188N) — Probots PA-T8-12-100-188 ₹3,199, cheap generic ~₹1,200 | 1 | ₹1,200–3,200 | Motorizes the press lever |
| 31 | Food-safe PVC tube ø50mm + piston disc | 1 | ₹300 | Dough ball hopper (piston feed, NOT auger — sticky dough) |
| 32 | SG90 servo ×2 (cutter + ejector) | 2 | ₹400 | Slice balls, eject roti |
| 33 | PTFE slide sheet + dust flour vibrator (reuse L5 spice vibrator) | 1 | ₹150 | Non-stick ejection |
| 34 | Scraper fold assembly (parotta layers) | 1 | ₹400 | Module B lamination |
| 35 | K-type thermocouple + MAX6675 breakout | 1 | ₹350 | Oil temp (luchi) |
| 36 | SS kadai + SS fry basket + tilt servo | 1 | ₹650 | Module C luchi fry bath |
| 37 | NEMA17 stepper + lead-screw (basket lift) — reuse L5 steppers | 1 | ₹0–1,200 | Dip/lift basket |
| | **Level 6 total** | | **≈ ₹9,600** | Roti+parotta alone ≈ ₹4,900 |

Brands/prices seen (Sep 2026): Bajaj VACCO MC-02 ₹2,552 · C-02 ₹2,579 · CMM-01 ₹3,212 · Libra 950W ₹1,900–2,300 · Prestige PRM 5.0 ~₹3,195 · Wonderchef Roti Magic ₹59,999 (for contrast — standalone, no luchi).

## Tools (One-time)

| Tool | Price | Where |
|------|-------|-------|
| Soldering iron (30W) + solder | ₹300 | Amazon / local electronics shop |
| Wire stripper | ₹100 | Hardware shop |
| Multimeter | ₹300 | Search Amazon: `DT9205A multimeter` |
| Screwdriver set | ₹150 | Hardware shop |
| Thermal fuse | ₹30 | Safety — heat protection |

## Grand Total

| Level | Cost |
|-------|------|
| Level 1 | ₹4,550 (+ ₹2,500 cooktop if needed) |
| Level 2 | + ₹2,300 |
| Level 3 | + ₹13,200 |
| Level 5 | + ₹13,200 (multi-station, beat-Posha config) |
| Level 6 | + ₹9,600 (roti/parotta/luchi flatbread station) |
| **Total** | **≈ ₹45,000** (Levels 1-4 solo ≈ ₹20,000) |

**Note on Raspberry Pi price:** Earlier estimates of ₹4,500 were outdated. Pi prices rose sharply since the 2023 shortage; current market price is ₹11,000–13,000 for the 4GB model.