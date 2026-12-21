"""Outlook adapter: mocked Microsoft and local HTTP, no real mail or credentials."""

import base64
import hashlib
import hmac
import json
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs

import httpx
import pytest
from fastapi.testclient import TestClient

from app.desktop_state import INGRESS_KEY, DesktopState, ProtectedStore
from app.main import create_app
from integrations.outlook import (
    AUTHORITY,
    SCOPES,
    DeviceCode,
    OutlookAccount,
    OutlookClient,
    OutlookError,
    submit_messages,
)
from scripts.demo import create_examples

CLIENT = "00001111-aaaa-2222-bbbb-3333cccc4444"
ACCOUNT = "synthetic-account"
ACCESS = "synthetic-access"
REFRESH = "synthetic-refresh"
SECRET = "synthetic-local-ingress-secret"
FOLDER = "synthetic-folder"


def token_response(refresh: str = REFRESH) -> dict:
    return {
        "token_type": "Bearer",
        "scope": "Mail.Read User.Read",
        "access_token": ACCESS,
        "refresh_token": refresh,
    }


class FastEvent(threading.Event):
    def __init__(self) -> None:
        super().__init__()
        self.intervals: list[float] = []

    def wait(self, timeout: float | None = None) -> bool:
        assert timeout is not None
        self.intervals.append(timeout)
        return self.is_set()


def test_device_flow_fixed_endpoints_scopes_and_polling() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        params = parse_qs(request.content.decode())
        assert request.url.host == "login.microsoftonline.com"
        assert params["client_id"] == [CLIENT]
        if request.url.path.endswith("/devicecode"):
            assert params["scope"] == [SCOPES]
            return httpx.Response(
                200,
                json={
                    "user_code": "TEST-123",
                    "device_code": "synthetic-device",
                    "verification_uri": "https://microsoft.com/devicelogin",
                    "interval": 5,
                    "expires_in": 900,
                },
            )
        assert params["device_code"] == ["synthetic-device"]
        assert params["grant_type"] == ["urn:ietf:params:oauth:grant-type:device_code"]
        if len(requests) == 2:
            return httpx.Response(400, json={"error": "authorization_pending"})
        if len(requests) == 3:
            return httpx.Response(400, json={"error": "slow_down"})
        return httpx.Response(200, json=token_response())

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        api = OutlookClient(http, CLIENT, "common")
        device = api.begin()
        event = FastEvent()
        tokens = api.authorize(device, event)
        assert tokens.access == ACCESS and tokens.refresh == REFRESH
        assert ACCESS not in repr(tokens) and REFRESH not in repr(tokens)
        assert "synthetic-device" not in repr(device)
        assert event.intervals == [5, 5, 10]


def test_reject_untrusted_verification_url_and_redirect() -> None:
    def bad(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "user_code": "TEST-123",
                "device_code": "synthetic-device",
                "verification_uri": "https://not-microsoft.invalid/devicelogin",
                "expires_in": 900,
                "interval": 5,
            },
        )

    with httpx.Client(transport=httpx.MockTransport(bad)) as http:
        with pytest.raises(OutlookError, match="Unrecognized"):
            OutlookClient(http, CLIENT, "common").begin()
    requests = []

    def redirect(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            302, headers={"Location": "https://not-microsoft.invalid"}
        )

    with httpx.Client(transport=httpx.MockTransport(redirect)) as http:
        with pytest.raises(OutlookError, match="redirect"):
            OutlookClient(http, CLIENT, "common").begin()
    assert len(requests) == 1


def test_cancelled_device_flow_never_polls() -> None:
    def fail(_request: httpx.Request) -> httpx.Response:
        pytest.fail("A cancelled flow must not contact Microsoft.")

    with httpx.Client(transport=httpx.MockTransport(fail)) as http:
        api = OutlookClient(http, CLIENT, "common")
        event = threading.Event()
        event.set()
        with pytest.raises(OutlookError, match="stopped"):
            api.authorize(
                DeviceCode(
                    "TEST-123",
                    "test-device",
                    "https://microsoft.com/devicelogin",
                    1,
                    time.monotonic() + 30,
                ),
                event,
            )


