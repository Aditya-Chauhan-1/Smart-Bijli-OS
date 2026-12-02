import asyncio
import json
import os
import time
from contextlib import asynccontextmanager
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

system_state = {
    "hardware_online": False,
    "main_mcb_on": True,
    "power_source": "GRID",  # GRID or INVERTER
    "ai_guard_enabled": True,
    "max_watt_limit": 3000.0,
    "voltage": 231.5,
    "power_factor": 0.96,
    "total_watts": 0.0,
    "session_kwh": 0.0,
    "monthly_budget_inr": 1500.0,
    "pump_timer_remaining": 0,
    "devices": {
        "relay_1": {"name": "Main Hall LED", "room": "Hall", "type": "dimmer", "pin": 26, "base_watts": 24, "level": 0, "on": False},
        "relay_2": {"name": "Ceiling Fan", "room": "Hall", "type": "dimmer", "pin": 27, "base_watts": 80, "level": 0, "on": False},
        "relay_3": {"name": "Bedroom Lights", "room": "Bedroom", "type": "switch", "pin": 25, "base_watts": 20, "level": 100, "on": False},
        "relay_4": {"name": "Wi-Fi & TV Socket", "room": "Hall", "type": "switch", "pin": 33, "base_watts": 110, "level": 100, "on": False},
        "relay_5": {"name": "Refrigerator", "room": "Kitchen", "type": "switch", "pin": 32, "base_watts": 180, "level": 100, "on": True},
        "relay_6": {"name": "Water Pump (1HP)", "room": "Utility", "type": "heavy", "pin": 14, "base_watts": 750, "level": 100, "on": False},
        "relay_7": {"name": "Geyser / Heater", "room": "Bathroom", "type": "heavy", "pin": 13, "base_watts": 1500, "level": 100, "on": False},
        "relay_8": {"name": "Split AC (1.5 Ton)", "room": "Bedroom", "type": "heavy", "pin": 12, "base_watts": 1600, "level": 100, "on": False},
    },
    "logs": [],
}

connected_clients: list[WebSocket] = []


def add_log(message: str, level: str = "info"):
    timestamp = time.strftime("%H:%M:%S")
    system_state["logs"].insert(0, {"time": timestamp, "text": message, "level": level})
    system_state["logs"] = system_state["logs"][:35]


def get_device_watts(dev: dict) -> float:
    if not system_state["main_mcb_on"] or not dev["on"]:
        return 0.0
    if dev["type"] == "dimmer":
        return round(dev["base_watts"] * (dev["level"] / 100.0), 1)
    return float(dev["base_watts"])


def recalculate_and_protect():
    if not system_state["main_mcb_on"]:
        system_state["total_watts"] = 0.0
        return

    # Inverter mode mein heavy appliances auto-block
    if system_state["power_source"] == "INVERTER":
        for dev_id, dev in system_state["devices"].items():
            if dev["type"] == "heavy" and dev["on"]:
                dev["on"] = False
                add_log(f"INVERTER PROTECT: Blocked {dev['name']} to save battery!", "warn")

    total = sum(get_device_watts(d) for d in system_state["devices"].values())

    # AI Overload Protection (>3000W)
    if system_state["ai_guard_enabled"] and total > system_state["max_watt_limit"]:
        for heavy_id in ("relay_8", "relay_7", "relay_6"):
            dev = system_state["devices"][heavy_id]
            if dev["on"]:
                dev["on"] = False
                add_log(f"AI OVERLOAD TRIP: Load exceeded {system_state['max_watt_limit']}W! Cut off {dev['name']}.", "error")
                total = sum(get_device_watts(d) for d in system_state["devices"].values())
                if total <= system_state["max_watt_limit"]:
                    break

    system_state["total_watts"] = round(total, 1)


async def broadcast_state():
    recalculate_and_protect()
    payload = json.dumps({"type": "STATE_UPDATE", "data": system_state})
    for ws in list(connected_clients):
        try:
            await ws.send_text(payload)
        except Exception:
            if ws in connected_clients:
                connected_clients.remove(ws)


async def background_loops():
    while True:
        await asyncio.sleep(1)
        changed = False
        if system_state["total_watts"] > 0:
            system_state["session_kwh"] = round(
                system_state["session_kwh"] + (system_state["total_watts"] / 1000.0) / 3600.0,
                5,
            )
            changed = True

        if system_state["pump_timer_remaining"] > 0:
            if system_state["devices"]["relay_6"]["on"] and system_state["main_mcb_on"]:
                system_state["pump_timer_remaining"] -= 1
                changed = True
                if system_state["pump_timer_remaining"] == 0:
                    system_state["devices"]["relay_6"]["on"] = False
                    add_log("AI TIMER: Tank Full! Water Pump auto-switched OFF.", "success")
            else:
                system_state["pump_timer_remaining"] = 0
                changed = True

        if changed:
            await broadcast_state()


