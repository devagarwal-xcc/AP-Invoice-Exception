"""Email behind an adapter. `fake` (default; tests and demos) records what was sent and lets tests inject replies.
`gmail` talks to the Gmail API with the credentials in backend/.env (send + read scopes only).
Core code never imports Gmail directly, so the provider can be swapped without touching business rules."""
import base64
import email.utils
import logging
import uuid
from dataclasses import dataclass, field
from email.message import EmailMessage
from email.utils import parseaddr
from typing import Protocol

from .config import settings

log = logging.getLogger("mail")


class MailError(Exception):
    pass


@dataclass
class Outbound:
    to: str
    cc: str
    subject: str
    body: str
    thread_id: str | None = None  # provider thread to continue
    in_reply_to: str | None = None  # RFC Message-ID of the message being answered


@dataclass
class Sent:
    message_id: str  # RFC Message-ID header (what replies carry in In-Reply-To)
    thread_id: str


@dataclass
class Inbound:
    message_id: str
    thread_id: str | None
    in_reply_to: str | None
    from_name: str
    from_email: str
    subject: str
    body: str
    ts_ms: int


class MailProvider(Protocol):
    sender: str

    def send(self, msg: Outbound) -> Sent: ...
    def poll(self) -> list[Inbound]: ...


@dataclass
class FakeMailProvider:
    sender: str = "ap@northwind-mfg.com"
    sent: list[Outbound] = field(default_factory=list)
    inbox: list[Inbound] = field(default_factory=list)
    fail_next: int = 0  # make the next N sends fail (tests the outbox)
    _threads: dict[str, str] = field(default_factory=dict)

    def send(self, msg: Outbound) -> Sent:
        if self.fail_next > 0:
            self.fail_next -= 1
            raise MailError("simulated provider outage")
        self.sent.append(msg)
        key = msg.thread_id or f"{msg.to}|{msg.subject.removeprefix('Follow-up: ')}"
        thread = self._threads.setdefault(key, f"fake-thread-{len(self._threads) + 1}")
        return Sent(message_id=f"<fake-{uuid.uuid4().hex}@fake.local>", thread_id=thread)

    def poll(self) -> list[Inbound]:
        out, self.inbox = self.inbox, []
        return out


class GmailProvider:
    """Gmail API. Scopes: gmail.send (send) and gmail.readonly (read replies); nothing broader."""

    SCOPES = ["https://www.googleapis.com/auth/gmail.send", "https://www.googleapis.com/auth/gmail.readonly"]

    def __init__(self) -> None:
        for k in ("gmail_client_id", "gmail_client_secret", "gmail_refresh_token", "gmail_sender"):
            if not getattr(settings, k):
                raise MailError(f"MAIL_PROVIDER=gmail needs {k.upper()} in backend/.env")
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build

        creds = Credentials(None, refresh_token=settings.gmail_refresh_token, token_uri="https://oauth2.googleapis.com/token",
                            client_id=settings.gmail_client_id, client_secret=settings.gmail_client_secret, scopes=self.SCOPES)
        self._svc = build("gmail", "v1", credentials=creds, cache_discovery=False)
        self.sender = settings.gmail_sender

    def send(self, msg: Outbound) -> Sent:
        m = EmailMessage()
        m["To"], m["From"], m["Subject"] = msg.to, self.sender, msg.subject
        if msg.cc:
            m["Cc"] = msg.cc
        mid = email.utils.make_msgid(domain=self.sender.split("@")[-1])
        m["Message-ID"] = mid
        if msg.in_reply_to:
            m["In-Reply-To"] = m["References"] = msg.in_reply_to
        m.set_content(msg.body)
        body = {"raw": base64.urlsafe_b64encode(m.as_bytes()).decode()}
        if msg.thread_id:
            body["threadId"] = msg.thread_id
        try:
            res = self._svc.users().messages().send(userId="me", body=body).execute()
        except Exception as e:  # network, quota, revoked token...
            raise MailError(str(e)) from e
        return Sent(message_id=mid, thread_id=res["threadId"])

    def poll(self) -> list[Inbound]:
        try:
            ids = self._svc.users().messages().list(userId="me", q="in:inbox newer_than:7d", maxResults=50).execute().get("messages", [])
            out = []
            for ref in ids:
                full = self._svc.users().messages().get(userId="me", id=ref["id"], format="full").execute()
                hdr = {h["name"].lower(): h["value"] for h in full["payload"].get("headers", [])}
                name, addr = parseaddr(hdr.get("from", ""))
                if addr.lower() == self.sender.lower():
                    continue
                out.append(Inbound(message_id=hdr.get("message-id", ref["id"]), thread_id=full.get("threadId"), in_reply_to=hdr.get("in-reply-to"), from_name=name,
                                   from_email=addr, subject=hdr.get("subject", ""), body=_text(full["payload"]), ts_ms=int(full.get("internalDate", 0))))
            return out
        except Exception as e:
            raise MailError(str(e)) from e


def _text(payload: dict) -> str:
    if payload.get("mimeType") == "text/plain" and payload.get("body", {}).get("data"):
        return base64.urlsafe_b64decode(payload["body"]["data"]).decode("utf-8", "replace")
    for part in payload.get("parts", []) or []:
        t = _text(part)
        if t:
            return t
    return ""


_provider: MailProvider | None = None


def get_mail_provider() -> MailProvider:
    global _provider
    if _provider is None:
        _provider = GmailProvider() if settings.mail_provider == "gmail" else FakeMailProvider()
    return _provider


def set_mail_provider(p: MailProvider | None) -> None:
    global _provider
    _provider = p
