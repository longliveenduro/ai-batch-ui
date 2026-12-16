"""Ersatz für Google Drive. Nichts hier ruft das Netzwerk auf."""
from types import SimpleNamespace


class _Req:
    def __init__(self, value):
        self.value = value

    def execute(self):
        return self.value


class _DriveFiles:
    def __init__(self, drive):
        self.d = drive

    def list(self, **kwargs):
        self.d.listed.append(kwargs)
        return _Req({"files": [{"id": i, "name": n} for i, (n, mime, _) in self.d.files_by_id.items()
                               if mime == "application/pdf"]})

    def get(self, fileId, **kwargs):
        name, mime, _ = self.d.files_by_id[fileId]
        return _Req({"name": name, "mimeType": mime})

    def get_media(self, fileId, **kwargs):
        self.d.downloaded.append(fileId)
        return _Req(self.d.files_by_id[fileId][2])

    def export_media(self, fileId, mimeType):
        self.d.exported.append((fileId, mimeType))
        return _Req(self.d.files_by_id[fileId][2])


class FakeDrive:
    """Ersatz für den Drive-Dienst. files_by_id: {id: (name, mime_type, bytes)}. listed sind die Argumente der Aufrufe
    von files().list()."""

    def __init__(self, files_by_id):
        self.files_by_id = files_by_id
        self.downloaded, self.exported, self.listed = [], [], []

    def files(self):
        return _DriveFiles(self)


def install_drive(monkeypatch, home, drive):
    """Ersetzt Anmeldung und Dienst, sodass kein Browser und kein Netzwerk gebraucht wird."""
    import google.oauth2.credentials as gc
    import googleapiclient.discovery as gd
    (home / "conf").mkdir(parents=True, exist_ok=True)
    (home / "conf" / "token.json").write_text("{}")
    monkeypatch.setattr(gc.Credentials, "from_authorized_user_file",
                        staticmethod(lambda path, scopes: SimpleNamespace(valid=True)))
    monkeypatch.setattr(gd, "build", lambda *args, **kwargs: drive)
    return drive
