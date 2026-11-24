// ============================================
// DIY COOKING ROBOT - LEVEL 2 + LEVEL 3 LINK
// Level 1 + Automatic Oil / Water / Spice Dispensing
// + Serial command handling for Raspberry Pi (STOP/TEMP/START)
// Add peristaltic pumps + extra relay channels
// ============================================

#include <OneWire.h>
#include <DallasTemperature.h>
#include <Wire.h>
#include <LiquidCrystal_I2C.h>

// ===== PIN DEFINITIONS =====
#define TEMP_SENSOR_PIN    4
#define MOTOR_IN1          25
#define MOTOR_IN2          26
#define MOTOR_ENA          27
#define RELAY_HEATER       14

// ===== PUMP RELAY PINS =====
#define OIL_PUMP_RELAY     32
#define WATER_PUMP_RELAY   33
#define SPICE_PUMP_RELAY   34   // on a 2nd relay board if needed

// ===== OBJECTS =====
OneWire oneWire(TEMP_SENSOR_PIN);
DallasTemperature tempSensor(&oneWire);
LiquidCrystal_I2C lcd(0x27, 16, 2);

// ===== VARIABLES =====
float currentTemp = 0.0;
int currentStep = 0;

// ===== SERIAL COMMAND STATE (Level 3 Pi link) =====
String inputString = "";
bool stringComplete = false;
bool stopRequested = false;
bool recipeRunning = true;   // boot = start cooking immediately

// ===== RECIPE STRUCTURE (extended for pumps) =====
struct RecipeStep {
  const char* description;
  float targetTemp;
  int durationSeconds;
  int stirSpeed;
  bool clockwise;
  int oilMl;        // oil to dispense at step start
  int waterMl;      // water to dispense at step start
  int spiceAmount;  // spice to dispense at step start
};

// ===== DAL RECIPE (low-oil: dry-toast + water bloom, <=2ml oil) =====
RecipeStep dalRecipe[] = {
  {"Dry-toast spices  ", 130, 60,  0,   true, 0, 0,   2},
  {"Bloom in stock... ", 100, 60,  0,   true, 0, 200, 0},
  {"Boiling water...  ", 100, 120, 0,   true, 0, 400, 0},
  {"Adding dal...     ", 90,  40,  120, true, 2, 0,   0},
  {"Pressure cooking..", 100, 900, 150, true, 0, 100, 0},
  {"Ghee finish...    ", 100, 60,  180, true, 3, 0,   1},
  {"Simmering...      ", 60,  60,  100, true, 0, 0,   0},
  {"DONE!             ", 0,   0,   0,   true, 0, 0,   0},
};
int totalSteps = 8;

// ===== PUMP CALIBRATION (seconds per ml) =====
// Measure real flow: run pump 10s into a cup, note ml, adjust.
// Example: 100ml in 10s  -> 10ml/s -> 0.1 sec/ml -> use 100ms
#define MS_PER_ML_OIL     100
#define MS_PER_ML_WATER   100
#define MS_PER_SPICE_UNIT 50

// ===== LOW-OIL HOUSE RULE =====
// No recipe may dispense more oil than this. The oil pump is a
// tiny-burst pump: it flavours the dish at the end, it never
// becomes a cooking medium. (Luchi fry module = the one flagged
// exception, separate hardware.)
#define MAX_OIL_ML        5

void setup() {
  Serial.begin(115200);
  Serial.println("DIY Cooking Robot Level 2 Starting...");

  tempSensor.begin();

  pinMode(MOTOR_IN1, OUTPUT);
  pinMode(MOTOR_IN2, OUTPUT);
  pinMode(MOTOR_ENA, OUTPUT);

  pinMode(RELAY_HEATER, OUTPUT);
  digitalWrite(RELAY_HEATER, LOW);

  // Pump relays OFF initially
  pinMode(OIL_PUMP_RELAY, OUTPUT);
  pinMode(WATER_PUMP_RELAY, OUTPUT);
  pinMode(SPICE_PUMP_RELAY, OUTPUT);
  digitalWrite(OIL_PUMP_RELAY, LOW);
  digitalWrite(WATER_PUMP_RELAY, LOW);
  digitalWrite(SPICE_PUMP_RELAY, LOW);

  lcd.init();
  lcd.backlight();
  lcd.setCursor(0, 0);
  lcd.print("Cooking Robot L2");
  lcd.setCursor(0, 1);
  lcd.print("Starting...");

  delay(2000);

  // Self-test: run each pump 1 second
  Serial.println("Pump self-test...");
  digitalWrite(OIL_PUMP_RELAY, HIGH); delay(1000); digitalWrite(OIL_PUMP_RELAY, LOW);
  digitalWrite(WATER_PUMP_RELAY, HIGH); delay(1000); digitalWrite(WATER_PUMP_RELAY, LOW);
  digitalWrite(SPICE_PUMP_RELAY, HIGH); delay(1000); digitalWrite(SPICE_PUMP_RELAY, LOW);
  Serial.println("Pump self-test done.");
}

