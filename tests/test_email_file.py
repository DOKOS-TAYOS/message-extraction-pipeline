"""Synthetic file import, MIME isolation and existing durable inbox integration."""

import threading
from email.message import EmailMessage
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.desktop_state import INGRESS_KEY, DesktopState
from app.main import create_app
from integrations.email_file import (
    MAX_FILE_BYTES,
    MAX_FILES,
    EmailFileError,
    parse_email,
    read_email_files,
)
from integrations.local_ingress import LocalIngressError, submit_messages
from scripts.demo import create_examples

ALIAS = "orders@example.test"


def sample(message_id: str | None = "<order-1@example.test>") -> EmailMessage:
    message = EmailMessage()
    message["From"] = "Example Customer <buyer@example.test>"
    message["Date"] = "Tue, 22 Dec 2026 10:00:00 +0100"
    message["Subject"] = "Fictional order"
    if message_id:
        message["Message-ID"] = message_id
    message.set_content("3 kg tomato")
    return message


def test_stable_id_and_scoped_sender() -> None:
    raw = sample().as_bytes()
    item = parse_email(raw, ALIAS)
    again = parse_email(
        raw.replace(b"Fictional order", b"Another subject"), ALIAS.upper()
    )
    other = parse_email(raw, "other@example.test")
    assert item.incoming == again.incoming
    assert item.incoming.id != other.incoming.id
    assert item.incoming.sender != other.incoming.sender
    assert item.incoming.text == "3 kg tomato\n"
    assert item.incoming.timestamp == 1797930000
    assert item.sender == "buyer@example.test"
    assert "Fictional order" not in repr(item)
    assert "3 kg tomato" not in repr(item)
    assert (
        parse_email(sample("<order-2@example.test>").as_bytes(), ALIAS).incoming.id
        != item.incoming.id
    )


def test_missing_id_dedup_exact_file() -> None:
    raw = sample(None).as_bytes()
    first = parse_email(raw, ALIAS)
    assert first.incoming == parse_email(raw, ALIAS, "renamed.eml").incoming
    assert (
        first.incoming.id
        != parse_email(raw.replace(b"3 kg", b"4 kg"), ALIAS).incoming.id
    )


def test_mixed_and_alternative_ignore_html_and_attachments() -> None:
    message = sample()
    message.add_alternative("<script>bad</script><p>HTML</p>", subtype="html")
    message.add_attachment("Attachment body", filename="other.txt")
    message.add_attachment(sample("<forwarded@example.test>"))
    result = parse_email(message.as_bytes(), ALIAS)
    assert result.incoming.text == "3 kg tomato\n"


def test_html_and_forwarded_only_not_imported() -> None:
    message = sample()
    message.set_content("<p>Order</p>", subtype="html")
    message.add_attachment("not the primary body", subtype="plain")
    message.add_attachment(sample())
    with pytest.raises(EmailFileError, match="plain-text body"):
        parse_email(message.as_bytes(), ALIAS)


def test_attachment_disposition_or_filename_not_imported() -> None:
    message = sample()
    message["Content-Disposition"] = 'inline; filename="order.txt"'
    with pytest.raises(EmailFileError, match="plain-text body"):
        parse_email(message.as_bytes(), ALIAS)


@pytest.mark.parametrize("header", ["From", "Date"])
def test_missing_metadata_rejected(header: str) -> None:
    message = sample()
    del message[header]
    with pytest.raises(EmailFileError, match="invalid sender"):
        parse_email(message.as_bytes(), ALIAS)


def test_invalid_date_multiple_from_and_oversized_body_rejected() -> None:
    message = sample()
    message.replace_header("Date", "not a date")
    with pytest.raises(EmailFileError):
        parse_email(message.as_bytes(), ALIAS)
    message = sample()
    message.replace_header("From", "one@example.test, two@example.test")
    with pytest.raises(EmailFileError):
        parse_email(message.as_bytes(), ALIAS)
    message = sample()
    message.set_content("x" * 100_001)
    with pytest.raises(EmailFileError):
        parse_email(message.as_bytes(), ALIAS)


def test_bounded_file_selection(tmp_path: Path) -> None:
    path = tmp_path / "synthetic.eml"
    path.write_bytes(sample().as_bytes())
    assert read_email_files((path,), ALIAS)[0].filename == path.name
    with pytest.raises(EmailFileError):
        read_email_files((path,) * (MAX_FILES + 1), ALIAS)
    with pytest.raises(EmailFileError):
        read_email_files((path,), "")
    with pytest.raises(EmailFileError, match="File 2"):
        read_email_files((path, tmp_path / "missing.eml"), ALIAS)
    oversized = tmp_path / "large.eml"
    oversized.write_bytes(b"x" * (MAX_FILE_BYTES + 1))
    with pytest.raises(EmailFileError, match="2 MiB"):
        read_email_files((oversized,), ALIAS)
    wrong = tmp_path / "message.txt"
    wrong.write_bytes(path.read_bytes())
    with pytest.raises(EmailFileError, match="regular"):
        read_email_files((wrong,), ALIAS)


def test_local_transport_stops_on_redirect_and_cancellation() -> None:
    item = parse_email(sample().as_bytes(), ALIAS).incoming
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(307, headers={"Location": "https://external.invalid"})

    with httpx.Client(
        transport=httpx.MockTransport(handler), follow_redirects=True
    ) as local:
        with pytest.raises(LocalIngressError, match="interrupted after 0"):
            submit_messages(local, "http://127.0.0.1:8765", "test-secret", [item])
        cancel = threading.Event()
        cancel.set()
        with pytest.raises(LocalIngressError, match="cancelled"):
            submit_messages(
                local, "http://127.0.0.1:8765", "test-secret", [item], cancel=cancel
            )
    assert len(requests) == 1
    assert requests[0].url.host == "127.0.0.1"


def test_file_ingress_dedup_and_mailbox_isolation(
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
    raw = sample().as_bytes()
    items = [
        parse_email(raw, ALIAS).incoming,
        parse_email(raw, ALIAS).incoming,
        parse_email(raw, "other@example.test").incoming,
    ]
    app = create_app(settings, start_worker=False)
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        assert (
            submit_messages(client, str(client.base_url), state.ingress_secret, items)
            == 3
        )
        assert (
            app.state.store.list_rows("SELECT COUNT(*) AS n FROM messages")[0]["n"] == 2
        )


def test_malformed_mime_headers_and_cancel(tmp_path: Path) -> None:
    raw = sample().as_bytes()
    with pytest.raises(EmailFileError, match="MIME headers"):
        parse_email(
            raw.replace(b"Content-Type:", b"Content-Type: text/html\nContent-Type:"),
            ALIAS,
        )
    with pytest.raises(EmailFileError, match="encoding"):
        parse_email(
            raw.replace(
                b"Content-Transfer-Encoding: 7bit",
                b"Content-Transfer-Encoding: unknown",
            ),
            ALIAS,
        )
    event = threading.Event()
    event.set()
    with pytest.raises(EmailFileError, match="cancelled"):
        read_email_files((tmp_path / "not-read.eml",), ALIAS, cancel=event)
