# AI Batch UI

Lokale Streamlit-Oberfläche, um ein **Gemini-4-Modell** (z. B. `gemini-4-carbon`), ein **OpenAI-Modell** (z. B. `gpt-6-astra`) oder ein **Claude-Modell** (z. B. `claude-sonnet-5-5`) mit **mehreren Dateien** und **vielen Prompts** zu benutzen. Typisch: Ein langes PDF wird mit vielen Prompts bearbeitet, wobei die Dateien die Kosten dominieren. Zwei Betriebsarten:

- **Batch** (alle Anbieter): asynchron, 50 % des Standardpreises, Ergebnis nach Minuten bis Stunden, spätestens nach 24 Stunden.
- **Hintergrund** (Gemini und OpenAI): Jeder Prompt läuft als Hintergrund-Lauf beim Anbieter (Gemini: Interaktion, OpenAI: Antwort der Responses API). Nur bei Gemini geht so **Long Decode** über 65.536 Ausgabe-Token (bis 1.048.576 minus Eingabe). Standardpreis ohne Batch-Rabatt, die App muss nicht durchlaufen.

Die Läufe arbeiten beim Anbieter, die App fragt nur den Stand ab und sichert die Ergebnisse lokal. Nicht-Ziele: Mehrbenutzerbetrieb, Hosting, Abrechnung.

Die Doku besteht aus dieser README und [docs/entwickeln.md](docs/entwickeln.md). Alles Weitere steht im Code: `src/aibui/models.py` (Modelle, Preise, Denktiefen), `providers.py` (Felder je Anbieter), `records.py` (Format der gespeicherten Einträge), `config.py` (Konstanten).

## Schnellstart

Python 3.12 (vom Besitzer genutzt). Die App und die Tests unterstützen mindestens Python 3.12, außerdem mindestens Streamlit 1.67.0, google-genai 3.3.0, openai 3.51.0 und anthropic 2.10.0. Dazu ein API-Key für den Anbieter, den man nutzt.

```bash
conda create -n ai-batch-ui python=3.12 -y && conda activate ai-batch-ui
pip install -r requirements.txt            # Tests zusätzlich: requirements-dev.txt
export GEMINI_API_KEY="dein-key"           # optional, sonst in der Seitenleiste eintragen
export OPENAI_API_KEY="dein-key"           # optional, für OpenAI
export ANTHROPIC_API_KEY="dein-key"        # optional, für Claude
streamlit run src/ai_batch_ui.py           # im Projektordner, öffnet http://localhost:8501
```

Beim ersten Start legt die App `conf/` (Zugangsdaten, geheim) und `data/` (erzeugte Daten) neben `src/` an. **Erster Lauf:** Anbieter und Modell in der Seitenleiste wählen, im Tab „Neue Anfrage“ Dateien hochladen, Prompts eintragen (mehrere mit `---` auf eigener Zeile trennen) und „Batch starten“ klicken. Das Ergebnis erscheint im Tab „Jobs und Ergebnisse“.

## Bedienung

**Seitenleiste:** Anbieter, API-Keys, Modell (Liste aus `MODELS`, eigener Name eintippbar), Infobox mit den Preisen.

**Neue Anfrage:** Modus (Gemini und OpenAI), Dateien (auch PDFs aus Google Drive), Systemanweisung, Prompts, Denktiefe („Standard“ sendet nichts, sonst die Stufen des Modells, eigener Wert eintippbar) und max. Ausgabe-Token (Gemini-Batch bis 32.768, Gemini-Hintergrund bis 1.048.576, OpenAI und Claude bis 128.000, Denk-Token zählen mit). Nur bei Claude gibt es „Dateien im Prompt-Cache halten“ (Cache-Schreiben kostet das Doppelte des Eingabepreises, Lesen nur einen Bruchteil). Bei Gemini gibt es „Bilder erzeugen lassen (Code-Ausführung)“: Gemini zeichnet in einer Sandbox Diagramme (nur Matplotlib), die App sichert die Bilder lokal und bietet sie unter der Antwort zum Download an (Batch und Hintergrund, standardmäßig aus, Token statt Aufpreis). Bei Claude und bei OpenAI im Modus „Hintergrund“ heißt das Kästchen „Dateien erzeugen lassen (Code-Ausführung)“: Das Modell erzeugt in einer Sandbox PDF, Excel, PowerPoint, Word oder Diagramme, die App sichert sie lokal und bietet sie unter der Antwort zum Download an (die Sandbox kostet extra und steht nicht in der Schätzung). Ein leerer Name wird mit Gemini aus dem Prompt erzeugt.