void loop() {
  checkForCommands();

  // Always refresh temperature so TEMP replies are accurate even when idle
  tempSensor.requestTemperatures();
  currentTemp = tempSensor.getTempCByIndex(0);

  // Idle mode: wait silently until Raspberry Pi sends START again
  if (!recipeRunning) {
    lcd.setCursor(0, 0);
    lcd.print("Robot STOPPED     ");
    lcd.setCursor(0, 1);
    lcd.print("Waiting...        ");
    delay(250);
    return;
  }

  lcd.setCursor(0, 0);
  lcd.print(dalRecipe[currentStep].description);
  lcd.setCursor(0, 1);
  lcd.print("Temp:");
  lcd.print(currentTemp);
  lcd.print("C Step:");
  lcd.print(currentStep + 1);
  lcd.print("/");
  lcd.print(totalSteps);

  if (currentStep >= totalSteps - 1) {
    stopHeater();
    stopMotor();
    lcd.setCursor(0, 0);
    lcd.print("RECIPE COMPLETE!  ");
    lcd.setCursor(0, 1);
    lcd.print("Ready to serve!  ");
    recipeRunning = false;
    delay(3000);
    return;
  }

  // Dispense ingredients at step start (skip for "DONE")
  if (dalRecipe[currentStep].oilMl > 0) addOil(dalRecipe[currentStep].oilMl);
  if (dalRecipe[currentStep].waterMl > 0) addWater(dalRecipe[currentStep].waterMl);
  if (dalRecipe[currentStep].spiceAmount > 0) addSpice(dalRecipe[currentStep].spiceAmount);

  executeStep(dalRecipe[currentStep]);
  delay(1000);
}

void executeStep(RecipeStep step) {
  unsigned long durationMs = step.durationSeconds * 1000;

  // Phase 1: Heat to target
  while (currentTemp < step.targetTemp - 2 && !stopRequested) {
    digitalWrite(RELAY_HEATER, HIGH);
    setMotorSpeed(step.stirSpeed, step.clockwise);
    tempSensor.requestTemperatures();
    currentTemp = tempSensor.getTempCByIndex(0);

    lcd.setCursor(0, 1);
    lcd.print("Heating:");
    lcd.print(currentTemp);
    lcd.print("/");
    lcd.print(step.targetTemp);
    lcd.print("C  ");
    delay(1000);
    checkForCommands();  // respond to STOP/START mid-cook
  }

  if (stopRequested) {
    stopHeater();
    stopMotor();
    return;
  }

  // Phase 2: Hold temperature for duration
  unsigned long startTime = millis();
  while ((millis() - startTime) < durationMs && !stopRequested) {
    if (currentTemp > step.targetTemp + 3) digitalWrite(RELAY_HEATER, LOW);
    else if (currentTemp < step.targetTemp - 3) digitalWrite(RELAY_HEATER, HIGH);

    setMotorSpeed(step.stirSpeed, step.clockwise);
    tempSensor.requestTemperatures();
    currentTemp = tempSensor.getTempCByIndex(0);

    unsigned long elapsed = millis() - startTime;
    unsigned long remaining = (durationMs - elapsed) / 1000;

    lcd.setCursor(0, 1);
    lcd.print("Cooking:");
    lcd.print(remaining);
    lcd.print("s left   ");
    delay(1000);
    checkForCommands();  // respond to STOP/START mid-cook
  }

  stopHeater();
  delay(stopRequested ? 0 : 2000);
  stopMotor();
  currentStep++;
}

