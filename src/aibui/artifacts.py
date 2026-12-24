"""Erzeugte Dateien (Issue #43): Was ein Modell als Datei liefert (Code-Ausführung bei Claude, Gemini und OpenAI),
sichert die App lokal und bietet es unter der Antwort zum Herunterladen an. Eine Datei liegt in
data/artifacts/<Eintrag>/<Zeile>/<Datei-ID>/<Name>. Der Ordner mit der ID hält zwei Dateien gleichen Namens in einer
Antwort auseinander, und er zeigt, dass eine Datei schon da ist: Ein erneuter Abruf fragt den Anbieter dann nicht noch
einmal (er kann die Datei inzwischen gelöscht haben). Im Verlauf steht je Datei ein RowFile (records.py) mit dem Pfad
relativ zu data/. is_image() sagt, ob die Oberfläche eine Datei als Vorschau zeigt (Issue #132). Das Modul kommt ohne
Streamlit und ohne SDK aus.
"""
import logging
import os
import re
import shutil
import uuid
from pathlib import Path, PurePath

from .config import ARTIFACTS_DIR, DATA_DIR
from .logs import error_text, size_text
from .records import RowFile

log = logging.getLogger(__name__)

# was kein Dateisystem als Namen mag (Windows-typische Zeichen, Steuerzeichen) und die Pfadtrenner
UNSAFE = re.compile(r'[<>:"|?*\\/\x00-\x1f]+')
MAX_PART = 120  # längster Teil eines Pfads: Dateisysteme erlauben 255 Byte, ein Umlaut zählt davon zwei
# Endungen der Dateien, die die Oberfläche als Vorschau zeigt (Issue #132). Gemini liefert PNG, JPG, WEBP und GIF
# (gemini_images.py), Claude benennt seine Dateien selbst: .jpeg ist dasselbe Format wie .jpg.
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp", ".gif")


def safe_part(name: str, fallback: str) -> str:
    """Ein Teil eines Pfads aus einem Namen, der von außen kommt (Name des Eintrags, Datei-ID, Dateiname): ohne
    Pfadtrenner und ohne Zeichen, die ein Dateisystem ablehnt, höchstens MAX_PART Zeichen lang (die Endung bleibt) und
    nie leer oder nur Punkte, denn „..“ führte aus dem Ordner heraus. In dem Fall gilt fallback."""
    clean = UNSAFE.sub("-", name).strip()
    if len(clean) > MAX_PART:
        ext = PurePath(clean).suffix[:20]
        clean = clean[:MAX_PART - len(ext)] + ext
    return clean if clean.strip(".") else fallback


def artifact_folder(entry_name: str, row_key: str, file_id: str) -> Path:
    """Der Ordner einer erzeugten Datei: data/artifacts/<Eintrag>/<Zeile>/<Datei-ID>."""
    return (ARTIFACTS_DIR / safe_part(entry_name, "eintrag") / safe_part(row_key, "zeile")
            / safe_part(file_id, "datei"))


def _row_file(path: Path, file_id: str) -> RowFile:
    """Das RowFile einer gesicherten Datei: der Pfad relativ zu data/ und mit /, damit er überall gleich aussieht."""
    return {"id": file_id, "name": path.name, "path": path.relative_to(DATA_DIR).as_posix(),
            "size": path.stat().st_size}


def save_artifact(entry_name: str, row_key: str, file_id: str, name: str, data: bytes) -> RowFile:
    """Eine erzeugte Datei sichern, und zwar atomar: erst in eine temporäre Datei neben dem Ordner der Datei, dann
    os.replace(). Bricht das Schreiben ab (Platte voll), gibt es nie eine halbe Datei, und saved_artifact() hält
    keine dafür. Die temporäre Datei hat bei jedem Aufruf einen eigenen Namen: Rufen zwei Tabs der App zugleich ab,
    schreiben beide dieselbe Datei, und keiner stolpert über die temporäre des anderen."""
    folder = artifact_folder(entry_name, row_key, file_id)
    target = folder / safe_part(name, "datei")
    tmp = folder.with_name(f"{folder.name}.{uuid.uuid4().hex}.tmp")
    folder.mkdir(parents=True, exist_ok=True)
    try:
        tmp.write_bytes(data)
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)  # nach einem Abbruch bleibt sonst die halbe temporäre Datei liegen
    log.info("Erzeugte Datei %s gesichert (%s, ID %s).", target.name, size_text(len(data)), file_id)
    return _row_file(target, file_id)


def saved_artifact(entry_name: str, row_key: str, file_id: str) -> RowFile | None:
    """Die schon gesicherte Datei zu dieser ID, sonst None."""
    folder = artifact_folder(entry_name, row_key, file_id)
    found = next((p for p in folder.glob("*") if p.is_file()), None)
    return _row_file(found, file_id) if found else None


def artifact_file(f: RowFile) -> Path | None:
    """Der Pfad einer gesicherten Datei, None wenn sie fehlt oder nicht unter data/artifacts/ liegt. Der Pfad kommt
    aus dem Verlauf, und den kann jemand von Hand ändern: Gelesen wird nur, was in diesem Ordner liegt."""
    rel = f.get("path")
    if not rel:
        return None
    path = (DATA_DIR / rel).resolve()
    return path if path.is_file() and path.is_relative_to(ARTIFACTS_DIR.resolve()) else None


def is_image(f: RowFile) -> bool:
    """Ob die Oberfläche die erzeugte Datei als Vorschau zeigt: Es zählt die Endung des Namens (IMAGE_SUFFIXES), nicht
    der Inhalt, und die Datei wird dafür nicht angefasst. Eine Datei, die sich nicht sichern ließ (error), zählt
    nicht."""
    return "error" not in f and (f.get("name") or "").lower().endswith(IMAGE_SUFFIXES)


def remove_artifacts(entry_name: str) -> None:
    """Die erzeugten Dateien eines Eintrags löschen, wenn der Eintrag geht. Scheitert das, steht es im Protokoll, und
    der Eintrag geht trotzdem: Übrig bleibt nur ein Ordner in data/artifacts/, den man von Hand löschen kann."""
    folder = ARTIFACTS_DIR / safe_part(entry_name, "eintrag")
    if not folder.is_dir():
        return
    try:
        shutil.rmtree(folder)
    except OSError as e:
        log.warning("Die erzeugten Dateien von %s ließen sich nicht löschen: %s", entry_name, error_text(e))