**Jobs und Ergebnisse:** Suche, Verlauf, alle 10 Sekunden automatische Statusprüfung. Je Lauf: geschätzte Kosten (keine Abrechnung), Download als Markdown, je Antwort Warnungen (`MAX_TOKENS`: Limit erreicht, Antwort abgeschnitten) und Kopieren als reiner Text, dazu „Eingaben übernehmen“ und „Gespräch fortsetzen“ (sendet Prompt und Antwort als Text in einer Nutzernachricht mit). Löschen entfernt nur den lokalen Eintrag.

## Dateien

Geprüft wird nur die Endung, nicht Inhalt und Größe. Nimmt der Anbieter einen Typ nicht an, ist der Start gesperrt. Quelle ist `FILE_TYPES` in `src/aibui/files.py`.

| Art | Endungen | Gemini | OpenAI | Claude |
|---|---|---|---|---|
| Dokumente | `.pdf`, `.docx`, `.pptx`, `.xlsx`, `.csv` u. a. | ja | ja | nur `.pdf`, `.csv` |
| Text, Bilder | `.txt`, `.md`, `.json`, `.png`, `.jpg` u. a. | ja | ja | ja |
| Audio, Video | `.mp3`, `.wav`, `.mp4`, `.mov` u. a. | ja | nein | nein |

Ob ein *Modell* einen Typ annimmt, hängt vom Modell ab. Bei Fehlern zu einer Datei hilft meist ein Export als PDF.

## Kosten sparen

- **Prefix stabil halten:** Implizites Caching vergleicht den Anfang einer Anfrage mit früheren. Darum immer `[Systemanweisung] [Dateien in fester Reihenfolge] [Prompt]`, nichts Variables davor.
- **Gemini:** Implizites Caching greift automatisch ab 4.096 Token, ist aber nicht garantiert und im Batch nicht dokumentiert. Explizites Caching kennt Carbon nicht. Im Hintergrund-Modus starten alle Prompts gleichzeitig, Treffer sind dort unwahrscheinlicher.
- **Claude:** „Dateien im Prompt-Cache halten“ lohnt sich bei vielen Prompts mit denselben Dateien, wenn der Prefix die Mindestlänge des Modells erreicht (512 bis 4.096 Token).

## Konfiguration

