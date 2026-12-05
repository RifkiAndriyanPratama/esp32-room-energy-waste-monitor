#include <DHT.h>

#define PAKAI_TELEGRAM true   // false = peringatan hanya dicetak ke Serial

#if PAKAI_TELEGRAM
  #include <WiFi.h>
  #include <WiFiClientSecure.h>
  #include <HTTPClient.h>
  #include "secrets.h"
#endif

#define PIN_DHT 4
#define PIN_LDR 34   // DO/OUT modul LDR 3-pin
#define PIN_PIR 27

DHT dht(PIN_DHT, DHT22);

// Konfigurasi
const float SUHU_NORMAL = 30.0;
const float TURUN_ON    = 3.0;
const float TURUN_OFF   = 1.0;
const bool  LDR_GELAP_HIGH = true;
const uint32_t TIMEOUT_KOSONG = 10000UL;
const uint32_t BATAS_ALERT    = 15000UL;
const float WATT_LAMPU = 35, WATT_AC = 500, TARIF = 1500;

// Logika
bool gelapTerdeteksi(int rawDigital) {
  bool isHigh = (rawDigital == HIGH);
  return LDR_GELAP_HIGH ? isHigh : !isHigh;
}

bool acAktif(float suhu, bool sebelumnya) {
  if (isnan(suhu)) return sebelumnya;
  if (suhu <= SUHU_NORMAL - TURUN_ON)  return true;
  if (suhu >= SUHU_NORMAL - TURUN_OFF) return false;
  return sebelumnya;
}

double rupiahTerbuang(uint32_t lampuMs, uint32_t acMs) {
  double kwh = ((double)WATT_LAMPU * lampuMs + (double)WATT_AC * acMs) / 1000.0 / 3600000.0;
  return kwh * TARIF;
}

// variabel status
uint32_t prevMs = 0, lastMotion = 0, lastDht = 0, lastPrint = 0, lastWifi = 0, lastCoba = 0;
uint32_t lampuMs = 0, acMs = 0, borosMs = 0;
bool lamp = false, ac = false, adaOrang = false, sudahKirim = false;
float suhu = NAN;

#if PAKAI_TELEGRAM
void pastikanWifi() {
  if (WiFi.status() == WL_CONNECTED) return;
  uint32_t now = millis();
  if (now - lastWifi < 10000 && lastWifi != 0) return;
  lastWifi = now;
  WiFi.disconnect();
  WiFi.begin(WIFI_SSID, WIFI_PASS);
}

bool kirimKe(const String& chatId, const String& pesan) {
  Serial.println("[TELEGRAM -> " + chatId + "] " + pesan);
  if (WiFi.status() != WL_CONNECTED) {
    Serial.println("[TELEGRAM] Gagal kirim: WiFi belum tersambung");
    return false;
  }
  WiFiClientSecure client;
  client.setInsecure();        
  HTTPClient http;
  http.setTimeout(4000);
  http.begin(client, String("https://api.telegram.org/bot") + BOT_TOKEN + "/sendMessage");
  http.addHeader("Content-Type", "application/json");
  int httpCode = http.POST(String("{\"chat_id\":\"") + chatId + "\",\"text\":\"" + pesan + "\"}");
  Serial.printf("[TELEGRAM] HTTP %d\n", httpCode);
  http.end();
  return httpCode == 200;
}
#endif

bool kirimPeringatan(const String& pesan) {
#if PAKAI_TELEGRAM
  pastikanWifi();
  return kirimKe(CHAT_ID, pesan);
#else
  Serial.println("[SIMULASI TELEGRAM] " + pesan);
  return true;
#endif
}

void setup() {
  Serial.begin(115200);
  pinMode(PIN_PIR, INPUT);
  pinMode(PIN_LDR, INPUT);
  dht.begin();

#if PAKAI_TELEGRAM
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  lastWifi = millis();
  Serial.print("Menyambung WiFi");
  uint32_t mulai = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - mulai < 20000) {
    delay(300);
    Serial.print(".");
  }
  Serial.println(WiFi.status() == WL_CONNECTED
                   ? "\nWiFi tersambung: " + WiFi.localIP().toString()
                   : "\nWiFi belum tersambung, akan dicoba ulang otomatis");
#endif

  lastMotion = millis();
  prevMs = millis();
}

void loop() {
  uint32_t now = millis();
  uint32_t dt = now - prevMs;
  prevMs = now;

#if PAKAI_TELEGRAM
  pastikanWifi();
#endif

  if (digitalRead(PIN_PIR) == HIGH) lastMotion = now;

  if (now - lastDht >= 2000) {
    lastDht = now;
    float t = dht.readTemperature();
    if (!isnan(t)) suhu = t;
  }

  int ldrRaw = digitalRead(PIN_LDR);
  bool gelap = gelapTerdeteksi(ldrRaw);
  lamp = !gelap;
  ac   = acAktif(suhu, ac);

  adaOrang = (now - lastMotion) < TIMEOUT_KOSONG;
  bool boros = !adaOrang && (lamp || ac);

  if (boros) {
    if (lamp) lampuMs += dt;
    if (ac)   acMs += dt;
    borosMs += dt;

    if (borosMs >= BATAS_ALERT && !sudahKirim && now - lastCoba >= 10000UL) {
      lastCoba = now;// jika gagal, coba lagi 10 dtk kemudian
      sudahKirim = kirimPeringatan(String("Peringatan: ruangan kosong, ") + (lamp ? "lampu " : "") +
                      (ac ? "AC " : "") + "menyala " + (borosMs / 1000) +
                      " detik. Perkiraan terbuang Rp" + String(rupiahTerbuang(lampuMs, acMs), 2));
    }
  } else {
    borosMs = 0;
    sudahKirim = false;
  }

  if (now - lastPrint >= 1000) {
    lastPrint = now;
    Serial.printf("LDR_DO=%d gelap=%d suhu=%.1f lampu=%s AC=%s orang=%s boros=%lus Rp=%.2f\n",
                  ldrRaw, gelap, suhu, lamp ? "ON" : "OFF", ac ? "ON" : "OFF",
                  adaOrang ? "ADA" : "KOSONG", (unsigned long)(borosMs / 1000),
                  rupiahTerbuang(lampuMs, acMs));
  }
  delay(20);
}
