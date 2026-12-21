"""Read-only, user-owned Microsoft Graph connection for a staged Outlook folder."""

import hashlib
import hmac
import json
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal
from urllib.parse import quote, urlsplit
from uuid import UUID

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from app.sources import Incoming

GRAPH = "https://graph.microsoft.com/v1.0"
AUTHORITY = "https://login.microsoftonline.com"
SCOPES = "https://graph.microsoft.com/Mail.Read https://graph.microsoft.com/User.Read offline_access"
FOLDER = "MEP Orders"
PAGE_SIZE = 50
MAX_RESPONSE = 2 * 1024 * 1024


class OutlookError(ValueError):
    """Fixed diagnostic only: do not expose credentials, mail or API response bodies."""


def identifier(value: Any) -> str:
    if (
        not isinstance(value, str)
        or not 1 <= len(value) <= 1024
        or value in {".", ".."}
        or not value.isascii()
        or any(ord(char) < 33 or ord(char) > 126 for char in value)
    ):
        raise OutlookError("Invalid Outlook identifier.")
    return value


def uuid_string(value: str) -> str:
    try:
        return str(UUID(value))
    except (ValueError, AttributeError, TypeError):
        raise OutlookError(
            "Use the application or tenant ID from Microsoft Entra."
        ) from None


def tenant_name(value: str) -> str:
    return (
        value
        if value in {"common", "organizations", "consumers"}
        else uuid_string(value)
    )