def account(refresh: str = REFRESH) -> OutlookAccount:
    return OutlookAccount(
        client_id=CLIENT, tenant="common", account_id=ACCOUNT, refresh_token=refresh
    )


def test_refresh_rotates_credentials_and_checks_destination() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == f"{AUTHORITY}/common/oauth2/v2.0/token"
        params = parse_qs(request.content.decode())
        assert params["grant_type"] == ["refresh_token"]
        assert params["refresh_token"] == [REFRESH]
        return httpx.Response(200, json=token_response("synthetic-rotated"))

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        api = OutlookClient(http, CLIENT, "common")
        assert api.refresh(account()).refresh == "synthetic-rotated"
        with pytest.raises(OutlookError, match="changed"):
            OutlookClient(http, CLIENT, "consumers").refresh(account())


def preview_item(mid: str) -> dict:
    return {
        "id": mid,
        "subject": "Synthetic order",
        "from": {"emailAddress": {"address": "test@example.invalid"}},
        "receivedDateTime": "2026-12-01T10:00:00Z",
    }


def message_item(mid: str, folder: str = FOLDER) -> dict:
    return {
        **preview_item(mid),
        "parentFolderId": folder,
        "uniqueBody": {"contentType": "text", "content": "Ponme 2 kg de patatas"},
    }


def graph_handler(
    request: httpx.Request, *, moved: bool = False, wrong_account: bool = False
) -> httpx.Response:
    assert request.method == "GET"
    assert request.url.host == "graph.microsoft.com"
    assert request.headers["Authorization"] == f"Bearer {ACCESS}"
    assert 'IdType="ImmutableId"' in request.headers["Prefer"]
    assert 'outlook.body-content-type="text"' in request.headers["Prefer"]
    path = request.url.path
    if path == "/v1.0/me":
        return httpx.Response(
            200, json={"id": "wrong-account" if wrong_account else ACCOUNT}
        )
    if path == "/v1.0/me/mailFolders":
        assert request.url.params["$filter"] == "displayName eq 'MEP Orders'"
        return httpx.Response(
            200, json={"value": [{"displayName": "MEP Orders", "id": FOLDER}]}
        )
    if path == f"/v1.0/me/mailFolders/{FOLDER}/messages":
        assert request.url.params["$select"] == "id,subject,from,receivedDateTime"
        return httpx.Response(
            200,
            json={
                "value": [preview_item("mid-one"), preview_item("mid-two")],
                "@odata.nextLink": "https://not-microsoft.invalid/never-follow",
            },
        )
    if path == "/v1.0/me/messages/mid-one":
        assert (
            request.url.params["$select"]
            == "id,parentFolderId,from,receivedDateTime,uniqueBody"
        )
        return httpx.Response(
            200, json=message_item("mid-one", "other-folder" if moved else FOLDER)
        )
    pytest.fail("Unexpected Microsoft request: " + path)


def test_only_selected_body_read_stable_dedup_and_mailbox_isolation() -> None:
    with httpx.Client(transport=httpx.MockTransport(graph_handler)) as http:
        api = OutlookClient(http, CLIENT, "common")
        inbox = api.inbox(ACCESS, ACCOUNT)
        assert inbox.has_more and len(inbox.messages) == 2
        selected = api.selected_messages(ACCESS, inbox, ("mid-one",))
        assert len(selected) == 1
        assert selected[0].text == "Ponme 2 kg de patatas"
        assert selected[0].id.startswith("outlook:")
        assert selected[0] == api.selected_messages(ACCESS, inbox, ("mid-one",))[0]
        other = api._incoming(message_item("mid-one"), "another-account")
        assert other.id != selected[0].id and other.sender != selected[0].sender
        with pytest.raises(OutlookError, match="current Outlook preview"):
            api.selected_messages(ACCESS, inbox, ("unlisted-id",))


