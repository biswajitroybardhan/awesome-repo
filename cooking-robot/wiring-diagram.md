# Wiring Diagram — Pin by Pin (Level 1)

Print this. Check every connection before powering on.

## DS18B20 Temperature Sensor (GPIO 4)
```
DS18B20 Board            ESP32
─────────────            ─────
RED   ──────────────────► 3V3
BLACK ──────────────────► GND
YELLOW ─────────────────► GPIO 4
Also: 4.7kΩ resistor between YELLOW and RED (pull-up)
```

## L298N Motor Driver (GPIO 25/26/27)
```
L298N                    ESP32
─────                    ─────
IN1   ──────────────────► GPIO 25
IN2   ──────────────────► GPIO 26
ENA   ──────────────────► GPIO 27
GND   ──────────────────► GND
+12V  ──────────────────► SMPS 12V+
GND   ──────────────────► SMPS 12V-

L298N OUT1 ─────────────► DC Motor wire 1
L298N OUT2 ─────────────► DC Motor wire 2
```
Keep the ENA jumper in place OR drive it from GPIO 27 (PWM speed control).

## 4-Channel Relay (GPIO 14) — MAINS WARNING
```
Relay                    ESP32
─────                    ─────
IN1   ──────────────────► GPIO 14
VCC   ──────────────────► 5V
GND   ──────────────────► GND

230V AC side (DANGER):
Relay COM ◄── Induction cooktop LIVE wire (cut one end of input plug wire)
Relay NO  ───► the same wire continuing into the cooktop

When relay triggers: COM connects to NO → power ON.
```

## 16x2 LCD I2C (GPIO 21/22)
```
LCD (I2C)                ESP32
─────────                ─────
SDA   ──────────────────► GPIO 21
SCL   ──────────────────► GPIO 22
VCC   ──────────────────► 5V
GND   ──────────────────► GND
```

## Power Layout
- **ESP32**: 5V from USB (laptop) or a 5V phone charger — NEVER the 12V SMPS directly
- **Motor**: 12V SMPS → L298N (has onboard regulator if needed)
- **Relay**: 5V from ESP32 5V pin
- **Common ground**: ESP32 GND must connect to L298N GND and Relay GND

## Level 2 Additions (pumps)
```
Pump Relay (2ch)         ESP32
─────────────            ─────
IN1   ──────────────────► GPIO 32 (OIL pump)
IN2   ──────────────────► GPIO 33 (WATER pump)
VCC   ──────────────────► 5V
GND   ──────────────────► GND

Each peristaltic pump:
RED  wire ──────────────► Relay NO
BLACK wire ─────────────► SMPS 12V-
Relay COM ──────────────► SMPS 12V+
```
(3rd spice pump: use relay channel 3 → GPIO 14 on a second relay, see code)

## Level 3 (Pi ↔ ESP32 comms)
```
Raspberry Pi USB port ──► ESP32 USB port (serial @ 115200)
Pi sends:   "STOP", "TEMP", "START:recipe", "STEP:{json}"
```

## Safety Hardnodes
1. Common ground required between ESP32/relay/motor or nothing works
2. 230V section must be fully insulated + thermal fuse inline
3. Never share 12V SMPS GND with ESP32 3V3 logic for sensors unless via L298N regulator