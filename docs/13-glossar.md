# 13. Glossar

Teil der Dokumentation von AI Batch UI, Übersicht in der [README](../README.md#inhalt).

- **Anbieter**: Gemini (Google), OpenAI oder Claude (Anthropic). Jeder Verlaufseintrag gehört zu einem Anbieter (Pflichtfeld `provider`: `Gemini`, `OpenAI` oder `Claude`).
- **Combobox**: Auswahlfeld mit freier Eingabe. Die Felder „Modell“ und „Denktiefe“ sind Comboboxen (`st.selectbox` mit `accept_new_options=True`): Man wählt aus der Liste oder tippt einen anderen Namen.
- **Bestes Modell** (Kennzeichen `best` in `MODELS`): das Modell, das ein Anbieter selbst als sein leistungsfähigstes nennt. Es ist im Feld „Modell“ vorausgewählt, steht aber nicht unbedingt an erster Stelle der Liste, denn die ist nach Preis sortiert (Issue #45).
- **Responses API**: OpenAIs Schnittstelle für Textantworten. Die Batch API nimmt sie als Endpunkt `/v1/responses` und liefert Ausgabe- und Fehlerdatei.
- **Message Batches API**: Anthropics Schnittstelle für Batches der Messages API. Sie nimmt die Anfragen als Liste (`custom_id` und `params`) statt als hochgeladene JSONL-Datei, liefert die Ergebnisse erst, wenn der Batch endet, und kennt keinen Namen für den Batch.
- **Prompt-Cache** (Claude): explizites Caching mit einer Cache-Marke (`cache_control`) auf einem Block: Sie gilt für den Prefix bis dorthin. Schreiben kostet einen Aufschlag, Lesen ist günstiger, Treffer sind in einem Batch nicht garantiert.
- **Prefix**: der gemeinsame Anfang zweier Anfragen. Implizites Caching greift darauf.
- **Implizites Caching**: Google erkennt gleiche Anfänge automatisch und berechnet sie günstiger. Keine Zusage.
- **Explizites Caching**: man legt selbst einen Cache an und referenziert ihn. Garantiert die Ersparnis, für Carbon und Argon nicht verfügbar.
- **Long Decode**: automatische Fortsetzung über mehrere Teilanfragen, wenn die Ausgabe das Limit pro Anfrage überschreitet. Im Hintergrund-Modus setzen Googles Server die Antwort fort (Schritte zu je 64K Token). Im Batch gibt es das nicht.
- **Hintergrund-Interaktion** (Background Execution): eine Anfrage der Interactions API mit `background=true`. Sie läuft bei Google bis zu 24 Stunden und wird über ihre ID abgefragt oder abgebrochen.
- **Runde**: ein früherer Prompt samt deiner Antwort dazu. Ein Gesprächsverlauf besteht aus Runden (Abschnitt 7).
- **Fragment**: ein Streamlit-Abschnitt, der sich allein neu ausführen kann (hier für die automatische Statusprüfung).
- **Preisdatei**: die optionale Datei `conf/prices.toml`, die Preise der eingebauten Tabelle ändert oder Modelle ergänzt (Abschnitt 6.6).
- **Kostenschätzung**: die Kosten eines Laufs, aus den Token der Antworten und den Preisen der Tabelle berechnet, mit dem Preisstand des Starttags (Abschnitt 4). Keine Abrechnung.
- **Klartext**: der Text einer Antwort ohne Markdown-Zeichen, so wie man ihn am Bildschirm liest. Das Symbol „Antwort als Text kopieren“ legt ihn in die Zwischenablage (Issue #35, `plain_text()`, Abschnitt 4).
- **Komponente** (Streamlit Custom Component v2): ein Baustein mit eigenem HTML, CSS und JavaScript, den Streamlit ohne iframe in die Seite setzt. Hier ist der Kopierknopf eine (`copy_button()`).
