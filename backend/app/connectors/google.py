"""The few calls to Google that a read-only folder sync needs. Addresses are fixed; nothing a person types becomes one."""

import asyncio
import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx

from app.core.settings import Settings

log = logging.getLogger("app.google")
SCOPE = "https://www.googleapis.com/auth/drive.readonly"
FOLDER, SHORTCUT = "application/vnd.google-apps.folder", "application/vnd.google-apps.shortcut"
_FILE = "id,name,mimeType,parents,trashed,modifiedTime,md5Checksum,size,capabilities(canDownload),permissions(type,emailAddress,domain,allowFileDiscovery,deleted)"
TRIES = 4


class NeedsReconnect(Exception):
    """Google no longer accepts the permission: it was withdrawn or has expired."""


class AppRejected(Exception):
    """Google does not accept the client id or secret."""


class Gone(Exception):
    """The file or folder does not exist, or the account cannot see it."""


class CursorExpired(Exception):
    """The place in the list of changes is too old. The folder has to be read again."""


class TooLarge(Exception):
    pass


class Unavailable(Exception):
    """Google is overloaded or away. The job tries again later."""


@dataclass(frozen=True, slots=True)
class Grant:
    refresh_token: str
    access_token: str


def consent_url(settings: Settings, client_id: str, redirect: str, state: str, challenge: str) -> str:
    return f"{settings.google_consent_url}?" + urlencode(
        {
            "client_id": client_id,
            "redirect_uri": redirect,
            "response_type": "code",
            "scope": SCOPE,
            "state": state,
            "access_type": "offline",
            "prompt": "consent",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
    )


class GoogleDrive:
    def __init__(self, settings: Settings, client_id: str, client_secret: str, refresh_token: str = "") -> None:
        self._settings, self._id, self._secret, self._refresh = settings, client_id, client_secret, refresh_token
        self._access = ""
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(10, read=60), follow_redirects=False)
        self.pause = 1.0  # seconds before the first new try

    async def close(self) -> None:
        await self._client.aclose()

    # ----- Permission -----

    async def _token(self, form: dict[str, str]) -> dict[str, Any]:
        try:
            r = await self._client.post(
                self._settings.google_token_url, data=form | {"client_id": self._id, "client_secret": self._secret}
            )
        except httpx.HTTPError as exc:
            raise Unavailable(type(exc).__name__) from None
        if r.status_code >= 500 or r.status_code == 429:
            raise Unavailable(str(r.status_code))
        body: dict[str, Any] = r.json() if "json" in r.headers.get("content-type", "") else {}
        if r.is_error:
            error = str(body.get("error"))
            if error in ("invalid_client", "unauthorized_client", "redirect_uri_mismatch"):
                raise AppRejected(error)
            raise NeedsReconnect(error)
        return body

    async def exchange(self, code: str, verifier: str, redirect: str) -> Grant:
        form = {"grant_type": "authorization_code", "code": code, "code_verifier": verifier, "redirect_uri": redirect}
        body = await self._token(form)
        # A person can untick the box of the scope on Google's page
        if SCOPE not in str(body.get("scope", "")).split() or not body.get("refresh_token"):
            raise NeedsReconnect("scope_missing")
        self._refresh, self._access = str(body["refresh_token"]), str(body["access_token"])
        return Grant(self._refresh, self._access)

    async def _renew(self) -> None:
        self._access = str(
            (await self._token({"grant_type": "refresh_token", "refresh_token": self._refresh}))["access_token"]
        )

    async def revoke(self) -> None:
        """Best effort: the token is deleted here in any case."""
        try:
            await self._client.post(self._settings.google_revoke_url, data={"token": self._refresh})
        except httpx.HTTPError as exc:
            log.warning("could not revoke", extra={"error": type(exc).__name__})

    # ----- Calls -----

    async def _send(self, path: str, params: dict[str, str], stream: bool = False) -> httpx.Response:
        renewed = False
        for attempt in range(TRIES):
            if not self._access:
                await self._renew()
            request = self._client.build_request(
                "GET",
                f"{self._settings.google_api_url}/{path}",
                params=params,
                headers={"authorization": f"Bearer {self._access}"},
            )
            try:
                r = await self._client.send(request, stream=stream)
                if not r.is_error:
                    return r
                await r.aread()
                await r.aclose()
            except httpx.HTTPError as exc:
                if attempt + 1 == TRIES:
                    raise Unavailable(type(exc).__name__) from None
                await asyncio.sleep(self.pause * 2**attempt)
                continue
            if r.status_code == 401 and not renewed:
                renewed, self._access = True, ""
                continue
            reason = _reason(r)
            if r.status_code in (404, 410):
                raise Gone(reason)
            if r.status_code == 401:
                raise NeedsReconnect(reason)
            if reason in ("exportSizeLimitExceeded", "fileNotDownloadable", "cannotDownloadFile"):
                raise TooLarge(reason) if reason == "exportSizeLimitExceeded" else Gone(reason)
            busy = r.status_code == 429 or r.status_code >= 500 or "ateLimitExceeded" in reason
            if not busy:
                log.warning("google refused a call", extra={"status": r.status_code, "reason": reason})
                raise AppRejected(reason) if reason in ("accessNotConfigured", "SERVICE_DISABLED") else Gone(reason)
            if attempt + 1 < TRIES:
                wait = r.headers.get("retry-after", "")
                await asyncio.sleep(min(float(wait) if wait.isdigit() else self.pause * 2**attempt, 60))
        raise Unavailable("busy")

    async def _json(self, path: str, **params: str) -> dict[str, Any]:
        body: dict[str, Any] = (await self._send(path, params)).json()
        return body

    async def account(self) -> str:
        return str((await self._json("about", fields="user(emailAddress)"))["user"]["emailAddress"])

    async def file(self, file_id: str) -> dict[str, Any]:
        return await self._json(f"files/{file_id}", fields=_FILE, supportsAllDrives="true")

    async def children(self, folder_id: str) -> AsyncIterator[dict[str, Any]]:
        params = {
            "q": f"'{folder_id}' in parents and trashed = false", "fields": f"nextPageToken,incompleteSearch,files({_FILE})",
            "pageSize": "100", "supportsAllDrives": "true", "includeItemsFromAllDrives": "true",
        }  # fmt: skip
        while True:
            page = await self._json("files", **params)
            if page.get("incompleteSearch"):
                raise Unavailable("incomplete list")  # what is missing here would be deleted by mistake
            for file in page.get("files", []):
                yield file
            if not (token := page.get("nextPageToken")):
                return
            params["pageToken"] = token

    async def now(self) -> str:
        return str((await self._json("changes/startPageToken", supportsAllDrives="true"))["startPageToken"])

    async def changes(self, cursor: str) -> tuple[list[dict[str, Any]], str]:
        found: list[dict[str, Any]] = []
        while True:
            try:
                page = await self._json(
                    "changes", pageToken=cursor, pageSize="500", includeRemoved="true", supportsAllDrives="true",
                    includeItemsFromAllDrives="true", fields=f"nextPageToken,newStartPageToken,changes(fileId,removed,file({_FILE}))",
                )  # fmt: skip
            except Gone:
                raise CursorExpired from None
            found += page.get("changes", [])
            if token := page.get("newStartPageToken"):
                return found, str(token)
            cursor = str(page["nextPageToken"])

    async def download(self, file_id: str, export: str | None, target: Path, limit: int) -> None:
        path, params = (
            (f"files/{file_id}/export", {"mimeType": export})
            if export
            else (f"files/{file_id}", {"alt": "media", "supportsAllDrives": "true"})
        )
        r = await self._send(path, params, stream=True)
        size = 0
        try:
            with await asyncio.to_thread(target.open, "wb") as out:
                async for block in r.aiter_bytes(1 << 18):
                    size += len(block)
                    if size > limit:
                        raise TooLarge
                    await asyncio.to_thread(out.write, block)
        except httpx.HTTPError as exc:
            raise Unavailable(type(exc).__name__) from None
        finally:
            await r.aclose()


def _reason(r: httpx.Response) -> str:
    try:
        error = r.json()["error"]
        return str((error.get("errors") or [{}])[0].get("reason") or error.get("status") or "")
    except (ValueError, KeyError, TypeError, AttributeError, IndexError):
        return ""
