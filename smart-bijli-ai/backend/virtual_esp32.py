import asyncio
import json
import random
import websockets

SERVER_WS_URL = "ws://localhost:8000/ws/hardware"


async def run_virtual_esp32():
    print("==================================================")
    print("   Booting Whole-Home ESP32 Master Controller     ")
    print("==================================================")

    while True:
        try:
            async with websockets.connect(SERVER_WS_URL) as ws:
                print("[CONNECTED] Master ESP32 linked to Whole-Home Server!\n")

                async def receive_commands():
                    last_state = None
                    async for raw in ws:
                        pkt = json.loads(raw)
                        if pkt.get("type") == "STATE_UPDATE":
                            d = pkt["data"]
                            snap = (d["main_mcb_on"], d["power_source"], tuple((k, v["on"], v["level"]) for k, v in d["devices"].items()))
                            if snap != last_state:
                                last_state = snap
                                print("\n============= WHOLE-HOME RELAY & PWM BOARD =============")
                                print(f"MAIN MCB: {'LIVE (ON)' if d['main_mcb_on'] else 'TRIPPED (OFF)'} | SOURCE: {d['power_source']} | LOAD: {d['total_watts']} W")
                                print("--------------------------------------------------------")
                                for dev in d["devices"].values():
                                    active = d["main_mcb_on"] and dev["on"]
                                    if dev["type"] == "dimmer":
                                        sig = f"PWM {dev['level']:3d}%" if active else "PWM   0%"
                                    else:
                                        sig = "HIGH [ON] " if active else "LOW  [OFF]"
                                    print(f"GPIO {dev['pin']:02d} | {dev['name']:<20} ({dev['room']:<8}) -> {sig}")
                                print("========================================================")

                async def send_telemetry():
                    while True:
                        await asyncio.sleep(4)
                        v = round(random.uniform(228.0, 234.5), 1)
                        await ws.send(json.dumps({"action": "TELEMETRY", "voltage": v}))

                await asyncio.gather(receive_commands(), send_telemetry())
        except Exception as e:
            print(f"[OFFLINE] Waiting for server ({e})... retrying in 3s")
            await asyncio.sleep(3)


if __name__ == "__main__":
    asyncio.run(run_virtual_esp32())