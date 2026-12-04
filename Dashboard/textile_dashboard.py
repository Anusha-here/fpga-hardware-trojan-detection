from __future__ import annotations

import json
import os
import queue
import smtplib
import threading
import time
from email.message import EmailMessage
from datetime import datetime
from pathlib import Path
from typing import Any

import serial
from flask import Flask, jsonify, render_template_string, request

# Tang Nano 20K telemetry connection
SERIAL_PORT = "COM6"
BAUD_RATE = 115200
WEB_HOST = "127.0.0.1"
WEB_PORT = 5000

BASE_DIR = Path(__file__).resolve().parent
INCIDENT_FILE = BASE_DIR / "textile_incidents.json"
MAX_SIGNAL_SAMPLES = 120

MODE_NAMES = {
    0: "NORMAL WINDING",
    1: "STOP TROJAN TEST",
    2: "UNSAFE SPEED TEST",
    3: "UNKNOWN MODE",
}
FAULT_NAMES = {
    0: "NO FAULT",
    1: "STOP RESPONSE VIOLATION",
    2: "SPEED LIMIT VIOLATION",
    3: "UNKNOWN FAULT",
}
RECIPIENTS = [
    "Production Supervisor",
    "Plant Security Officer",
    "Maintenance Engineer",
]
ALERT_EMAIL_TO = os.getenv("TEXTILE_ALERT_EMAIL", "anushaprivateone@gmail.com")
SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 587

app = Flask(__name__)
lock = threading.Lock()
stop_event = threading.Event()
command_queue: queue.Queue[tuple[bytes, str]] = queue.Queue()

state: dict[str, Any] = {
    "connected": False, "port": SERIAL_PORT, "baud": BAUD_RATE,
    "mode": None, "mode_name": "WAITING FOR FPGA",
    "running": None, "fault": None, "fault_code": None,
    "fault_reason": "WAITING FOR DATA", "raw_pwm": None, "safe_pwm": None, "attack_armed": None, "attack_active": None,
    "output_gate": "WAITING", "last_update": None, "last_line": "",
    "messages_received": 0, "invalid_messages": 0, "error": "",
    "events": [], "signals": [], "incidents": [],
    "last_command": "None",
}

