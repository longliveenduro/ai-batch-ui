"""Prüft die Code-Ausführung von OpenAI (Code Interpreter) an der echten API, mit den Funktionen der App (Issue #159).

Aufruf im Projektordner, Dauer rund 25 Minuten, Kosten: höchstens fünf Container zu je 0,03 USD plus Token:

    python scripts/check_openai_code_interpreter.py [--modell gpt-6-luna] [--ohne-warten]

Den Key nimmt das Skript aus OPENAI_API_KEY, sonst fragt es danach (die Eingabe bleibt unsichtbar). Gespeichert wird er
nicht. Alles landet in einem eigenen Ordner unter data/pruefung-159/ (steht in .gitignore) und nicht im Verlauf der App:
bericht.md, roh.json, die erzeugten Dateien und ein Verlauf, den sich die App danach ansehen lässt. --ohne-warten lässt
die Prüfung nach Ablauf des Containers weg.
"""
import argparse
import getpass
import json
import os
import re
import sys
import threading
import time
from datetime import datetime
from importlib import metadata
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))  # aibui wird erst in den Funktionen importiert: Es liest AI_BATCH_UI_HOME

MODEL = "gpt-6-luna"       # das günstigste Modell der Liste
EFFORT, MAX_OUT = "low", 16_000
PAUSE = 10                 # Sekunden zwischen zwei Abfragen, wie das Polling der App
WAIT_LIMIT = 15 * 60       # länger wartet das Skript auf keine Antwort
EXPIRY_WAIT = 21 * 60      # der Container verfällt 20 Minuten nach der letzten Nutzung
PROMPTS = {
    "dateien": "Erzeuge eine PDF- und eine Excel-Datei mit einer kleinen Tabelle: Apfel 0,50 €, Birne 0,70 €.",
    "diagramm": "Zeichne mit Matplotlib ein Balkendiagramm: Apfel 5, Birne 3, Kiwi 7.",
    "still": "Speichere die Zahlen 1 bis 10 als CSV-Datei. Antworte nur mit „Fertig“, ohne Link und ohne Dateinamen.",
}
UPLOAD = ("werte.csv", b"name,wert\nalpha,4111\nbeta,2203\ngamma,1009\n")
UPLOAD_SUM = "7323"
UPLOAD_PROMPT = ("Öffne die angehängte CSV-Datei mit Python unter /mnt/data, nenne ihren Pfad und die Summe der Spalte "
                 "wert. Erzeuge keine neue Datei.")
EXPIRY_PROMPT = "Erzeuge mit Python die Datei notiz.txt mit dem Text Hallo und gib mir den Download-Link."
OK, DEVIATION, OPEN, MANUAL = "✅ ok", "❌ Abweichung", "⚠️ offen", "👀 von Hand"
SANDBOX = re.compile(r"sandbox:/[^\s)\]\"'>]+")


# ---------- Läufe ----------
def start(client, model, label, prompts, uploads=()):
    """Den Lauf wie der Knopf „Im Hintergrund starten“ anlegen (run_start) und den Eintrag zurückgeben."""
    from aibui.starts import StartRequest, run_start

    request = StartRequest(provider="OpenAI", background=True, model=model, prompts=prompts, think=EFFORT,
                           max_out=MAX_OUT, uploads=uploads, code=True, label=label)
    return run_start(client, SimpleNamespace(lock=threading.Lock()), request, print).entry


def wait_until_done(client, response_id):
    """Auf das Ende einer Antwort warten, ohne ihren Container anzufassen (das verlängerte seine Frist)."""
    from aibui.config import BG_RUNNING

    deadline = time.monotonic() + WAIT_LIMIT
    while client.responses.retrieve(response_id).status in BG_RUNNING:
        if time.monotonic() > deadline:
            raise TimeoutError(f"{response_id} ist nach {WAIT_LIMIT // 60} Minuten nicht fertig")
        time.sleep(PAUSE)


