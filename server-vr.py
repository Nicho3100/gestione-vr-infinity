"""Dashboard locale per i Meta Quest con lettura dall'app Quest, da ADB o Home Assistant."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import partial
from getpass import GetPassWarning, getpass
from hashlib import pbkdf2_hmac
from hmac import compare_digest
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import ip_address, ip_network
import json
import os
from pathlib import Path
import re
from secrets import token_bytes, token_urlsafe
import subprocess
from tempfile import NamedTemporaryFile
from threading import Event, Lock, Thread
from time import monotonic, sleep
from urllib.parse import parse_qs, urlsplit
import warnings

from telemetria_ha import HomeAssistantMonitor
from telemetria_quest import PORT as QUEST_PORT
from telemetria_quest import QuestReceiver, QuestTelemetry, load_quest_registry, local_address, valid_id
from turni_gruppo import GameCloser, GroupTurns, TurnError

ROOT = Path(__file__).resolve().parent
PORT = 8000
SESSION_SECONDS = 8 * 60 * 60
MAX_LOGIN_BYTES = 192 * 1024
ACCESS_FILE = ROOT / "accesso-dashboard.json"
QUEST_FILE = ROOT / "visori-app-quest.json"
PASSWORD_ROUNDS = 600_000
PASSWORD_SALT_BYTES = 16
PASSWORD_HASH_BYTES = 32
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


def write_json(path, data):
    temp_path = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
            temp_path = Path(file.name)
            json.dump(data, file, indent=2, sort_keys=True)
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
            write_json(self.wifi_file, updated)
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


@dataclass(frozen=True)
class PasswordRecord:
    salt: bytes
    digest: bytes

    def matches(self, password):
        return compare_digest(derive_password(password, self.salt), self.digest)


def derive_password(password, salt):
    return pbkdf2_hmac("sha256", password, salt, PASSWORD_ROUNDS, dklen=PASSWORD_HASH_BYTES)


def load_password(path):
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except ValueError as error:
        raise ValueError(f"{path.name} non contiene un archivio di accesso valido.") from error

    try:
        if record["algoritmo"] != "pbkdf2-sha256" or record["iterazioni"] != PASSWORD_ROUNDS:
            raise ValueError
        salt = bytes.fromhex(record["sale"])
        digest = bytes.fromhex(record["hash"])
        if len(salt) != PASSWORD_SALT_BYTES or len(digest) != PASSWORD_HASH_BYTES:
            raise ValueError
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError(f"{path.name} non contiene un archivio di accesso valido.") from error
    return PasswordRecord(salt, digest)


def create_password(path):
    while True:
        password = getpass("Scegli una password per la dashboard: ")
        if not password.strip():
            print("Inserisci una password non vuota.")
            continue
        if password == getpass("Conferma la password: "):
            break
        print("Le password non coincidono. Riprova.")

    salt = token_bytes(PASSWORD_SALT_BYTES)
    digest = derive_password(password.encode("utf-8"), salt)
    write_json(path, {
        "algoritmo": "pbkdf2-sha256",
        "iterazioni": PASSWORD_ROUNDS,
        "sale": salt.hex(),
        "hash": digest.hex()
    })
    print(f"Accesso salvato in {path.name}.", flush=True)
    return PasswordRecord(salt, digest)


class Sessions:
    def __init__(self):
        self.expiries = {}
        self.lock = Lock()

    def create(self):
        token = token_urlsafe(32)
        now = monotonic()
        with self.lock:
            self.expiries = {key: expiry for key, expiry in self.expiries.items() if expiry > now}
            self.expiries[token] = now + SESSION_SECONDS
        return token

    def valid(self, token):
        if not token:
            return False
        with self.lock:
            return self.expiries.get(token, 0) > monotonic()

    def remove(self, token):
        with self.lock:
            self.expiries.pop(token, None)


class DashboardHandler(BaseHTTPRequestHandler):
    def __init__(self, *args, html, css, login_html, monitor, password_record, sessions, group_turns, **kwargs):
        self.html = html
        self.css = css
        self.login_html = login_html
        self.monitor = monitor
        self.password_record = password_record
        self.sessions = sessions
        self.group_turns = group_turns
        super().__init__(*args, **kwargs)

    @property
    def cookie_name(self):
        return f"arena_vr_session_{self.server.server_port}"

    def session_token(self):
        try:
            cookies = SimpleCookie(self.headers.get("Cookie", ""))
        except CookieError:
            return None
        entry = cookies.get(self.cookie_name)
        return entry.value if entry else None

    def local_host(self):
        host = self.headers.get("Host", "")
        port = self.server.server_port
        permitted = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if port == 80:
            permitted.update({"127.0.0.1", "localhost"})
        return host if host in permitted else None

    def do_GET(self):
        self.serve_resource(send_body=True)

    def do_HEAD(self):
        self.serve_resource(send_body=False)

    def do_POST(self):
        host = self.local_host()
        if not host or self.headers.get("Origin") != f"http://{host}":
            self.respond(403, b"Richiesta di accesso non valida.")
            return

        path = urlsplit(self.path).path
        if path == "/accedi":
            self.sign_in()
        elif path == "/esci":
            self.sessions.remove(self.session_token())
            self.redirect("/accedi", cookie=self.session_cookie("", clear=True))
        elif path == "/turno-gruppo":
            self.manage_group_turn()
        else:
            self.respond(404)

    def manage_group_turn(self):
        if not self.sessions.valid(self.session_token()):
            self.group_response(401, {"errore": "Accedi alla dashboard."})
            return
        if self.headers.get_content_type() != "application/json":
            self.group_response(415, {"errore": "Richiesta non valida."})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 16384:
                raise ValueError
            self.connection.settimeout(4)
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError
            action = data.get("azione")
            if action == "avvia":
                turn = self.group_turns.start(data.get("minuti"), data.get("visori"), data.get("gioco", ""))
            elif action == "rimuovi" and isinstance(data.get("visore"), str):
                turn = self.group_turns.remove(data["visore"])
            else:
                raise ValueError
        except TurnError as error:
            self.group_response(409, {"errore": str(error)})
        except (OSError, ValueError, RecursionError):
            self.group_response(400, {"errore": "Richiesta non valida."})
        else:
            self.group_response(200, {"turno_gruppo": turn})

    def group_response(self, status, data):
        self.respond(status, json.dumps(data).encode("utf-8"), content_type="application/json; charset=utf-8")

    def sign_in(self):
        if self.headers.get_content_type() != "application/x-www-form-urlencoded":
            self.respond(415)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if not 0 < length <= MAX_LOGIN_BYTES:
            self.respond(400)
            return
        try:
            self.connection.settimeout(10)
            fields = parse_qs(self.rfile.read(length).decode("ascii"),
                              errors="strict", max_num_fields=4)
        except (OSError, ValueError):
            self.respond(400)
            return

        passwords = fields.get("password", [])
        if len(passwords) != 1 or not self.password_record.matches(passwords[0].encode("utf-8")):
            error = b'<p class="login-error" role="alert">Password errata. Riprova.</p>'
            html = self.login_html.replace(b"<!-- login-error -->", error)
            self.respond(403, html, content_type="text/html; charset=utf-8")
            return

        self.sessions.remove(self.session_token())
        self.redirect("/dashboard-vr.html", cookie=self.session_cookie(self.sessions.create()))

    def session_cookie(self, token, clear=False):
        attributes = f"{self.cookie_name}={token}; Path=/; HttpOnly; SameSite=Strict"
        return f"{attributes}; Max-Age=0" if clear else attributes

    def serve_resource(self, send_body):
        if not self.local_host():
            self.respond(403, send_body=send_body)
            return
        path = urlsplit(self.path).path
        authenticated = self.sessions.valid(self.session_token())
        if path == "/dashboard.css":
            self.respond(200, self.css, content_type="text/css; charset=utf-8", send_body=send_body)
        elif path == "/accedi":
            if authenticated:
                self.redirect("/dashboard-vr.html")
            else:
                self.respond(200, self.login_html, content_type="text/html; charset=utf-8",
                             send_body=send_body)
        elif path in ("/", "/dashboard-vr.html"):
            if authenticated:
                self.respond(200, self.html, content_type="text/html; charset=utf-8", send_body=send_body)
            else:
                self.redirect("/accedi")
        elif path == "/visori.json":
            if authenticated:
                body = json.dumps({
                    **self.monitor.snapshot, "turno_gruppo": self.group_turns.snapshot(),
                    "giochi_turno": list(self.group_turns.closer.games),
                }).encode("utf-8")
                self.respond(200, body, content_type="application/json; charset=utf-8", send_body=send_body)
            else:
                self.respond(401, b'{"errore":"accesso_richiesto"}',
                             content_type="application/json; charset=utf-8", send_body=send_body)
        else:
            self.respond(404, send_body=send_body)

    def redirect(self, location, cookie=None):
        headers = {"Location": location}
        if cookie:
            headers["Set-Cookie"] = cookie
        self.respond(303, headers=headers)

    def respond(self, status, body=b"", *, content_type="text/plain; charset=utf-8",
                headers=None, send_body=True):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "frame-ancestors 'none'; form-action 'self'; base-uri 'none'")
        self.send_header("X-Content-Type-Options", "nosniff")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        if body and send_body:
            self.wfile.write(body)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true", help="Simula le letture senza visori e senza ADB.")
    parser.add_argument("--wifi-auto", action="store_true", help="Configura e ricollega i Quest Wi-Fi memorizzati.")
    parser.add_argument("--home-assistant", action="store_true", help="Legge i sensori in home-assistant.json.")
    parser.add_argument("--cambia-password", action="store_true", help="Cambia la password salvata e chiude il programma.")
    parser.add_argument("--quest-bind", help="IPv4 del PC per ricevere la batteria dall’app Quest sulla porta 8765.")
    parser.add_argument("--registra-quest", metavar="ID", help="Crea o mostra una chiave per un Quest.")
    parser.add_argument("--modello", choices=("Quest 2", "Quest 3"), help="Modello per --registra-quest.")
    parser.add_argument("--giochi-turno", type=Path, help="File JSON dei giochi e dei Quest autorizzati per la chiusura ADB.")
    parser.add_argument("--adb", default="adb", help="Percorso al programma adb o adb.exe, se fuori dal PATH.")
    parser.add_argument("--port", type=int, default=PORT, help="Porta HTTP locale (predefinita: 8000).")
    args = parser.parse_args()
    if args.demo and args.giochi_turno:
        parser.error("La modalità demo usa solo il timer.")
    if args.quest_bind and (args.demo or args.wifi_auto or args.home_assistant):
        parser.error("Usa --quest-bind da solo come fonte delle letture.")
    if args.home_assistant and (args.demo or args.wifi_auto):
        parser.error("--home-assistant è una modalità di lettura alternativa a --demo e --wifi-auto.")
    if args.modello and not args.registra_quest:
        parser.error("--modello si usa con --registra-quest.")
    try:
        if args.registra_quest:
            if not valid_id(args.registra_quest):
                parser.error("Usa un ID di massimo 60 caratteri fra lettere, numeri, punti, trattini e trattini bassi.")
            devices = load_quest_registry(QUEST_FILE)
            if args.registra_quest not in devices:
                if not args.modello:
                    parser.error("Indica --modello per registrare un visore nuovo.")
                devices[args.registra_quest] = {"modello": args.modello, "chiave": token_urlsafe(32)}
                write_json(QUEST_FILE, devices)
            print(f"ID Quest: {args.registra_quest}")
            print(f"Chiave da copiare nell’app: {devices[args.registra_quest]['chiave']}")
            return

        quest_ip = local_address(args.quest_bind) if args.quest_bind else None
        if quest_ip:
            devices = load_quest_registry(QUEST_FILE)
            if not devices:
                parser.error("Registra prima un visore usando --registra-quest.")
        password_record = load_password(ACCESS_FILE)
        with warnings.catch_warnings():
            warnings.simplefilter("error", GetPassWarning)
            if args.cambia_password:
                if password_record is not None:
                    current = getpass("Password attuale: ").encode("utf-8")
                    if not password_record.matches(current):
                        parser.exit(1, "Password attuale errata. L’archivio non è stato modificato.\n")
                create_password(ACCESS_FILE)
                return
            if password_record is None:
                password_record = create_password(ACCESS_FILE)
            if args.home_assistant:
                token = os.environ.get("HOME_ASSISTANT_TOKEN") or getpass("Token Home Assistant: ")
                monitor = HomeAssistantMonitor(ROOT / "home-assistant.json", token.strip())
            elif quest_ip:
                monitor = QuestTelemetry(devices)
            else:
                monitor = Monitor(args.adb, args.demo, args.wifi_auto)

        html = (ROOT / "dashboard-vr.html").read_bytes()
        login_html = (ROOT / "accedi.html").read_bytes()
        css = (ROOT / "dashboard.css").read_bytes()
        group_turns = GroupTurns(GameCloser(args.giochi_turno, args.adb, adb, read_identity))
        handler = partial(DashboardHandler, html=html, css=css, login_html=login_html,
                          monitor=monitor, password_record=password_record, sessions=Sessions(),
                          group_turns=group_turns)
    except GetPassWarning:
        parser.exit(1, "Apri un terminale interattivo per inserire la password.\n")
    except (KeyboardInterrupt, EOFError):
        parser.exit(1, "\nAvvio annullato.\n")
    except (OSError, ValueError) as error:
        parser.exit(1, f"Avvio non riuscito: {error}\n")

    stop = Event()
    try:
        with ExitStack() as stack:
            stack.callback(group_turns.stop)
            server = stack.enter_context(ThreadingHTTPServer(("127.0.0.1", args.port), handler))
            if quest_ip:
                receiver = stack.enter_context(ThreadingHTTPServer(
                    (quest_ip, QUEST_PORT), partial(QuestReceiver, telemetry=monitor)))
                Thread(target=receiver.serve_forever, daemon=True).start()
                stack.callback(receiver.shutdown)
                print(f"Indirizzo da inserire nell’app Quest: http://{quest_ip}:{receiver.server_port}", flush=True)
            else:
                Thread(target=monitor.run, args=(stop,), daemon=True).start()
            print(f"Dashboard VR: http://127.0.0.1:{server.server_port}/dashboard-vr.html", flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                stop.set()
    except OSError as error:
        parser.exit(1, f"Avvio non riuscito: {error}\n")


if __name__ == "__main__":
    main()
