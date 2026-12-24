"""Stands in for Google: consent, tokens and the calls of the Drive API this product makes. Also used by the browser tests.

It checks what Google checks: client id and secret, redirect address, proof key, one use per code, scope and access token.
"""

import base64
import hashlib
import json
import re
import secrets
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

SCOPE = "https://www.googleapis.com/auth/drive.readonly"
FOLDER = "application/vnd.google-apps.folder"
CLIENT, SECRET, ACCOUNT = "123-abc.apps.googleusercontent.com", "GOCSPX-test-secret", "olga@drive.test"


class Drive:
    def __init__(self) -> None:
        self.files: dict[str, dict[str, Any]] = {}
        self.data: dict[str, bytes] = {}
        self.log: list[dict[str, Any]] = []
        self.codes: dict[str, dict[str, str]] = {}
        self.access: set[str] = set()
        self.refresh: set[str] = set()
        self.calls: list[str] = []
        self.fail: list[tuple[int, str]] = []  # the next answers of the Drive API
        self.scope, self.page, self.oldest = SCOPE, 2, 0
        self.put("rootfolder01", "Contracts", FOLDER, parent="outside00001")

    def put(
        self, file_id: str, name: str, mime: str = "text/plain", data: bytes = b"", parent: str = "rootfolder01",
        people: tuple[str, ...] = (), **more: Any,
    ) -> str:  # fmt: skip
        permissions = [{"type": "user", "emailAddress": p} for p in (ACCOUNT, *people)]
        file = {
            "id": file_id, "name": name, "mimeType": mime, "parents": [parent], "trashed": False, "permissions": permissions,
            "modifiedTime": f"2026-12-24T10:00:{len(self.log) % 60:02d}.{len(self.log):03d}Z", "capabilities": {"canDownload": True},
        }  # fmt: skip
        if not mime.startswith("application/vnd.google-apps"):
            file |= {"md5Checksum": hashlib.md5(data).hexdigest(), "size": str(len(data))}  # noqa: S324 - what Google sends
        self.files[file_id], self.data[file_id] = file | more, data
        self.log.append({"fileId": file_id})
        return file_id

    def change(self, file_id: str, **more: Any) -> None:
        self.files[file_id] |= more
        self.log.append({"fileId": file_id})

    def remove(self, file_id: str) -> None:
        del self.files[file_id]
        self.log.append({"fileId": file_id, "removed": True})

    def share(self, file_id: str, *permissions: dict[str, Any]) -> None:
        self.change(file_id, permissions=[{"type": "user", "emailAddress": ACCOUNT}, *permissions])