def fetch(client, entry):
    """Abfragen wie der Tab „Jobs und Ergebnisse“ (Dateien sofort sichern) und den Stand im Verlauf speichern."""
    from aibui.history import mutate_jobs
    from aibui.openai_background import fetch_openai_background

    deadline = time.monotonic() + WAIT_LIMIT
    state, rows, error, api_model = fetch_openai_background(client, entry)
    while state == "in_progress" and time.monotonic() < deadline:
        time.sleep(PAUSE)
        state, rows, error, api_model = fetch_openai_background(client, entry, rows)

    def save(jobs):
        for j in jobs:
            if j["name"] == entry["name"]:
                j.update(state=state, rows=rows, error=error, api_model=api_model)

    mutate_jobs(threading.Lock(), save)
    return {r["key"]: r for r in rows}


def ask(call, *args, **kwargs):
    """(Ergebnis, None) oder (None, Fehlertext): Ein gescheiterter Abruf ist hier ein Befund, kein Abbruch."""
    try:
        return call(*args, **kwargs), None
    except Exception as e:
        status = getattr(e, "status_code", None)
        return None, f"{type(e).__name__}{f' (HTTP {status})' if status else ''}: {e}"


def container_facts(client, container_ids):
    """Dateien und Eckdaten der Container einer Antwort: (Dateien, Container, Fehler)."""
    from aibui.rows import as_dict

    files, containers, errors = [], [], []
    for cid in container_ids:
        listed, error = ask(lambda c=cid: list(client.containers.files.list(c)))
        files += [as_dict(f) for f in listed or []]
        info, gone = ask(client.containers.retrieve, cid)
        containers.append(as_dict(info) if info else {"id": cid, "error": gone})
        errors += [error] if error else []
    return files, containers, errors


def raw_response(client, response_id):
    """Die Antwort als dict, wenn möglich mit den Ausgaben der Werkzeug-Aufrufe."""
    from aibui.rows import as_dict

    full, _ = ask(client.responses.retrieve, response_id, include=["code_interpreter_call.outputs"])
    return as_dict(full or client.responses.retrieve(response_id))


def collect(client, entry, names):
    """Je Antwort: die Zeile der App, die rohe Antwort, ihre Annotationen und was in ihrem Container liegt."""
    from aibui.openai_batch import openai_citations, openai_containers

    rows = fetch(client, entry)
    runs = {}
    for name, (key, response_id) in zip(names, entry["interactions"].items(), strict=True):
        raw = raw_response(client, response_id)
        calls = [item for item in raw.get("output") or [] if item.get("type") == "code_interpreter_call"]
        files, containers, errors = container_facts(client, openai_containers(raw))
        row = rows.get(key, {})
        runs[name] = {"response_id": response_id, "row": row, "raw": raw, "calls": calls,
                      "cited": openai_citations(raw), "listed": files, "containers": containers, "errors": errors,
                      "sandbox": SANDBOX.findall(row.get("text", ""))}
    return runs


# ---------- Prüfpunkte: je (Ergebnis, Einzelheiten) ----------
def saved_files(run):
    return [f for f in run["row"].get("files", []) if "path" in f]


def uncited(run):
    """Dateien, die im Container entstanden sind, die die Antwort aber nicht nennt."""
    return [f for f in run["listed"] if f.get("source") == "assistant" and f.get("id") not in run["cited"]]


def missed(run):
    """Vom Modell angelegte Dateien im Container, die die App nicht gesichert hat (Issue #162)."""
    saved = {f["id"] for f in saved_files(run)}
    return [f for f in run["listed"] if f.get("source") == "assistant" and f.get("id") not in saved]


