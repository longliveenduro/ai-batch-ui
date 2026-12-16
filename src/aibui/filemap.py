"""Zuordnung hochgeladener Dateien (Issue #58): Je Anbieter merkt eine JSON-Datei in data/ {Hash des Inhalts: ID der
Datei beim Anbieter}, damit gleicher Inhalt nicht noch einmal hochgeladen wird, solange der Anbieter die Datei hält.

Die Anbieter-Module (gemini, openai_batch, claude_batch) halten nur ihren eigenen Teil (lebt die Datei noch? hochladen)
und fragen hier mit get() und put(). Lesen und Schreiben der Datei steht nur hier: Eine beschädigte Datei sichert
FileMap und beginnt leer, geschrieben wird atomar. Eine verlorene Zuordnung kostet höchstens einen neuen Upload.
"""
import hashlib
import json
import logging
import threading
from pathlib import Path
from typing import Any

from .history import set_aside, write_json
from .logs import error_text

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
        JSON-Objekt), wird sie gesichert und die Zuordnung ist leer: Der Upload läuft trotzdem."""
        try:
            data = json.loads(self.path.read_text("utf-8"))
        except FileNotFoundError:
            return {}
        except ValueError as e:  # JSONDecodeError und UnicodeDecodeError
            return self._start_over(error_text(e))
        if not isinstance(data, dict):
            return self._start_over(f"kein JSON-Objekt, sondern {type(data).__name__}")
        return data

    def _start_over(self, reason: str) -> dict[str, Any]:
        """Die beschädigte Datei sichern, die Warnung ins Protokoll schreiben und eine leere Zuordnung liefern."""
        backup = set_aside(self.path)
        log.warning("%s: Die Zuordnungsdatei %s ist beschädigt (%s). Sie wurde als %s gesichert, die App macht mit "
                    "einer leeren Zuordnung weiter und lädt die Dateien neu hoch.",
                    self.provider, self.path.name, reason, backup.name)
        return {}
