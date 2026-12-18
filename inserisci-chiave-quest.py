"""Inserisce la chiave di un visore nel campo selezionato dell'app Infinity Space Bari."""

import argparse
import json
from pathlib import Path
import re
import subprocess


def main():
    directory = Path(__file__).resolve().parent
    local_adb = directory / "platform-tools" / "adb.exe"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("id", help="ID del visore, per esempio VR-01.")
    parser.add_argument("--adb", default=str(local_adb) if local_adb.is_file() else "adb",
                        help="Percorso di adb.exe se non è disponibile nella cartella o nel PATH.")
    args = parser.parse_args()
    registry = directory / "visori-app-quest.json"

    try:
        devices = json.loads(registry.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        parser.exit(1, "Metti questo script nella cartella dashboard, accanto a visori-app-quest.json.\n")
    except (OSError, ValueError):
        parser.exit(1, "Impossibile leggere il registro visori-app-quest.json.\n")

    device = devices.get(args.id) if isinstance(devices, dict) else None
    key = device.get("chiave") if isinstance(device, dict) else None
    if not isinstance(key, str) or re.fullmatch(r"[a-zA-Z0-9_-]{43}", key) is None:
        parser.exit(1, "Chiave non trovata. Controlla l’ID visore nel registro.\n")

    try:
        result = subprocess.run(
            [args.adb, "-d", "shell", "-T", "sh"],
            input=f"input text '{key}'\nexit $?\n".encode("ascii"),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=15,
        )
    except FileNotFoundError:
        parser.exit(1, "ADB non trovato. Usa --adb con il percorso di adb.exe.\n")
    except (OSError, subprocess.TimeoutExpired):
        parser.exit(1, "ADB non ha risposto. Verifica il cavo e riprova.\n")

    if result.returncode:
        parser.exit(1, "Invio non riuscito. Collega un solo Quest via USB e autorizza il debug.\n")
    print("Chiave inviata. Verifica il campo sul Quest e premi «Salva e avvia l’invio».")


if __name__ == "__main__":
    main()
