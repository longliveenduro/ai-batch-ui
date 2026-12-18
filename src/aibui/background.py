"""Hintergrund-Modus (nur Gemini): Jeder Prompt läuft als Interaktion mit background=true auf Googles Servern
(Interactions API). Nur so geht Long Decode über 65.536 Ausgabe-Token: Die Server setzen die Antwort in Schritten zu je
64K Token fort (bis 1.048.576 Token minus Eingabe) und fügen sie zu einer Antwort zusammen. Die App muss dafür nicht
laufen. Sie fragt wie bei einem Batch nur den Stand ab. Die Batch API kennt kein Long Decode, die Interactions API
keinen Batch-Rabatt: Es gilt der Standardpreis. Kein Streamlit-Aufruf in diesem Modul."""
import logging
import time
import uuid
from datetime import datetime

from .config import BG_RUNNING, GEMINI_INTERACTION_CODE_TOOL
from .files import file_mime, mime_kind
from .logs import error_text
from .records import Entry, Row, keyed_prompts
from .rows import as_dict, parse_interaction

log = logging.getLogger(__name__)

# Endzustände, die fetch_background() meldet (in_progress ist keiner). Ein Hintergrund-Eintrag trägt sie als state, sie
# gehören darum zu den Endzuständen (Feld done) des Anbieters, der den Modus kennt (providers.PROVIDERS, Issue #86).
BACKGROUND_DONE = frozenset({"completed", "failed", "cancelled"})
RETRY_CODES = (429,)  # nur Ratenbegrenzung. Nach einem 5xx könnte die Interaktion schon angelegt sein: Ein zweiter
                      # Aufruf würde sie doppelt berechnen (das SDK wiederholt 5xx selbst, kurz und höchstens zweimal)


def http_code(e):
    """HTTP-Code eines Fehlers: Das Interactions-SDK meldet ihn als status_code, ältere Fehlerklassen als code."""
    return getattr(e, "status_code", None) or getattr(e, "code", None)


def input_part(f):
    """Eingabeteil für eine Datei der Files API: Der Inhaltstyp (document, image, audio oder video) folgt aus ihrem
    MIME-Typ, die Datei selbst steht als uri darin."""
    mime = file_mime(f)
    return {"type": mime_kind(mime), "uri": f.uri, "mime_type": mime}


def interaction_request(model, files, prompt, system, think, max_out, code=False):
    """Anfrage für client.interactions.create(). Die Dateien stehen ganz vorn, immer in derselben Reihenfolge (gleicher
    Prefix fürs Caching), dann der Prompt. background=True verlangt store=True (das ist auch der Standard). Mit code
    bekommt die Interaktion das Werkzeug Code-Ausführung (Issue #124)."""
    config = {"max_output_tokens": int(max_out)}
    if think != "Standard":
        config["thinking_level"] = think
    request = {
        "model": model,
        "input": [input_part(f) for f in files] + [{"type": "text", "text": prompt}],
        "generation_config": config,
        "background": True,
        "store": True,
    }
    if system:
        request["system_instruction"] = system
    if code:
        request["tools"] = [dict(GEMINI_INTERACTION_CODE_TOOL)]
    return request


def create_interaction(client, request):
    """Eine Hintergrund-Interaktion anlegen (kehrt sofort mit der ID zurück). Bei Ratenbegrenzung (429) bis zu zweimal
    mit 10 und 20 Sekunden Pause wiederholen, andere Fehler gehen sofort nach oben."""
    for attempt in range(2):
        try:
            return client.interactions.create(**request)
        except Exception as e:
            if http_code(e) not in RETRY_CODES:
                raise
            log.warning("Gemini: Ratenbegrenzung (%s), neuer Versuch in %d s", http_code(e), 10 * (attempt + 1))
            time.sleep(10 * (attempt + 1))
    return client.interactions.create(**request)  # der dritte Versuch: Fehler gehen nach oben


def cancel_interactions(client, ids):
    """Interaktionen abbrechen. Fehler (z. B. bei schon beendeten) werden gesammelt zurückgegeben, nicht ausgelöst."""
    errors = []
    for interaction_id in ids:
        try:
            client.interactions.cancel(id=interaction_id)
        except Exception as e:
            log.warning("Gemini: Abbruch von %s gescheitert: %s", interaction_id, error_text(e))
            errors.append(e)
    return errors


