// ============================================
// DIY COOKING ROBOT - LEVEL 1
// Auto Stir + Auto Heat + Recipe Following
// Upload to ESP32 with Arduino IDE
// ============================================

// Include libraries
#include <OneWire.h>
#include <DallasTemperature.h>
#include <Wire.h>
#include <LiquidCrystal_I2C.h>

// ===== PIN DEFINITIONS =====
#define TEMP_SENSOR_PIN    4    // Temperature sensor data
#define MOTOR_IN1          25   // Motor direction 1
#define MOTOR_IN2          26   // Motor direction 2
#define MOTOR_ENA          27   // Motor speed (PWM)
#define RELAY_HEATER       14   // Relay for induction cooktop

// ===== OBJECTS =====
OneWire oneWire(TEMP_SENSOR_PIN);
DallasTemperature tempSensor(&oneWire);
LiquidCrystal_I2C lcd(0x27, 16, 2);  // LCD address 0x27 (try 0x3F if blocks show)

// ===== VARIABLES =====
float currentTemp = 0.0;
int currentStep = 0;

// ===== RECIPE STRUCTURE =====
struct RecipeStep {
  const char* description;  // What's happening
  float targetTemp;          // Target temperature in °C
  int durationSeconds;       // How long to cook
  int stirSpeed;             // Motor speed (0-255)
  bool clockwise;            // Stir direction
};

// ===== DAL RECIPE =====
RecipeStep dalRecipe[] = {
  {"Heating water...  ", 100, 300, 200, true},   // Step 0: Boil water (5 min)
  {"Adding dal...     ", 80,  600, 150, true},    // Step 1: Cook dal (10 min)
  {"Adding spices...  ", 100, 300, 200, false},   // Step 2: Add spices (5 min)
  {"Simmering...      ", 60,  120, 100, true},    // Step 3: Simmer (2 min)
  {"DONE! Ready to eat", 0,   0,   0,   true},    // Step 4: Done
};

int totalSteps = 5;

// ===== SETUP (Runs once when powered on) =====
void setup() {
  Serial.begin(115200);
  Serial.println("DIY Cooking Robot Starting...");

  // Initialize temperature sensor
  tempSensor.begin();

  // Initialize motor pins
  pinMode(MOTOR_IN1, OUTPUT);
  pinMode(MOTOR_IN2, OUTPUT);
  pinMode(MOTOR_ENA, OUTPUT);

  // Initialize relay pin
  pinMode(RELAY_HEATER, OUTPUT);
  digitalWrite(RELAY_HEATER, LOW);  // Heater OFF initially

  // Initialize LCD
  lcd.init();
  lcd.backlight();
  lcd.setCursor(0, 0);
  lcd.print("Cooking Robot");
  lcd.setCursor(0, 1);
  lcd.print("Starting...");

  delay(2000);
  Serial.println("Ready to cook!");
}

// ===== MAIN LOOP (Runs forever) =====
void loop() {
  // Read current temperature
  tempSensor.requestTemperatures();
  currentTemp = tempSensor.getTempCByIndex(0);

  // Display current status
  lcd.setCursor(0, 0);
  lcd.print(dalRecipe[currentStep].description);
  lcd.setCursor(0, 1);
  lcd.print("Temp:");
  lcd.print(currentTemp);
  lcd.print("C Step:");
  lcd.print(currentStep + 1);
  lcd.print("/");
  lcd.print(totalSteps);

  // Print to Serial monitor (for debugging)
  Serial.print("Step: ");
  Serial.print(currentStep);
  Serial.print(" | Temp: ");
  Serial.print(currentTemp);
  Serial.print("C | Target: ");
  Serial.print(dalRecipe[currentStep].targetTemp);
  Serial.println("C");

  // Check if recipe is done
  if (currentStep >= totalSteps - 1) {
    // Recipe complete!
    stopHeater();
    stopMotor();
    lcd.setCursor(0, 0);
    lcd.print("RECIPE COMPLETE!  ");
    lcd.setCursor(0, 1);
    lcd.print("Ready to serve!  ");

    while (true) {
      delay(1000);  // Stop here forever
    }
  }

  // Execute current recipe step
  executeStep(dalRecipe[currentStep]);

  delay(1000);  // Wait 1 second before next check
}

// ===== EXECUTE A RECIPE STEP =====
void executeStep(RecipeStep step) {
  unsigned long startTime = millis();
  unsigned long durationMs = step.durationSeconds * 1000;

  Serial.print("Executing: ");
  Serial.println(step.description);

  // Phase 1: Heat to target temperature
  while (currentTemp < step.targetTemp - 2) {
    // Turn heater ON
    digitalWrite(RELAY_HEATER, HIGH);

    // Start stirring
    setMotorSpeed(step.stirSpeed, step.clockwise);

    // Update temperature
    tempSensor.requestTemperatures();
    currentTemp = tempSensor.getTempCByIndex(0);

    // Update display
    lcd.setCursor(0, 1);
    lcd.print("Heating:");
    lcd.print(currentTemp);
    lcd.print("/");
    lcd.print(step.targetTemp);
    lcd.print("C  ");

    Serial.print("Heating: ");
    Serial.print(currentTemp);
    Serial.print(" -> ");
    Serial.println(step.targetTemp);

    delay(1000);
  }

  Serial.println("Target temperature reached!");

  // Phase 2: Maintain temperature for duration
  startTime = millis();
  while ((millis() - startTime) < durationMs) {
    // Temperature control (hysteresis)
    if (currentTemp > step.targetTemp + 3) {
      digitalWrite(RELAY_HEATER, LOW);   // Turn OFF if too hot
    } else if (currentTemp < step.targetTemp - 3) {
      digitalWrite(RELAY_HEATER, HIGH);  // Turn ON if too cold
    }

    // Keep stirring
    setMotorSpeed(step.stirSpeed, step.clockwise);

    // Update temperature
    tempSensor.requestTemperatures();
    currentTemp = tempSensor.getTempCByIndex(0);

    // Calculate remaining time
    unsigned long elapsed = millis() - startTime;
    unsigned long remaining = (durationMs - elapsed) / 1000;

    // Update display
    lcd.setCursor(0, 1);
    lcd.print("Cooking:");
    lcd.print(remaining);
    lcd.print("s left   ");

    Serial.print("Cooking: ");
    Serial.print(remaining);
    Serial.println(" seconds remaining");

    delay(1000);
  }

  // Step complete - stop heater, keep motor running briefly
  stopHeater();
  delay(2000);
  stopMotor();

  Serial.println("Step complete!");

  // Move to next step
  currentStep++;
}

// ===== CONTROL FUNCTIONS =====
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