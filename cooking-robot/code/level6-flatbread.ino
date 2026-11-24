// ============================================
// DIY COOKING ROBOT - LEVEL 6
// Flatbread Station: Roti / Parotta / Luchi
// Runs alongside Tri-Pot Brain (Level 5)
//
// Requires: press-style roti maker (motorized
// lever via linear actuator), dough portioner,
// servos, thermocouple for luchi oil.
// ============================================

#include <ESP32Servo.h>
#include <AccelStepper.h>
#include <SPI.h>
#include "max6675.h"    // Adafruit MAX6675 library (header name changed in v1.1.2)

// ===== PINS =====
#define ACT_PUSH_RELAY    32   // actuator relay: press plates down
#define ACT_PULL_RELAY    33   // actuator relay: release plates up
#define PLATE_HEAT_RELAY  14   // press maker plate heater (reuse L1 sense)
#define CUTTER_SERVO      25   // dough ball cutter
#define EJECTOR_SERVO     18   // roti ejector
#define PISTON_STEP       26   // NEMA17 dough piston
#define PISTON_DIR        27
#define MAX_CS            15   // luchi oil thermocouple
#define MAX_SO            19
#define MAX_SCK           23   // keep away from servo pin 18

// ===== OBJECTS =====
Servo cutter;
Servo ejector;
AccelStepper piston(AccelStepper::DRIVER, PISTON_STEP, PISTON_DIR);
MAX6675 thermocouple(MAX_SCK, MAX_CS, MAX_SO);

// ===== STATE MACHINE =====
enum BreadState { IDLE, PRESS, COOK, CHECK, FOLD, FRY, EJECT, STOPPED };
BreadState state = IDLE;
BreadState nextState = IDLE;

enum BreadMode { ROTI_MODE, PAROTTA_MODE, LUCHI_MODE };
BreadMode mode = ROTI_MODE;

// timing + counts
unsigned long stateStart = 0;
int rotiCounter = 0;
int foldCount = 0;
bool platesDown = false;
float pressPlateTemp = 0.0;
float oilTemp = 0.0;

// ===== RECIPE / MACHINE PARAMS =====
#define PRESS_TIME_MS      1200   // actuator travel to close plates
#define COOK_TIME_MS       50000  // 50s first side both plates
#define PAROTTA_COOK_MS    25000
#define LUCHI_FRY_MS       20000  // 20s in oil
#define DOUGH_BALL_STEPS   1500   // piston steps per 40g ball (CALIBRATE)
#define THRESH_GOLDEN      120    // camera golden-brown triggers LOOK (from Pi)
#define OIL_FRY_TEMP_C     178

// ===== SERIAL INTERFACE =====
String inputString = "";
bool stringComplete = false;
bool stopRequested = false;

// ============================================
void setup() {
  Serial.begin(115200);
  Serial.println("Flatbread Station v1");

  pinMode(ACT_PUSH_RELAY, OUTPUT);
  pinMode(ACT_PULL_RELAY, OUTPUT);
  pinMode(PLATE_HEAT_RELAY, OUTPUT);
  digitalWrite(ACT_PUSH_RELAY, LOW);
  digitalWrite(ACT_PULL_RELAY, LOW);
  digitalWrite(PLATE_HEAT_RELAY, LOW);

  cutter.attach(CUTTER_SERVO);
  ejector.attach(EJECTOR_SERVO);
  cutter.write(90);
  ejector.write(90);

  piston.setMaxSpeed(2000);
  piston.setAcceleration(800);

  // heat plate to cooking temp before any job
  digitalWrite(PLATE_HEAT_RELAY, HIGH);
  Serial.println("Preheating plates...");
  delay(60000);  // 1 min warm-up (press makers need ~2 min; adjust)
  Serial.println("Ready.");
}

// ============================================
void loop() {
  checkForCommands();

  if (stopRequested) {
    safetyStop();
    return;
  }

  switch (state) {
    case IDLE:
      // wait for a "FLAT:" command
      break;

    case PRESS:
      // force a fresh ball onto bottom plate, then close plates
      extrudeBall(DOUGH_BALL_STEPS);
      closePlates();
      stateStart = millis();
      state = COOK;
      break;

    case COOK:
      // both plates cooking. Poll doneness via "LOOK?" from Pi.
      if (pressPlateTemp >= 95.0 && (millis() - stateStart) >= effectiveCookTime()) {
        openPlates();
        state = CHECK;
      }
      break;

    case CHECK:
      // camera (Pi) replies "DONE" when golden-brown, else "MORE"
      // if no answer within 10s, assume done (timeout)
      if (millis() - stateStart > 10000) {
        Serial.println("LOOK:?");
        delay(500);
      }
      break;

    case FOLD:
      // parotta lamination: mist ghee, fold, re-press
      mistGhee();
      foldDisc();
      pressPlateFold();
      foldCount++;
      if (foldCount >= 2) {
        foldCount = 0;
        state = EJECT;
      } else {
        stateStart = millis();
        state = COOK;
      }
      break;

    case FRY:
      // luchi: lower basket into oil
      if (oilTemp < OIL_FRY_TEMP_C - 3) {
        digitalWrite(PLATE_HEAT_RELAY, HIGH);  // heat oil (fry heater shares relay)
      } else {
        digitalWrite(PLATE_HEAT_RELAY, LOW);
      }
      if (oilTemp >= OIL_FRY_TEMP_C && (millis() - stateStart) >= LUCHI_FRY_MS) {
        liftBasket();
        state = EJECT;
      }
      break;

    case EJECT:
      ejectRoti();
      rotiCounter++;
      Serial.print("DONE roti #");
      Serial.println(rotiCounter);
      digitalWrite(PLATE_HEAT_RELAY, LOW);
      state = IDLE;
      break;

    case STOPPED:
      break;
  }
}

