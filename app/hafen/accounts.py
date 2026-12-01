"""AnchorLoad credentials are scoped to this Windows user."""
import json
import sys


class Accounts:
    # Other supported platforms keep accounts in memory for the active process.
    session = {}

    def load(self, service):
        if sys.platform != "win32":
            return self.session.get(service, ("", ""))
        import pywintypes
        import win32cred
        try:
            record = win32cred.CredRead("AnchorLoad/" + service, win32cred.CRED_TYPE_GENERIC)
        except pywintypes.error as exc:
            if exc.winerror == 1168:
                return "", ""
            raise
        return tuple(json.loads(record["CredentialBlob"].decode("utf-8")))

    def save(self, service, username, secret):
        if sys.platform != "win32":
            self.session[service] = username, secret
            return
        import win32cred
        win32cred.CredWrite({
            "Type": win32cred.CRED_TYPE_GENERIC, "TargetName": "AnchorLoad/" + service,
            "UserName": service, "Persist": win32cred.CRED_PERSIST_LOCAL_MACHINE,
            "CredentialBlob": json.dumps([username, secret], ensure_ascii=False).encode("utf-8"),
        })

    def remove(self, service):
        if sys.platform != "win32":
            self.session.pop(service, None)
            return
        import pywintypes
        import win32cred
        try:
            win32cred.CredDelete("AnchorLoad/" + service, win32cred.CRED_TYPE_GENERIC)
        except pywintypes.error as exc:
            if exc.winerror != 1168:
                raise