class Handler(BaseHTTPRequestHandler):
    drive: Drive

    def _send(self, status: int, body: object, kind: str = "application/json", **headers: str) -> None:
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        for name, value in {"content-type": kind, "content-length": str(len(data)), **headers}.items():
            self.send_header(name.replace("_", "-"), value)
        self.end_headers()
        self.wfile.write(data)

    def _error(self, status: int, reason: str) -> None:
        self._send(status, {"error": {"code": status, "errors": [{"reason": reason}]}})

    def do_POST(self) -> None:
        form = {
            k: v[0] for k, v in parse_qs(self.rfile.read(int(self.headers.get("content-length", 0))).decode()).items()
        }
        d, path = self.drive, urlsplit(self.path).path
        if path == "/revoke":
            d.calls.append("revoke")
            d.refresh.discard(form["token"])
            return self._send(200, {})
        if form.get("client_id") != CLIENT or form.get("client_secret") != SECRET:
            return self._send(401, {"error": "invalid_client"})
        if form["grant_type"] == "refresh_token":
            if form["refresh_token"] not in d.refresh:
                return self._send(400, {"error": "invalid_grant"})
            token = secrets.token_hex(8)
            d.access.add(token)
            return self._send(
                200, {"access_token": token, "expires_in": 3599, "scope": d.scope, "token_type": "Bearer"}
            )
        asked = d.codes.pop(form["code"], None)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest()).rstrip(b"=")
        if not asked or asked["redirect_uri"] != form["redirect_uri"] or asked["code_challenge"] != challenge.decode():
            return self._send(400, {"error": "invalid_grant"})
        token, refresh = secrets.token_hex(8), "1//" + secrets.token_hex(8)
        d.access.add(token)
        d.refresh.add(refresh)
        body = {"access_token": token, "refresh_token": refresh, "scope": d.scope, "token_type": "Bearer"}
        return self._send(200, body)

    def do_GET(self) -> None:
        url, d = urlsplit(self.path), self.drive
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        if url.path == "/consent":  # agrees at once
            ok = q["client_id"] == CLIENT and q["scope"] == SCOPE and q["access_type"] == "offline"
            code = secrets.token_hex(8)
            d.codes[code] = q
            answer = {"state": q["state"], **({"code": code, "scope": SCOPE} if ok else {"error": "access_denied"})}
            return self._send(302, b"", location=f"{q['redirect_uri']}?{urlencode(answer)}")
        path = url.path.removeprefix("/drive/v3")
        d.calls.append(path)
        if self.headers.get("authorization", "").removeprefix("Bearer ") not in d.access:
            return self._error(401, "authError")
        if d.fail:
            return self._error(*d.fail.pop(0))
        if path == "/about":
            return self._send(200, {"user": {"emailAddress": ACCOUNT}})
        if path == "/changes/startPageToken":
            return self._send(200, {"startPageToken": str(len(d.log))})
        if path == "/changes":
            at = int(q["pageToken"])
            if at < d.oldest:
                return self._error(410, "pageTokenExpired")
            part = d.log[at : at + d.page]
            changes = [
                c | ({"file": d.files[c["fileId"]]} if c["fileId"] in d.files else {"removed": True}) for c in part
            ]
            more = at + d.page < len(d.log)
            return self._send(
                200, {"changes": changes, ("nextPageToken" if more else "newStartPageToken"): str(at + len(part))}
            )
        if path == "/files":
            parent = re.match(r"'(.+)' in parents and trashed = false$", q["q"])[1]  # type: ignore[index]
            if parent not in d.files:
                return self._error(404, "notFound")
            found = [f for f in d.files.values() if parent in f["parents"] and not f["trashed"]]
            at = int(q.get("pageToken", 0))
            page: dict[str, Any] = {"files": found[at : at + d.page]}
            return self._send(200, page | ({"nextPageToken": str(at + d.page)} if at + d.page < len(found) else {}))
        file_id = path.split("/")[2]
        if file_id not in d.files:
            return self._error(404, "notFound")
        if path.endswith("/export") or q.get("alt") == "media":
            return self._send(200, d.data[file_id], "application/octet-stream")
        return self._send(200, d.files[file_id])

    def log_message(self, *_: object) -> None: ...


def serve(port: int = 0) -> tuple[Drive, ThreadingHTTPServer]:
    drive = Drive()
    server = ThreadingHTTPServer(("127.0.0.1", port), type("Bound", (Handler,), {"drive": drive}))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return drive, server


def settings(server: ThreadingHTTPServer) -> dict[str, str]:
    base = f"http://127.0.0.1:{server.server_address[1]}"
    return {
        "google_consent_url": f"{base}/consent", "google_token_url": f"{base}/token", "google_revoke_url": f"{base}/revoke",
        "google_api_url": f"{base}/drive/v3", "secrets_key": "ab" * 32,
    }  # fmt: skip


if __name__ == "__main__":  # for the browser tests: a folder with a readable, an unsupported and a damaged file
    shown, _ = serve(int(sys.argv[1]))
    shown.put("file00000001", "Lease.txt", data=b"Termination needs three months of notice. The house has a garden.")
    shown.put("file00000002", "Holiday.mp4", "video/mp4", b"\x00\x01")
    shown.put("file00000003", "Broken.pdf", "application/pdf", b"not a pdf")
    threading.Event().wait()
