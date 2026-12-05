#include <DHT.h>

#define PIN_DHT 4
#define PIN_LDR 34   // DO/OUT modul LDR 3-pin
#define PIN_PIR 27

DHT dht(PIN_DHT, DHT22);

// Ubah ke false jika saat gelap pin DO modul LDR bernilai LOW (0)
const bool LDR_GELAP_HIGH = true;
const uint32_t TIMEOUT_KOSONG = 10000UL;   // 10 dtk tanpa gerakan = ruangan kosong

uint32_t lastMotion = 0, lastDht = 0, lastPrint = 0;
float suhu = NAN;

bool gelapTerdeteksi(int rawDigital) {
  bool isHigh = (rawDigital == HIGH);
  return LDR_GELAP_HIGH ? isHigh : !isHigh;
}

void setup() {
  Serial.begin(115200);
  pinMode(PIN_PIR, INPUT);
  pinMode(PIN_LDR, INPUT);
  dht.begin();
  lastMotion = millis();   // anggap ada orang saat alat baru dinyalakan
}

void loop() {
  uint32_t now = millis();

  if (digitalRead(PIN_PIR) == HIGH) lastMotion = now;

  if (now - lastDht >= 2000) {             // DHT22 minimal jeda 2 detik antar baca
    lastDht = now;
    float t = dht.readTemperature();
    if (!isnan(t)) suhu = t;
  }

  int ldrRaw = digitalRead(PIN_LDR);
  bool gelap = gelapTerdeteksi(ldrRaw);
  bool adaOrang = (now - lastMotion) < TIMEOUT_KOSONG;

  if (now - lastPrint >= 1000) {
    lastPrint = now;
    Serial.printf("LDR_DO=%d gelap=%d suhu=%.1f orang=%s\n",
                  ldrRaw, gelap, suhu, adaOrang ? "ADA" : "KOSONG");
  }
  delay(20);
}

