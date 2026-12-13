"""Der Kopierknopf unter jeder Antwort (Issue #35, eigenes Modul seit Issue #63): ein Symbol, das eine Antwort als
Klartext in die Zwischenablage kopiert. copy_button() zeichnet es als Komponente (st.components.v2) aus COPY_HTML,
COPY_CSS und COPY_JS, copy_component() meldet sie einmal je Prozess an."""
import streamlit as st

from .plaintext import plain_text

COPY_TITLE, COPY_DONE, COPY_FAILED = "Antwort als Text kopieren", "Kopiert", "Kopieren nicht möglich"
COPY_HTML = f"""
<button type="button" class="copy" title="{COPY_TITLE}" aria-label="{COPY_TITLE}"
        data-title="{COPY_TITLE}" data-done="{COPY_DONE}" data-failed="{COPY_FAILED}">
  <svg class="icon-copy" viewBox="0 0 24 24" aria-hidden="true">
    <path d="M16 1H4c-1.1 0-2 .9-2 2v14h2V3h12V1z
             m3 4H8c-1.1 0-2 .9-2 2v14c0 1.1.9 2 2 2h11c1.1 0 2-.9 2-2V7c0-1.1-.9-2-2-2z
             m0 16H8V7h11v14z"/>
  </svg>
  <svg class="icon-done" viewBox="0 0 24 24" aria-hidden="true">
    <path d="M9 16.17 4.83 12l-1.42 1.41L9 19 21 7l-1.41-1.41z"/>
  </svg>
</button>
"""  # Symbole: Material Icons „content_copy“ und „check“ (Apache-Lizenz), wie sie Streamlit selbst zeigt
COPY_CSS = """
button.copy { all: unset; box-sizing: border-box; display: inline-flex; align-items: center; justify-content: center;
  width: 2rem; height: 2rem; border-radius: var(--st-button-radius, 0.5rem); cursor: pointer;
  color: var(--st-text-color); opacity: .65; font-family: var(--st-font, sans-serif); }
button.copy:hover { background: var(--st-secondary-background-color); opacity: 1; }
button.copy:focus-visible { outline: 2px solid var(--st-primary-color); outline-offset: 1px; }
svg { width: 1.1rem; height: 1.1rem; fill: currentColor; }
.icon-done { display: none; color: var(--st-green-color, currentColor); }
button.copy.done { opacity: 1; }
button.copy.done .icon-copy { display: none; }
button.copy.done .icon-done { display: inline; }
"""
COPY_JS = """
export default function (component) {
  const { data, parentElement } = component;
  const button = parentElement.querySelector("button.copy");
  let timer = null;

  async function write(text) {
    try {
      await navigator.clipboard.writeText(text);  // nur Klartext, keine Formatierung
      return true;
    } catch (error) {  // etwa über http im Netzwerk: dort gibt es die Zwischenablage-API nicht
      const area = document.createElement("textarea");
      area.value = text;
      area.style.cssText = "position:fixed;top:0;left:0;opacity:0";
      document.body.appendChild(area);
      area.select();
      try { return document.execCommand("copy"); } catch (e) { return false; } finally { area.remove(); }
    }
  }

  function say(text) {
    button.title = text;
    button.setAttribute("aria-label", text);
  }

  button.onclick = async () => {
    const ok = await write(data.text);
    button.classList.toggle("done", ok);
    say(ok ? button.dataset.done : button.dataset.failed);
    clearTimeout(timer);
    timer = setTimeout(() => { button.classList.remove("done"); say(button.dataset.title); }, 2000);
  };
  return () => clearTimeout(timer);
}
"""


@st.cache_resource
def copy_component():
    """Der Kopierknopf als Komponente (st.components.v2). Sie wird einmal angemeldet und nicht bei jedem Aufruf neu."""
    return st.components.v2.component("aibui_copy_text", html=COPY_HTML, css=COPY_CSS, js=COPY_JS)


def copy_button(text, key):
    """Ein Symbol, das die Antwort als Klartext in die Zwischenablage kopiert (Issue #35): den Text, den man liest,
    ohne Markdown-Zeichen (plain_text() in plaintext.py), nicht den Quelltext und ohne Formatierung. Der Text geht als
    Daten an die Komponente, nie in deren HTML oder JavaScript: Die Antwort eines Modells ist keine vertrauenswürdige
    Eingabe. key muss je Antwort verschieden sein."""
    copy_component()(key=key, data={"text": plain_text(text)}, width="content")
