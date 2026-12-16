"""Verlauf der Läufe (data/batch_jobs.json). Batches und Hintergrund-Läufe laufen bis zu 24 h bei Google: daher
lokal gespeichert. Geschrieben wird nur über mutate_jobs(). Dazu die zwei Bausteine für JSON-Dateien in data/, die
auch filemap.py nutzt (Issue #58): atomar schreiben (write_json) und eine beschädigte Datei sichern (set_aside)."""
import json
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import streamlit as st

from .config import HISTORY
from .records import Entry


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


def load_jobs() -> list[Entry]:
    if not HISTORY.exists():
        return []
    try:
        return json.loads(HISTORY.read_text("utf-8"))
    except json.JSONDecodeError:  # beschädigte Datei sichern, statt die App abstürzen zu lassen
        set_aside(HISTORY)
        return []


def mutate_jobs(lock, change: Callable[[list[Entry]], None]) -> None:
    """Verlauf unter Sperre lesen, mit change(jobs) ändern und atomar zurückschreiben (auch aus Threads nutzbar)."""
    with lock:
        jobs = load_jobs()
        change(jobs)
        write_json(HISTORY, jobs, ensure_ascii=False, indent=1)
