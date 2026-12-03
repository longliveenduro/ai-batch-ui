# AI Batch UI

Lokale Streamlit-Oberfläche, um ein **Gemini-4-Modell** (z. B. `gemini-4-carbon`), ein **OpenAI-Modell** (z. B. `gpt-6-astra`) oder ein **Claude-Modell** (z. B. `claude-sonnet-5-5`) mit **einer oder mehreren Dateien** (PDFs, Office-Dokumente, Text, Bilder, bei Gemini auch Audio und Video, bei Claude nur PDF, Text und Bilder) und **vielen Prompts** zu benutzen. Es gibt zwei Betriebsarten:

- **Batch** (Gemini, OpenAI und Claude): asynchron, 50 % des Standardpreises, Ergebnis nach Minuten bis Stunden (bei OpenAI und Claude innerhalb von 24 Stunden, bei Claude meist schon nach einer Stunde).
- **Hintergrund** (nur Gemini): Jeder Prompt läuft als Hintergrund-Interaktion bei Google (Interactions API, `background=true`). Nur so geht **Long Decode** über 65.536 Ausgabe-Token hinaus (bis 1.048.576 minus Eingabe), etwa wenn Carbon bei hoher Denktiefe das Limit von 32.768 im Batch aufbraucht. Standardpreis statt Batch-Rabatt, die App muss nicht durchgehend laufen.