def facts(run):
    """Die Eckdaten einer Antwort als Zeilen für den Bericht."""
    saved = [f"{f['name']} ({f['size']} B)" for f in saved_files(run)]
    problems = [f"Nicht gesichert: {f.get('name') or f['id']}: {f['error']}"
                for f in run["row"].get("files", []) if "error" in f]
    problems += [f"Dateiliste des Containers: {error}" for error in run["errors"]]
    if run["row"].get("error"):
        problems.append(f"Fehler der Antwort: {run['row']['error']}")
    return [f"Von der Antwort genannt: {[name for _, name in run['cited'].values()]}",
            f"Von der App gesichert: {saved}",
            f"Im Container: {[(f.get('path'), f.get('source')) for f in run['listed']]}", *problems]


def has_valid_content(f):
    """Ob eine gesicherte PDF- oder Excel-Datei mit der passenden Kennung beginnt, andere Endungen gelten als gut."""
    from aibui.artifacts import artifact_file

    head = {".pdf": b"%PDF", ".xlsx": b"PK"}.get(Path(f["name"]).suffix.lower())
    return head is None or artifact_file(f).read_bytes().startswith(head)


def check_documents(run):
    saved = saved_files(run)
    valid = all(map(has_valid_content, saved))
    if valid and {".pdf", ".xlsx"} <= {Path(f["name"]).suffix.lower() for f in saved}:
        return OK, facts(run)
    broken = not valid or missed(run) or not set(run["cited"]) <= {f["id"] for f in saved}
    return DEVIATION if broken else OPEN, facts(run)


def is_readable_image(f):
    from PIL import Image

    from aibui.artifacts import artifact_file, is_image

    return is_image(f) and ask(lambda: Image.open(artifact_file(f)).verify())[1] is None


def check_chart(run):
    outputs = [o.get("type") for call in run["calls"] for o in call.get("outputs") or []]
    details = facts(run) + [f"Ausgaben der Werkzeug-Aufrufe: {outputs}"]
    if any(is_readable_image(f) for f in saved_files(run)):
        return OK, details + ["Die App zeigt die Datei als Vorschau (is_image, Pillow liest sie)."]
    return DEVIATION if missed(run) or "image" in outputs else OPEN, details


def check_uncited(runs):
    """Dateien ohne Annotation: Die App muss sie über die Dateiliste sichern (Issue #162)."""
    found = [f"{name}: nicht gesichert: {f.get('path')}" for name, run in runs.items() for f in missed(run)]
    if found:
        return DEVIATION, found
    errors = [error for run in runs.values() for error in run["errors"]]
    if errors:
        return OPEN, errors
    saved = [f"{name}: ohne Annotation, gesichert: {f.get('path')}" for name, run in runs.items() for f in uncited(run)]
    return OK, saved or ["Jede Datei im Container, die das Modell angelegt hat, ist genannt."]


def check_sandbox(runs):
    found = [f"{name}: {link}" for name, run in runs.items() for link in run["sandbox"]]
    if not found:
        return OK, ["Kein Antworttext enthält einen sandbox:-Link."]
    return DEVIATION, found + ["Die App gibt sie unverändert als Link aus, ein Klick führt ins Leere."]


def after_expiry(client, run):
    """Was die API beim erneuten Holen meldet und was die App unter der Antwort anzeigt."""
    from aibui.views import _missing_file_text

    lines = []
    for file_id, (cid, _) in run["cited"].items():
        error = ask(client.containers.files.content.retrieve, file_id, container_id=cid)[1]
        lines.append(f"API beim Abruf: {error or 'liefert die Datei noch'}")
    return lines + [f"Anzeige in der App: {_missing_file_text(f)}" for f in run["row"].get("files", [])
                    if "error" in f]


def check_expiry(client, run):
    """Nach Ablauf des Containers: Bleibt die Antwort, was meldet die API, was steht in der App?"""
    if not run:
        return OPEN, ["Noch nicht geprüft: Die Wartezeit läuft noch, oder der Aufruf hatte --ohne-warten."]
    details = facts(run) + after_expiry(client, run)
    if not run["row"].get("files"):
        return OPEN, details + ["Die Antwort nennt keine Datei."]
    if run["row"].get("error") or saved_files(run):  # die Antwort ist weg, oder der Container lebte noch
        return DEVIATION, details
    return MANUAL, details + ["Die Antwort bleibt stehen. Bitte selbst beurteilen: Ist die Anzeige verständlich?"]


