"""Formular „Neue Anfrage“ und Verlaufseinträge: Beschriftung und Callbacks (Eingaben übernehmen, Gespräch
fortsetzen, Name und Beschreibung ändern, Eintrag löschen). Callbacks setzen Widget-Werte, bevor das Widget im Lauf
erzeugt wird."""
import logging
from typing import Any, cast

import streamlit as st

from . import keys
from .artifacts import remove_artifacts
from .config import MIN_OUT, MODE_BATCH, MODE_BG, TABS, TALK_NEW
from .history import mutate_jobs, runtime
from .logs import error_text
from .naming import generate_name, matches
from .providers import PROVIDERS, entry_mode, entry_provider
from .records import Entry
from .talk import conversation_text

log = logging.getLogger(__name__)

# Formularfelder mit Schlüssel. Streamlit vergisst den Wert eines Widgets, das einen Lauf lang fehlt (Felder des anderen
# Anbieters, alles hinter st.stop()), und der Browser baut es dann mit dem Standardwert neu auf. Darum wird jeder Wert
# vor dem Zeichnen neu zugewiesen: Das hält ihn am Leben und schickt ihn an den Browser. Die Felder, die allen Anbietern
# gemeinsam gehören, stehen hier, die eines Anbieters nennt dessen Beschreibung (providers.PROVIDERS, Issue #62).
COMMON_FORM_KEYS = (keys.MODE, keys.SYSTEM, keys.RAW, keys.AUTO_NAME, keys.NAME_MODEL, keys.NAME_THINK)
FORM_KEYS = [*COMMON_FORM_KEYS, *(key for spec in PROVIDERS.values() for key in spec.form_keys())]


def entry_label(x: Entry):
    return f"{x['label']} ({x['created'][:16].replace('T', ' ')}) {x['name'][-6:]}"


def _fill_provider_fields(j: Entry, prov, background):
    """Die Felder mit eigenem Schlüssel je Anbieter aus dem Eintrag füllen: Modell, Denktiefe, max. Ausgabe,
    Prompt-Cache und Code-Ausführung. Ein neues Feld eines Anbieters kommt hierher."""
    ss, spec = st.session_state, PROVIDERS[prov]
    if j.get("model"):
        ss[spec.model_key] = j["model"]
    effort = j.get("think")
    if isinstance(effort, str) and effort.strip():  # jede Stufe, auch eine eigene (Issue #10): Das Feld nimmt sie auf
        ss[spec.effort_key] = effort.strip()
    if j.get("max_out"):
        field = spec.max_out(background)
        ss[field.key] = max(MIN_OUT, min(int(j["max_out"]), field.cap))
    if spec.cache:
        ss[spec.cache.key] = bool(j.get("cache"))
    if spec.code:
        ss[spec.code.key] = bool(j.get("code"))


def _reuse_note(j: Entry, mode, text):
    """Der einmalige Hinweis nach dem Übernehmen: text, dazu, was anders ist als im Eintrag (kein synchroner Modus
    mehr) und was noch zu tun bleibt (Dateien erneut anhängen)."""
    note = text
    if mode == "sync":
        note += (" Den synchronen Modus gibt es nicht mehr: Die Eingaben stehen im Modus „Hintergrund“ bereit, "
                 "jeder Prompt läuft dort für sich.")
    if pdfs := j.get("pdf"):
        note += f" Bitte die Dateien erneut anhängen: {pdfs}. Schon hochgeladene Dateien werden wiederverwendet."
    return note


def fill_form(j: Entry, raw, text):
    """Callback-Hilfe: Formular „Neue Anfrage“ mit dem Prompt-Text raw und den Einstellungen eines Eintrags füllen
    und zu dem Tab wechseln. text beginnt den einmaligen Hinweis. Nur aus Callbacks aufrufen (Widget-Werte lassen
    sich nur setzen, bevor das Widget im Lauf erzeugt wurde). Einträge des entfernten synchronen Modus landen im
    Modus „Hintergrund“: Er läuft wie sie zum Standardpreis und kennt Long Decode."""
    ss, mode, prov = st.session_state, entry_mode(j), entry_provider(j)
    background = mode in ("background", "sync")
    ss[keys.PROVIDER] = prov
    _fill_provider_fields(j, prov, background)
    ss[keys.MODE] = MODE_BG if background else MODE_BATCH
    ss[keys.RAW] = raw
    ss[keys.SYSTEM] = j.get("system", "")
    ss[keys.REUSED_NOTE] = _reuse_note(j, mode, text)
    ss[keys.VIEW] = TABS[0]  # wechselt zum Tab „Neue Anfrage“


