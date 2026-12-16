"""Google Drive (optional): Anmeldung, Datei-ID aus einem Link, die zuletzt geänderten PDFs, PDF laden oder als PDF
exportieren."""
import json
import logging
import re

from .config import CONF_DIR, CREDENTIALS_FILE, SCOPES, TOKEN_FILE
from .history import set_aside, write_json
from .logs import error_text

log = logging.getLogger(__name__)


def _stored_credentials(credentials_cls):
    """Die gespeicherte Anmeldung aus conf/token.json oder None, wenn es keine brauchbare gibt. Eine beschädigte Datei
    (abgeschnitten, leer, kein UTF-8, Token im falschen Format: alles ValueError) wird mit set_aside() in conf/
    gesichert und gemeldet, dann geht es weiter wie ohne Token: mit einer neuen Anmeldung im Browser. Das Protokoll
    nennt nie den Inhalt, nur den Grund (Issue #112)."""
    if not TOKEN_FILE.exists():
        return None
    try:
        return credentials_cls.from_authorized_user_file(str(TOKEN_FILE), SCOPES)
    except ValueError as err:
        backup = set_aside(TOKEN_FILE)
        log.warning("Die Drive-Anmeldung %s ist beschädigt (%s). Sie wurde als %s gesichert, die Anmeldung im Browser "
                    "startet neu.", TOKEN_FILE.name, error_text(err), backup.name)
        return None


def drive_service():
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    creds = _stored_credentials(Credentials)
    if not creds or not creds.valid:
        try:
            if not (creds and creds.expired and creds.refresh_token):
                raise RefreshError("kein gültiger Login")
            creds.refresh(Request())
        except RefreshError as err:  # keine, abgelaufene oder widerrufene Freigabe (z. B. nach 7 Tagen im Testmodus)
            if not CREDENTIALS_FILE.exists():
                raise FileNotFoundError(
                    f"credentials.json fehlt. Lege sie nach {CONF_DIR} (Anleitung oben im Skript).") from err
            creds = InstalledAppFlow.from_client_secrets_file(str(CREDENTIALS_FILE), SCOPES).run_local_server(port=0)
        write_json(TOKEN_FILE, json.loads(creds.to_json()))  # atomar: scheitert es, bleibt die alte token.json
    return build("drive", "v3", credentials=creds)


def drive_id(text):
    m = re.search(r"/d/([\w-]{20,})|[?&]id=([\w-]{20,})", text)
    return (m.group(1) or m.group(2)) if m else text.strip()


def recent_pdfs():
    """Die 50 zuletzt geänderten PDFs in Drive (ohne Papierkorb, auch aus geteilten Ablagen) als {Anzeigename:
    Datei-ID}. Der Anzeigename ist der Dateiname mit den ersten sechs Zeichen der ID („Buch.pdf [1a2b3c]“), damit
    gleiche Namen unterscheidbar bleiben."""
    res = drive_service().files().list(
        q="mimeType='application/pdf' and trashed=false", orderBy="modifiedTime desc",
        pageSize=50, fields="files(id,name)", supportsAllDrives=True, includeItemsFromAllDrives=True,
    ).execute()
    return {f"{f['name']} [{f['id'][:6]}]": f["id"] for f in res["files"]}


def drive_fetch(file_id):
    svc = drive_service()
    meta = svc.files().get(fileId=file_id, fields="name,mimeType", supportsAllDrives=True).execute()
    mime, name = meta["mimeType"], meta["name"]
    log.info("Drive: lade „%s“ (%s)", name, mime)
    if mime.startswith("application/vnd.google-apps"):  # Docs, Slides usw. werden als PDF exportiert
        data = svc.files().export_media(fileId=file_id, mimeType="application/pdf").execute()
    elif mime == "application/pdf":
        data = svc.files().get_media(fileId=file_id, supportsAllDrives=True).execute()
    else:
        raise ValueError(f"„{name}“ ist kein PDF (Typ: {mime}).")
    log.info("Drive: „%s“ geladen (%d Byte)", name, len(data))
    return (name if name.lower().endswith(".pdf") else name + ".pdf"), data
