// Vundu_VST3 push test for any ESP32 with a PDM microphone (e.g. M5Stack SPM1423 unit).
// Use it to test the server before the LCD Wizard design is ready.
// Needs Arduino-ESP32 core 3.x (uses ESP_I2S.h). Press "Record" in the Vundu_VST3 UI.
//
// What it does: says hello, checks for a command every second, and on record_start
// streams 16 kHz 16-bit mono to the server until record_stop, or until the server says
// the time limit set in Vundu_VST3 is reached ("stop":true in the chunk answer).

#include <WiFi.h>
#include <HTTPClient.h>
#include <ESP_I2S.h>

const char* WIFI_SSID = "your-wifi";
const char* WIFI_PASS = "your-password";
const char* SERVER    = "http://192.168.1.10:8765";   // computer running Vundu_VST3
const char* DEVICE_ID = "esp32-sampler-1";
const char* TOKEN     = "";                            // set if you started the server with VUNDU_TOKEN

const int PDM_CLK  = 26;   // mic CLK  (any free output pin; not GPIO 6-11)
const int PDM_DATA = 32;   // mic DATA
const int RATE = 16000;

I2SClass i2s;
HTTPClient http;
static int16_t buf[2048];   // 4 KB = 128 ms of audio per POST

String call(const String& method, const String& path, const uint8_t* body = nullptr, size_t len = 0,
            const char* type = "application/json") {
  http.begin(String(SERVER) + path);
  http.setReuse(true);
  if (*TOKEN) http.addHeader("X-Vundu-Token", TOKEN);
  int code;
  if (method == "GET") code = http.GET();
  else { http.addHeader("Content-Type", type); code = http.POST((uint8_t*)body, len); }
  String out = code > 0 ? http.getString() : "";
  if (code != 200) Serial.printf("%s %s -> %d %s\n", method.c_str(), path.c_str(), code, out.c_str());
  http.end();
  return out;
}

String jsonValue(const String& json, const char* key) {   // tiny reader for {"key":"value"}
  int i = json.indexOf(String("\"") + key + "\"");
  if (i < 0) return "";
  i = json.indexOf('"', json.indexOf(':', i) + 1);
  return json.substring(i + 1, json.indexOf('"', i + 1));
}

void recordLive() {
  String start = "{\"device\":\"" + String(DEVICE_ID) + "\",\"rate\":16000,\"bits\":16,\"channels\":1}";
  String sid = jsonValue(call("POST", "/api/v1/live/start", (uint8_t*)start.c_str(), start.length()), "session");
  if (sid == "") return;
  Serial.println("recording " + sid);
  int n = 0;
  for (;;) {
    size_t got = i2s.readBytes((char*)buf, sizeof(buf));
    if (got && call("POST", "/api/v1/live/" + sid + "/chunk", (uint8_t*)buf, got, "application/octet-stream")
                   .indexOf("\"stop\":true") >= 0) break;                      // time limit reached
    if (++n % 8 == 0 && call("GET", String("/api/v1/devices/") + DEVICE_ID + "/command").indexOf("record_stop") >= 0) break;
  }
  Serial.println(call("POST", "/api/v1/live/" + sid + "/stop"));
}

void setup() {
  Serial.begin(115200);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  while (WiFi.status() != WL_CONNECTED) { delay(300); Serial.print('.'); }
  Serial.println("\nIP " + WiFi.localIP().toString());

  i2s.setPinsPdmRx(PDM_CLK, PDM_DATA);
  if (!i2s.begin(I2S_MODE_PDM_RX, RATE, I2S_DATA_BIT_WIDTH_16BIT, I2S_SLOT_MODE_MONO)) {
    Serial.println("Mic (I2S PDM) failed to start"); while (true) delay(1000);
  }
  String hello = "{\"id\":\"" + String(DEVICE_ID) + "\",\"name\":\"ESP32 push test\",\"mic\":\"PDM\",\"has_sd\":false,\"ip\":\""
                 + WiFi.localIP().toString() + "\"}";
  call("POST", "/api/v1/devices/hello", (uint8_t*)hello.c_str(), hello.length());
}

void loop() {
  String cmd = call("GET", String("/api/v1/devices/") + DEVICE_ID + "/command");
  if (cmd.indexOf("record_start") >= 0) recordLive();
  delay(1000);
}
