"""Zuordnung hochgeladener Dateien (Issue #58): Je Anbieter merkt eine JSON-Datei in data/ {Hash des Inhalts: ID der
Datei beim Anbieter}, damit gleicher Inhalt nicht noch einmal hochgeladen wird, solange der Anbieter die Datei hält.

Die Anbieter-Module (gemini, openai_batch, claude_batch) halten nur ihren eigenen Teil (lebt die Datei noch? hochladen)
und fragen hier mit get() und put(). Lesen und Schreiben der Datei läuft nur hier, über read_json() und write_json()
aus history.py: Eine beschädigte Datei wird gesichert und FileMap beginnt leer, geschrieben wird atomar. Eine
verlorene Zuordnung kostet höchstens einen neuen Upload.
"""
import hashlib
import logging
import threading
from pathlib import Path
from typing import Any

from .history import read_json, write_json

log = logging.getLogger(__name__)


def content_key(data: bytes) -> str:
    """Schlüssel einer Datei in der Zuordnung: der SHA-256 ihres Inhalts als Hexzahl. Der Name der Datei zählt nicht."""
    return hashlib.sha256(data).hexdigest()


class FileMap:
    """Eine Zuordnungsdatei {content_key: Datei-ID}. Das Format ist das der früheren Dateien (pdf_files.json,
    openai_files.json, claude_files.json), alte Dateien bleiben lesbar. Eine Sperre je Datei hält die Sitzungen (eigene
    Threads) auseinander: Jedes Anbieter-Modul hält genau eine FileMap, damit ihre Sperre für alle gilt."""

    def __init__(self, path: Path, provider: str) -> None:
        self.path = path
        self.provider = provider  # steht vor den Zeilen im Protokoll („Gemini: …“)
        self._lock = threading.Lock()

    def get(self, key: str) -> str | None:
        """Die gemerkte Datei-ID zu diesem Schlüssel, sonst None. Ein Eintrag, der keine ID ist, zählt als nicht
        gemerkt (die Datei wird neu hochgeladen und der Eintrag dabei überschrieben)."""
        with self._lock:
            value = self._load().get(key)
        return value if isinstance(value, str) and value else None

    def put(self, key: str, file_id: str) -> None:
        """Die Datei-ID unter dem Schlüssel merken. Die Datei wird dafür neu gelesen und atomar geschrieben, die übrigen
        Einträge bleiben, wie sie sind. Scheitert das Schreiben, bleibt die alte Datei unverändert und der Fehler geht
        an den Aufrufer."""
        with self._lock:
            entries = self._load()
            entries[key] = file_id
            write_json(self.path, entries)

    def _load(self) -> dict[str, Any]:
        """Alle Einträge. Fehlt die Datei, ist die Zuordnung leer. Ist sie beschädigt (abgeschnitten, kein UTF-8, kein
        JSON-Objekt), sichert read_json() sie und die Zuordnung ist leer: Der Upload läuft trotzdem."""
        return read_json(self.path, dict, self._warn_is_corrupt)

    def _warn_is_corrupt(self, reason: str, backup: Path) -> None:
        """Die Warnung ins Protokoll schreiben: Datei, Grund und gesicherte Datei."""
        log.warning("%s: Die Zuordnungsdatei %s ist beschädigt (%s). Sie wurde als %s gesichert, die App macht mit "
                    "einer leeren Zuordnung weiter und lädt die Dateien neu hoch.",
                    self.provider, self.path.name, reason, backup.name)
