"""Verlauf der Läufe (data/batch_jobs.json). Batches und Hintergrund-Läufe laufen bis zu 24 h beim Anbieter: daher
lokal gespeichert. Geschrieben wird nur über mutate_jobs(). Dazu die Bausteine für JSON-Dateien in data/, die auch
filemap.py nutzt: atomar schreiben (write_json, Issue #58) und lesen, wobei eine beschädigte Datei gesichert wird
(read_json und set_aside, Issue #58 und #111)."""
import json
import logging
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import streamlit as st

from .config import HISTORY
from .logs import error_text
from .records import Entry

log = logging.getLogger(__name__)
SHAPES = {list: "JSON-Array", dict: "JSON-Objekt"}  # wie die Warnung die erwartete Form der Datei nennt


@st.cache_resource(show_spinner=False)
def runtime():
    """Prozessweit geteilt: Sperre für den Verlauf (mehrere Sitzungen laufen in eigenen Threads)."""
    return SimpleNamespace(lock=threading.Lock())


def write_json(path: Path, data: Any, **dumps_kwargs) -> None:
    """JSON atomar schreiben: erst in eine temporäre Datei neben dem Ziel, dann os.replace() an die Stelle der alten.
    Bricht das Schreiben ab (Platte voll, Absturz), bleibt die alte Datei, wie sie war: Es gibt nie eine halbe Datei.
    Fehlt der Ordner, wird er angelegt. dumps_kwargs gehen an json.dumps(). Zwei Schreiber derselben Datei sperrt der
    Aufrufer gegeneinander (mutate_jobs() und FileMap), sie teilen sich die temporäre Datei."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    try:
        tmp.write_text(json.dumps(data, **dumps_kwargs), "utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)  # nach einem Abbruch bleibt sonst die halbe temporäre Datei liegen


def set_aside(path: Path) -> Path:
    """Eine beschädigte Datei sichern, statt die App an ihr scheitern zu lassen: Sie heißt danach
    <Name>.defekt-<Zeit>.json im selben Ordner (batch_jobs.defekt-1765800000.json). Gibt den neuen Pfad zurück."""
    backup = path.with_name(f"{path.stem}.defekt-{int(time.time())}{path.suffix}")
    path.rename(backup)
    return backup


def read_json[T: (list, dict)](path: Path, expected: type[T], on_set_aside: Callable[[str, Path], None]) -> T:
    """Eine JSON-Datei lesen, die ein Array (list) oder ein Objekt (dict) enthält. Fehlt die Datei, ist das Ergebnis
    leer (expected()). Ist sie beschädigt (abgeschnitten, kein UTF-8, gültiges JSON von anderer Form), wird sie mit
    set_aside() gesichert, on_set_aside(Grund, gesicherte Datei) schreibt die Warnung ins Protokoll, und das Ergebnis
    ist leer: Die App macht weiter, statt an der Datei zu scheitern (Issue #58 und #111)."""
    try:
        data = json.loads(path.read_text("utf-8"))
    except FileNotFoundError:
        return expected()
    except ValueError as e:  # JSONDecodeError und UnicodeDecodeError
        reason = error_text(e)
    else:
        if isinstance(data, expected):
            return data
        reason = f"kein {SHAPES[expected]}, sondern {type(data).__name__}"
    on_set_aside(reason, set_aside(path))
    return expected()


def _warn_history_is_corrupt(reason: str, backup: Path) -> None:
    log.warning("Der Verlauf %s ist beschädigt (%s). Er wurde als %s gesichert, die Einträge stehen nur noch dort. "
                "Die App macht mit einem leeren Verlauf weiter.", HISTORY.name, reason, backup.name)


def load_jobs() -> list[Entry]:
    """Der Verlauf. Fehlt die Datei oder ist sie beschädigt, ist er leer (read_json() sichert sie und warnt)."""
    return read_json(HISTORY, list, _warn_history_is_corrupt)


def mutate_jobs(lock, change: Callable[[list[Entry]], None]) -> None:
    """Verlauf unter Sperre lesen, mit change(jobs) ändern und atomar zurückschreiben (auch aus Threads nutzbar)."""
    with lock:
        jobs = load_jobs()
        change(jobs)
        write_json(HISTORY, jobs, ensure_ascii=False, indent=1)
