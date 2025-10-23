#include <Arduino.h>
#include <Adafruit_NeoPixel.h>

// ---- Pins ----
#define LED_PIN 6 // NeoPixel strip data pin
#define LED_COUNT 3
#define PRESENCE_PIN 4 // Beam-break sensor signal

// ---- Sensor polarity / debounce ----
#define SENSOR_ACTIVE_LOW 1              // LOW = beam blocked = part present
const unsigned long PRESENT_MIN_MS = 50; // assert fast
const unsigned long ABSENT_MIN_MS = 300; // release slower

// ---- NeoPixel ----
Adafruit_NeoPixel strip(LED_COUNT, LED_PIN, NEO_RGB + NEO_KHZ800);

// Colors
uint32_t COL_READY = strip.Color(255, 0, 0);    // RED   = not present
uint32_t COL_WORK = strip.Color(255, 120, 0);   // AMBER = working
uint32_t COL_COMPLETE = strip.Color(0, 255, 0); // GREEN = present/done
uint32_t COL_ERROR = strip.Color(0, 0, 255);    // BLUE  = error
uint32_t COL_OFF = strip.Color(0, 0, 0);

// ---- LED state bits driven by host ----
// We’ll render with priority: ERROR > WORK > COMPLETE > READY > OFF
bool ledReady = false;
bool ledWork = false;
bool ledError = false;
bool ledComplete = false;

static inline void setStrip(uint32_t c)
{
  for (int i = 0; i < LED_COUNT; i++)
    strip.setPixelColor(i, c);
  strip.show();
}

static inline void renderLeds()
{
  if (ledError)
  {
    setStrip(COL_ERROR);
    return;
  }
  if (ledWork)
  {
    setStrip(COL_WORK);
    return;
  }
  if (ledComplete)
  {
    setStrip(COL_COMPLETE);
    return;
  }
  if (ledReady)
  {
    setStrip(COL_READY);
    return;
  }
  setStrip(COL_OFF);
}

// ---- Presence (hysteresis debounce) ----
bool presence = false; // debounced state
bool lastRaw = false;  // last instantaneous read
unsigned long lastRawChange = 0;

static inline bool readRawPresent()
{
  int lv = digitalRead(PRESENCE_PIN);
#if SENSOR_ACTIVE_LOW
  return (lv == LOW);
#else
  return (lv == HIGH);
#endif
}

static inline void emitPresence(bool v)
{
  Serial.print("{\"evt\":\"presence\",\"value\":");
  Serial.print(v ? "true" : "false");
  Serial.print(",\"t\":");
  Serial.print(millis());
  Serial.println("}");
}

// ---- Serial LED command parser ----
// Accepts lines like: {"cmd":"led","which":"work","on":true}
static inline void handleSerialLine(String &line)
{
  line.trim();
  if (line.indexOf("\"cmd\":\"led\"") < 0)
    return;

  bool on = (line.indexOf("\"on\":true") >= 0);

  if (line.indexOf("\"which\":\"ready\"") >= 0)
    ledReady = on;
  else if (line.indexOf("\"which\":\"work\"") >= 0)
    ledWork = on;
  else if (line.indexOf("\"which\":\"error\"") >= 0)
    ledError = on;
  else if (line.indexOf("\"which\":\"complete\"") >= 0)
    ledComplete = on;

  renderLeds();
  Serial.println("{\"ack\":\"led\"}");
}

void setup()
{
  Serial.begin(115200);

  pinMode(PRESENCE_PIN, INPUT_PULLUP); // typical beam-break is open-collector, pull-up here

  strip.begin();
  strip.setBrightness(50);

  // Startup: host shows READY; we default to READY true so there’s a visible idle state
  ledReady = true;
  ledWork = ledError = ledComplete = false;
  renderLeds();
}

void loop()
{
  // --- Presence with hysteresis ---
  bool rawPresent = readRawPresent();
  unsigned long now = millis();

  if (rawPresent != lastRaw)
  {
    lastRaw = rawPresent;
    lastRawChange = now;
  }

  if (!presence && rawPresent)
  {
    // become present only after stable block
    if ((now - lastRawChange) >= PRESENT_MIN_MS)
    {
      presence = true;
      emitPresence(true); // NOTE: LEDs are host-driven; no auto color change here
    }
  }
  else if (presence && !rawPresent)
  {
    // become absent only after stable clear
    if ((now - lastRawChange) >= ABSENT_MIN_MS)
    {
      presence = false;
      emitPresence(false); // host will flip LEDs
    }
  }

  // --- Serial command handling ---
  if (Serial.available())
  {
    String line = Serial.readStringUntil('\n');
    if (line.length() > 0)
      handleSerialLine(line);
  }
}
