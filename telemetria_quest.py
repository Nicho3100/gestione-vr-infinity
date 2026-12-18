"""Ricevitore locale per la batteria inviata dall'app Infinity Space Bari."""

from datetime import datetime, timezone
from hashlib import sha256
from hmac import compare_digest, new as hmac_new
from http.server import BaseHTTPRequestHandler
from ipaddress import ip_address, ip_network
import json
import re
from threading import Lock
from time import time

PORT = 8765
MAX_BODY = 2048
RECENT_SECONDS = 90
CLOCK_TOLERANCE = 60
PRIVATE_NETWORKS = tuple(ip_network(value) for value in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


def local_address(value):
    address = ip_address(value)
    if not any(address in network for network in PRIVATE_NETWORKS):
        raise ValueError("Indica l’indirizzo IPv4 privato del PC sulla rete dei visori.")
    return str(address)


def valid_id(value):
    return isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9._-]{1,60}", value) is not None


def load_quest_registry(path):
    try:
        records = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return {}
    if not isinstance(records, dict) or any(
        not valid_id(key) or not isinstance(record, dict)
        or record.get("modello") not in ("Quest 2", "Quest 3")
        or not isinstance(record.get("chiave"), str)
        or re.fullmatch(r"[a-zA-Z0-9_-]{43}", record["chiave"]) is None
        for key, record in records.items()
    ):
        raise ValueError(f"{path.name} contiene una configurazione Quest non valida.")
    return records


class QuestTelemetry:
    def __init__(self, devices):
        self.devices = devices
        self.readings = {}
        self.lock = Lock()

    @property
    def snapshot(self):
        with self.lock:
            readings = dict(self.readings)
        now = time()
        devices = []
        for device_id, settings in self.devices.items():
            reading = readings.get(device_id)
            fresh = reading is not None and now - reading["ricevuta_epoch"] <= RECENT_SECONDS
            state = "quest_recente" if fresh else ("quest_vecchia" if reading else "quest_attesa")
            card = {"id": device_id, "modello": settings["modello"], "connessione": state, "recente": fresh}
            if reading:
                card.update({key: reading[key] for key in ("batteria", "rilevata", "avvio", "uptime_secondi")})
            devices.append(card)
        return {"fonte": "app_quest", "demo": False, "stato": "ok", "visori": devices}

    def accept(self, body, signature):
        try:
            data = json.loads(body)
        except (ValueError, RecursionError):
            return 400
        if not isinstance(data, dict):
            return 400
        device_id = data.get("id")
        if not valid_id(device_id) or device_id not in self.devices:
            return 401
        expected = hmac_new(self.devices[device_id]["chiave"].encode("ascii"), body, sha256).hexdigest()
        if not signature.isascii() or not compare_digest(expected, signature):
            return 401

        sent = data.get("timestamp")
        battery = data.get("batteria")
        start = data.get("avvio")
        uptime = data.get("uptime_secondi")
        if (type(sent) is not int or type(battery) is not int or not 0 <= battery <= 100
                or start not in ("manuale", "boot", "ripristino")
                or type(uptime) is not int or uptime < 0):
            return 400

        now = time()
        if abs(now - sent) > CLOCK_TOLERANCE:
            return 422
        with self.lock:
            previous = self.readings.get(device_id)
            if previous and sent <= previous["timestamp"]:
                return 409
            self.readings[device_id] = {
                "batteria": battery, "rilevata": datetime.fromtimestamp(now, timezone.utc).isoformat(),
                "avvio": start, "uptime_secondi": uptime, "ricevuta_epoch": now, "timestamp": sent,
            }
        return 204


class QuestReceiver(BaseHTTPRequestHandler):
    def __init__(self, *args, telemetry, **kwargs):
        self.telemetry = telemetry
        super().__init__(*args, **kwargs)

    def do_POST(self):
        if self.path != "/quest/batteria":
            self.reply(404)
            return
        if self.headers.get_content_type() != "application/json":
            self.reply(415)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if not 0 < length <= MAX_BODY:
            self.reply(400)
            return
        try:
            self.connection.settimeout(4)
            body = self.rfile.read(length)
        except OSError:
            self.reply(400)
            return
        if len(body) != length:
            self.reply(400)
            return
        self.reply(self.telemetry.accept(body, self.headers.get("X-Quest-Signature", "")))

    def reply(self, code):
        self.send_response(code)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, format, *args):
        # I messaggi periodici dell'app non devono riempire il terminale.
        return
