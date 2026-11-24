// ============================================
// DIY COOKING ROBOT - LEVEL 5
// Tri-Pot Kitchen Brain: Multi-Station Scheduler
//
// Three stations cook in parallel (Dal / Rice / Bhaji),
// driven by a non-blocking per-station state machine.
// First refactor of the single-recipe loop (Level 2)
// into a round-robin scheduler that can run up to 3
// recipes at the same time and finish a Bengali thali
// together.
//
// Wiring add-on vs Level 2 (see wiring-diagram.md):
//   Station A (Dal):  heater 14, stir 25/26/27 -> as Level 2
//   Station B (Rice): heater 15, stir 19/21/22
//   Station C (Bhaji):heater 13, stir 12/11/10
//   DS18B20 x3 all on ONE data wire (GPIO 4), order A,B,C
//   Pumps: oil 32, water 33, ghee/spice 34
//   Solid hoppers: NEMA17 augers, see HOPPER_* pins
// ============================================

#include <OneWire.h>
#include <DallasTemperature.h>
#include <LiquidCrystal_I2C.h>

// ===== SHARED BUS =====
#define TEMP_BUS_PIN       4
OneWire oneWire(TEMP_BUS_PIN);
DallasTemperature tempSensor(&oneWire);
LiquidCrystal_I2C lcd(0x27, 16, 2);
DeviceAddress sensorAddr[3];   // ordered A, B, C as wired

// ===== STATION PINS =====
struct StationPins {
  int heaterRelay;
  int motorIN1;
  int motorIN2;
  int motorENA;
};
StationPins pinsA = {14, 25, 26, 27};
StationPins pinsB = {15, 19, 21, 22};
StationPins pinsC = {13, 12, 11, 10};

// ===== PUMP PINS =====
#define OIL_PUMP_RELAY     32
#define WATER_PUMP_RELAY   33
#define GHEE_PUMP_RELAY    34

// ===== DUAL-TONE SOLID HOPPERS (auger feed, NEMA17+A4988) =====
// 6 hoppers: 0=rice, 1=dal, 2=veg, 3=paneer, 4=reserved, 5=reserved
#define HOPPER_MAX         6
int hopStep[HOPPER_MAX] = {26, 27, 25, 21, 19, 18};
int hopDir[HOPPER_MAX]  = {32, 33, 34, 22, 23, 5};

// ===== RECIPE STEP =====
struct RecipeStep {
  const char* description;
  float targetTemp;
  int durationSeconds;
  int stirSpeed;
  bool clockwise;
  int oilMl;
  int waterMl;
  int gheeMl;
  int solidGrams;     // from the station's own hopper (0 = none)
};

// Low-oil house rule: no step may dispense more than 5ml of oil.
#define MAX_OIL_ML       5

// Pump calibration: seconds per ml (define early - used by dispatchStep)
#define MS_PER_ML_OIL     100
#define MS_PER_ML_WATER   100
#define MS_PER_ML_GHEE    80
#define CHUNK_STEPS       200
#define GRAMS_PER_CHUNK   3

// ===== RECIPES (LOW-OIL: dry-toast + water bloom, oil <= 5ml) =====
// Station A: DAL
RecipeStep dalRecipe[] = {
  {"A dal: dry-toast",  130, 60,  0,   true, 0, 0,   2},
  {"A dal: water bloom",100, 60,  0,   true, 0, 200, 0},
  {"A dal: boil water", 100, 120, 0,   true, 0, 400, 0},
  {"A dal: add dal",    90,  40,  120, true, 2, 0,   150},
  {"A dal: pressure",   100, 900, 150, true, 0, 100, 0},
  {"A dal: ghee fin.",  100, 60,  180, true, 3, 0,   0},
  {"A dal: simmer",     60,  60,  100, true, 0, 0,   0},
  {"A dal DONE",        0,   0,   0,   true, 0, 0,   0},
};
// Station B: RICE (0 oil)
RecipeStep riceRecipe[] = {
  {"B rice: rinse",      30,  60,  60,  false, 0, 500, 0,   0},
  {"B rice: boil",       100, 300, 100, true,  0, 600, 0,   200},
  {"B rice: steam",      95,  540, 0,   true,  0,   0,   0,  0},  // no stir
  {"B rice DONE",        0,   0,   0,   true,  0,   0,   0,  0},
};
// Station C: BHAJI (water-sear + steam-wilt, <=4ml oil)
RecipeStep bhajiRecipe[] = {
  {"C bhaji: bloom sp", 100, 30,  0,   true, 0, 100, 3, 30},
  {"C bhaji: steam",    100, 480, 80,  true, 0, 50,  0, 0},
  {"C bhaji: reduce",   80,  300, 100, true, 0, 0,   0, 0},
  {"C bhaji: ghee fin", 60,  30,  40,  true, 4, 0,   0, 250},
  {"C bhaji DONE",      0,   0,   0,   true, 0, 0,   0, 0},
};

