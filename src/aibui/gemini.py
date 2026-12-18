"""Gemini: Client, Dateien in die Files API laden, Batch-Anfragen bauen und starten, Stand holen, abbrechen."""
import io
import json
import logging
import time
from functools import partial
from typing import Any

from google import genai
from google.genai import types

from .config import (
    DATA_DIR,
    FILE_POLL_SECONDS,
    FILE_PROCESSING_SECONDS,
    FILES_DB,
    GEMINI_CODE_TOOL,
    GEMINI_TIMEOUT_MS,
)
from .filemap import FileMap, content_key
from .files import file_info, file_mime
from .logs import error_text, size_text
from .records import Entry, keyed_prompts
from .rows import parse_line, parse_results

log = logging.getLogger(__name__)

# Endzustände eines Batches (job.state.name der Batch API): Ab ihnen fragt die App den Eintrag nicht mehr ab. Sie stehen
# im Feld done von Gemini in providers.PROVIDERS (Issue #86), zusammen mit BACKGROUND_DONE aus background.py.
BATCH_DONE = frozenset({"JOB_STATE_SUCCEEDED", "JOB_STATE_FAILED", "JOB_STATE_CANCELLED", "JOB_STATE_EXPIRED"})
# Welche Datei der Files API zu welchem Inhalt gehört (data/pdf_files.json, Issue #58)
GEMINI_FILE_MAP = FileMap(FILES_DB, "Gemini")


def gemini_client(api_key):
    """Gemini-Client. Er bekommt ein Zeitlimit je HTTP-Anfrage (Issue #52): Das SDK hat von sich aus keines und wartet
    bei einem Server, der nicht antwortet, ewig. OpenAI und Anthropic haben eines in ihren SDKs."""
    return genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=GEMINI_TIMEOUT_MS))


def _reuse_file(client, name, key):
    """Liefert eine bereits hochgeladene, aktive Datei zu key aus GEMINI_FILE_MAP, sonst None."""
    remembered = GEMINI_FILE_MAP.get(key)
    if not remembered:
        return None
    try:
        f = client.files.get(name=remembered)
        if not f.state or f.state.name == "ACTIVE":
            log.info("Gemini: „%s“ liegt schon bei Google (%s), wird wiederverwendet", name, remembered)
            return f
        log.info("Gemini: Die gemerkte Datei %s zu „%s“ hat den Status %s, sie wird neu hochgeladen",
                 remembered, name, f.state.name)
    except Exception as e:
        log.info("Gemini: Die gemerkte Datei %s zu „%s“ ist nicht abrufbar (%s), sie wird neu hochgeladen",
                 remembered, name, error_text(e))
    return None


def _wait_until_active(client, name, f, since):
    """Wartet nach dem Hochladen, bis die Datei nicht mehr PROCESSING ist, höchstens FILE_PROCESSING_SECONDS
    (Issue #52). Bei Fristablauf oder einem anderen Endstatus als ACTIVE wird RuntimeError ausgelöst."""
    report = since + 30  # alle 30 s eine Zeile im Protokoll: Man sieht, dass die App noch wartet und worauf
    while f.state and f.state.name == "PROCESSING":
        now = time.monotonic()
        if now - since >= FILE_PROCESSING_SECONDS:
            log.error("Gemini: „%s“ (%s) steht nach %.0f s noch im Status PROCESSING, die App gibt auf", name, f.name,
                      now - since)
            raise RuntimeError(
                f"Gemini hat „{name}“ nach {FILE_PROCESSING_SECONDS} Sekunden noch nicht fertig verarbeitet (Status "
                "PROCESSING). Das liegt meist an einer Störung bei Google. Später noch einmal starten. Die Wartezeit "
                "steht in FILE_PROCESSING_SECONDS (src/aibui/config.py).")
        if now >= report:
            log.info("Gemini: „%s“ wird seit %.0f s verarbeitet (Status PROCESSING)", name, now - since)
            report += 30
        time.sleep(FILE_POLL_SECONDS)
        f = client.files.get(name=f.name)
    if f.state and f.state.name != "ACTIVE":
        log.error("Gemini: „%s“ (%s) hat den Status %s", name, f.name, f.state.name)
        raise RuntimeError(f"Gemini konnte „{name}“ nicht verarbeiten (Status {f.state.name}).")
    return f