def load_incidents() -> list[dict[str, Any]]:
    try:
        if INCIDENT_FILE.exists():
            data = json.loads(INCIDENT_FILE.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        pass
    return []

def save_incidents_locked() -> None:
    try:
        INCIDENT_FILE.write_text(
            json.dumps(state["incidents"], indent=2), encoding="utf-8"
        )
    except OSError as exc:
        state["error"] = f"Could not save incident history: {exc}"

state["incidents"] = load_incidents()

def add_event_locked(message: str, level: str = "info") -> None:
    stamp = datetime.now().strftime("%H:%M:%S")
    state["events"].insert(0, {"time": stamp, "message": message, "level": level})
    del state["events"][100:]

def record_incident_locked(code: int, mode: int, raw_pwm: int, safe_pwm: int) -> None:
    # One incident is recorded per transition into a fault state.
    incident_id = f"TW-{datetime.now().strftime('%Y%m%d-%H%M%S-%f')}"
    incident = {
        "id": incident_id,
        "timestamp": datetime.now().astimezone().isoformat(timespec="seconds"),
        "fault_type": FAULT_NAMES.get(code, "UNKNOWN FAULT"),
        "mode": MODE_NAMES.get(mode, "UNKNOWN MODE"),
        "raw_pwm": "HIGH" if raw_pwm else "LOW",
        "safe_pwm": "HIGH" if safe_pwm else "LOW",
        "detection_source": "FPGA runtime safety monitor (reported over UART)",
        "isolation_state": "BLOCKED" if safe_pwm == 0 else "CHECK REQUIRED",
        "recipients": RECIPIENTS,
        "dispatch_status": "Saved in dashboard inbox; email queued",
        "email_status": "QUEUED",
        "email_to": ALERT_EMAIL_TO,
    }
    state["incidents"].insert(0, incident)
    del state["incidents"][200:]
    save_incidents_locked()
    add_event_locked(f"Incident {incident_id} recorded; FPGA output isolation reported", "danger")
    threading.Thread(target=send_incident_email, args=(dict(incident),), daemon=True, name="incident-email").start()

def send_incident_email(incident: dict[str, Any]) -> str:
    """Send an industrial security incident alert through Gmail."""

    sender = os.getenv(
        "TEXTILE_GMAIL_ADDRESS",
        "anushaprivateone@gmail.com"
    )
    app_password = os.getenv(
        "TEXTILE_GMAIL_APP_PASSWORD", ""
    ).replace(" ", "")

    incident_id = incident.get("id", "UNKNOWN")

    if not app_password:
        status = "NOT SENT — configure TEXTILE_GMAIL_APP_PASSWORD"

        with lock:
            for item in state["incidents"]:
                if item.get("id") == incident_id:
                    item["email_status"] = status
                    item["dispatch_status"] = status
                    break

            save_incidents_locked()
            add_event_locked(
                "Email alert not sent: Gmail App Password is not configured",
                "warning"
            )

        return status

    try:
        fault_type = incident.get("fault_type", "Unknown violation")
        timestamp = incident.get("timestamp", "Unknown")
        mode = incident.get("mode", "Unknown")
        raw_pwm = incident.get("raw_pwm", "Unknown")
        safe_pwm = incident.get("safe_pwm", "Unknown")
        isolation = incident.get("isolation_state", "Unknown")

        msg = EmailMessage()

        msg["Subject"] = (
            f"🚨 CRITICAL SECURITY ALERT | TW-01 | {fault_type}"
        )

        msg["From"] = (
            f"TEXTILE INDUSTRIAL SECURITY MONITOR <{sender}>"
        )

        msg["To"] = ALERT_EMAIL_TO

        msg.set_content(
            "🚨CRITICAL INDUSTRIAL SECURITY ALERT🚨\n" 


            "TEXTILE INDUSTRIAL SECURITY MONITOR\n"
            "WINDING UNIT 01 | MACHINE ID: TW-01\n\n"

            "⚠️ SECURITY VIOLATION DETECTED\n"
            "A hardware-security violation has been reported "
            "by the FPGA runtime safety monitor.\n\n"

            "📋 INCIDENT INFORMATION\n"
            "------------------------------------------------\n"
            f"Incident ID       : {incident_id}\n"
            f"Timestamp         : {timestamp}\n"
            f"Violation         : {fault_type}\n"
            f"Operating Scenario: {mode}\n\n"

            "🔍 FPGA MONITORING DETAILS\n"
            "------------------------------------------------\n"
            f"Detection Source  : {incident.get('detection_source')}\n"
            f"Raw PWM State     : {raw_pwm}\n"
            f"Protected PWM     : {safe_pwm}\n"
            f"Output Isolation  : {isolation}\n\n"

            "🛡️ SECURITY RESPONSE\n"
            "------------------------------------------------\n"
            "The FPGA runtime monitor has reported a violation "
            "and the protected output isolation state shown "
            "above.\n\n"

            "🚨 ACTION REQUIRED\n"
            "------------------------------------------------\n"
            "1. Review the incident details immediately.\n"
            "2. Verify the controller and output status.\n"
            "3. Investigate the reported violation.\n"
            "4. Do not resume operation until the system "
            "has been independently checked and safely reset.\n\n"
 

            "AUTOMATED SECURITY NOTIFICATION\n"
            "TEXTILE INDUSTRIAL SECURITY MONITOR – TW-01\n" 
        )

        with smtplib.SMTP(
            SMTP_HOST, SMTP_PORT, timeout=15
        ) as server:
            server.ehlo()
            server.starttls()
            server.ehlo()
            server.login(sender, app_password)
            server.send_message(msg)

        status = f"SENT to {ALERT_EMAIL_TO}"
        level = "success"

    except Exception as exc:
        status = f"FAILED — {type(exc).__name__}: {exc}"[:240]
        level = "danger"

    with lock:
        for item in state["incidents"]:
            if item.get("id") == incident_id:
                item["email_status"] = status
                item["dispatch_status"] = status
                break

        save_incidents_locked()
        add_event_locked(f"Incident email {status}", level)

    return status



@app.post("/api/test-email")
def api_test_email():
    test_incident = {
        "id": f"EMAIL-TEST-{datetime.now().strftime('%Y%m%d-%H%M%S')}",
        "timestamp": datetime.now().astimezone().isoformat(timespec="seconds"),
        "fault_type": "TEST NOTIFICATION — no FPGA fault was generated",
        "mode": "EMAIL CONFIGURATION TEST",
        "raw_pwm": "N/A", "safe_pwm": "N/A",
        "detection_source": "Dashboard email test",
        "isolation_state": "NOT APPLICABLE",
    }
    status = send_incident_email(test_incident)
    return jsonify({"ok": status.startswith("SENT"), "message": status})

def parse_status(line: str) -> tuple[int, int, int, int, int, int, int, int] | None:
    fields = line.strip().split(",")
    if len(fields) != 8:
        return None
    try:
        values = tuple(int(x.strip()) for x in fields)
    except ValueError:
        return None
    mode, running, fault, code, raw_pwm, safe_pwm, attack_armed, attack_active = values
    if mode not in (0, 1, 2, 3):
        return None
    if running not in (0, 1) or fault not in (0, 1):
        return None
    if code not in (0, 1, 2, 3):
        return None
    if raw_pwm not in (0, 1) or safe_pwm not in (0, 1) or attack_armed not in (0, 1) or attack_active not in (0, 1):
        return None
    return values

def serial_reader() -> None:
    previous_key = None
    previous_fault = False
    while not stop_event.is_set():
        try:
            with serial.Serial(
                port=SERIAL_PORT, baudrate=BAUD_RATE,
                bytesize=serial.EIGHTBITS, parity=serial.PARITY_NONE,
                stopbits=serial.STOPBITS_ONE, timeout=0.1,
                xonxoff=False, rtscts=False, dsrdtr=False,
            ) as ser:
                with lock:
                    state["connected"] = True
                    state["error"] = ""
                    add_event_locked(f"Serial port {SERIAL_PORT} connected at {BAUD_RATE} baud")
                while not stop_event.is_set():
                    # All UART writes happen in this same thread so the reader and
                    # dashboard can never open COM6 independently or race each other.
                    try:
                        packet, label = command_queue.get_nowait()
                        ser.write(packet)
                        ser.flush()
                        with lock:
                            state["last_command"] = label
                            add_event_locked(f"Dashboard command transmitted: {label}", "success")
                    except queue.Empty:
                        pass
                    raw = ser.readline()
                    if not raw:
                        continue
                    line = raw.decode("ascii", errors="replace").strip()
                    if not line:
                        continue
                    parsed = parse_status(line)
                    if parsed is None:
                        with lock:
                            state["invalid_messages"] += 1
                            state["last_line"] = line[:120]
                        continue
                    mode, running, fault, code, raw_pwm, safe_pwm, attack_armed, attack_active = parsed
                    # PWM is a sampled signal and may toggle continuously.
                    # Only control/security state changes belong in the event log.
                    key = (mode, running, fault, code, attack_armed, attack_active)
                    with lock:
                        state.update({
                            "mode": mode, "mode_name": MODE_NAMES.get(mode, "UNKNOWN MODE"),
                            "running": bool(running), "fault": bool(fault),
                            "fault_code": code, "fault_reason": FAULT_NAMES.get(code, "UNKNOWN FAULT"),
                            "raw_pwm": bool(raw_pwm), "safe_pwm": bool(safe_pwm),
                            "attack_armed": bool(attack_armed), "attack_active": bool(attack_active),
                            "output_gate": "BLOCKED" if fault else "ENABLED",
                            "last_update": time.time(), "last_line": line,
                            "messages_received": state["messages_received"] + 1,
                            "error": "",
                        })
                        state["signals"].append({
                            "time": datetime.now().strftime("%H:%M:%S"),
                            "raw": raw_pwm, "safe": safe_pwm, "fault": fault
                        })
                        del state["signals"][:-MAX_SIGNAL_SAMPLES]
                        if key != previous_key:
                            if previous_key is None:
                                add_event_locked(
                                    f"FPGA telemetry established: {MODE_NAMES.get(mode, 'UNKNOWN MODE')}",
                                    "success",
                                )
                            else:
                                old_mode, old_running, old_fault, old_code, old_armed, old_attack = previous_key
                                if mode != old_mode:
                                    add_event_locked(
                                        f"FPGA demo mode changed: {MODE_NAMES.get(mode, 'UNKNOWN MODE')}",
                                        "info",
                                    )
                                if running != old_running:
                                    add_event_locked(
                                        "Winding controller started" if running else "Winding controller stopped",
                                        "success" if running else "info",
                                    )
                                if attack_armed and not old_armed:
                                    add_event_locked("Autonomous Trojan scenario armed; FPGA trigger timer started", "warning")
                                if attack_active and not old_attack:
                                    attack_name = "STOP-response Trojan" if mode == 1 else "unsafe-speed Trojan" if mode == 2 else "unknown Trojan"
                                    add_event_locked(f"AUTOMATIC ATTACK TRIGGERED by FPGA: {attack_name}", "danger")
                                if fault and (not old_fault or code != old_code):
                                    record_incident_locked(code, mode, raw_pwm, safe_pwm)
                                    add_event_locked(
                                        f"{FAULT_NAMES.get(code, 'UNKNOWN FAULT')}; protected output blocked",
                                        "danger",
                                    )
                                elif old_fault and not fault:
                                    add_event_locked(
                                        "Hardware reset received; fault cleared and output isolation released",
                                        "success",
                                    )
                            previous_key = key
                        previous_fault = bool(fault)
        except (serial.SerialException, OSError) as exc:
            with lock:
                was_connected = state["connected"]
                state["connected"] = False
                state["error"] = str(exc)
                if was_connected:
                    add_event_locked(f"Serial connection lost: {exc}", "danger")
            stop_event.wait(2)

@app.get("/api/status")
def api_status():
    with lock:
        payload = dict(state)
        payload["events"] = list(state["events"])
        payload["signals"] = list(state["signals"])
        payload["incidents"] = list(state["incidents"])
        payload["unread_incidents"] = sum(1 for item in state["incidents"] if item.get("seen") is not True)
    payload["last_update_text"] = (
        datetime.fromtimestamp(payload["last_update"]).strftime("%H:%M:%S")
        if payload["last_update"] else "No data yet"
    )
    return jsonify(payload)

@app.post("/api/notifications/read")
def api_notifications_read():
    with lock:
        for item in state["incidents"]:
            item["seen"] = True
        save_incidents_locked()
    return jsonify({"ok": True})

@app.post("/api/command")
def api_command():
    data = request.get_json(silent=True) or {}
    try:
        cmd = int(data.get("cmd", 0))
        rpm = int(data.get("rpm", 1000))
        limit = int(data.get("limit", 2400))
        trojan = int(data.get("trojan", 0))
        passcode = int(data.get("passcode", 0) or 0)
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "Enter valid numeric values."}), 400

    if cmd not in (1, 2, 3, 4):
        return jsonify({"ok": False, "error": "Unknown command."}), 400
    if cmd == 4:
        rpm, limit, trojan, passcode = 1000, 2400, 0, 0
    else:
        if not (0 <= rpm <= 3000 and 1 <= limit <= 3000 and trojan in (0, 1, 2)):
            return jsonify({"ok": False, "error": "RPM must be 0–3000, limit 1–3000, and Trojan type must be valid."}), 400
        if trojan != 0 and passcode != 4826:
            return jsonify({"ok": False, "error": "Correct passcode 4826 is required to enable a Trojan test."}), 400

    body = [cmd, (rpm >> 8) & 0x0F, rpm & 0xFF,
            (limit >> 8) & 0x0F, limit & 0xFF, trojan,
            (passcode >> 8) & 0xFF, passcode & 0xFF]
    checksum = 0
    for value in body:
        checksum ^= value
    packet = bytes([0xA5] + body + [checksum])
    labels = {1: "APPLY SETTINGS", 2: "START", 3: "STOP", 4: "RESET / CLEAR FAULT"}
    label = labels[cmd]
    if cmd != 4:
        label += f" · RPM {rpm} · LIMIT {limit} · TROJAN {trojan}"
    if not state["connected"]:
        return jsonify({"ok": False, "error": f"FPGA serial port {SERIAL_PORT} is not connected."}), 503
    command_queue.put((packet, label))
    with lock:
        add_event_locked(f"Dashboard queued command: {label}", "info")
    return jsonify({"ok": True, "message": f"{label} queued for FPGA transmission."})