def was_read(run):
    """Ob der Code die hochgeladene Datei gelesen hat: Er nennt /mnt/data, und die Summe stimmt."""
    logs = [o.get("logs", "") for call in run["calls"] for o in call.get("outputs") or []]
    numbers = re.sub(r"[.,'\s]", "", " ".join([run["row"].get("text", ""), *logs]))
    return UPLOAD_SUM in numbers and any("/mnt/data" in (call.get("code") or "") for call in run["calls"])


def is_upload(path):
    """Ob der Pfad die hochgeladene Datei meint (OpenAI stellt im Container oft die Datei-ID davor)."""
    name = path.rsplit("/", 1)[-1]
    return name == UPLOAD[0] or name.endswith(f"-{UPLOAD[0]}")


def offered_uploads(run):
    """Die hochgeladene Datei, falls die Antwort oder die Dateiliste sie wie eine erzeugte führt."""
    uploaded = {f.get("id") for f in run["listed"] if f.get("source") == "user"}
    offered = [name for file_id, (_, name) in run["cited"].items() if file_id in uploaded or is_upload(name)]
    return offered + [f["path"] for f in uncited(run) if is_upload(f.get("path", ""))]


def check_upload(run):
    offered, read = offered_uploads(run), was_read(run)
    details = facts(run) + [f"Code hat die Datei gelesen: {'ja' if read else 'nicht belegt'}"]
    if offered:
        return DEVIATION, details + [f"Als erzeugt geführt: {offered}"]
    return OK if read else OPEN, details


def check_costs(runs):
    containers = {c["id"]: c for run in runs.values() for c in run["containers"]}
    sizes = sorted({c["memory_limit"] for c in containers.values() if c.get("memory_limit")})
    return MANUAL, [
        f"{len(containers)} Container angelegt, Speicher: {', '.join(sizes) or '?'}.",
        "Preisliste: 1 GB 0,03 USD je 20-Minuten-Sitzung, laut Fußnote auch minutengenau (mindestens 5 Minuten).",
        f"Zu erwarten sind höchstens {len(containers) * 0.03:.2f} USD. Nachsehen auf platform.openai.com unter Spend, "
        "Reiter „Line items“, ohne API-Key-Filter (die Usage-API führt Sitzungen nur je Projekt). Die Anzeige kann "
        "nachlaufen. Mit dem Hilfetext am Kästchen „Dateien erzeugen lassen“ vergleichen.",
    ]


def evaluate(client, runs):
    """Alle Prüfpunkte aus Issue #159 als (Titel, Ergebnis, Einzelheiten), dazu die Schlüssel für die Tickets."""
    results = [
        ("PDF und Excel: genannt, gesichert, gültig", *check_documents(runs["dateien"])),
        ("Matplotlib-Diagramm: Datei mit Annotation und Vorschau", *check_chart(runs["diagramm"])),
        ("Dateien ohne Annotation", *check_uncited({n: r for n, r in runs.items() if n != "spaet"})),
        ("sandbox:-Links im Antworttext", *check_sandbox(runs)),
        ("Abruf nach Ablauf des Containers", *check_expiry(client, runs.get("spaet"))),
        ("Hochgeladene Datei lesbar und nicht als erzeugt genannt", *check_upload(runs["upload"])),
        ("Container-Kosten", *check_costs(runs)),
    ]
    found = {"ohne_annotation": results[2][1], "sandbox_links": results[3][1]}
    return results, [key for key, status in found.items() if status == DEVIATION]


