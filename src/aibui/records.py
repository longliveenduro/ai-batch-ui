"""Ergebniszeilen und Verlaufseinträge als benannte Strukturen (Issue #60): die Typen Row und Entry und die
Konstruktoren new_row() und new_entry(). Parser und Start bauen Zeilen und Einträge nur über sie, nie als Dict-Literal.
Dazu keyed_prompts(): der Schlüssel jeder Einzelanfrage (Issue #61), an der einen Stelle, an der er entsteht.

Ein TypedDict ist zur Laufzeit ein gewöhnliches dict: Das JSON in data/batch_jobs.json und die Feldnamen bleiben, wie
sie waren, und zur Laufzeit wird nichts geprüft. Die Typen nennen jedes Feld einmal mit seinem Typ (für Editor und
Typprüfer), die Konstruktoren setzen die Standardwerte, und ein falsch geschriebener Name beim Bauen ist ein TypeError.
Was die Felder bedeuten, steht an den Feldern selbst. Das Modul kommt ohne Streamlit und ohne andere Module von
aibui aus.
"""
from datetime import datetime
from typing import Any, NotRequired, TypedDict, cast


class RowFile(TypedDict):
    """Eine Datei, die das Modell erzeugt hat (Issue #43, #124 und #127: Code-Ausführung bei Claude, Gemini und OpenAI).
    Bei Claude und OpenAI kennt der Zeilenleser nur die ID, den Rest füllt das Sichern in artifacts.py, bei Gemini
    sichert der Zeilenleser das Bild selbst (gemini_images.py). Scheitert das Herunterladen oder Sichern, steht statt
    path und size der Grund (error), name nur, wenn er schon bekannt ist (OpenAI). Lässt sich bei OpenAI die
    Dateiliste eines Containers nicht abrufen, steht dafür ein Eintrag mit listing und error da (Issue #162)."""
    id: str  # Kennung der Datei beim Anbieter (Files API), bei Gemini ein Hash des Inhalts, bei listing der Container
    name: NotRequired[str]  # Dateiname laut Anbieter
    path: NotRequired[str]  # gesichert unter data/, mit / geschrieben: artifacts/<Eintrag>/<Zeile>/<ID>/<Name>
    size: NotRequired[int]  # Größe in Byte
    error: NotRequired[str]  # warum das Herunterladen scheiterte
    listing: NotRequired[bool]  # keine Datei, sondern die gescheiterte Dateiliste eines Containers (OpenAI)


# Funktionale Schreibweise, weil „in“ ein reserviertes Wort ist: Die Klassenschreibweise lässt es nicht zu.
Row = TypedDict("Row", {
    "key": str,
    "prompt": str,
    "text": str,
    "model": str,
    "finish": str,
    "usage": dict[str, Any],
    "error": str | dict[str, Any] | None,  # bei Gemini auch das Fehlerobjekt der API
    "in": int,
    "cached": int,
    "think": int,
    "out": int,
    "tool": NotRequired[int],  # Tool-Use-Token (Gemini, Issue #137): nur in Zeilen, die welche haben
    "secs": NotRequired[int],  # nur in Zeilen älterer synchroner Einträge
    "files": NotRequired[list[RowFile]],  # nur wenn das Modell Dateien erzeugt hat (Issue #43)
})


class Entry(TypedDict):
    # Pflichtfelder: new_entry() schreibt sie bei jedem neuen Eintrag. Ältere Einträge haben nicht alle (provider,
    # pdfs, system, think, max_out), darum wird mit .get() gelesen (docs/entwickeln.md, Regel 3).
    name: str
    provider: str
    label: str
    model: str
    pdf: str | None
    pdfs: list[str]
    prompts: dict[str, str]
    system: str
    think: str
    max_out: int
    created: str
    # je nach Betriebsart oder Anbieter
    mode: NotRequired[str]
    interactions: NotRequired[dict[str, str]]
    cache: NotRequired[bool]
    code: NotRequired[bool]  # Code-Ausführung an (Claude, Gemini und OpenAI, Issue #43, #124 und #127)
    # kommen später dazu: Beschreibung ändern, Endzustand sichern
    description: NotRequired[str]
    state: NotRequired[str]
    rows: NotRequired[list[Row]]
    error: NotRequired[str | dict[str, Any] | None]  # wie Row.error: bei Gemini auch das Fehlerobjekt der API
    api_model: NotRequired[str | None]
    # nur ältere synchrone Einträge
    group: NotRequired[int]
    chat: NotRequired[bool]