def test_changed_folder_or_account_is_rejected() -> None:
    with httpx.Client(
        transport=httpx.MockTransport(lambda r: graph_handler(r, moved=True))
    ) as http:
        api = OutlookClient(http, CLIENT, "common")
        inbox = api.inbox(ACCESS, ACCOUNT)
        with pytest.raises(OutlookError, match="moved"):
            api.selected_messages(ACCESS, inbox, ("mid-one",))
    with httpx.Client(
        transport=httpx.MockTransport(lambda r: graph_handler(r, wrong_account=True))
    ) as http:
        with pytest.raises(OutlookError, match="account changed"):
            OutlookClient(http, CLIENT, "common").inbox(ACCESS, ACCOUNT)


@pytest.mark.parametrize(
    "body",
    [
        {"contentType": "html", "content": "<p>text</p>"},
        {"contentType": "text", "content": " "},
        {"contentType": "text", "content": "x" * 100_001},
    ],
)
def test_unacceptable_body_fails_closed(body: dict) -> None:
    item = message_item("mid-one")
    item["uniqueBody"] = body
    with pytest.raises(OutlookError, match="unsupported"):
        OutlookClient._incoming(item, ACCOUNT)


def test_only_loopback_ingress_with_signature_and_retry() -> None:
    message = OutlookClient._incoming(message_item("mid-one"), ACCOUNT)
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert str(request.url) == "http://127.0.0.1:8765/ingest/desktop"
        assert request.headers["X-Source-Signature"] == (
            "sha256="
            + hmac.new(SECRET.encode(), request.content, hashlib.sha256).hexdigest()
        )
        assert json.loads(request.content) == {"messages": [message.model_dump()]}
        return httpx.Response(200, json={"status": "ok"})

    with httpx.Client(transport=httpx.MockTransport(handler)) as local:
        assert submit_messages(local, "http://127.0.0.1:8765", SECRET, [message]) == 1
        with pytest.raises(OutlookError, match="local desktop"):
            submit_messages(local, "https://not-local.invalid", SECRET, [message])
        event = threading.Event()
        event.set()
        with pytest.raises(OutlookError, match="cancelled"):
            submit_messages(
                local, "http://127.0.0.1:8765", SECRET, [message], cancel=event
            )
    assert len(requests) == 1


class EncodingCipher:
    """Non-secure test double; the real Windows launcher uses DPAPI."""

    def protect(self, data: bytes) -> bytes:
        return base64.b64encode(data)

    def unprotect(self, data: bytes) -> bytes:
        return base64.b64decode(data, validate=True)


def test_outlook_cache_uses_protected_store_and_no_plaintext(tmp_path: Path) -> None:
    cache = ProtectedStore(
        tmp_path / "outlook-state.bin", EncodingCipher(), OutlookAccount
    )
    cache.save(account())
    assert cache.load() == account()
    assert REFRESH.encode() not in cache.path.read_bytes()
    assert REFRESH not in repr(cache.load())
    cache.save(account("synthetic-rotated"))
    assert cache.load().refresh_token == "synthetic-rotated"


def test_repeated_outlook_import_deduplicates_in_existing_local_inbox(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mapping = Path(__file__).resolve().parents[1] / "config" / "mapping.json"
    initial = DesktopState.initial()
    state = initial.configure(
        mode="connected",
        slot="local",
        provider="llama_cpp",
        model="local-orders",
        endpoint="http://127.0.0.1:8080/v1",
        fallback="",
        timeout=35,
        credential="",
        clear_credential=False,
        allow_remote=False,
    )
    settings = state.settings(tmp_path, mapping)
    create_examples(settings.data)
    monkeypatch.setenv(INGRESS_KEY, state.ingress_secret)
    message = OutlookClient._incoming(message_item("mid-one"), ACCOUNT)
    app = create_app(settings, start_worker=False)
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        for _ in range(2):
            assert (
                submit_messages(
                    client, str(client.base_url), state.ingress_secret, [message]
                )
                == 1
            )
        assert (
            app.state.store.list_rows("SELECT COUNT(*) AS n FROM messages")[0]["n"] == 1
        )