// ===== PUMP FUNCTIONS =====
// Dispensing runs in 100ms chunks so a STOP command arrives mid-dispense it always breaks out.
void addOil(int ml) {
  if (ml > MAX_OIL_ML) ml = MAX_OIL_ML;   // low-oil house rule clamp
  Serial.print("Adding oil: "); Serial.print(ml); Serial.println(" ml");
  lcd.setCursor(0, 1); lcd.print("Adding oil...    ");
  digitalWrite(OIL_PUMP_RELAY, HIGH);
  for (long i = 0; i < ((long)ml * MS_PER_ML_OIL) / 100 && !stopRequested; i++) {
    delay(100);
  }
  digitalWrite(OIL_PUMP_RELAY, LOW);
  if (!stopRequested) delay(500);
}

void addWater(int ml) {
  Serial.print("Adding water: "); Serial.print(ml); Serial.println(" ml");
  lcd.setCursor(0, 1); lcd.print("Adding water...  ");
  digitalWrite(WATER_PUMP_RELAY, HIGH);
  for (long i = 0; i < ((long)ml * MS_PER_ML_WATER) / 100 && !stopRequested; i++) {
    delay(100);
  }
  digitalWrite(WATER_PUMP_RELAY, LOW);
  if (!stopRequested) delay(500);
}

void addSpice(int amount) {
  Serial.print("Adding spice: "); Serial.print(amount); Serial.println(" units");
  lcd.setCursor(0, 1); lcd.print("Adding spice...  ");
  digitalWrite(SPICE_PUMP_RELAY, HIGH);
  for (long i = 0; i < ((long)amount * MS_PER_SPICE_UNIT) / 100 && !stopRequested; i++) {
    delay(100);
  }
  digitalWrite(SPICE_PUMP_RELAY, LOW);
  if (!stopRequested) delay(500);
}

// ===== SERIAL COMMAND HANDLER (Level 3 / Level 4 link) =====
// Raspberry Pi sends one of:
//   "STOP\n"        -> halt everything now
//   "TEMP\n"        -> reply like "28.50\n"
//   "START:dal\n"   -> restart recipe from step 0
//   "STEP:{json}\n" -> acknowledged (advanced control; keep as is for now)
void checkForCommands() {
  while (Serial.available()) {
    char inChar = (char)Serial.read();
    if (inChar == '\n') {
      stringComplete = true;
      break;
    }
    inputString += inChar;
  }

  if (!stringComplete) return;
  inputString.trim();

  if (inputString == "STOP") {
    Serial.println("ACK:STOP");
    stopRequested = true;
    recipeRunning = false;
    stopHeater();
    stopMotor();
    lcd.setCursor(0, 0);
    lcd.print("AI: FOOD DONE!   ");
    lcd.setCursor(0, 1);
    lcd.print("Stopping...      ");
  } else if (inputString == "TEMP") {
    Serial.println(currentTemp);
  } else if (inputString.startsWith("START:")) {
    stopRequested = false;
    recipeRunning = true;
    currentStep = 0;
    Serial.println("ACK:START");
    lcd.setCursor(0, 0);
    lcd.print("Recipe started   ");
    lcd.setCursor(0, 1);
    lcd.print("Cooking...       ");
  } else if (inputString.startsWith("STEP:")) {
    Serial.println("ACK:STEP");
  } else {
    Serial.print("CMD:UNKNOWN ");
    Serial.println(inputString);
  }

  inputString = "";
  stringComplete = false;
}

// ===== MOTOR FUNCTIONS =====
void setMotorSpeed(int speed, bool clockwise) {
  digitalWrite(MOTOR_IN1, clockwise ? HIGH : LOW);
  digitalWrite(MOTOR_IN2, clockwise ? LOW : HIGH);
  analogWrite(MOTOR_ENA, speed);
}

void stopMotor() {
  digitalWrite(MOTOR_IN1, LOW);
  digitalWrite(MOTOR_IN2, LOW);
  analogWrite(MOTOR_ENA, 0);
}

void stopHeater() {
  digitalWrite(RELAY_HEATER, LOW);
}