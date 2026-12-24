"""Logik der App ohne die Oberfläche (die steht in src/ai_batch_ui.py), nach Thema in Module geteilt.

Ein Modul importiert nur Module, die in dieser Liste über ihm stehen. So bleibt die Reihenfolge ohne Zyklen:

    config         Konstanten, Ordner conf/ und data/
    keys           Schlüssel im Session State und der Widgets: Konstanten und Funktionen (Issue #66)
    logs           Protokoll in data/logs/ (Issue #52): einrichten, Schlüssel maskieren, Fehlertexte
    network        IPv4 vor IPv6 bei den Servern der Anbieter (Issue #52)
    files          Dateien als Eingabe: erlaubte Typen mit MIME-Typ und Art
    records        Zeilen und Einträge als benannte Strukturen (Row, Entry) mit Konstruktoren (Issue #60)
    history        Verlauf in data/batch_jobs.json (Sperre, Lesen, atomares Schreiben), dazu die Bausteine für JSON-
                   Dateien in data/: read_json(), write_json() und set_aside() (Issue #58 und #111)
    filemap        Zuordnung hochgeladener Dateien je Anbieter in data/ (Issue #58): Hash des Inhalts -> Datei-ID,
                   beschädigte Datei sichern, atomar schreiben
    artifacts      Erzeugte Dateien eines Modells (Issue #43): in data/artifacts/ sichern, wiederfinden, löschen
    gemini_images  Bilder aus Antworten von Gemini (Issue #124): Code-Ausführung, Base64 -> data/artifacts/
    rows           Ergebniszeilen: Parser für Gemini, Sortierung
    drive          Google Drive
    gemini         Gemini: Client, Dateien hochladen, Batch starten, Ergebnisse lesen, abbrechen
    background     Hintergrund-Modus: Bausteine für alle Anbieter, bei Gemini (Interactions API, Long Decode) starten,
                   abfragen, abbrechen
    openai_batch   OpenAI: Client, Dateien hochladen, Batch starten, Ergebnisse lesen, abbrechen
    openai_background  OpenAI: Hintergrund-Modus (Responses API, Issue #123), starten, abfragen, abbrechen, Dateien
                   aus dem Code Interpreter sichern (Issue #127)
    claude_batch   Claude: Client, Dateien hochladen, Batch starten, Ergebnisse lesen, erzeugte Dateien holen, abbrechen
    providers      Anbieter: Beschreibung je Anbieter (PROVIDERS, Issue #62, #86 und #87), Client, Dateien prüfen und
                   hochladen, Betriebsart eines Eintrags, Status holen und sichern, abbrechen
    models         Modelltabelle (Issue #64): je Modell Anbieter, Preise, Denktiefen und Kennzeichen „bestes Modell“
    pricefile      Preisdatei conf/prices.toml (Issue #78): lesen, prüfen, Preise je Anbieter und Modell, Fehlertexte
    pricing        Preise: Kosten des gewählten Modells für die Infobox, Liste der Modelle, geltende Preistabelle
    efforts        Denktiefen: Optionen und Hinweis für das Feld „Denktiefe“ (Issue #10), Stufen aus der Modelltabelle
    costs          Kosten eines Laufs: aus den Token der Ergebniszeilen und den Preisen geschätzt
    talk           Gesprächsverlauf als Text
    naming         Namen der Einträge: aus dem Prompt erzeugen, Standardname, Suche im Verlauf
    starts         Start einer Anfrage: Dateien laden und hochladen, Name wählen, starten, Eintrag speichern (Issue #61)
    plaintext      Antwort als Klartext zum Kopieren: Markdown ohne Markdown-Zeichen
    copy_button    Kopierknopf unter jeder Antwort (Issue #35, #63): Komponente aus HTML, CSS und JavaScript
    export         Markdown-Export der Ergebnisse eines Eintrags (Issue #63)
    polling        Entscheidung nach einem Abruf (Issue #63): weiter, melden oder aufgeben
    forms          Formular „Neue Anfrage“ (Schlüssel der Felder, FORM_KEYS) und Verlaufseinträge (Callbacks)
    views          Anzeige der Einträge und Ergebnisse (läuft als Fragment)

Auf Modulebene steht kein Streamlit-Aufruf außer Dekoratoren wie @st.cache_resource: Module laufen nur beim ersten
Import, das Hauptskript dagegen bei jedem Rerun.
"""
