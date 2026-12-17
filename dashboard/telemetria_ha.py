"""Lettura della batteria dei Quest dall'API REST di Home Assistant."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from http.client import HTTPException
import json
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

POLL_SECONDS = 15
MAX_READING_AGE = timedelta(minutes=25)
MAX_STATE_BYTES = 64 * 1024


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class HomeAssistantMonitor:
    def __init__(self, path, token):
        if not token or any(char.isspace() for char in token):
            raise ValueError("Inserisci un token Home Assistant valido.")
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        url = data.get("url") if isinstance(data, dict) else None
        devices = data.get("visori") if isinstance(data, dict) else None
        if not isinstance(url, str):
            raise ValueError("Indica l’indirizzo di Home Assistant in home-assistant.json.")
        url = url.strip()
        base = urlsplit(url)
        if (any(char.isspace() for char in url) or base.scheme not in {"http", "https"} or not base.hostname or base.username is not None
                or base.query or base.fragment):
            raise ValueError("Usa l’indirizzo HTTP o HTTPS di Home Assistant senza credenziali.")
        if base.port == 0:
            raise ValueError("Indica una porta valida per Home Assistant.")
        if not isinstance(devices, list) or not devices:
            raise ValueError("Aggiungi almeno un visore in home-assistant.json.")

        ids = set()
        sensors = set()
        for device in devices:
            if not isinstance(device, dict):
                raise ValueError("Ogni visore deve avere un ID, un modello e un sensore batteria.")
            device_id = device.get("id")
            model = device.get("modello")
            sensor = device.get("sensore")
            if (not isinstance(device_id, str) or not device_id.strip() or device_id in ids
                    or model not in ("Quest 2", "Quest 3") or not isinstance(sensor, str)
                    or not re.fullmatch(r"sensor\.[a-z0-9_]+", sensor) or sensor in sensors):
                raise ValueError("Controlla ID, modello e ID entità. ID e sensori devono essere univoci.")
            ids.add(device_id)
            sensors.add(sensor)

        self.url = base.geturl().rstrip("/")
        self.token = token
        self.devices = devices
        self.last_readings = {}
        self.snapshot = self.result([self.card(device, "ha_attesa") for device in self.devices])

    @staticmethod
    def result(devices):
        return {"fonte": "home_assistant", "demo": False, "stato": "ok", "visori": devices}

    def run(self, stop):
        with ThreadPoolExecutor(max_workers=8) as pool:
            while not stop.is_set():
                self.snapshot = self.result(list(pool.map(self.read_device, self.devices)))
                stop.wait(POLL_SECONDS)

    def card(self, device, state, reading=None):
        device_id = device["id"]
        reading = reading or self.last_readings.get(device_id, {})
        return {"id": device_id, "modello": device["modello"], "connessione": state,
                "recente": state == "ha_recente", **reading}

    def read_device(self, device):
        request = Request(f"{self.url}/api/states/{device['sensore']}", headers={
            "Authorization": f"Bearer {self.token}", "Accept": "application/json",
        })
        try:
            with build_opener(NoRedirect()).open(request, timeout=4) as response:
                body = response.read(MAX_STATE_BYTES + 1)
            if len(body) > MAX_STATE_BYTES:
                return self.card(device, "ha_sensore")
            data = json.loads(body)
        except HTTPError as error:
            code = error.code
            error.close()
            state = {401: "ha_token", 403: "ha_token", 404: "ha_sensore"}.get(code, "ha_server")
            return self.card(device, state)
        except (URLError, OSError, HTTPException):
            return self.card(device, "ha_server")
        except ValueError:
            return self.card(device, "ha_sensore")

        reading = parse_reading(data)
        if reading is None:
            return self.card(device, "ha_sensore")

        battery, reported = reading
        now = datetime.now(timezone.utc)
        record = {"batteria": battery, "rilevata": reported.isoformat(timespec="seconds")}
        self.last_readings[device["id"]] = record
        recent = -timedelta(minutes=1) <= now - reported <= MAX_READING_AGE
        return self.card(device, "ha_recente" if recent else "ha_vecchia", record)


def parse_reading(data):
    if not isinstance(data, dict):
        return None
    state = data.get("state")
    stamp = data.get("last_reported") or data.get("last_updated")
    if (not isinstance(state, str) or not re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]+)?", state)
            or not isinstance(stamp, str)):
        return None
    value = Decimal(state)
    if value > 100:
        return None
    try:
        # Python 3.10 non accetta il suffisso Z in fromisoformat.
        reported = datetime.fromisoformat(stamp[:-1] + "+00:00" if stamp.endswith("Z") else stamp)
    except ValueError:
        return None
    if reported.tzinfo is None:
        return None
    return round(value), reported
