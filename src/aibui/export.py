"""Der Markdown-Export der Ergebnisse eines Eintrags (Issue #63), ohne Streamlit. views.show_rows() reicht den Text an
den Knopf „Ergebnisse als Markdown“ weiter."""
from .records import Row


def results_markdown(rows: list[Row]):
    """Alle Zeilen als ein Markdown-Text: je Zeile eine Überschrift mit dem Schlüssel, der Prompt und darunter die
    Antwort, bei einer Zeile ohne Antwort der Fehler (nur Dateien: nichts). Die Abschnitte trennt eine Leerzeile. Ohne
    Zeilen ein leerer Text."""
    return "\n\n".join(f"## {r['key']}\n\n**Prompt:** {r['prompt']}\n\n{r['text'] or r['error'] or ''}" for r in rows)