# ---------- Bericht ----------
def report_text(results, findings, runs, model):
    api_models = sorted({run["row"].get("model", "?") for run in runs.values()})
    lines = ["# Prüfung Code Interpreter (Issue #159)", "",
             f"{datetime.now():%d.%m.%Y %H:%M}, Modell {model} (API: {', '.join(api_models)}), "
             f"openai {metadata.version('openai')}, Denktiefe {EFFORT}.", "",
             "| Nr. | Prüfpunkt | Ergebnis |", "|---|---|---|"]
    lines += [f"| {n} | {title} | {status} |" for n, (title, status, _) in enumerate(results, 1)]
    lines += ["", f"Schlüssel für die Tickets: {' '.join(findings) or 'keine'}", ""]
    for n, (title, status, details) in enumerate(results, 1):
        lines += [f"## {n}. {title}: {status}", "", *(f"- {detail}" for detail in details), ""]
    lines += ["## Antworttexte", ""]
    for name, run in runs.items():
        lines += [f"### {name} ({run['response_id']})", "", "````text", run["row"].get("text", ""), "````", ""]
    return "\n".join(lines)


def write_report(client, folder, runs, model):
    """bericht.md und roh.json schreiben, ohne alles, was wie ein Schlüssel aussieht."""
    from aibui.logs import mask_secrets

    results, findings = evaluate(client, runs)
    raw = {name: {k: run[k] for k in ("raw", "row", "listed", "containers")} for name, run in runs.items()}
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "roh.json").write_text(mask_secrets(json.dumps(raw, ensure_ascii=False, indent=1)), "utf-8")
    (folder / "bericht.md").write_text(mask_secrets(report_text(results, findings, runs, model)), "utf-8")
    return results, findings


def run_checks(client, folder, model=MODEL, wait=True):
    """Alle Läufe starten, abfragen und auswerten. Gibt (Ergebnisse, Schlüssel für die Tickets) zurück."""
    from aibui.logs import setup_logging

    setup_logging()
    late, ended = None, 0.0
    if wait:  # zuerst starten: Die Wartezeit bis zum Verfall läuft dann neben den anderen Prüfungen
        late = start(client, model, "159 Verfall", [EXPIRY_PROMPT])
        wait_until_done(client, late["interactions"]["prompt-1"])
        ended = time.monotonic()
    main_entry = start(client, model, "159 Dateien", list(PROMPTS.values()))
    upload = start(client, model, "159 Upload", [UPLOAD_PROMPT], [UPLOAD])
    runs = collect(client, main_entry, list(PROMPTS)) | collect(client, upload, ["upload"])
    result = write_report(client, folder, runs, model)  # Zwischenstand, falls beim Warten etwas passiert
    if late:
        rest = max(0.0, ended + EXPIRY_WAIT - time.monotonic())
        print(f"Zwischenstand in {folder / 'bericht.md'}. Warte noch {rest / 60:.0f} Minuten auf den Verfall …")
        time.sleep(rest)
        result = write_report(client, folder, runs | collect(client, late, ["spaet"]), model)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--modell", default=MODEL, help=f"Voreinstellung {MODEL}")
    parser.add_argument("--ohne-warten", action="store_true", help="ohne die Prüfung nach 21 Minuten")
    args = parser.parse_args()
    key = os.environ.get("OPENAI_API_KEY") or getpass.getpass("OpenAI API-Key (unsichtbar): ").strip()
    if not key:
        sys.exit("Ohne API-Key geht nichts.")
    folder = ROOT / "data" / "pruefung-159" / f"{datetime.now():%Y%m%d-%H%M%S}"
    os.environ["AI_BATCH_UI_HOME"] = str(folder)

    from aibui.network import prefer_ipv4
    from aibui.openai_batch import openai_client

    prefer_ipv4()
    results, findings = run_checks(openai_client(key), folder, args.modell, wait=not args.ohne_warten)
    print()
    for n, (title, status, _) in enumerate(results, 1):
        print(f"{n}. {status:<14} {title}")
    print(f"\nSchlüssel für die Tickets: {' '.join(findings) or 'keine'}\nBericht: {folder / 'bericht.md'}\n"
          f"In der App ansehen: AI_BATCH_UI_HOME={folder} streamlit run src/ai_batch_ui.py")


if __name__ == "__main__":
    main()