- **Keys:** Seitenleiste oder `GEMINI_API_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY` als Vorbelegung, nie gespeichert.
- **Ordner:** `AI_BATCH_UI_HOME` legt fest, wo `conf/` und `data/` liegen (Voreinstellung: Ordner über `src/`). In `data/` liegen der Verlauf `batch_jobs.json`, gesendete Anfragen (`requests_*.jsonl`) und erzeugte Dateien (`artifacts/`).
- **Google Drive** (optional): In der Cloud Console die Drive API aktivieren, eine Google Auth Platform anlegen (bei „External“ sich als Test user eintragen), den Scope `drive.readonly` freigeben und einen Client „Desktop-App“ erzeugen. Dessen JSON gehört nach `conf/credentials.json`, beim ersten Zugriff öffnet sich der Browser zur Freigabe. Im Status „Testing“ läuft sie nach 7 Tagen ab, die App meldet sich dann neu an. Maßgeblich ist der [Drive-Python-Quickstart](https://developers.google.com/workspace/drive/api/quickstart/python).

### Eigene Preise (`conf/prices.toml`)

Preise, Modellliste und Kostenschätzung kommen aus `MODELS`. Abweichende Preise (Preisänderung, Rabatt, neues Modell) trägt man in `conf/prices.toml` ein, die App liest sie bei jedem Neuzeichnen.

```toml
# USD je 1 Mio. Token im Standardtarif, der Batch kostet die Hälfte.
[[price]]
provider = "Gemini"        # Gemini, OpenAI oder Claude
model = "gemini-4-neon"    # klein geschrieben, ohne Datumsstand
input = 3.5
output = 16                # einschließlich Denk-Token
cache = 0.20               # Eingabe-Token aus dem Cache
```

Optional sind `from` (Preis gilt ab diesem Tag, der erste Preisstand hat keins) und `up_to` (Stufe nach Prompt-Länge in Token, die letzte Stufe hat keins). Ein Modell in der Datei **ersetzt** alle eingebauten Preise dieses Modells, ein neuer Name erscheint zusätzlich in der Liste. Fehler in einem Eintrag nennt die Seitenleiste, dann gelten die eingebauten Preise.

### Stand der Angaben

Stand der Preise und der Modellliste: 18.12.2026 (`PRICES_AS_OF` in `src/aibui/models.py`). Stand der Denktiefen je Modell: 18.12.2026 (`EFFORTS_AS_OF`). Beides sind feste Tabellen und veralten, wenn ein Anbieter etwas ändert. Dann `MODELS` anpassen oder per `conf/prices.toml` überschreiben.

## Fehlersuche

- **Der Start hängt** (z. B. bei „Lade Datei … hoch“) oder die Meldung nennt **ConnectTimeout**, obwohl der Browser Google erreicht: meist defektes IPv6. Browser und `curl` weichen auf IPv4 aus, Python-Clients probieren erst alle IPv6-Adressen durch. Die App versucht IPv4 zuerst (`IPV4_FIRST_HOSTS`) und setzt ein Zeitlimit (`GEMINI_TIMEOUT_MS`). Prüfen: `curl -6 -m 5 -sS -o /dev/null https://generativelanguage.googleapis.com` bricht nach 5 Sekunden ab, mit `-4` antwortet es sofort. Dauerhaft hilft, IPv6 am Router zu reparieren oder im WLAN abzuschalten.
- **ReadTimeout:** Der Server antwortete nicht rechtzeitig. Später wiederholen, bei sehr großen Dateien `GEMINI_TIMEOUT_MS` erhöhen.
- **Protokoll:** `data/logs/ai-batch-ui.log` und das Terminal von `streamlit run`. Prompts und Dateiinhalte stehen nie darin.
- **`max_output_tokens cannot exceed 32768`** (Gemini-Batch kennt kein Long Decode) oder Antwort abgeschnitten (`MAX_TOKENS`): Denktiefe senken, weniger Token oder (bei Gemini) Modus „Hintergrund“.
- **Cache-Token überall 0:** Caching ist nicht garantiert. Dateien, Reihenfolge und Systemanweisung unverändert lassen.
- **Start gesperrt:** Der Anbieter nimmt die Endung nicht an. **Start bricht ab:** Ein Tab-Wechsel während des Starts löst einen Rerun aus, im Tab bleiben.
- **Drive „Zugriff blockiert“:** Das Konto fehlt als Test user. **`ModuleNotFoundError`:** `pip install -r requirements.txt` nachholen. **Verlauf leer:** `AI_BATCH_UI_HOME` prüfen.

## Einschränkungen

Claude gibt es nur im Batch, bei OpenAI auch im Hintergrund (Issue #123, mit Zero Data Retention bleibt die Antwort nur etwa 10 Minuten abrufbar). Den früheren Modus „Synchron“ gibt es nicht mehr (Issue #17, ältere Einträge bleiben les- und löschbar). Preise, Modellliste und Denktiefen stehen fest in `MODELS`, keine API liefert sie verlässlich. Bei OpenAI fehlt der Schätzung das Cache-Schreiben. Nicht zwei Instanzen im selben Ordner starten. Drive liefert nur PDFs und Google-Dokumente. Bei OpenAI sichert die App Dateien nur beim Abfragen und nur, solange der Container lebt (20 Minuten nach der letzten Nutzung). Ideen und offene Punkte stehen als [Issues auf GitHub](https://github.com/longliveenduro/ai-batch-ui/issues).

## Verifikationsstand und Quellen

Die Tests (über 1.000) laufen gegen Ersatzdienste und bestätigen die Logik, nicht das Verhalten der echten Dienste. Gegen die echte Gemini-API beobachtet wurden Batches (19.10.2026 mit Argon, 12.11.2026 mit Carbon) sowie die Code-Ausführung im Batch- und Hintergrund-Modus (18.12.2026 mit Hydrogen: beide liefern PNG-Bilder). Gegen die echte OpenAI-API beobachtet wurde der Hintergrund-Modus (23.12.2026 mit gpt-6-luna): Status und Teilergebnisse, Abruf nach 11 Minuten, Abbruch, `MAX_TOKENS`, Token; ein Abbruch beendeter Antworten meldet HTTP 400. Ebenso die Code-Ausführung (25.12.2026 mit gpt-6-luna): PDF, Excel, Diagramm und Upload funktionieren; eine ungenannte CSV fehlte noch, `sandbox:`-Links sind tot, ein verfallener Container meldet HTTP 404. Am selben Tag waren 0,0075 USD Containernutzung abgerechnet. **Nur simuliert geprüft:** Long Decode über 65.536 Token, OpenAI-Batch, OpenAI-Ratenbegrenzung, OpenAI mit Zero Data Retention, OpenAI-Dateiliste (ungenannte Dateien), Claude, Drive und Kostenschätzung.

Quellen: [Gemini Batch](https://ai.google.dev/gemini-api/docs/batch-api), [Gemini Long Decode](https://ai.google.dev/gemini-api/docs/long-decode), [Gemini Preise](https://aistudio.google.com/docs/pricing), [OpenAI Batch](https://developers.openai.com/api/docs/guides/batch), [OpenAI Hintergrund](https://developers.openai.com/api/docs/guides/background), [Claude Batch](https://platform.claude.com/docs/en/build-with-claude/batch-processing), [Gemini Code-Ausführung](https://ai.google.dev/gemini-api/docs/code-execution), [Claude Code-Ausführung](https://platform.claude.com/docs/en/agents-and-tools/tool-use/code-execution-tool), [OpenAI Code Interpreter](https://developers.openai.com/api/docs/guides/tools-code-interpreter).
