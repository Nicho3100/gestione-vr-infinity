"""Timer di gruppo sul server e chiusura dei giochi configurati via ADB."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
import re
from secrets import token_urlsafe
import subprocess
from threading import Lock, Timer
from time import time

PACKAGE = re.compile(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+")


class TurnError(ValueError):
    """Una richiesta di turno che l'operatore può correggere."""


class GameCloser:
    def __init__(self, path, executable, adb, read_identity):
        self.executable = executable
        self.adb = adb
        self.read_identity = read_identity
        self.games = {}
        self.headsets = {}
        if path is None:
            return

        data = json.loads(path.read_text(encoding="utf-8-sig"))
        games = data.get("giochi") if isinstance(data, dict) else None
        headsets = data.get("visori") if isinstance(data, dict) else None
        if not isinstance(games, dict) or not games or not isinstance(headsets, dict) or not headsets:
            raise ValueError("Il file dei giochi deve contenere almeno un gioco e un visore.")
        if any(not name.strip() or len(name) > 80 or not isinstance(package, str)
               or not PACKAGE.fullmatch(package) or package == "it.infinityspacebari.quest"
               for name, package in games.items()):
            raise ValueError("Controlla i nomi e i pacchetti Android nel file dei giochi.")
        if any(not key.strip() or not isinstance(serial, str) or not serial.strip()
               for key, serial in headsets.items()) or len(set(headsets.values())) != len(headsets):
            raise ValueError("Associa ogni scheda del turno a un seriale hardware diverso.")
        self.games = games
        self.headsets = headsets

    def close(self, game, members):
        result = {key: "non_configurato" for key in members}
        targets = {self.headsets[key]: key for key in members if key in self.headsets}
        if not targets:
            return result
        try:
            output = self.adb(self.executable, "devices", "-l")
        except (OSError, subprocess.SubprocessError):
            return {key: "adb_non_disponibile" if key in self.headsets else result[key] for key in members}

        transports = re.findall(r"^(\S+)[ \t]+device(?=[ \t\r\n]|$)", output, re.MULTILINE)
        with ThreadPoolExecutor(max_workers=8) as pool:
            identities = pool.map(lambda value: self.read_identity(self.executable, value), transports)
            for identity, transport in zip(identities, transports):
                if identity and identity["seriale_hardware"] and identity["id"] in targets:
                    # In caso di USB e Wi-Fi, basta il primo collegamento autorizzato.
                    key = targets.pop(identity["id"])
                    result[key] = transport
            for key, status in pool.map(
                lambda item: self.close_one(item[0], item[1], self.games[game]), result.items()
            ):
                result[key] = status

        for key in targets.values():
            result[key] = "non_raggiungibile"
        return result

    def close_one(self, member, transport, package):
        if transport == "non_configurato":
            return member, transport
        try:
            output = self.adb(self.executable, "-s", transport, "shell", "am", "force-stop", package)
        except (OSError, subprocess.SubprocessError):
            return member, "errore_chiusura"
        denied = re.search(r"Exception|Permission Denial|\bError\b", output, re.IGNORECASE)
        return member, "errore_chiusura" if denied else "chiusura_inviata"


class GroupTurns:
    def __init__(self, closer):
        self.closer = closer
        self.lock = Lock()
        self.current = None
        self.timer = None

    def snapshot(self):
        with self.lock:
            return deepcopy(self.current)

    def start(self, minutes, members, game):
        if type(minutes) is not int or not 1 <= minutes <= 180:
            raise TurnError("Scegli una durata tra 1 e 180 minuti.")
        if (not isinstance(members, list) or not 1 <= len(members) <= 64
                or any(not isinstance(member, str) or not member.strip() or len(member) > 120
                       for member in members)):
            raise TurnError("Avvia un turno su almeno un visore.")
        if not isinstance(game, str) or (game and game not in self.closer.games):
            raise TurnError("Scegli uno dei giochi configurati.")
        with self.lock:
            if self.current and self.current["stato"] in ("attivo", "chiusura"):
                raise TurnError("C’è già un timer di gruppo in corso.")
            duration = minutes * 60
            reference = token_urlsafe(12)
            self.current = {
                "id": reference, "stato": "attivo", "fine_ms": int((time() + duration) * 1000),
                "gioco": game, "visori": dict.fromkeys(members, "in_turno"),
            }
            self.timer = Timer(duration, self.expire, args=(reference,))
            self.timer.daemon = True
            self.timer.start()
            return deepcopy(self.current)

    def remove(self, member):
        with self.lock:
            if not self.current or member not in self.current["visori"]:
                return deepcopy(self.current)
            if self.current["stato"] == "chiusura":
                raise TurnError("La chiusura è in corso. Riprova tra un momento.")
            self.current["visori"].pop(member)
            if not self.current["visori"]:
                self.timer.cancel()
                self.current = None
            return deepcopy(self.current)

    def expire(self, reference):
        with self.lock:
            if not self.current or self.current["id"] != reference or self.current["stato"] != "attivo":
                return
            self.current["stato"] = "chiusura"
            members = list(self.current["visori"])
            game = self.current["gioco"]

        results = self.closer.close(game, members) if game else dict.fromkeys(members, "tempo_scaduto")
        with self.lock:
            self.current["stato"] = "scaduto"
            self.current["visori"] = results

    def stop(self):
        with self.lock:
            if self.timer:
                self.timer.cancel()
