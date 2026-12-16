"""Dashboard locale con rilevamento automatico dei Meta Quest tramite ADB."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import ip_address, ip_network
import json
from pathlib import Path
import re
import subprocess
from tempfile import NamedTemporaryFile
from threading import Event, Thread
from time import monotonic, sleep
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
PORT = 8000
WIFI_FILE = ROOT / "visori-wifi.json"
POLL_SECONDS = 5
DEMO_PHASE_SECONDS = 15
WIFI_RETRY_SECONDS = 30
ADB_WIFI_PORT = 5555
LOCAL_NETWORKS = tuple(ip_network(network) for network in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def adb(executable, *args):
    return subprocess.run(
        [executable, *args], capture_output=True, encoding="utf-8", errors="replace", timeout=4, check=True
    ).stdout


def read_battery(executable, serial):
    output = adb(executable, "-s", serial, "shell", "dumpsys", "battery")
    level = re.search(r"^\s*level:\s*(\d+)\s*$", output, re.MULTILINE)
    scale = re.search(r"^\s*scale:\s*(\d+)\s*$", output, re.MULTILINE)
    if level is None:
        return None
    capacity = int(scale[1]) if scale else 100
    value = int(level[1])
    if not 0 <= value <= capacity or capacity == 0:
        return None
    return round(100 * value / capacity)


def read_identity(executable, transport):
    try:
        output = adb(executable, "-s", transport, "shell", "getprop")
    except (OSError, subprocess.SubprocessError):
        return None

    props = dict(re.findall(r"^\[([^\]]+)\]: \[([^\]]*)\]\s*$", output, re.MULTILINE))
    model_name = props.get("ro.product.model", "").strip()
    match = re.fullmatch(r"(?:(?:Meta|Oculus) )?(Quest [23])", model_name, re.IGNORECASE)
    product = props.get("ro.product.device", "").lower()
    model = f"Quest {match[1][-1]}" if match else {"hollywood": "Quest 2", "eureka": "Quest 3"}.get(product)
    if not model:
        return None

    serial = props.get("ro.serialno") or props.get("ro.boot.serialno")
    return {"id": serial or transport, "modello": model, "seriale_hardware": bool(serial)}


def is_wifi_transport(transport):
    return ":" in transport or transport.endswith("._adb-tls-connect._tcp")


def is_local_endpoint(endpoint):
    host, separator, port = endpoint.rpartition(":")
    if not separator or not port.isascii() or not port.isdecimal():
        return False
    try:
        address = ip_address(host)
        return 0 < int(port) <= 65535 and any(address in network for network in LOCAL_NETWORKS)
    except ValueError:
        return False


def load_wifi(path):
    try:
        saved = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return {}
    if not isinstance(saved, dict) or any(
        not serial or not isinstance(endpoint, str) or not is_local_endpoint(endpoint)
        for serial, endpoint in saved.items()
    ) or len(set(saved.values())) != len(saved):
        raise ValueError("Il registro Wi-Fi contiene indirizzi non validi o duplicati.")
    return saved


def save_wifi(path, addresses):
    temp_path = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
            temp_path = Path(file.name)
            json.dump(addresses, file, indent=2, sort_keys=True)
            file.write("\n")
        temp_path.replace(path)
    finally:
        if temp_path:
            temp_path.unlink(missing_ok=True)


def prepare_wifi(executable, transport):
    try:
        routes = adb(executable, "-s", transport, "shell", "ip", "route")
        match = re.search(r"dev[ \t]+wlan\d+[^\r\n]*?\bsrc[ \t]+([\d.]+)", routes)
        if not match:
            return "wifi_senza_ip", None
        address = ip_address(match[1])
        if not any(address in network for network in LOCAL_NETWORKS):
            return "wifi_senza_ip", None
        adb(executable, "-s", transport, "tcpip", str(ADB_WIFI_PORT))
        sleep(1)
        endpoint = f"{address}:{ADB_WIFI_PORT}"
        reply = adb(executable, "connect", endpoint)
        if not reply.strip().startswith(("connected to ", "already connected to ")):
            return "wifi_errore", None
        return "wifi_verifica", endpoint
    except (OSError, ValueError, subprocess.SubprocessError):
        return "wifi_errore", None


class Monitor:
    def __init__(self, executable, demo, wifi_auto=False, wifi_file=WIFI_FILE):
        self.executable = executable
        self.demo = demo
        self.wifi_auto = wifi_auto and not demo
        self.wifi_attempts = {}
        self.reconnect_attempts = {}
        self.wifi_file = wifi_file
        self.saved_wifi = {}
        self.wifi_read_error = False
        self.wifi_write_error = False
        if self.wifi_auto:
            try:
                self.saved_wifi = load_wifi(wifi_file)
            except (OSError, ValueError):
                self.wifi_read_error = True
        self.started_at = monotonic()
        self.identities = {}
        self.snapshot = self.result("in_attesa")

    def result(self, state, devices=(), unauthorized=0):
        devices = list(devices)
        connected_ids = {device["id"] for device in devices}
        return {"demo": self.demo, "wifi_auto": self.wifi_auto, "stato": state,
                "da_autorizzare": unauthorized, "visori": devices,
                "wifi_da_ricollegare": len(self.saved_wifi.keys() - connected_ids),
                "errore_registro_wifi": self.wifi_read_error or self.wifi_write_error}

    def run(self, stop):
        with ThreadPoolExecutor(max_workers=8) as pool:
            while not stop.is_set():
                self.snapshot = self.sample_demo() if self.demo else self.sample(pool)
                stop.wait(POLL_SECONDS)

    def sample_demo(self):
        headsets = (
            {"id": "DEMO-01", "modello": "Quest 3", "batteria": 84},
            {"id": "DEMO-02", "modello": "Quest 2", "batteria": 72},
            {"id": "DEMO-03", "modello": "Quest 3", "batteria": 63},
        )
        phase = int((monotonic() - self.started_at) // DEMO_PHASE_SECONDS) % 3
        visible = ((0, 1), (1,), (0, 1, 2))[phase]
        devices = [{**headsets[index], "rilevata": timestamp()} for index in visible]
        return self.result("ok", devices)

    def sample(self, pool):
        try:
            output = adb(self.executable, "devices", "-l")
        except FileNotFoundError:
            self.identities.clear()
            return self.result("adb_assente")
        except (OSError, subprocess.SubprocessError):
            self.identities.clear()
            return self.result("adb_errore")

        entries = re.findall(r"^(\S+)[ \t]+(device|unauthorized|offline)(?=[ \t\r\n]|$)([^\r\n]*)", output, re.MULTILINE)
        transports = [(transport, find_transport_id(details)) for transport, state, details in entries
                      if state == "device"]
        self.identities = {key: self.identities[key] for key in transports if key in self.identities}
        missing = [key for key in transports if key not in self.identities]
        identities = pool.map(lambda key: read_identity(self.executable, key[0]), missing)
        self.identities.update((key, identity) for key, identity in zip(missing, identities) if identity)

        headsets = self.group_devices(transports)
        if self.wifi_auto:
            self.remember_wifi(headsets)
            states = {transport: state for transport, state, _ in entries}
            self.reconnect_wifi(pool, headsets, states)

        devices = list(pool.map(self.sample_device, headsets.values()))
        devices.sort(key=lambda device: device["id"])
        return self.result("ok", devices, sum(state == "unauthorized" for _, state, _ in entries))

    def group_devices(self, transports):
        headsets = {}
        owners = {endpoint: serial for serial, endpoint in self.saved_wifi.items()}
        for key in transports:
            identity = self.identities.get(key)
            if not identity:
                continue
            transport = key[0]
            serial = identity["id"]
            recorded_owner = owners.get(transport)
            usb_setup = self.wifi_attempts.get(serial)
            if recorded_owner and recorded_owner != serial and not (usb_setup and usb_setup[2] == transport):
                # Un altro dispositivo può avere ricevuto l'IP via DHCP.
                continue
            _, connections = headsets.setdefault(serial, (identity, []))
            connections.append(transport)
        return headsets

    def remember_wifi(self, headsets):
        if self.wifi_read_error:
            return

        updated = dict(self.saved_wifi)
        for serial, (identity, connections) in headsets.items():
            if not identity["seriale_hardware"]:
                continue
            candidates = [transport for transport in connections if is_local_endpoint(transport)]
            if not candidates or updated.get(serial) in candidates:
                continue
            endpoint = candidates[0]
            updated = {key: value for key, value in updated.items() if value != endpoint}
            updated[serial] = endpoint

        if updated == self.saved_wifi:
            return
        try:
            save_wifi(self.wifi_file, updated)
        except OSError:
            self.wifi_write_error = True
        else:
            self.wifi_write_error = False
            self.saved_wifi = updated

    def reconnect_wifi(self, pool, headsets, states):
        pending = []
        now = monotonic()
        for serial, endpoint in self.saved_wifi.items():
            state = states.get(endpoint)
            if serial in headsets or state not in (None, "offline"):
                continue
            previous = self.reconnect_attempts.get(endpoint)
            if previous is not None and now - previous < WIFI_RETRY_SECONDS:
                continue
            self.reconnect_attempts[endpoint] = now
            pending.append((endpoint, state))
        list(pool.map(self.reconnect_endpoint, pending))

    def reconnect_endpoint(self, target):
        endpoint, state = target
        try:
            if state == "offline":
                adb(self.executable, "disconnect", endpoint)
            adb(self.executable, "connect", endpoint)
        except (OSError, subprocess.SubprocessError):
            return  # Il monitor riprova al prossimo tentativo pianificato.

    def sample_device(self, device):
        identity, connections = device
        wifi = next((transport for transport in connections if is_wifi_transport(transport)), None)
        usb = next((transport for transport in connections if not is_wifi_transport(transport)), None)
        if wifi:
            connection = "wifi_pronto" if usb else "wifi"
        elif self.wifi_auto and usb:
            connection = self.try_wifi(identity["id"], usb)
        else:
            connection = "usb"

        result = {"id": identity["id"], "modello": identity["modello"], "connessione": connection,
                  "wifi_memorizzato": bool(wifi and self.saved_wifi.get(identity["id"]) in connections)}
        try:
            battery = read_battery(self.executable, wifi or usb)
        except (OSError, subprocess.SubprocessError):
            battery = None
        if battery is not None:
            result.update(batteria=battery, rilevata=timestamp())
        return result

    def try_wifi(self, serial, transport):
        previous = self.wifi_attempts.get(serial)
        now = monotonic()
        if previous and now - previous[0] < WIFI_RETRY_SECONDS:
            return previous[1]
        status, endpoint = prepare_wifi(self.executable, transport)
        self.wifi_attempts[serial] = (now, status, endpoint)
        return status


def find_transport_id(details):
    match = re.search(r"\btransport_id:(\d+)", details)
    return match[1] if match else ""


class DashboardHandler(BaseHTTPRequestHandler):
    def __init__(self, *args, html, monitor, **kwargs):
        self.html = html
        self.monitor = monitor
        super().__init__(*args, **kwargs)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path in ("/", "/dashboard-vr.html"):
            body = self.html
            content_type = "text/html; charset=utf-8"
        elif path == "/visori.json":
            body = json.dumps(self.monitor.snapshot).encode("utf-8")
            content_type = "application/json; charset=utf-8"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true", help="Simula le letture senza visori e senza ADB.")
    parser.add_argument("--wifi-auto", action="store_true", help="Configura e ricollega i Quest Wi-Fi memorizzati.")
    parser.add_argument("--adb", default="adb", help="Percorso al programma adb o adb.exe, se fuori dal PATH.")
    parser.add_argument("--port", type=int, default=PORT, help="Porta HTTP locale (predefinita: 8000).")
    args = parser.parse_args()
    try:
        html = (ROOT / "dashboard-vr.html").read_bytes()
        monitor = Monitor(args.adb, args.demo, args.wifi_auto)
        handler = partial(DashboardHandler, html=html, monitor=monitor)
        server = ThreadingHTTPServer(("127.0.0.1", args.port), handler)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Avvio non riuscito: {error}\n")

    stop = Event()
    with server:
        Thread(target=monitor.run, args=(stop,), daemon=True).start()
        print(f"Dashboard VR: http://127.0.0.1:{server.server_port}/dashboard-vr.html", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            stop.set()


if __name__ == "__main__":
    main()