RecipeStep* recipes[3] = {dalRecipe, riceRecipe, bhajiRecipe};
int stepCount[3] = {8, 4, 5};
const char* dishName[3] = {"Dal", "Rice", "Bhaji"};

// ===== STATION OBJECT =====
enum Phase { P_IDLE_ENTRY, P_DISPENSE, P_HEAT, P_HOLD, P_DONE };

struct Station {
  StationPins pins;
  int tempIndex;          // which DS18B20 address block
  int hopperIndex;        // which auger feeds solids to this pot
  RecipeStep* steps;
  int stepCnt;
  int step;
  float temp;
  Phase phase;
  unsigned long ts;       // phase timestamp
  // pending liquid/solid amounts for the current step
  int pendOil, pendWater, pendGhee, pendSolid;
  bool active;
  bool doneBroadcast;
};
Station stations[3];

bool stopRequested = false;
bool allDone = false;
String inputString = "";
bool stringComplete = false;

// ===========================
void setup() {
  Serial.begin(115200);
  Serial.println("Tri-Pot Kitchen Brain v1 (Level 5)");

  // relays
  uint8_t relays[] = {pinsA.heaterRelay, pinsB.heaterRelay, pinsC.heaterRelay,
                      OIL_PUMP_RELAY, WATER_PUMP_RELAY, GHEE_PUMP_RELAY};
  for (int i = 0; i < 6; i++) {
    pinMode(relays[i], OUTPUT);
    digitalWrite(relays[i], LOW);
  }
  // motor pins
  for (int s = 0; s < 3; s++) {
    pinMode(stations[s].pins.motorIN1, OUTPUT);
    pinMode(stations[s].pins.motorIN2, OUTPUT);
    pinMode(stations[s].pins.motorENA, OUTPUT);
  }
  // hopper steppers
  for (int i = 0; i < HOPPER_MAX; i++) {
    pinMode(hopStep[i], OUTPUT);
    pinMode(hopDir[i], OUTPUT);
  }

  // locate DS18B20 sensors (order = physical wiring order)
  tempSensor.begin();
  for (int i = 0; i < 3; i++) {
    if (tempSensor.getAddress(sensorAddr[i], i)) {
      tempSensor.setResolution(sensorAddr[i], 10);
      Serial.print("Sensor #"); Serial.print(i); Serial.println(" located.");
    } else {
      Serial.print("Sensor #"); Serial.print(i); Serial.println(" NOT FOUND!");
    }
  }

  // attach recipes to stations
  stations[0] = {pinsA, 0, 1, dalRecipe,  stepCount[0], 0, 0, P_IDLE_ENTRY, 0, 0,0,0,0, false, false};
  stations[1] = {pinsB, 1, 0, riceRecipe, stepCount[1], 0, 0, P_IDLE_ENTRY, 0, 0,0,0,0, false, false};
  stations[2] = {pinsC, 2, 2, bhajiRecipe,stepCount[2], 0, 0, P_IDLE_ENTRY, 0, 0,0,0,0, false, false};

  lcd.init();
  lcd.backlight();
  lcd.setCursor(0, 0);
  lcd.print("Tri-Pot Brain L5 ");
  lcd.setCursor(0, 1);
  lcd.print("Starting...");
  delay(2000);
}

// ===========================
void loop() {
  checkForCommands();

  // refresh temps: one request converts ALL sensors on the bus
  tempSensor.requestTemperatures();
  for (int s = 0; s < 3; s++) {
    stations[s].temp = tempSensor.getTempCByIndex(stations[s].tempIndex);
  }
  delay(700);   // wait out the DS18B20 conversion (750ms max)

  // round-robin: tick each active station
  allDone = true;
  for (int s = 0; s < 3; s++) {
    if (stations[s].active) {
      tickStation(&stations[s]);
      if (stations[s].phase != P_DONE) allDone = false;
    }
  }
  if (allDone && !stopRequested && (stations[0].active || stations[1].active || stations[2].active)) {
    Serial.println("THALI:DONE");
    allDone = false;      // broadcast once
  }

  updateLCD();
  delay(50);
}