def reuse_inputs(j: Entry):
    """Callback: Prompts und Einstellungen eines Eintrags ins Formular „Neue Anfrage“ übernehmen."""
    fill_form(j, "\n---\n".join(j["prompts"].values()), f"Eingaben aus „{j['label']}“ übernommen.")


def continue_conversation(j: Entry, turns):
    """Callback: Gesprächsverlauf (turns, siehe history_turns) als Text ins Formular übernehmen. Darunter schreibt man
    den neuen Prompt. Der Verlauf steckt im Prompt selbst."""
    fill_form(j, conversation_text(turns),
              f"Gespräch aus „{j['label']}“ fortgesetzt: {len(turns)} Runde(n) Verlauf stehen im Prompt. "
              f"Schreibe deinen neuen Prompt unter „{TALK_NEW}“.")


def delete_entry(name):
    """Callback: Eintrag samt lokal gesicherter Ergebnisse und erzeugter Dateien aus dem Verlauf entfernen (beim
    Anbieter bleibt alles)."""
    def change(jobs: list[Entry]):
        jobs[:] = [x for x in jobs if x["name"] != name]
    mutate_jobs(runtime().lock, change)
    remove_artifacts(name)
    for key in (keys.result_key(name), keys.error_key(name), keys.error_count_key(name)):
        st.session_state.pop(key, None)
    st.session_state.pop(keys.SEL, None)


def keep_visible(entry: Entry):
    """Callback-Hilfe: den Eintrag (mit seinem neuen Namen) im Jobs-Tab auswählen. Passt er nicht mehr zur Suche, wird
    die Suche geleert, damit er sichtbar bleibt und nicht ein anderer Eintrag an seine Stelle rückt."""
    ss = st.session_state
    ss[keys.SEL] = entry_label(entry)
    if not matches(entry, ss.get(keys.JOBS_SEARCH) or ""):
        ss[keys.JOBS_SEARCH] = ""


def update_entry(name, **fields):
    """Felder eines Eintrags im Verlauf ändern (unter Sperre, auf dem frischen Stand der Datei)."""
    def change(jobs: list[Entry]):
        for x in jobs:
            if x["name"] == name:
                # **fields: Der Typprüfer kann die Namen nicht gegen Entry prüfen
                cast(dict[str, Any], x).update(fields)
    mutate_jobs(runtime().lock, change)


def save_details(j: Entry):
    """Callback: Name und Beschreibung aus den Feldern im Popover „Name und Beschreibung“ im Eintrag speichern. Ein
    leerer Name behält den bisherigen, die Beschreibung darf leer sein."""
    ss = st.session_state
    title = " ".join((ss.get(keys.title_key(j["name"])) or "").split()) or j["label"]
    description = (ss.get(keys.description_key(j["name"])) or "").strip()
    update_entry(j["name"], label=title, description=description)
    ss[keys.title_key(j["name"])] = title
    keep_visible({**j, "label": title, "description": description})


def generate_title(j: Entry, get_client, model, think):
    """Callback: Name des Eintrags aus seinen Prompts erzeugen (wie beim Start) und speichern. get_client() liefert den
    Gemini-Client. Scheitert es, steht der Grund als einmaliger Hinweis (name_note) im Jobs-Tab, der Name bleibt."""
    ss = st.session_state
    try:
        client = get_client()
        if client is None:
            raise RuntimeError("Der Gemini API-Key fehlt (Seitenleiste).")
        title = generate_name(client, list(j["prompts"].values()), model, think)
        if not title:
            raise RuntimeError("Das Modell hat keinen Namen geliefert.")
    except Exception as e:  # jeder Fehler wird gemeldet, nichts bricht ab
        log.warning("Der Name von %s ließ sich nicht aus dem Prompt erzeugen: %s", j["name"], error_text(e))
        ss[keys.NAME_NOTE] = f"Der Name ließ sich nicht aus dem Prompt erzeugen: {error_text(e)}"
        return
    update_entry(j["name"], label=title)
    ss[keys.title_key(j["name"])] = title
    keep_visible({**j, "label": title})