def start_background(client, model, files, prompts, system, think, max_out,
                     code=False) -> tuple[str, dict[str, str], dict[str, str]]:
    """Jeden Prompt als Hintergrund-Interaktion starten (alle gleichzeitig). Gibt wie die Starts der Batches zurück, was
    der Eintrag braucht: (Name des Eintrags, Prompts je Schlüssel, Interaktions-ID je Schlüssel). Den Eintrag baut und
    speichert run_start() in starts.py. Scheitert einer, werden die schon gestarteten wieder abgebrochen, damit nichts
    unbeobachtet Kosten verursacht."""
    keyed, started = keyed_prompts(prompts), {}
    try:
        for key, prompt in keyed.items():
            request = interaction_request(model, files, prompt, system, think, max_out, code)
            created = create_interaction(client, request)
            started[key] = created.id
            log.info("Gemini: Hintergrund-Lauf %d von %d gestartet: %s", len(started), len(keyed), created.id)
    except Exception as e:
        log.error("Gemini: Prompt %d von %d ließ sich nicht starten, die %d gestarteten Läufe werden abgebrochen: %s",
                  len(started) + 1, len(keyed), len(started), error_text(e))
        cancel_interactions(client, started.values())
        if not started:
            raise
        raise RuntimeError(f"Prompt {len(started) + 1} von {len(keyed)} ließ sich nicht starten ({e}). "
                           f"Die {len(started)} schon gestarteten Läufe wurden abgebrochen.") from e
    return f"bg-{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:4]}", keyed, started


def fetch_interaction(client, interaction_id):
    """Eine Interaktion als dict abfragen. Gibt es sie bei Google nicht mehr (404), steht stattdessen eine
    fehlgeschlagene da, damit der Eintrag nicht an einer verschwundenen Interaktion hängen bleibt. Andere Fehler gehen
    nach oben."""
    try:
        return as_dict(client.interactions.get(id=interaction_id))
    except Exception as e:
        if http_code(e) != 404:
            raise
        log.warning("Gemini: Die Interaktion %s gibt es bei Google nicht mehr (404)", interaction_id)
        return {"status": "failed", "errors": [{"message": "Die Interaktion gibt es bei Google nicht mehr "
                                                           "(gelöscht oder abgelaufen)."}]}


def background_state(running, rows):
    """Zustand und Fehler eines Hintergrund-Eintrags als (state, error): in_progress, solange eine Interaktion läuft,
    sonst cancelled (alle abgebrochen), failed (alle fehlgeschlagen, mit dem Fehler der ersten) oder completed."""
    if running:
        return "in_progress", None
    finishes = {r["finish"] for r in rows}
    if finishes == {"CANCELLED"}:
        return "cancelled", None
    if finishes == {"FAILED"}:
        return "failed", rows[0]["error"]
    return "completed", None


def api_model_of(rows):
    """Das Modell, das die Interaktionen gemeldet haben (das der ersten Zeile, die eines nennt), sonst None."""
    return next((r["model"] for r in rows if r["model"] != "unbekannt"), None)


def settled_rows(known: list[Row] | None) -> dict[str, Row]:
    """Die beendeten Zeilen einer früheren Abfrage nach Schlüssel: Sie werden nicht erneut geladen. Ausnahme ist eine
    Zeile mit einem Bild, das sich nicht sichern ließ (Issue #124): Sie fehlt hier, der nächste Abruf holt sie neu."""
    return {r["key"]: r for r in known or [] if not any("error" in f for f in r.get("files") or [])}


def fetch_background(client, j: Entry, known: list[Row] | None = None):
    """Stand eines Hintergrund-Eintrags als (state, rows, error, api_model), wie bei den Batches. Je Prompt wird die
    Interaktion abgefragt. Zeilen aus known (frühere Abfrage) sind beendet und werden nicht erneut geladen. Zeilen
    erscheinen, sobald ihre Interaktion beendet ist. state ist in_progress, solange eine läuft, danach completed
    (einzelne Fehler stehen in den Zeilen), cancelled (alle abgebrochen) oder failed (alle fehlgeschlagen)."""
    # Hintergrund-Einträge haben interactions immer (new_entry() schreibt es), darum der Zugriff ohne .get()
    interactions = j["interactions"]  # pyright: ignore[reportTypedDictNotRequiredAccess]
    rows, running = settled_rows(known), False
    for key, interaction_id in interactions.items():
        if key in rows:
            continue
        d = fetch_interaction(client, interaction_id)
        if d.get("status") in BG_RUNNING:
            running = True
        else:
            rows[key] = parse_interaction(d, key, j["prompts"], j["name"])
    ordered = [rows[k] for k in interactions if k in rows]
    state, error = background_state(running, ordered)
    return state, ordered, error, api_model_of(ordered)


def cancel_background(client, j: Entry):
    """Alle Läufe eines Eintrags abbrechen. Beendete lassen sich nicht abbrechen: Ihre Fehler zählen nur, wenn gar
    kein Abbruch gelang."""
    ids = list(j["interactions"].values())  # pyright: ignore[reportTypedDictNotRequiredAccess]  # siehe fetch_background
    errors = cancel_interactions(client, ids)
    if errors and len(errors) == len(ids):
        raise errors[0]