def new_row(*, key: str, model: str, finish: str, prompt: str = "", text: str = "",
            usage: dict[str, Any] | None = None, error: str | dict[str, Any] | None = None, in_: int = 0,
            cached: int = 0, think: int = 0, out: int = 0, tool: int = 0,
            files: list[RowFile] | None = None) -> Row:
    """Eine Ergebniszeile. Alle Angaben sind benannt, ein falsch geschriebener Name ist ein TypeError. in_ ist das Feld
    „in“ (Eingabe-Token), denn das Wort ist in Python reserviert. Ohne Angabe sind die Texte leer, die Token 0, usage
    leer und error None. tool sind die Tool-Use-Token: die Ergebnisse von Werkzeugen (Gemini: der Code-Ausführung), die
    dem Modell als Eingabe zurückgegeben werden. Sie stehen nicht in in_, der Anbieter nennt sie zusätzlich (Issue
    #137). Wie files steht tool nur in der Zeile, wenn es welche gibt (files: Issue #43), sonst fehlt das Feld."""
    row: dict[str, Any] = {"key": key, "prompt": prompt, "text": text, "model": model, "finish": finish,
                           "usage": {} if usage is None else usage, "error": error, "in": in_, "cached": cached,
                           "think": think, "out": out}
    if tool:
        row["tool"] = tool
    if files:
        row["files"] = files
    return cast(Row, row)


def keyed_prompts(prompts: list[str]) -> dict[str, str]:
    """Die Prompts eines Laufs je Schlüssel: prompt-1, prompt-2, … in der Reihenfolge der Liste. Der Schlüssel ist bei
    jedem Anbieter die Kennung der Einzelanfrage (key bei Gemini, custom_id bei OpenAI und Claude, der Schlüssel der
    Interaktion im Hintergrund-Modus), steht im Feld prompts des Eintrags und kommt als Feld key in der Ergebniszeile
    zurück. sort_rows() in rows.py liest die Nummer wieder heraus. Alle vier Starts nehmen ihn von hier (Issue #61)."""
    return {f"prompt-{i}": p for i, p in enumerate(prompts, 1)}


def token_count(source: Any, name: str) -> int:
    """Token-Zahl aus einem Feld eines Dicts (eine ganze Zahl über 0). Fehlt es oder ist es etwas anderes, zählt es 0:
    Zeilen älterer Läufe und Nutzungsdaten haben nicht jedes Feld."""
    value = source.get(name) if isinstance(source, dict) else None
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def new_entry(*, name: str, provider: str, label: str, model: str, names: list[str], prompts: dict[str, str],
              system: str, think: str, max_out: int, mode: str | None = None,
              interactions: dict[str, str] | None = None, cache: bool | None = None, code: bool | None = None,
              created: str | None = None) -> Entry:
    """Ein neuer Verlaufseintrag ohne Endzustand (state, rows, error und api_model kommen später). names sind die Namen
    aller angehängten Dateien in der Reihenfolge der Anfrage: pdf (durch Komma getrennt, ohne Dateien None) und pdfs
    heißen aus der Zeit, als nur PDFs möglich waren, noch so. mode, interactions, cache und code stehen nur im
    Eintrag, wenn sie angegeben sind, auch cache=False. created ist ohne Angabe der Zeitpunkt jetzt, auf die Sekunde."""
    # Die Reihenfolge der Felder ist die der früheren Literale: So sieht data/batch_jobs.json unverändert aus. Der
    # Eintrag wächst darum Schritt für Schritt, ein Literal mit bedingten Feldern kennt der Typprüfer nicht.
    entry: dict[str, Any] = {"name": name, "provider": provider}
    if mode is not None:
        entry["mode"] = mode
    entry |= {"label": label, "model": model, "pdf": ", ".join(names) or None, "pdfs": list(names),
              "prompts": prompts, "system": system, "think": think, "max_out": int(max_out)}
    if cache is not None:
        entry["cache"] = cache
    if code is not None:
        entry["code"] = code
    if interactions is not None:
        entry["interactions"] = interactions
    entry["created"] = created or datetime.now().isoformat(timespec="seconds")
    return cast(Entry, entry)