def upload_file(client, name, data):
    """Datei in die Files API laden, mit dem MIME-Typ, den ihre Endung vorgibt (ValueError bei unbekanntem Typ, siehe
    file_info()). Gleicher Inhalt: gleiche Datei, solange die Files API sie hält. Danach wartet sie, bis Google die
    Datei verarbeitet hat, aber höchstens FILE_PROCESSING_SECONDS (dann RuntimeError, Issue #52): Ohne Frist hing der
    Start endlos, wenn eine Datei bei Google im Status PROCESSING stehen blieb."""
    _kind, mime = file_info(name)
    key = content_key(data)
    reused = _reuse_file(client, name, key)
    if reused is not None:
        return reused
    log.info("Gemini: lade „%s“ hoch (%s, %s)", name, mime, size_text(len(data)))
    started = time.monotonic()
    f = client.files.upload(
        file=io.BytesIO(data),
        config=types.UploadFileConfig(mime_type=mime, display_name=name[:100]),
    )
    since = time.monotonic()
    log.info("Gemini: „%s“ ist oben nach %.1f s (%s, Status %s)", name, since - started, f.name,
             f.state.name if f.state else "ohne Angabe")
    f = _wait_until_active(client, name, f, since)
    log.info("Gemini: „%s“ ist fertig (%s, %.1f s seit dem Hochladen)", name, f.name, time.monotonic() - since)
    GEMINI_FILE_MAP.put(key, f.name)
    return f


def batch_part(f):
    """Teil einer Batch-Anfrage für eine Datei der Files API, mit dem MIME-Typ, den die API für sie führt."""
    return {"file_data": {"mime_type": file_mime(f), "file_uri": f.uri}}


def start_batch(client, model, files, prompts, system, think, max_out, label, code=False):
    """Anfragen bauen (je Prompt eine), zur Kontrolle als JSONL ablegen und den Batch anlegen. Mit code bekommt jede
    Anfrage das Werkzeug Code-Ausführung (Issue #124): Gemini kann dann Diagramme als Bild liefern."""
    gen: dict[str, Any] = {"max_output_tokens": int(max_out)}
    if think != "Standard":
        gen["thinking_config"] = {"thinking_level": think}
    lines, keyed = [], keyed_prompts(prompts)
    for key, p in keyed.items():
        # Die Dateien stehen in jeder Anfrage ganz vorn, immer in derselben Reihenfolge
        # -> identischer Prefix fürs Caching
        parts = [batch_part(f) for f in files] + [{"text": p}]
        req = {"contents": [{"role": "user", "parts": parts}], "generation_config": gen}
        if system:
            req["system_instruction"] = {"parts": [{"text": system}]}
        if code:
            req["tools"] = [dict(GEMINI_CODE_TOOL)]
        lines.append(json.dumps({"key": key, "request": req}, ensure_ascii=False))
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    path = DATA_DIR / f"requests_{int(time.time())}.jsonl"
    path.write_text("\n".join(lines), "utf-8")
    log.info("Gemini: lade %d Anfrage(n) als %s hoch (%s)", len(lines), path.name, size_text(path.stat().st_size))
    jf = client.files.upload(file=str(path), config=types.UploadFileConfig(display_name=label, mime_type="jsonl"))
    job = client.batches.create(model=model, src=jf.name, config={"display_name": label})
    log.info("Gemini: Batch angelegt: %s (Modell %s, Anfragen in %s)", job.name, model, jf.name)
    return job, keyed


def fetch_gemini_batch(client, j: Entry):
    """Stand eines Gemini-Batches als (Status, Zeilen, Fehlertext, Modell), wie bei OpenAI und Claude. Erst wenn er
    erfolgreich endet, werden die Ergebnisse aus der Ausgabedatei geladen. Dabei sichert parse_line() die Bilder der
    Code-Ausführung (Issue #124) unter dem Namen des Eintrags in data/artifacts/."""
    job = client.batches.get(name=j["name"])
    state, rows = job.state.name, None
    if state == "JOB_STATE_SUCCEEDED" and job.dest and job.dest.file_name:
        rows = parse_results(client.files.download(file=job.dest.file_name), j["prompts"],
                             partial(parse_line, entry_name=j["name"]))
    return state, rows, (str(job.error) if job.error else None), job.model


def cancel_gemini_batch(client, j: Entry):
    """Einen Gemini-Batch abbrechen."""
    client.batches.cancel(name=j["name"])