PAGE = r'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Textile Winding Security Console</title>
<style>
:root{--bg:#f3f6f8;--card:#fff;--ink:#172b3a;--muted:#657786;--line:#dce5e9;--green:#12a86b;--greenbg:#e7f8ef;--red:#dc3545;--redbg:#fff0f1;--orange:#d97706;--orangebg:#fff5e5;--blue:#2368a2;--shadow:0 8px 26px #20394b0c}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.5 Inter,Segoe UI,Arial,sans-serif}
.wrap{max-width:1320px;margin:auto;padding:24px 22px 38px}.top{display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap;margin-bottom:20px}
.brand{display:flex;gap:13px;align-items:center}.logo{width:46px;height:46px;border-radius:13px;background:#e1f2eb;color:#087c4d;display:grid;place-items:center;font-weight:900;font-size:20px}
.eyebrow{font-size:10px;letter-spacing:1.7px;color:var(--blue);font-weight:800}.title{font-size:25px;font-weight:800;line-height:1.2}.sub,.desc,.muted{color:var(--muted);font-size:12px}
.connection{background:#fff;border:1px solid var(--line);border-radius:30px;padding:9px 14px;display:flex;gap:9px;align-items:center;font-size:12px;color:var(--muted)}
.dot{width:9px;height:9px;border-radius:50%;background:#aab6bd}.dot.up{background:var(--green);box-shadow:0 0 0 4px #12a86b20}.dot.down{background:var(--red)}
.banner{display:flex;align-items:center;gap:14px;padding:17px 19px;border:1px solid var(--line);border-radius:15px;background:#fff;margin-bottom:17px;box-shadow:var(--shadow)}
.banner.ok{background:var(--greenbg);border-color:#b7e9ce}.banner.bad{background:var(--redbg);border-color:#f2bdc2}
.bannerIcon{width:40px;height:40px;border-radius:12px;display:grid;place-items:center;background:#fff;font-size:22px}.banner h2{margin:0;font-size:17px}.banner p{margin:2px 0 0;color:var(--muted);font-size:12px}
.pill{margin-left:auto;padding:6px 10px;border-radius:20px;background:#d9f2e5;color:#087c4d;font-size:10px;font-weight:900;white-space:nowrap}.pill.bad{background:#ffe0e3;color:#b42332}
.grid{display:grid;grid-template-columns:1.15fr 1fr 1fr;gap:15px}.panel{background:var(--card);border:1px solid var(--line);border-radius:15px;padding:17px;box-shadow:var(--shadow);min-width:0}
.panel h3{font-size:14px;margin:0 0 3px}.panel .desc{margin-bottom:13px}.machine{grid-row:span 2}
.stage{height:230px;border:1px solid #e0e9e8;border-radius:12px;background:linear-gradient(145deg,#f8fbfa,#edf4f4);position:relative;display:grid;place-items:center;overflow:hidden}
.machineSvg{width:100%;height:100%;max-width:430px}.bobbin{transform-origin:210px 120px}.spinning .bobbin{animation:spin 1.4s linear infinite}.halted .bobbin{filter:grayscale(.8);opacity:.65}
.thread{stroke-dasharray:7 5}.spinning .thread{animation:thread 1.1s linear infinite}@keyframes spin{to{transform:rotateY(360deg)}}@keyframes thread{to{stroke-dashoffset:-24}}
.stageLabel{position:absolute;bottom:9px;left:12px;right:12px;display:flex;justify-content:space-between;color:#657786;font-size:10px;font-weight:700;letter-spacing:1px}
.machineFoot{display:flex;justify-content:space-between;margin-top:11px;padding:11px 12px;border:1px solid var(--line);border-radius:10px;background:#fafcfc}
.smallLabel{font-size:10px;color:var(--muted);text-transform:uppercase;letter-spacing:.8px}.smallValue{font-size:13px;font-weight:800;margin-top:3px}
.metrics{display:grid;grid-template-columns:1fr 1fr;gap:9px}.metric{border:1px solid var(--line);border-radius:11px;padding:12px;background:#fcfdfd}.metricLabel{font-size:10px;color:var(--muted);font-weight:700;letter-spacing:.5px}.metricValue{font-size:19px;font-weight:850;margin-top:7px}.metricFoot{font-size:11px;color:var(--muted);margin-top:2px}
.green{color:var(--green)}.red{color:var(--red)}.orange{color:var(--orange)}.blue{color:var(--blue)}
.kv{display:flex;justify-content:space-between;gap:8px;padding:9px 0;border-bottom:1px solid #edf1f3;font-size:12px}.kv:last-child{border:0}.kv span:first-child{color:var(--muted)}.value{font-weight:800;text-align:right}
.chart{width:100%;height:170px;display:block;border:1px solid var(--line);border-radius:10px;background:#fbfdfd}.chartLegend{display:flex;gap:14px;flex-wrap:wrap;font-size:11px;color:var(--muted);margin-top:8px}.legendDot{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:5px}
.section{margin-top:15px}.sectionHead{display:flex;justify-content:space-between;align-items:center;gap:10px;margin-bottom:11px}.tag{background:#edf4f8;color:var(--blue);font-size:10px;font-weight:800;padding:5px 8px;border-radius:7px}
.eventList{display:grid;gap:7px}.event{display:flex;gap:11px;align-items:flex-start;padding:10px 11px;border:1px solid var(--line);border-radius:10px;background:#fcfdfd}.eventTime{min-width:60px;color:var(--muted);font-size:11px}.mark{width:8px;height:8px;border-radius:50%;background:var(--blue);margin-top:5px;flex-shrink:0}.mark.danger{background:var(--red)}.mark.success{background:var(--green)}.eventText{font-size:12px}
.incidentList{display:grid;gap:8px}.incident{width:100%;text-align:left;border:1px solid #f0c6ca;background:#fffafa;border-radius:10px;padding:11px;cursor:pointer;color:var(--ink)}.incident:hover{border-color:var(--red);background:#fff5f6}.incident strong{display:block;font-size:12px}.incident small{color:var(--muted)}
.notice{padding:10px 12px;border-radius:9px;background:var(--orangebg);color:#8a5200;font-size:11px;margin-top:10px}
.empty{padding:15px;text-align:center;color:var(--muted);font-size:12px}.footer{text-align:center;color:var(--muted);font-size:10px;margin-top:20px;line-height:1.7}
.modal{display:none;position:fixed;inset:0;background:#10233180;z-index:10;align-items:center;justify-content:center;padding:16px}.modal.open{display:flex}.modalBox{width:min(600px,100%);max-height:85vh;overflow:auto;background:#fff;border-radius:16px;padding:20px;box-shadow:0 20px 70px #0003}.modalTop{display:flex;justify-content:space-between;gap:10px;align-items:center}.close{border:0;background:#eef2f4;border-radius:8px;padding:7px 11px;cursor:pointer}.detailGrid{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin:15px 0}.detail{background:#f7f9fa;border:1px solid var(--line);border-radius:9px;padding:10px}.detail b{display:block;font-size:10px;color:var(--muted);margin-bottom:3px}.detail span{font-size:12px;font-weight:700}.recipients{padding-left:20px;font-size:12px}.dispatch{padding:11px;background:var(--orangebg);border-radius:9px;color:#8a5200;font-size:12px}
.topActions{display:flex;align-items:center;gap:10px;flex-wrap:wrap}.bellButton{position:relative;border:1px solid var(--line);background:#fff;border-radius:12px;padding:10px 13px;font-size:18px;cursor:pointer;color:var(--ink);box-shadow:var(--shadow)}.bellButton span{display:inline-grid;place-items:center;min-width:19px;height:19px;padding:0 5px;border-radius:20px;background:var(--red);color:#fff;font-size:10px;font-weight:900;vertical-align:top}.notificationDrawer{display:none;background:#fff;border:1px solid var(--line);border-radius:14px;padding:15px;margin:-8px 0 16px auto;max-width:520px;box-shadow:var(--shadow)}.notificationDrawer.open{display:block}.notificationDrawer .sectionHead{margin-bottom:10px}
@media(max-width:950px){.grid{grid-template-columns:1fr 1fr}.machine{grid-row:auto;grid-column:span 2}}@media(max-width:620px){.wrap{padding:15px 11px}.grid{grid-template-columns:1fr}.machine{grid-column:auto}.banner{align-items:flex-start;flex-wrap:wrap}.pill{margin-left:0}.detailGrid{grid-template-columns:1fr 1fr}}

.controls{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:12px;align-items:end;margin-bottom:16px}
.controlField label{display:block;font-size:10px;font-weight:800;letter-spacing:.7px;color:var(--muted);margin:0 0 6px}
.controlField input,.controlField select{width:100%;border:1px solid var(--line);border-radius:9px;padding:11px;background:#fff;color:var(--ink);font:inherit;min-width:0}
.controlButtons{display:flex;gap:8px;flex-wrap:wrap;margin-top:12px}
.action{border:0;border-radius:9px;padding:11px 16px;font-weight:800;cursor:pointer;background:#e6eef3;color:#17354b}
.action.primary{background:#087c55;color:white}.action.stop{background:#fff0f1;color:#b42335}.action.reset{background:#fff5e5;color:#8a5200}
.action:disabled{opacity:.5;cursor:not-allowed}.commandMsg{font-size:12px;margin-top:10px;min-height:18px;color:var(--muted)}
@media(max-width:900px){.controls{grid-template-columns:repeat(2,minmax(0,1fr))}}
</style></head>
<body><div class="wrap">
<header class="top"><div class="brand"><div class="logo">TW</div><div><div class="eyebrow">FPGA HARDWARE SECURITY</div><div class="title">Textile Winding Security Console</div><div class="sub">Runtime monitoring · Trojan containment · UART telemetry</div></div></div>
<div class="topActions"><button id="bellButton" class="bellButton" onclick="toggleNotifications()" aria-label="Open security notifications">🔔 <span id="bellCount">0</span></button><div class="connection"><span id="connDot" class="dot"></span><span id="connText">CONNECTING</span><span>·</span><span id="portText">COM6</span></div></div></header>
<div id="notificationDrawer" class="notificationDrawer"><div class="sectionHead"><div><b>Security notifications</b><div class="desc">FPGA violations and email dispatch</div></div><button class="close" onclick="toggleNotifications(false)">Close</button></div><div class="controlButtons"><button class="action" onclick="sendTestEmail()">SEND TEST EMAIL</button></div><div id="emailTestMsg" class="commandMsg"></div><div id="notificationList" class="incidentList"><div class="empty">No notifications yet.</div></div></div>

<section id="banner" class="banner"><div id="bannerIcon" class="bannerIcon">◌</div><div><h2 id="bannerTitle">Waiting for FPGA telemetry</h2><p id="bannerDesc">Waiting for valid eight-field UART status records.</p></div><span id="bannerPill" class="pill">INITIALISING</span></section>

<section class="panel section">
<div class="sectionHead"><div><h3>FPGA command console</h3><div class="desc">Commands are transmitted to the FPGA; selected attack triggers automatically after START</div></div><span class="tag">TWO-WAY UART CONTROL</span></div>
<div class="controls">
 <div class="controlField"><label for="rpmInput">RPM SETPOINT (0–3000)</label><input id="rpmInput" type="number" min="0" max="3000" value="1000"></div>
 <div class="controlField"><label for="limitInput">MAXIMUM RPM LIMIT</label><input id="limitInput" type="number" min="1" max="3000" value="2400"></div>
 <div class="controlField"><label for="trojanInput">TROJAN INJECTION</label><select id="trojanInput"><option value="0">Disabled</option><option value="1">STOP Trojan</option><option value="2">Unsafe-speed Trojan</option></select></div>
 <div class="controlField"><label for="passInput">MANUAL PASSCODE</label><input id="passInput" type="password" inputmode="numeric" maxlength="4" placeholder="4826"></div>
 <div class="controlField"><label>LAST COMMAND</label><div id="lastCommand" class="smallValue">None</div></div>
</div>
<div class="controlButtons">
 <button class="action" onclick="sendCommand(1)">APPLY SETTINGS</button>
 <button class="action primary" onclick="sendCommand(2)">▶ START</button>
 <button class="action stop" onclick="sendCommand(3)">■ STOP</button>
 <button class="action reset" onclick="sendCommand(4)">↻ RESET / CLEAR FAULT</button>
</div><div id="commandMsg" class="commandMsg">Ready. Choose settings, then transmit a command to the FPGA.</div>
<div class="tiny">Trojan tests require passcode 4826. After START, the FPGA waits 3 seconds and triggers the selected attack automatically; no manual STOP is needed for the STOP-Trojan scenario. RESET / CLEAR FAULT is operator recovery. RPM is a commanded digital setpoint, not a sensor measurement.</div>
</section>

<main class="grid">
<section class="panel machine"><h3>Digital textile winding unit</h3><div class="desc">Animated illustration; motion follows reported run and fault states</div>
<div id="stage" class="stage"><svg class="machineSvg" viewBox="0 0 420 230" role="img" aria-label="Illustration of yarn winding onto a bobbin">
<path d="M60 182 H360 M95 178 V55 H125 V178 M295 178 V55 H325 V178" fill="none" stroke="#8799a4" stroke-width="8" stroke-linecap="round"/>
<path d="M105 55 H315" stroke="#8799a4" stroke-width="7" stroke-linecap="round"/>
<path d="M125 83 H295" stroke="#b0bdc4" stroke-width="5"/>
<g class="bobbin"><ellipse cx="210" cy="75" rx="39" ry="10" fill="#d5a45e" stroke="#986b3d" stroke-width="3"/><rect x="171" y="75" width="78" height="88" rx="10" fill="#d9ad70" stroke="#986b3d" stroke-width="3"/><path d="M174 88 H246 M174 98 H246 M174 108 H246 M174 118 H246 M174 128 H246 M174 138 H246 M174 148 H246" stroke="#b47c48" stroke-width="4"/><ellipse cx="210" cy="163" rx="39" ry="10" fill="#bd8952" stroke="#986b3d" stroke-width="3"/></g>
<path class="thread" d="M125 88 C145 35 270 35 295 88" fill="none" stroke="#16a36a" stroke-width="3"/>
<circle cx="125" cy="88" r="6" fill="#16a36a"/><circle cx="295" cy="88" r="6" fill="#16a36a"/>
</svg><div class="stageLabel"><span>YARN PACKAGE</span><span id="motion">WAITING</span></div></div>
<div class="machineFoot"><div><div class="smallLabel">Controller</div><div id="machineRun" class="smallValue">WAITING</div></div><div><div class="smallLabel">Output isolation</div><div id="machineGate" class="smallValue">WAITING</div></div></div>
<div class="notice">Illustrative digital model only. It does not measure physical RPM, yarn tension, or a connected motor.</div></section>

<section class="panel"><h3>Live operating status</h3><div class="desc">Current state reported by the FPGA</div><div class="metrics">
<div class="metric"><div class="metricLabel">OPERATING MODE</div><div id="modeValue" class="metricValue blue">—</div><div id="modeFoot" class="metricFoot">Waiting for data</div></div>
<div class="metric"><div class="metricLabel">CONTROLLER</div><div id="runValue" class="metricValue">—</div><div class="metricFoot">Raw controller state</div></div>
<div class="metric"><div class="metricLabel">FAULT MONITOR</div><div id="faultValue" class="metricValue">—</div><div id="faultFoot" class="metricFoot">No status yet</div></div>
<div class="metric"><div class="metricLabel">ISOLATION GATE</div><div id="gateValue" class="metricValue">—</div><div id="gateFoot" class="metricFoot">No status yet</div></div>
<div class="metric"><div class="metricLabel">ATTACK STATE</div><div id="attackValue" class="metricValue">—</div><div id="attackFoot" class="metricFoot">Waiting for FPGA</div></div>
</div></section>

<section class="panel"><h3>FPGA signal monitor</h3><div class="desc">Latest UART-reported logic samples</div>
<div class="kv"><span>Raw PWM sample</span><b id="rawValue" class="value">—</b></div><div class="kv"><span>Protected PWM sample</span><b id="safeValue" class="value">—</b></div><div class="kv"><span>Fault code</span><b id="codeValue" class="value">—</b></div><div class="kv"><span>Last valid message</span><b id="lastValue" class="value">—</b></div><div class="kv"><span>Valid messages</span><b id="countValue" class="value">0</b></div><div class="kv"><span>Malformed lines ignored</span><b id="invalidValue" class="value">0</b></div>
</section>

<section class="panel"><h3>Signal history</h3><div class="desc">Recent samples received over UART (not a high-frequency oscilloscope trace)</div><canvas id="signalChart" class="chart" width="600" height="170"></canvas><div class="chartLegend"><span><i class="legendDot" style="background:#2368a2"></i>Raw PWM</span><span><i class="legendDot" style="background:#12a86b"></i>Safe PWM</span><span><i class="legendDot" style="background:#dc3545"></i>Fault</span></div></section>

<section class="panel"><div class="sectionHead"><div><h3>Incident notification history</h3><div class="desc">Locally recorded FPGA fault transitions</div></div><span class="tag" id="incidentCount">0 INCIDENTS</span></div><div id="incidentList" class="incidentList"><div class="empty">No incidents recorded.</div></div><div class="notice">Bell notifications are stored locally. Gmail alerts are sent to anushaprivateone@gmail.com when TEXTILE_GMAIL_APP_PASSWORD is configured; dispatch status appears in each incident.</div></section>
</main>

<section class="panel section"><div class="sectionHead"><div><h3>Security event log</h3><div class="desc">Mode changes, fault transitions, and serial connection events</div></div><span class="tag">LIVE EVENTS</span></div><div id="eventList" class="eventList"><div class="empty">Waiting for FPGA messages…</div></div></section>
<div class="footer">TEXTILE WINDING SECURITY DEMONSTRATOR · Tang Nano 20K · UART 115200 baud<br><b>Research prototype for defined test scenarios — not a certified industrial safety controller.</b></div>
</div>

<div id="modal" class="modal" role="dialog" aria-modal="true" aria-labelledby="modalTitle"><div class="modalBox"><div class="modalTop"><div><div class="eyebrow">SECURITY INCIDENT REPORT</div><h2 id="modalTitle" style="margin:3px 0">Incident details</h2></div><button class="close" onclick="closeModal()">Close</button></div><div id="modalBody"></div></div></div>

<script>
const $=id=>document.getElementById(id);
function esc(v){return String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
function text(id,v,cls){const n=$(id);n.textContent=v;if(cls!==undefined)n.className=cls;}
function render(s){
 const connected=!!s.connected, has=s.mode!==null&&s.mode!==undefined, fault=!!s.fault, running=!!s.running;
 text('connText',connected?'SERIAL CONNECTED':'SERIAL DISCONNECTED');text('portText',s.port||'COM6');$('connDot').className='dot '+(connected?'up':'down');
 $('banner').className='banner '+(fault?'bad':(has?'ok':''));text('bannerIcon',fault?'⚠':(has?'✓':'◌'));
 text('bannerTitle',fault?'TROJAN / FAULT DETECTED — OUTPUT ISOLATED':(has?(running?'Winding controller operating':'Controller stopped safely'):'Waiting for FPGA telemetry'));
 text('bannerDesc',fault?(s.fault_reason+'. FPGA reports protected output blocked.'):(has?'No fault is latched. Protected output follows the controller PWM.':(s.error||'Connect the FPGA and wait for valid UART data.')));
 text('bannerPill',fault?'THREAT CONTAINED':(has?'NO FAULT':'WAITING'),'pill'+(fault?' bad':''));
 text('modeValue',has?String(s.mode):'—','metricValue blue');text('modeFoot',has?(s.mode_name||'Unknown'):'Waiting for data');
 text('runValue',has?(running?'RUNNING':'STOPPED'):'—','metricValue '+(running?'green':(has?'orange':'')));
 text('faultValue',has?(fault?'DETECTED':'CLEAR'):'—','metricValue '+(fault?'red':(has?'green':'')));text('faultFoot',has?(s.fault_reason||'Unknown'):'No status yet');
 text('gateValue',has?(fault?'BLOCKED':'ENABLED'):'—','metricValue '+(fault?'red':(has?'green':'')));text('gateFoot',has?(fault?'Latched until reset':'Following controller output'):'No status yet');
 text('attackValue',has?(s.attack_active?'ACTIVE':(s.attack_armed?'ARMED':'INACTIVE')):'—','metricValue '+(s.attack_active?'red':(s.attack_armed?'orange':'green')));text('attackFoot',has?(s.attack_active?'FPGA-triggered Trojan':(s.attack_armed?'Waiting for FPGA attack timer':'No malicious behaviour active')):'Waiting for FPGA');
 text('rawValue',has?(s.raw_pwm?'HIGH':'LOW'):'—','value '+(s.raw_pwm?'blue':''));text('safeValue',has?(s.safe_pwm?'HIGH':'LOW'):'—','value '+(fault?'red':(s.safe_pwm?'green':'')));
 text('codeValue',has?`${s.fault_code} · ${s.fault_reason}`:'—');text('lastValue',s.last_update_text||'—');text('countValue',s.messages_received??0);text('invalidValue',s.invalid_messages??0);text('lastCommand',s.last_command||'None');
 const spin=has&&running&&!fault;$('stage').className='stage '+(fault?'halted':(spin?'spinning':''));text('motion',fault?'ISOLATED':(spin?'WINDING':'STOPPED'),fault?'red':(spin?'green':''));text('machineRun',has?(running?'RUNNING':'STOPPED'):'WAITING','smallValue '+(running?'green':'orange'));text('machineGate',has?(fault?'BLOCKED':'ENABLED'):'WAITING','smallValue '+(fault?'red':'green'));
 renderChart(s.signals||[]);renderEvents(s.events||[]);renderIncidents(s.incidents||[]);
}
function renderEvents(events){$('eventList').innerHTML=events.length?events.map(e=>`<div class="event"><span class="eventTime">${esc(e.time)}</span><i class="mark ${esc(e.level)}"></i><span class="eventText">${esc(e.message)}</span></div>`).join(''):'<div class="empty">No events received yet.</div>';}
function renderIncidents(items){text('incidentCount',`${items.length} INCIDENT${items.length===1?'':'S'}`);$('incidentList').innerHTML=items.length?items.slice(0,8).map((i,n)=>`<button class="incident" onclick="showIncident(${n})"><strong>⚠ ${esc(i.fault_type)}</strong><small>${esc(i.timestamp)} · ${esc(i.id)} · ${esc(i.email_status||'Email pending')}</small></button>`).join(''):'<div class="empty">No incidents recorded. Fault transitions will appear here.</div>';window.incidentCache=items;text('bellCount',String(safeUnread(items)));$('notificationList').innerHTML=items.length?items.slice(0,12).map((i,n)=>`<button class="incident" onclick="showIncident(${n})"><strong>🔔 ${esc(i.fault_type)}</strong><small>${esc(i.timestamp)} · ${esc(i.email_status||'Email pending')}</small></button>`).join(''):'<div class="empty">No notifications yet.</div>';}
function safeUnread(items){return items.filter(i=>i.seen!==true).length;}
async function sendTestEmail(){const n=$('emailTestMsg');n.textContent='Sending test email…';try{const r=await fetch('/api/test-email',{method:'POST'});const d=await r.json();n.textContent=d.message||d.error;n.style.color=d.ok?'#087c55':'#b42335';}catch(e){n.textContent='Could not reach dashboard API.';n.style.color='#b42335';}}
async function toggleNotifications(force){const d=$('notificationDrawer');const open=(force===undefined)?!d.classList.contains('open'):!!force;d.classList.toggle('open',open);if(open){try{await fetch('/api/notifications/read',{method:'POST'});$('bellCount').textContent='0';}catch(e){}}}
function showIncident(n){const i=(window.incidentCache||[])[n];if(!i)return;text('modalTitle',i.fault_type||'Incident details');$('modalBody').innerHTML=`<div class="muted">${esc(i.id)} · ${esc(i.timestamp)}</div><div class="detailGrid"><div class="detail"><b>OPERATING MODE</b><span>${esc(i.mode)}</span></div><div class="detail"><b>DETECTION SOURCE</b><span>${esc(i.detection_source)}</span></div><div class="detail"><b>RAW PWM</b><span>${esc(i.raw_pwm)}</span></div><div class="detail"><b>SAFE PWM</b><span>${esc(i.safe_pwm)}</span></div><div class="detail"><b>OUTPUT ISOLATION</b><span>${esc(i.isolation_state)}</span></div></div><div class="dispatch"><b>Notification dispatch:</b> ${esc(i.dispatch_status)}<br><b>Email destination:</b> ${esc(i.email_to||'Not configured')}<br><b>Email status:</b> ${esc(i.email_status||i.dispatch_status)}<br>Incident is also saved locally in textile_incidents.json.</div>`;$('modal').classList.add('open');}
function closeModal(){$('modal').classList.remove('open');}
$('modal').addEventListener('click',e=>{if(e.target===$('modal'))closeModal();});
function renderChart(samples){const c=$('signalChart'),ctx=c.getContext('2d'),w=c.width,h=c.height;ctx.clearRect(0,0,w,h);ctx.strokeStyle='#e8eef0';ctx.lineWidth=1;for(let y=25;y<h;y+=55){ctx.beginPath();ctx.moveTo(0,y);ctx.lineTo(w,y);ctx.stroke();}ctx.fillStyle='#71818b';ctx.font='11px Arial';ctx.fillText('HIGH',8,17);ctx.fillText('LOW',8,h-7);if(!samples.length){ctx.fillText('Waiting for UART samples…',w/2-70,h/2);return;}const left=48,right=12,top=22,bottom=12,usableW=w-left-right,usableH=h-top-bottom;function trace(key,color,offset){ctx.strokeStyle=color;ctx.lineWidth=2;ctx.beginPath();samples.forEach((p,n)=>{const x=left+(samples.length===1?0:n/(samples.length-1)*usableW);const y=top+(p[key]?offset:usableH-offset);if(n===0)ctx.moveTo(x,y);else ctx.lineTo(x,y);});ctx.stroke();}trace('raw','#2368a2',8);trace('safe','#12a86b',20);trace('fault','#dc3545',32);}
async function sendCommand(cmd){
 const msg=$('commandMsg');msg.textContent='Sending command to FPGA…';
 const payload={cmd,rpm:Number($('rpmInput').value),limit:Number($('limitInput').value),trojan:Number($('trojanInput').value),passcode:$('passInput').value};
 try{const r=await fetch('/api/command',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});const d=await r.json();msg.textContent=d.message||d.error||'Command failed';msg.style.color=d.ok?'#087c55':'#b42335';if(d.ok){$('lastCommand').textContent=cmd===1?'APPLY':cmd===2?'START':cmd===3?'STOP':'RESET';if(cmd===4){$('trojanInput').value='0';$('passInput').value='';}}}
 catch(e){msg.textContent='Dashboard could not reach its local command API.';msg.style.color='#b42335';}
}
async function poll(){try{const r=await fetch('/api/status',{cache:'no-store'});if(!r.ok)throw Error('HTTP '+r.status);render(await r.json());}catch(e){text('connText','DASHBOARD API ERROR');$('connDot').className='dot down';}}
poll();setInterval(poll,500);
</script></body></html>'''

@app.get("/")
def dashboard():
    return render_template_string(PAGE)

def main() -> None:
    reader = threading.Thread(target=serial_reader, daemon=True, name="uart-reader")
    reader.start()
    print("Textile Winding Security Dashboard — Light Upgrade")
    print(f"UART: {SERIAL_PORT} at {BAUD_RATE} baud")
    print(f"Open: http://{WEB_HOST}:{WEB_PORT}")
    print(f"Incident history: {INCIDENT_FILE}")
    print("Keep textile_monitor.py closed while this dashboard uses COM6.")
    print("Press Ctrl+C to stop.")
    try:
        app.run(host=WEB_HOST, port=WEB_PORT, debug=False, use_reloader=False)
    except KeyboardInterrupt:
        pass
    finally:
        stop_event.set()

if __name__ == "__main__":
    main()