// ============================================
unsigned long effectiveCookTime() {
  return (mode == PAROTTA_MODE) ? PAROTTA_COOK_MS : COOK_TIME_MS;
}

// ===== PORTIONER =====
void extrudeBall(int steps) {
  // house-keeping: piston out (extrude dough) then cut
  for (int i = 0; i < steps && !stopRequested; i += 200) {
    piston.move(200);
    piston.run();
    delay(15);
  }
  piston.move(0);
  piston.run();
  cutter.write(20);   // blade across
  delay(300);
  cutter.write(90);   // back
  delay(200);
  Serial.println("Ball extruded.");
}

// ===== PRESS PLATES =====
void closePlates() {
  digitalWrite(ACT_PULL_RELAY, LOW);
  digitalWrite(ACT_PUSH_RELAY, HIGH);
  delay(PRESS_TIME_MS);
  digitalWrite(ACT_PUSH_RELAY, LOW);
  digitalWrite(PLATE_HEAT_RELAY, HIGH);
  platesDown = true;
}

void openPlates() {
  digitalWrite(ACT_PUSH_RELAY, LOW);
  digitalWrite(ACT_PULL_RELAY, HIGH);
  delay(PRESS_TIME_MS);
  digitalWrite(ACT_PULL_RELAY, LOW);
  platesDown = false;
}

void pressPlateFold() {
  // short re-press for parotta layers
  closePlates();
  delay(1500);
  openPlates();
}

// ===== PAROTTA LAMINATION =====
void mistGhee() {
  // Optional 2g ghee mist for parotta layers. Skip for dry lachha — the
  // low-oil house rule keeps parotta oil-free unless the recipe says so.
  Serial.println("ghee burst 2g");  // pump fire ~160ms (calibrate)
  delay(160);
}

void foldDisc() {
  // scraper: 3 servo keyframes fold the disc into thirds
  int phases[4] = {60, 45, 30, 90};
  for (int i = 0; i < 4; i++) {
    ejector.write(phases[i]);   // reuse servo movement as scraper arm
    delay(400);
  }
}

// ===== LUCHI FRY MODULE =====
void liftBasket() {
  // NEMA17 lead-screw: lift basket out of oil
  // (reuse piston motor if free: run reverse)
  piston.move(-2000);
  while (piston.distanceToGo() != 0 && !stopRequested) piston.run();
  Serial.println("Basket up.");
}

void lowerBasket() {
  piston.move(2000);
  while (piston.distanceToGo() != 0 && !stopRequested) piston.run();
  Serial.println("Basket down.");
}

// ===== EJECT =====
void ejectRoti() {
  ejector.write(10);
  delay(600);
  ejector.write(90);
  delay(200);
}

// ===== SAFETY =====
void safetyStop() {
  digitalWrite(ACT_PUSH_RELAY, LOW);
  digitalWrite(ACT_PULL_RELAY, LOW);
  digitalWrite(PLATE_HEAT_RELAY, LOW);
  state = STOPPED;
  Serial.println("FLAT:STOPPED");
}

// ===== SERIAL COMMANDS FROM PI =====
//  "FLAT:ROTI"   start roti mode
//  "FLAT:PAROTTA"
//  "FLAT:LUCHI"
//  "LOOK:DONE"   camera says golden brown
//  "STOP"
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
  } else if (inputString == "FLAT:ROTI") {
    mode = ROTI_MODE; stopRequested = false; state = PRESS; rotiCounter = 0;
    Serial.println("ACK:ROTI");
  } else if (inputString == "FLAT:PAROTTA") {
    mode = PAROTTA_MODE; stopRequested = false; foldCount = 0; state = PRESS;
    Serial.println("ACK:PAROTTA");
  } else if (inputString == "FLAT:LUCHI") {
    mode = LUCHI_MODE; stopRequested = false; state = FRY; stateStart = millis();
    lowerBasket();
    Serial.println("ACK:LUCHI");
  } else if (inputString == "LOOK:DONE") {
    openPlates();
    state = (mode == PAROTTA_MODE) ? FOLD : ((mode == LUCHI_MODE) ? FRY : EJECT);
    stateStart = millis();
  } else if (inputString == "LOOK:MORE") {
    stateStart = millis();  // keep cooking, reset timeout
  } else if (inputString == "TEMP") {
    Serial.println(pressPlateTemp);
  } else {
    Serial.print("FLAT:UNKNOWN ");
    Serial.println(inputString);
  }

  inputString = "";
  stringComplete = false;
}