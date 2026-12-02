#include <WiFi.h>
#include <WebSocketsClient.h>
#include <ArduinoJson.h>

const char *ssid = "YOUR_WIFI_NAME";
const char *password = "YOUR_WIFI_PASSWORD";
const char *serverIP = "192.168.1.100";

const int PINS[8] = {26, 27, 25, 33, 32, 14, 13, 12};
const char *KEYS[8] = {"relay_1", "relay_2", "relay_3", "relay_4", "relay_5", "relay_6", "relay_7", "relay_8"};

WebSocketsClient webSocket;

void webSocketEvent(WStype_t type, uint8_t *payload, size_t length)
{
    if (type == WStype_TEXT)
    {
        StaticJsonDocument<3072> doc;
        if (deserializeJson(doc, payload) == DeserializationError::Ok && strcmp(doc["type"], "STATE_UPDATE") == 0)
        {
            bool mcbOn = doc["data"]["main_mcb_on"];
            JsonObject devs = doc["data"]["devices"];
            for (int i = 0; i < 8; i++)
            {
                bool devOn = mcbOn && devs[KEYS[i]]["on"];
                if (i < 2)
                {
                    // PWM Dimmer output (0-255) for Hall LED & Ceiling Fan
                    int lvl = devOn ? devs[KEYS[i]]["level"].as<int>() : 0;
                    analogWrite(PINS[i], map(lvl, 0, 100, 0, 255));
                }
                else
                {
                    digitalWrite(PINS[i], devOn ? HIGH : LOW);
                }
            }
        }
    }
}

void setup()
{
    Serial.begin(115200);
    for (int i = 0; i < 8; i++)
        pinMode(PINS[i], OUTPUT);
    WiFi.begin(ssid, password);
    while (WiFi.status() != WL_CONNECTED)
        delay(500);
    webSocket.begin(serverIP, 8000, "/ws/hardware");
    webSocket.onEvent(webSocketEvent);
    webSocket.setReconnectInterval(3000);
}

void loop()
{
    webSocket.loop();
}