class OutlookAccount(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    version: Literal[1] = 1
    client_id: str
    tenant: str
    account_id: str = Field(repr=False)
    refresh_token: str = Field(min_length=1, max_length=64_000, repr=False)

    @field_validator("client_id")
    @classmethod
    def validate_client(cls, value: str) -> str:
        return uuid_string(value)

    @field_validator("tenant")
    @classmethod
    def validate_tenant(cls, value: str) -> str:
        return tenant_name(value)

    @field_validator("account_id")
    @classmethod
    def validate_account(cls, value: str) -> str:
        return identifier(value)


@dataclass(frozen=True)
class DeviceCode:
    user_code: str
    device_code: str = field(repr=False)
    verification_uri: str
    interval: int
    expires_at: float


@dataclass(frozen=True)
class Tokens:
    access: str = field(repr=False)
    refresh: str = field(repr=False)


@dataclass(frozen=True)
class Preview:
    id: str
    subject: str = field(repr=False)
    sender: str = field(repr=False)
    received: str


@dataclass(frozen=True)
class Inbox:
    account_id: str = field(repr=False)
    folder_id: str = field(repr=False)
    messages: tuple[Preview, ...]
    has_more: bool


def _token(value: Any) -> str:
    if (
        not isinstance(value, str)
        or not 1 <= len(value) <= 64_000
        or not value.isascii()
        or any(ord(char) < 33 or ord(char) > 126 for char in value)
    ):
        raise OutlookError("Invalid Microsoft token response.")
    return value


def _integer(value: Any, minimum: int, maximum: int) -> int:
    if type(value) is not int or not minimum <= value <= maximum:
        raise OutlookError("Invalid Microsoft authorization response.")
    return value


class OutlookClient:
    """Fixed Microsoft endpoints, bounded responses and explicit device authorization."""

    def __init__(self, http: httpx.Client, client_id: str, tenant: str) -> None:
        self.http = http
        self.client_id = uuid_string(client_id)
        self.tenant = tenant_name(tenant)
        self.auth_url = f"{AUTHORITY}/{self.tenant}/oauth2/v2.0"

    def _json(self, method: str, url: str, **kwargs: Any) -> tuple[int, dict]:
        try:
            with self.http.stream(
                method, url, follow_redirects=False, timeout=20, **kwargs
            ) as response:
                if response.status_code == 429:
                    raise OutlookError(
                        "Microsoft is rate limiting requests. Try again later."
                    )
                if response.status_code >= 500 or 300 <= response.status_code < 400:
                    raise OutlookError(
                        "Microsoft service unavailable or unexpected redirect."
                    )
                body = bytearray()
                for chunk in response.iter_bytes():
                    body.extend(chunk)
                    if len(body) > MAX_RESPONSE:
                        raise OutlookError(
                            "Microsoft response exceeded the size limit."
                        )
                payload = json.loads(body)
                if not isinstance(payload, dict):
                    raise OutlookError("Invalid Microsoft response.")
                return response.status_code, payload
        except (httpx.HTTPError, UnicodeError, json.JSONDecodeError):
            raise OutlookError("Could not read the Microsoft response.") from None

    def begin(self) -> DeviceCode:
        status, data = self._json(
            "POST",
            self.auth_url + "/devicecode",
            data={"client_id": self.client_id, "scope": SCOPES},
        )
        if status != 200:
            raise OutlookError(
                "Microsoft authorization could not start. Check app registration."
            )
        user_code = data.get("user_code")
        uri = data.get("verification_uri")
        if (
            not isinstance(user_code, str)
            or not re.fullmatch(r"[A-Za-z0-9-]{4,32}", user_code)
            or uri
            not in {
                "https://microsoft.com/devicelogin",
                "https://www.microsoft.com/devicelogin",
            }
        ):
            raise OutlookError("Unrecognized Microsoft device authorization response.")
        return DeviceCode(
            user_code=user_code,
            device_code=_token(data.get("device_code")),
            verification_uri=uri,
            interval=_integer(data.get("interval", 5), 1, 60),
            expires_at=time.monotonic() + _integer(data.get("expires_in"), 1, 1800),
        )

    @staticmethod
    def _tokens(data: dict, previous: str | None = None) -> Tokens:
        scope = data.get("scope")
        if not isinstance(scope, str) or not {"mail.read", "user.read"} <= {
            item.removeprefix("https://graph.microsoft.com/")
            for item in scope.lower().split()
        }:
            raise OutlookError(
                "Microsoft did not grant the required delegated permissions."
            )
        if str(data.get("token_type", "")).lower() != "bearer":
            raise OutlookError("Invalid Microsoft token type.")
        return Tokens(
            access=_token(data.get("access_token")),
            refresh=_token(data.get("refresh_token", previous)),
        )

    def authorize(self, code: DeviceCode, cancel: threading.Event) -> Tokens:
        interval = code.interval
        while time.monotonic() < code.expires_at:
            if cancel.wait(min(interval, max(0, code.expires_at - time.monotonic()))):
                break
            if time.monotonic() >= code.expires_at:
                break
            status, data = self._json(
                "POST",
                self.auth_url + "/token",
                data={
                    "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                    "client_id": self.client_id,
                    "device_code": code.device_code,
                },
            )
            if cancel.is_set():
                break
            if status == 200:
                return self._tokens(data)
            if data.get("error") == "authorization_pending":
                continue
            if data.get("error") == "slow_down":
                interval += 5
                continue
            raise OutlookError("Microsoft sign-in was declined, expired or blocked.")
        raise OutlookError("Microsoft sign-in stopped or expired.")

    def refresh(self, account: OutlookAccount) -> Tokens:
        if (self.client_id, self.tenant) != (account.client_id, account.tenant):
            raise OutlookError("Microsoft account configuration has changed.")
        status, data = self._json(
            "POST",
            self.auth_url + "/token",
            data={
                "grant_type": "refresh_token",
                "client_id": self.client_id,
                "refresh_token": account.refresh_token,
                "scope": SCOPES,
            },
        )
        if status != 200:
            raise OutlookError(
                "Microsoft authorization expired or was revoked. Connect again."
            )
        return self._tokens(data, account.refresh_token)

    def _get(self, access: str, path: str, **params: str) -> dict:
        status, data = self._json(
            "GET",
            GRAPH + path,
            params=params,
            headers={
                "Authorization": "Bearer " + _token(access),
                "Prefer": 'IdType="ImmutableId", outlook.body-content-type="text"',
            },
        )
        if status != 200:
            raise OutlookError(
                "Microsoft Graph read failed. Check permissions and folder."
            )
        return data

    def account_id(self, access: str) -> str:
        return identifier(self._get(access, "/me", **{"$select": "id"}).get("id"))

    @staticmethod
    def _items(data: dict, limit: int) -> list[dict]:
        items = data.get("value")
        if (
            not isinstance(items, list)
            or len(items) > limit
            or not all(isinstance(item, dict) for item in items)
        ):
            raise OutlookError("Invalid Microsoft Graph collection.")
        return items

    def inbox(self, access: str, expected_account: str) -> Inbox:
        if self.account_id(access) != expected_account:
            raise OutlookError("The Microsoft account changed. Connect again.")
        # Deliberately only a root-level dedicated folder. Never enumerate message
        # bodies across the mailbox or follow arbitrary server-supplied links.
        folders = self._get(
            access,
            "/me/mailFolders",
            **{
                "$select": "id,displayName",
                "$filter": f"displayName eq '{FOLDER}'",
                "$top": "100",
            },
        )
        matches = [
            identifier(item.get("id"))
            for item in self._items(folders, 100)
            if item.get("displayName") == FOLDER
        ]
        if len(matches) != 1 or folders.get("@odata.nextLink"):
            raise OutlookError(
                "Create one visible root folder named MEP Orders in Outlook."
            )
        folder = matches[0]
        data = self._get(
            access,
            f"/me/mailFolders/{quote(folder, safe='')}/messages",
            **{
                "$select": "id,subject,from,receivedDateTime",
                "$orderby": "receivedDateTime desc",
                "$top": str(PAGE_SIZE),
            },
        )
        previews = []
        for item in self._items(data, PAGE_SIZE):
            try:
                subject = item.get("subject") or "(no subject)"
                sender = item["from"]["emailAddress"]["address"]
                received = item["receivedDateTime"]
                if not all(
                    isinstance(value, str) for value in (subject, sender, received)
                ):
                    raise ValueError
                previews.append(
                    Preview(
                        identifier(item.get("id")),
                        subject[:200],
                        sender[:200],
                        received[:64],
                    )
                )
            except (TypeError, KeyError, ValueError):
                # Skip entries with missing metadata, never substitute a sender.
                continue
        return Inbox(
            expected_account, folder, tuple(previews), bool(data.get("@odata.nextLink"))
        )

    def selected_messages(
        self,
        access: str,
        inbox: Inbox,
        selected: tuple[str, ...],
        *,
        cancel: threading.Event | None = None,
    ) -> list[Incoming]:
        if (
            not selected
            or len(selected) > PAGE_SIZE
            or len(set(selected)) != len(selected)
        ):
            raise OutlookError("Select between one and fifty distinct messages.")
        if not set(selected) <= {item.id for item in inbox.messages}:
            raise OutlookError("Select messages from the current Outlook preview.")
        if self.account_id(access) != inbox.account_id:
            raise OutlookError("The Microsoft account changed. Connect again.")
        messages = []
        for mid in selected:
            if cancel is not None and cancel.is_set():
                raise OutlookError("Outlook operation cancelled.")
            data = self._get(
                access,
                f"/me/messages/{quote(mid, safe='')}",
                **{"$select": "id,parentFolderId,from,receivedDateTime,uniqueBody"},
            )
            if data.get("id") != mid or data.get("parentFolderId") != inbox.folder_id:
                raise OutlookError(
                    "A selected message moved or changed. Refresh the preview."
                )
            messages.append(self._incoming(data, inbox.account_id))
        return messages

    @staticmethod
    def _incoming(data: dict, account_id: str) -> Incoming:
        try:
            body = data["uniqueBody"]
            if body["contentType"].lower() != "text":
                raise ValueError
            text = body["content"]
            sender = data["from"]["emailAddress"]["address"]
            timestamp = datetime.fromisoformat(data["receivedDateTime"])
            if (
                timestamp.tzinfo is None
                or not isinstance(sender, str)
                or not sender.strip()
                or not isinstance(text, str)
                or not text.strip()
            ):
                raise ValueError
            identity = hashlib.sha256(account_id.encode()).hexdigest()
            mid = hashlib.sha256(
                (account_id + "\x00" + identifier(data["id"])).encode()
            ).hexdigest()
            # Scope by mailbox and channel so identical names in other sources
            # or accounts cannot accidentally share an order lifecycle.
            return Incoming(
                id=f"outlook:{mid}",
                sender=f"outlook:{identity}:{sender.strip().lower()}",
                text=text,
                timestamp=int(timestamp.timestamp()),
            )
        except (
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            OverflowError,
            ValidationError,
        ):
            raise OutlookError(
                "A selected email has missing, unsupported or oversized content."
            ) from None


def submit_messages(
    local: httpx.Client,
    address: str,
    secret: str,
    messages: list[Incoming],
    *,
    cancel: threading.Event | None = None,
) -> int:
    """Use the existing signed local desktop ingress; each send is idempotent."""
    parsed = urlsplit(address)
    if (
        parsed.scheme != "http"
        or parsed.hostname != "127.0.0.1"
        or parsed.username is not None
        or parsed.password is not None
        or parsed.port is None
        or parsed.path not in ("", "/")
        or parsed.query
        or parsed.fragment
    ):
        raise OutlookError("Outlook import must target the local desktop service.")
    count = 0
    for message in messages:
        if cancel is not None and cancel.is_set():
            raise OutlookError(
                f"Local import cancelled after {count} accepted messages; retry the selection safely."
            )
        body = json.dumps(
            {"messages": [message.model_dump()]}, ensure_ascii=False
        ).encode()
        if len(body) > 1_000_000:
            raise OutlookError("A selected email exceeds the local ingestion limit.")
        signature = (
            "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        )
        try:
            response = local.post(
                address.rstrip("/") + "/ingest/desktop",
                content=body,
                headers={
                    "Content-Type": "application/json",
                    "X-Source-Signature": signature,
                },
                timeout=20,
                follow_redirects=False,
            )
            if response.status_code != 200 or response.json() != {"status": "ok"}:
                raise OutlookError(
                    "The local service did not accept the selected email."
                )
        except (httpx.HTTPError, ValueError):
            raise OutlookError(
                f"Local import interrupted after {count} accepted messages; retry the selection safely."
            ) from None
        count += 1
    return count
