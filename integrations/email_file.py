"""Offline import of explicitly selected RFC 5322/MIME message files."""

import hashlib
import re
import stat
import threading
from dataclasses import dataclass, field
from email import policy
from email.errors import MessageError
from email.message import EmailMessage
from email.parser import BytesParser
from pathlib import Path

from app.sources import Incoming

MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_FILES = 20


class EmailFileError(ValueError):
    """Fixed diagnostic; never include file contents or full paths."""


@dataclass(frozen=True)
class EmailPreview:
    filename: str = field(repr=False)
    subject: str = field(repr=False)
    sender: str = field(repr=False)
    incoming: Incoming = field(repr=False)


def mailbox_scope(alias: str) -> str:
    """A stable user-chosen namespace, not verified account ownership."""
    alias = alias.strip().casefold()
    if not re.fullmatch(r"[a-z0-9][a-z0-9@._+-]{0,127}", alias):
        raise EmailFileError("Use a stable mailbox alias (letters, digits, @ . _ + -).")
    return hashlib.sha256(alias.encode()).hexdigest()


def _plain(part: EmailMessage, depth: int = 0) -> EmailMessage | None:
    if depth > 20 or part.defects:
        raise EmailFileError("Unsupported or malformed MIME structure.")
    for name in ("Content-Type", "Content-Disposition", "Content-Transfer-Encoding"):
        headers = part.get_all(name, [])
        if len(headers) > 1 or any(header.defects for header in headers):
            raise EmailFileError("Unsupported or malformed MIME headers.")
    encoding = str(part.get("Content-Transfer-Encoding", "7bit")).strip().lower()
    if encoding not in {"7bit", "8bit", "binary", "base64", "quoted-printable"}:
        raise EmailFileError("Unsupported message encoding.")
    if part.get_content_disposition() == "attachment" or part.get_filename():
        return None
    kind = part.get_content_type()
    if kind == "text/plain":
        return part
    if kind == "multipart/mixed":
        # Only the main body, never later attachment-like parts.
        return _plain(part.get_payload(0), depth + 1)
    if kind == "multipart/alternative":
        plain = [
            body for child in part.iter_parts() if (body := _plain(child, depth + 1))
        ]
        if len(plain) > 1:
            raise EmailFileError("Ambiguous plain-text message body.")
        return plain[0] if plain else None
    # In particular, do not traverse forwarded message/rfc822 or HTML.
    return None


def parse_email(raw: bytes, alias: str, filename: str = "message.eml") -> EmailPreview:
    scope = mailbox_scope(alias)
    if not raw or len(raw) > MAX_FILE_BYTES:
        raise EmailFileError("Select an EML file no larger than 2 MiB.")
    try:
        msg = BytesParser(policy=policy.default).parsebytes(raw)
        if msg.defects:
            raise ValueError
        from_headers = msg.get_all("From", [])
        date_headers = msg.get_all("Date", [])
        if len(from_headers) != 1 or len(date_headers) != 1:
            raise ValueError
        origin, date = from_headers[0], date_headers[0]
        if origin.defects or date.defects or len(origin.addresses) != 1:
            raise ValueError
        address = origin.addresses[0]
        if not address.username or not address.domain:
            raise ValueError
        sender = f"{address.username}@{address.domain.lower()}"
        timestamp = date.datetime
        if timestamp is None or timestamp.utcoffset() is None:
            raise ValueError
        part = _plain(msg)
        if part is None:
            raise EmailFileError(
                "No supported plain-text body; HTML and attachments are not imported."
            )
        body = part.get_content(errors="strict")
        if part.defects or not isinstance(body, str) or not body.strip():
            raise ValueError
        # A valid Message-ID survives repeated downloads. A missing/malformed
        # ID falls back to the exact file bytes rather than a guessed identity.
        ids = msg.get_all("Message-ID", [])
        mid = str(ids[0]).strip() if len(ids) == 1 and not ids[0].defects else ""
        if re.fullmatch(r"<[^<>\s@]+@[^<>\s@]+>", mid) and len(mid) <= 1024:
            external_id = "mid:" + mid
        else:
            external_id = "file:" + hashlib.sha256(raw).hexdigest()
        digest = hashlib.sha256(
            (scope + "\x00" + sender + "\x00" + external_id).encode()
        ).hexdigest()
        incoming = Incoming(
            id=f"email-file:{digest}",
            sender=f"email-file:{scope}:{sender}",
            text=body,
            timestamp=int(timestamp.timestamp()),
        )
        return EmailPreview(
            filename, str(msg.get("Subject", ""))[:200], sender, incoming
        )
    except EmailFileError:
        raise
    except (
        ValueError,
        TypeError,
        AttributeError,
        LookupError,
        IndexError,
        OverflowError,
        OSError,
        RecursionError,
        MessageError,
    ):
        raise EmailFileError(
            "Missing or invalid sender, date or plain-text message content."
        ) from None


def read_email_files(
    paths: tuple[Path, ...], alias: str, *, cancel: threading.Event | None = None
) -> list[EmailPreview]:
    mailbox_scope(alias)
    if not 1 <= len(paths) <= MAX_FILES:
        raise EmailFileError(f"Select between one and {MAX_FILES} EML files.")
    result = []
    for index, path in enumerate(paths, 1):
        if cancel is not None and cancel.is_set():
            raise EmailFileError("Email file selection cancelled.")
        try:
            if path.suffix.lower() != ".eml" or not stat.S_ISREG(path.stat().st_mode):
                raise EmailFileError("Select regular .eml files.")
            # Read at most the limit plus one even if the file grows.
            with path.open("rb") as stream:
                raw = stream.read(MAX_FILE_BYTES + 1)
            result.append(parse_email(raw, alias, path.name))
        except OSError:
            raise EmailFileError(
                f"File {index}: could not read the selected file."
            ) from None
        except EmailFileError as error:
            raise EmailFileError(f"File {index}: {error}") from None
    return result
