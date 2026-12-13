"""Verlauf der Läufe (data/batch_jobs.json). Batches und Hintergrund-Läufe laufen bis zu 24 h bei Google: daher
lokal gespeichert. Geschrieben wird nur über mutate_jobs()."""
import json
import os
import threading
import time
from collections.abc import Callable
from types import SimpleNamespace

import streamlit as st

from .config import DATA_DIR, HISTORY
from .records import Entry


@st.cache_resource(show_spinner=False)
def runtime():
    """Prozessweit geteilt: Sperre für den Verlauf (mehrere Sitzungen laufen in eigenen Threads)."""
    return SimpleNamespace(lock=threading.Lock())


def load_jobs() -> list[Entry]:
    if not HISTORY.exists():
        return []
    try:
        return json.loads(HISTORY.read_text("utf-8"))
    except json.JSONDecodeError:  # beschädigte Datei sichern, statt die App abstürzen zu lassen
        HISTORY.rename(HISTORY.with_name(f"batch_jobs.defekt-{int(time.time())}.json"))
        return []


def mutate_jobs(lock, change: Callable[[list[Entry]], None]) -> None:
    """Verlauf unter Sperre lesen, mit change(jobs) ändern und atomar zurückschreiben (auch aus Threads nutzbar)."""
    with lock:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        jobs = load_jobs()
        change(jobs)
        tmp = HISTORY.with_suffix(".tmp")
        tmp.write_text(json.dumps(jobs, ensure_ascii=False, indent=1), "utf-8")
        os.replace(tmp, HISTORY)