// ===========================
void tickStation(Station* st) {
  if (stopRequested) { stationIdle(st); return; }

  switch (st->phase) {
    case P_IDLE_ENTRY:
      // start the current step: grab its dispensables (oil clamped by house rule)
      st->pendOil   = min(st->steps[st->step].oilMl, MAX_OIL_ML);
      st->pendWater = st->steps[st->step].waterMl;
      st->pendGhee  = st->steps[st->step].gheeMl;
      st->pendSolid = st->steps[st->step].solidGrams;
      st->phase = P_DISPENSE;
      Serial.print("STEP "); Serial.print(1 + st->step);
      Serial.print(": "); Serial.println(st->steps[st->step].description);
      break;

    case P_DISPENSE:
      dispatchStep(st);
      if (st->phase == P_DISPENSE) return;   // still draining
      if (st->step >= st->stepCnt - 1) {     // "DONE" row
        st->phase = P_DONE;
        dvoff(st);
        return;
      }
      st->phase = P_HEAT;                    // moving on to cooking
      break;

    case P_HEAT:
      stirOn(st, st->steps[st->step].stirSpeed, st->steps[st->step].clockwise);
      if (st->temp >= st->steps[st->step].targetTemp - 2) {
        digitalWrite(st->pins.heaterRelay, LOW);
        st->phase = P_HOLD;
        st->ts = millis();
      } else {
        digitalWrite(st->pins.heaterRelay, HIGH);
      }
      break;

    case P_HOLD:
      {
        float tgt = st->steps[st->step].targetTemp;
        if (st->temp > tgt + 3)     digitalWrite(st->pins.heaterRelay, LOW);
        else if (st->temp < tgt - 3) digitalWrite(st->pins.heaterRelay, HIGH);
        stirOn(st, st->steps[st->step].stirSpeed, st->steps[st->step].clockwise);
        if (millis() - st->ts >= (unsigned long)st->steps[st->step].durationSeconds * 1000) {
          digitalWrite(st->pins.heaterRelay, LOW);
          dvoff(st);
          st->step++;
          st->phase = P_IDLE_ENTRY;
        }
      }
      break;

    case P_DONE:
      dvoff(st);
      if (!st->doneBroadcast) {
        Serial.print("STATION_DONE:"); Serial.println(dishName[st->tempIndex]);
        st->doneBroadcast = true;
      }
      break;
  }
}

// ===== non-blocking ingredient dispensing =====
// Choruses pumps in ~100ms slices so STOP stays responsive.
void dispatchStep(Station* st) {
  bool stillBusy = false;

  if (st->pendOil > 0) {
    digitalWrite(OIL_PUMP_RELAY, HIGH); delay(100);
    digitalWrite(OIL_PUMP_RELAY, LOW);
    st->pendOil -= (int)(100 / MS_PER_ML_OIL);
    stillBusy = true;
  } else if (st->pendWater > 0) {
    digitalWrite(WATER_PUMP_RELAY, HIGH); delay(100);
    digitalWrite(WATER_PUMP_RELAY, LOW);
    st->pendWater -= (int)(100 / MS_PER_ML_WATER);
    stillBusy = true;
  } else if (st->pendGhee > 0) {
    digitalWrite(GHEE_PUMP_RELAY, HIGH); delay(100);
    digitalWrite(GHEE_PUMP_RELAY, LOW);
    st->pendGhee -= (int)(100 / MS_PER_ML_GHEE);
    stillBusy = true;
  } else if (st->pendSolid > 0) {
    augerChunk(st->hopperIndex, CHUNK_STEPS);
    st->pendSolid -= GRAMS_PER_CHUNK;
    stillBusy = true;
  }

  if (!stillBusy) st->phase = P_HEAT;   // done -> next caller advances (see tickStation)
  else st->phase = P_DISPENSE;
}

void stationIdle(Station* st) {
  dvoff(st);
  digitalWrite(st->pins.heaterRelay, LOW);
  st->phase = P_DONE;
  st->active = false;
}

