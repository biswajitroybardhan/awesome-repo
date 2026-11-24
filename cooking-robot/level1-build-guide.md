# Part 2: Level 1 Build Guide (Zero-Experience)

Auto Stir + Auto Heat + Recipe Following. Time: 2 weeks. Cost: ₹4,550.

## Tools You'll Need
| Tool | Where | Price |
|------|-------|-------|
| Soldering iron (30W) + solder | Amazon / local electronics shop | ₹300 |
| Wire stripper | Hardware shop | ₹100 |
| Multimeter | Amazon `DT9205A multimeter` | ₹300 |
| Screwdriver set | Hardware shop | ₹150 |

## Phase A — Practice First
> Cold run rule: test motor + sensors with NO pot, NO heat on the table first. Only mount over the stove after everything works.

| Day | Activity | What You Learn |
|-----|----------|----------------|
| 1-2 | ESP32 kit tutorials: Blink LED | Power, GND, pins, upload |
| 3-4 | Button + LED | `digitalRead`, `digitalWrite` |
| 5-6 | Temperature sensor readout | Wiring sensors, serial monitor |
| 7-8 | Motor driver speed control | PWM, motor driver wiring |

## Phase B — Physical Assembly

Frame layout:
```
        [ Motor ]
           |
      [Metal shaft]
           |
    [Silicone stirrer]
           |
      [Pot of food]
           |
    [Induction cooktop]
           |
       [Wood table]
```

Steps:
1. **Support arm:** Use a small wooden board or old tripod. Attach the DC motor pointing downward over the pot.
2. **Mount the motor:** Screw motor to the arm. Shaft must reach the centre of your pot.
3. **Attach stirrer:** Push silicone stirrer onto the motor shaft. It should clear the pot bottom by 2cm.
4. **Protect electronics:** ESP32 + relay + driver go in a plastic box at least 50cm from the stove. Heat + electronics = danger.
5. **Tidy wires:** Zip-tie wires to the arm so they can't touch the pot or coil.

## Phase C — Wiring (see wiring-diagram.md for full pin map)

Summary:
- DS18B20: data → GPIO 4, red → 3V3, black → GND (+ 4.7kΩ resistor between data and 3V3)
- Relay: IN1 → GPIO 14, VCC → 5V, GND → GND. Mains: coil wire → COM, cut wire → NO
- L298N: IN1 → GPIO 25, IN2 → GPIO 26, ENA → GPIO 27, +12V → SMPS, OUT1/OUT2 → motor
- LCD: SDA → GPIO 21, SCL → GPIO 22, VCC → 5V, GND → GND

## Phase D — Upload Code

1. Install Arduino IDE from https://arduino.cc/en/software
2. **Add ESP32 support (one time):** File → Preferences → Additional Boards Manager URLs → paste:
   `https://raw.githubusercontent.com/espressif/arduino-esp32/gh-pages/package_esp32_index.json`
   → OK → Tools → Board → Boards Manager → search "ESP32" → install
3. **Install libraries:** Sketch → Include Library → Manage Libraries → install `DallasTemperature`, `OneWire`, `LiquidCrystal_I2C`
4. Paste code from `code/level1-basic.ino` → select board "ESP32 Dev Module" → select port → Upload
5. Open Tools → Serial Monitor (115200 baud) → you see temperature readings

## Phase E — Test Sequence (safety-first)

| Test | What | Expect | If it fails |
|------|------|--------|-------------|
| 1 | Power on ESP32 | LCD shows "Cooking Robot" | Check USB, board selected |
| 2 | Touch sensor | Serial ≈30°C (room temp) | Wrong pin, bad solder, resistor missing |
| 3 | Motor test | Stirrer spins | Check L298N jumper, IN pins, power |
| 4 | Relay click test | Audible click | Check relay VCC/GND/IN |
| 5 | **Water only test** | Heats to 100°C, stirs | Troubleshoot per table |
| 6 | Dal recipe test | Full cycle completes | Debug per Serial output |

## Troubleshooting

| Symptom | Cause | Fix |
|---------|-------|-----|
| Upload: "No such file or directory" | Boards manager not installed | Repeat Phase D step 2 |
| Upload: "port busy" | USB driver missing | Install CP2102/CH340 driver (Google) |
| "error: #include <DallasTemperature.h>" | Library missing | Install libraries (Phase D step 3) |
| Temperature reads -127°C | Sensor wire / resistor | Check GPIO 4, add 4.7kΩ |
| Motor doesn't spin | ENA jumper removed | Ensure ENA has jumper / GPIO 27 |
| Motor hums, no turn | Power too low | Verify 12V SMPS separate from ESP32 |
| Relay no click | IN pin float | Verify GPIO 14, add pull-down |
| LCD shows blocks | Wrong I2C address | Change `0x27` to `0x3F` in code |
| Food burns | Hysteresis too loose | Reduce ±3°C band |
| Stirrer hits pot bottom | Mount too low | Raise motor arm 2cm |
| ESP32 resets at motor start | Voltage spike | 100µF cap across motor, separate 12V supply |

## ⚠️ Critical Safety Rules
1. Never touch wiring while induction/heat is on. Unplug before changes.
2. The 230V mains wire cut into the relay is the most dangerous part — heat-shrink every joint. If unsure, hire an electrician to wire the relay into the cooktop plug (₹200).
3. Keep all electronics at least 50cm from heat + steam.
4. Add a thermal fuse (₹30) between coil and mains — if code fails, fuse blows instead of fire.
5. First 10 runs: supervise from start to end. Only trust it after 10 perfect runs.