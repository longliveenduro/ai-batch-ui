"""Google Drive (optional): Anmeldung, Datei-ID aus einem Link, die zuletzt geänderten PDFs, PDF laden oder als PDF
exportieren."""
import logging
import re

from .config import CONF_DIR, CREDENTIALS_FILE, SCOPES, TOKEN_FILE

log = logging.getLogger(__name__)


def drive_service():
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    creds = None
    if TOKEN_FILE.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)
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
        CONF_DIR.mkdir(parents=True, exist_ok=True)
        TOKEN_FILE.write_text(creds.to_json())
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