// ===== helpers =====
void stirOn(Station* st, int speed, bool cw) {
  digitalWrite(st->pins.motorIN1, cw ? HIGH : LOW);
  digitalWrite(st->pins.motorIN2, cw ? LOW : HIGH);
  analogWrite(st->pins.motorENA, speed);
}
void dvoff(Station* st) {
  digitalWrite(st->pins.motorIN1, LOW);
  digitalWrite(st->pins.motorIN2, LOW);
  analogWrite(st->pins.motorENA, 0);
}
void augerChunk(int hopper, int steps) {
  digitalWrite(hopDir[hopper], (hopper == 0) ? HIGH : LOW);  // direction per hopper
  for (int i = 0; i < steps; i++) {
    digitalWrite(hopStep[hopper], HIGH); delayMicroseconds(400);
    digitalWrite(hopStep[hopper], LOW);  delayMicroseconds(400);
  }
}

// ===== LCD: rotate through active stations =====
// 16x2: line0 "1:Dal .."  line1 "2:Rice .."
void updateLCD() {
  String l0 = String("1:") + (stations[0].active ? String(dishName[0]) + statChar(0) : "idle");
  String l1 = String("2:") + (stations[1].active ? String(dishName[1]) + statChar(1) : "idle");
  lcd.setCursor(0, 0);
  lcd.print(pad(l0));
  lcd.setCursor(0, 1);
  lcd.print(pad(l1));
}

char statChar(int s) {
  switch (stations[s].phase) {
    case P_HEAT: return 'H';
    case P_HOLD: return 'C';
    case P_DISPENSE: return 'D';
    case P_DONE: return '!';
    default: return '?';
  }
}

String pad(String s) {
  while (s.length() < 16) s += ' ';
  return s;
}

// ===== SERIAL COMMANDS =====
//  "START:THALI"   -> start all 3 stations
//  "START:DAL" / "START:RICE" / "START:BHAJI" -> single station
//  "STOP"          -> halt everything
//  "TEMP"          -> reply "28.5 30.1 29.7" (all three temps)
//  "STATUS"        -> per-station phase line
//  "RESUME"        -> clear STOP flag
void checkForCommands() {
  while (Serial.available()) {
    char c = (char)Serial.read();
    if (c == '\n') { stringComplete = true; break; }
    inputString += c;
  }
  if (!stringComplete) return;
  inputString.trim();

  if (inputString == "STOP") {
    stopRequested = true;
    Serial.println("ACK:STOP");
    for (int s = 0; s < 3; s++) stationIdle(&stations[s]);
  } else if (inputString == "RESUME") {
    stopRequested = false;
    for (int s = 0; s < 3; s++) { stations[s].active = true; stations[s].phase = P_IDLE_ENTRY; }
    Serial.println("ACK:RESUME");
  } else if (inputString == "TEMP") {
    Serial.print(stations[0].temp); Serial.print(" ");
    Serial.print(stations[1].temp); Serial.print(" ");
    Serial.println(stations[2].temp);
  } else if (inputString == "STATUS") {
    for (int s = 0; s < 3; s++)
      Serial.println(String(dishName[s]) + " step=" + stations[s].step + " phase=" + stations[s].phase);
  } else if (inputString == "START:THALI") {
    startAll();
  } else if (inputString == "START:DAL") {
    startOne(0);
  } else if (inputString == "START:RICE") {
    startOne(1);
  } else if (inputString == "START:BHAJI") {
    startOne(2);
  } else {
    Serial.print("CMD:UNKNOWN ");
    Serial.println(inputString);
  }

  inputString = "";
  stringComplete = false;
}

void startAll() {
  stopRequested = false;
  for (int s = 0; s < 3; s++) { stations[s].step = 0; stations[s].phase = P_IDLE_ENTRY; stations[s].active = true; stations[s].doneBroadcast = false; }
  Serial.println("THALI:STARTED");
  lcd.setCursor(0, 0); lcd.print("Thai ready!     ");
  lcd.setCursor(0, 1); lcd.print("Dal+Rice+Bhaji  ");
}

void startOne(int s) {
  stopRequested = false;
  stations[s].step = 0;
  stations[s].phase = P_IDLE_ENTRY;
  stations[s].active = true;
  stations[s].doneBroadcast = false;
  Serial.print("START:"); Serial.println(dishName[s]);
}