@asynccontextmanager
async def lifespan(app: FastAPI):
    add_log("Whole-Home Smart Bijli OS initialized.", "success")
    task = asyncio.create_task(background_loops())
    yield
    task.cancel()


app = FastAPI(title="Whole-Home Smart Bijli OS", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


@app.get("/")
def serve_frontend():
    return FileResponse(os.path.join(os.path.dirname(__file__), "..", "frontend", "index.html"))


@app.websocket("/ws/{client_type}")
async def websocket_endpoint(websocket: WebSocket, client_type: str):
    await websocket.accept()
    connected_clients.append(websocket)
    if client_type == "hardware":
        system_state["hardware_online"] = True
        add_log("Main ESP32 Controller Board CONNECTED.", "success")
    await broadcast_state()

    try:
        while True:
            msg = json.loads(await websocket.receive_text())
            action = msg.get("action")

            if action == "TOGGLE_MCB":
                system_state["main_mcb_on"] = not system_state["main_mcb_on"]
                add_log(
                    f"MAIN BREAKER (MCB): {'RESTORED (230V LIVE)' if system_state['main_mcb_on'] else 'EMERGENCY CUTOFF (0V)'}",
                    "success" if system_state["main_mcb_on"] else "error",
                )

            elif action == "SWITCH_SOURCE":
                system_state["power_source"] = "INVERTER" if system_state["power_source"] == "GRID" else "GRID"
                add_log(f"POWER SOURCE switched to {system_state['power_source']}.", "warn")

            elif action == "TOGGLE_DEVICE":
                dev_id = msg.get("device_id")
                if dev_id in system_state["devices"]:
                    dev = system_state["devices"][dev_id]
                    dev["on"] = not dev["on"]
                    if dev["type"] == "dimmer":
                        dev["level"] = 80 if dev["on"] else 0
                    add_log(f"{dev['name']} -> {'ON' if dev['on'] else 'OFF'}", "success" if dev["on"] else "info")

            elif action == "SET_LEVEL":
                dev_id = msg.get("device_id")
                level = max(0, min(100, int(msg.get("level", 0))))
                if dev_id in system_state["devices"]:
                    dev = system_state["devices"][dev_id]
                    dev["level"] = level
                    dev["on"] = level > 0
                    add_log(f"{dev['name']} speed/brightness set to {level}%.", "info")

            elif action == "PUMP_TIMER":
                system_state["devices"]["relay_6"]["on"] = True
                system_state["pump_timer_remaining"] = int(msg.get("seconds", 15))
                add_log(f"AI TIMER: Water Pump ON for {system_state['pump_timer_remaining']}s.", "warn")

            elif action == "APPLY_SCENE":
                scene = msg.get("scene")
                if scene == "night":
                    for k, d in system_state["devices"].items():
                        d["on"] = k in ("relay_2", "relay_5")
                        if k == "relay_2":
                            d["level"] = 60
                    add_log("SCENE [Night Mode]: Fan 60% + Fridge ON.", "success")
                elif scene == "away":
                    for k, d in system_state["devices"].items():
                        d["on"] = k == "relay_5"
                    add_log("SCENE [Away Mode]: Only Fridge ON, all else OFF.", "warn")
                elif scene == "stress":
                    for d in system_state["devices"].values():
                        d["on"] = True
                        if d["type"] == "dimmer":
                            d["level"] = 100
                    add_log("STRESS TEST: Turning ON all 8 home circuits...", "warn")

            elif action == "ALL_OFF":
                for d in system_state["devices"].values():
                    d["on"] = False
                    if d["type"] == "dimmer":
                        d["level"] = 0
                system_state["pump_timer_remaining"] = 0
                add_log("MASTER OFF: All 8 circuits switched OFF.", "error")

            elif action == "TOGGLE_AI_GUARD":
                system_state["ai_guard_enabled"] = not system_state["ai_guard_enabled"]
                add_log(f"AI Overload Guard {'ENABLED' if system_state['ai_guard_enabled'] else 'DISABLED'}.", "info")

            elif action == "TELEMETRY":
                system_state["voltage"] = round(float(msg.get("voltage", 231.0)), 1)

            await broadcast_state()

    except WebSocketDisconnect:
        if websocket in connected_clients:
            connected_clients.remove(websocket)
        if client_type == "hardware":
            system_state["hardware_online"] = False
            add_log("WARNING: Main ESP32 Board DISCONNECTED.", "error")
            await broadcast_state()