Den früheren Modus „Synchron“ gibt es nicht mehr (Issue #17). Ältere Einträge davon bleiben im Tab „Jobs und Ergebnisse“ les- und löschbar (Abschnitt 4).

Dokumentationsstand: 01.11.2026 (Python 3.12, Streamlit 1.66, google-genai 2.34). Alle Aussagen zur Google-API gelten für diesen Stand, die zu Gemini 4 Carbon beruhen auf der Google-Dokumentation vom 11.11.2026, die zum Hintergrund-Modus (Long Decode, Background Execution) auf der vom 13.11.2026. Die Aussagen zur OpenAI-Anbindung beruhen auf der OpenAI-Dokumentation vom 10.11.2026 (openai 3.46), die zur Claude-Anbindung auf der Anthropic-Dokumentation vom 18.11.2026 (anthropic 2.10). Die Preise der Kosten-Infobox und die Liste der Modelle im Feld „Modell“ (Abschnitt 4) beruhen auf den Preisseiten der Anbieter vom 21.11.2026 (`PRICES_AS_OF`), bei Gemini 4 Neon und Hydrogen auf Berichten Dritter (Abschnitt 13). Die Denktiefen je Modell im Feld „Denktiefe“ (Abschnitt 4) beruhen auf den Modellseiten der Anbieter vom 29.11.2026 (`EFFORTS_AS_OF`), bei `gpt-6.2-astra` und `gpt-6.2-sol` teils auf Hinweisen der Doku statt auf einer Aufzählung (Abschnitt 13). Vor Änderungen an API-nahem Code die Links in Abschnitt 13 prüfen, Preise und Limits ändern sich.

## Inhalt

1. [Worum es geht und warum](#1-worum-es-geht-und-warum)
2. [Funktionen im Überblick](docs/02-funktionen-im-ueberblick.md): alle Funktionen im Einzelnen, eine Kurzfassung steht in Abschnitt 1
3. [Schnellstart](#3-schnellstart)
4. [Bedienung](docs/04-bedienung.md): Seitenleiste, Formular „Neue Anfrage“, erlaubte Dateitypen, Tab „Jobs und Ergebnisse“
5. [Kosten sparen: Batch und Caching](docs/05-kosten-sparen.md): Eigenheiten von Gemini, OpenAI und Claude, Cache-Strategie
6. [Konfiguration](docs/06-konfiguration.md): API-Keys, Konstanten, Google Drive, Abhängigkeiten, eigene Preise, Denktiefen
7. [Lokale Dateien und Datenformate](docs/07-dateien-und-datenformate.md): `conf/` und `data/`, Format des Verlaufs und der übrigen Dateien
8. [Architektur](docs/08-architektur.md): Landkarte der Module, Datenflüsse, Schlüssel im Session-State
9. [Weiterentwickeln](docs/09-weiterentwickeln.md): Spielregeln, Rezepte, Tests, Checkliste, GitHub Actions
10. [Fehlersuche](docs/10-fehlersuche.md)
11. [Bekannte Einschränkungen und Ideen](docs/11-einschraenkungen-und-ideen.md)
12. [Sicherheit und Datenschutz](docs/12-sicherheit-und-datenschutz.md)
13. [Verifikationsstand und Quellen](docs/13-verifikationsstand-und-quellen.md): womit die Aussagen geprüft sind, Quellen der Anbieter
14. [Glossar](docs/14-glossar.md): Begriffe wie Prompt-Cache, Long Decode, Fragment und Klartext

Die Abschnitte 2 und 4 bis 14 stehen als eigene Dateien im Ordner `docs/`, der Dateiname beginnt mit der Abschnittsnummer. Die Nummern bleiben gültig: Ein Verweis wie „Abschnitt 6.6“ in der Doku, im Quelltext oder in den Tests meint `docs/06-konfiguration.md`. Wer die App nur benutzt, braucht meist die Abschnitte 3, 4 und 10. Wer sie weiterentwickelt (von Hand oder mit Claude), beginnt mit Abschnitt 9.

---

## 1. Worum es geht und warum

**Ausgangslage.** Typischer Einsatz: Ein langes PDF (z. B. ein Buch mit rund 80.000 Token) wird mit mehreren Prompts bearbeitet, etwa „erzähle Abschnitt X in einfacher Sprache nach“. Bei jedem Prompt wird das ganze PDF erneut als Eingabe berechnet. Die PDF-Token dominieren deshalb die Kosten.

**Ziele der App**

- **Günstig**: Batch-Rabatt nutzen, und wo möglich das PDF aus dem (impliziten) Cache lesen lassen.
- **Bequem**: kein Skript pro Lauf. Ein Prompts-Feld, Datei-Upload (auch mehrere, nicht nur PDFs) oder PDFs aus Google Drive.
- **Nachvollziehbar**: pro Antwort Modell, Abschlussgrund, Eingabe-, Cache-, Denk- und Ausgabe-Token, rohe Nutzungsdaten und die geschätzten Kosten (Issue #39).
- **Robust**: Batches und Hintergrund-Läufe laufen bei Google (bis zu 24 Stunden), die App fragt nur den Stand ab. Alles überlebt Tab-Wechsel und Seiten-Neuladen. Ergebnisse werden lokal gesichert.

**Nicht-Ziele**: Mehrbenutzerbetrieb, Hosting im Netz, Anmeldung, Kostenabrechnung (die App schätzt die Kosten eines Laufs aus den Token, rechnet aber nichts ab, Abschnitt 4), explizites Caching bei Gemini (Carbon und Argon unterstützen es nicht, siehe Abschnitt 5). Bei Claude gibt es den Prompt-Cache als Kästchen, ein eigenes Cache-Management gibt es nicht.

**Herkunft.** Die Idee war ein kleines Streamlit-Werkzeug für den Batch-Betrieb mit dem Gemini-Batch-API. Daraus wurde zuerst eine Ein-Datei-App und mit dem Umfang ein Hauptskript für die Oberfläche plus das Paket `aibui` für die Logik (Abschnitt 8). Die Oberfläche ist deutsch.

**Name.** Bis Issue #18 hieß das Projekt `gemini-batch-ui`. Weil die App Batches auch bei anderen Anbietern als Google ausführt (derzeit OpenAI und Claude, weitere sollen folgen), heißt sie jetzt `ai-batch-ui` (in der Oberfläche „AI Batch UI“). Gemini-spezifische Teile behalten Gemini im Namen (`gemini.py`, `GEMINI_API_KEY`, `PROVIDER_GEMINI`). Wer von der alten Fassung umsteigt, beachtet vier Namen: Das Hauptskript heißt `src/ai_batch_ui.py` (vorher `src/gemini_batch_ui.py`), das Paket `aibui` (vorher `gbui`), die Umgebungsvariable `AI_BATCH_UI_HOME` (vorher `GEMINI_UI_HOME`, der alte Name wird nicht mehr gelesen) und die conda-Umgebung aus Abschnitt 3 `ai-batch-ui` (vorher `gemini-batch`, umbenennen mit `conda rename -n gemini-batch ai-batch-ui`). Der Inhalt von `conf/` und `data/` bleibt unverändert.

### Funktionen auf einen Blick

- Drei Anbieter (**Gemini**, **OpenAI**, **Claude**) und zwei Betriebsarten: **Batch** bei allen, **Hintergrund** nur bei Gemini.
- Mehrere Dateien (Upload oder Google Drive) und mehrere Prompts je Anfrage, optional mit Systemanweisung, dazu Modell und Denktiefe je Anbieter und ein Prompt-Cache bei Claude.
- Preise des gewählten Modells und geschätzte Kosten je Lauf, eigene Preise über `conf/prices.toml`.
- Tab „Jobs und Ergebnisse“: Verlauf mit automatischer Statusprüfung, lokale Sicherung der Ergebnisse, Name und Suche, Antwort kopieren, Gespräch fortsetzen.
- Protokoll in `data/logs/` und Zeitlimits, damit ein Start nicht mehr endlos hängt.

Alle Funktionen im Einzelnen stehen in [Abschnitt 2](docs/02-funktionen-im-ueberblick.md).

## 3. Schnellstart

**Voraussetzungen**

- Python 3.12 (vom Besitzer genutzt). Die App und die Tests unterstützen mindestens Python 3.12, außerdem mindestens Streamlit 1.67.0, google-genai 3.3.0, openai 3.51.0 und anthropic 2.10.0 (Abschnitt 6.5). Ältere Versionen werden weder unterstützt noch getestet.
- Ein API-Key für den Anbieter, den man nutzt: Gemini (in Google AI Studio erzeugen), OpenAI (auf der OpenAI-Plattform erzeugen) und/oder Claude (in der Anthropic Console erzeugen).
- Optional für Drive: OAuth-Zugang, siehe 6.4.

**Installation** (am besten in einer eigenen Umgebung, damit andere Pakete unberührt bleiben):

```bash
conda create -n ai-batch-ui python=3.12 -y
conda activate ai-batch-ui
pip install -r requirements.txt
```

Für die Tests zusätzlich `pip install -r requirements-dev.txt` (Abschnitt 9.3).

`requirements.txt`:

```text
streamlit>=1.67.0
google-genai>=3.3.0
openai>=3.51.0
anthropic>=2.10.0
markdown-it-py>=3.0.0
google-api-python-client
google-auth-oauthlib
```

Kein `pip install -U -r ...` in einer gemeinsam genutzten Umgebung (z. B. Anaconda „base“ mit TensorFlow): `-U` hebt unbeteiligte Pakete an und erzeugt Abhängigkeitskonflikte.

**Starten**

```bash
export GEMINI_API_KEY="dein-key"      # optional, sonst in der Seitenleiste eintragen
export OPENAI_API_KEY="dein-key"      # optional, für den Anbieter OpenAI
export ANTHROPIC_API_KEY="dein-key"   # optional, für den Anbieter Claude
streamlit run src/ai_batch_ui.py  # im Projektordner ausführen, öffnet http://localhost:8501
```

Anderer Port: `streamlit run src/ai_batch_ui.py --server.port 8502`. Beenden mit Strg+C (Batches und Hintergrund-Läufe laufen bei Google weiter). Beim ersten Start legt die App die Ordner `conf/` und `data/` im Projektordner neben `src/` an (Abschnitt 7).

**Erster Lauf in 60 Sekunden**

1. Seitenleiste: Anbieter wählen (Gemini, OpenAI oder Claude), API-Key prüfen, Modell aus der Liste wählen oder eintippen.
2. Tab „Neue Anfrage“: Modus wählen (nur bei Gemini), Dateien hochladen, Prompts eintragen (mehrere mit `---` auf eigener Zeile trennen).
3. „Batch starten“ oder „Im Hintergrund starten“. Der neue Eintrag ist danach im Tab „Jobs und Ergebnisse“ vorausgewählt.
