import pytest

from app import mail
from app.config import settings
from app.mail import FakeMailProvider, GmailProvider, MailError

from .test_commands import act, finders, pick, ws


def provider() -> FakeMailProvider:
    return mail.get_mail_provider()


def send_one(client, h, kind="Price variance"):
    data = ws(client, h)["data"]
    inv = pick(data, lambda i: i["status"] == "Exception" and i["exceptionType"] == kind and i.get("draft") and not i.get("humanLocked") and not i.get("awaitingReply")
               and not i.get("escalated") and not i["cls"]["requiresManager"] and i["cls"]["actionKind"] == "send_email")["id"]
    r = act(client, h, inv, "approve")
    assert r.status_code == 201, r.text
    thread = next(t for t in r.json()["data"]["threads"] if t["invoiceId"] == inv and t["status"] != "Closed")
    return inv, thread, r.json()


def test_a_sent_email_goes_through_the_provider_and_is_recorded(client, clerk):
    inv, thread, body = send_one(client, clerk)
    out = provider().sent
    assert len(out) == 1 and out[0].to == thread["counterpartEmail"] and out[0].subject == thread["subject"]
    d = thread["messages"][-1]["delivery"]
    assert d["status"] == "sent" and d["providerMessageId"].startswith("<fake-") and d["providerThreadId"] and d["attempts"] == 1
    seed_msgs = [m for t in ws(client, clerk)["data"]["threads"] for m in t["messages"] if m["id"] != thread["messages"][-1]["id"]]
    assert all("delivery" not in m for m in seed_msgs if m["direction"] == "out")  # history was not re-sent


def test_failed_send_is_visible_retryable_and_never_duplicated(client, clerk):
    provider().fail_next = 1
    inv, thread, body = send_one(client, clerk)
    msg = thread["messages"][-1]
    assert msg["delivery"]["status"] == "failed" and "outage" in msg["delivery"]["error"] and provider().sent == []
    assert any(t["tone"] == "error" and "failed to send" in t["title"] for t in body["toasts"])
    r = client.post(f"/api/v1/threads/{thread['id']}/messages/{msg['id']}/deliveries", headers=clerk)
    assert r.status_code == 201 and r.json()["outcome"] == "sent" and len(provider().sent) == 1
    assert client.post(f"/api/v1/threads/{thread['id']}/messages/{msg['id']}/deliveries", headers=clerk).status_code == 409
    assert len(provider().sent) == 1  # retrying a sent message cannot send it again
    assert client.post(f"/api/v1/threads/{thread['id']}/messages/nope/deliveries", headers=clerk).status_code == 404


def test_retry_that_fails_again_stays_failed(client, clerk):
    provider().fail_next = 2
    _, thread, _ = send_one(client, clerk)
    msg = thread["messages"][-1]
    r = client.post(f"/api/v1/threads/{thread['id']}/messages/{msg['id']}/deliveries", headers=clerk)
    assert r.json()["outcome"] == "failed" and r.json()["toasts"][0]["tone"] == "error"
    d = next(m for t in r.json()["data"]["threads"] for m in t["messages"] if m["id"] == msg["id"])["delivery"]
    assert d["status"] == "failed" and d["attempts"] == 2


def test_follow_up_continues_the_same_email_thread(client, clerk):
    _, thread, _ = send_one(client, clerk)
    first = thread["messages"][-1]["delivery"]
    r = client.post(f"/api/v1/threads/{thread['id']}/follow-ups", headers=clerk)
    assert r.status_code == 201 and r.json()["toasts"][0]["title"].startswith("Follow-up sent")
    second = provider().sent[-1]
    assert second.subject.startswith("Follow-up:") and second.thread_id == first["providerThreadId"] and second.in_reply_to == first["providerMessageId"]
    assert client.post("/api/v1/threads/th-nope/follow-ups", headers=clerk).status_code == 404


def test_simulated_reply_is_demo_only(client, clerk, monkeypatch):
    inv, thread, _ = send_one(client, clerk)
    monkeypatch.setattr(settings, "mail_provider", "gmail")
    assert client.post(f"/api/v1/threads/{thread['id']}/simulated-replies", headers=clerk).status_code == 409
    monkeypatch.setattr(settings, "mail_provider", "fake")
    r = client.post(f"/api/v1/threads/{thread['id']}/simulated-replies", headers=clerk)
    assert r.status_code == 201 and r.json()["data"]["invoices"][inv]["status"] == "Resolved" and r.json()["data"]["invoices"][inv]["creditNote"]


def test_requester_answers_only_their_own_request(client, clerk, buyer):
    inv, thread, _ = send_one(client, clerk, "Missing GRN")
    assert thread["counterpartEmail"] == "sophie.martin@northwind-mfg.com"
    mine = [t for t in client.get("/api/v1/threads", headers=buyer).json()]
    assert all(t["counterpartEmail"] == "sophie.martin@northwind-mfg.com" for t in mine)
    assert len(mine) < len(client.get("/api/v1/threads", headers=clerk).json())
    other = client.post("/api/v1/users", json={"name": "Other Buyer", "email": "other@x.com", "password": "Password1", "role": "requester"}).json()
    oh = {"Authorization": f"Bearer {other['token']}"}
    assert client.get("/api/v1/threads", headers=oh).json() == []
    assert client.post(f"/api/v1/threads/{thread['id']}/replies", json={"body": "hi"}, headers=oh).status_code == 403
    assert client.post(f"/api/v1/threads/{thread['id']}/replies", json={"body": "hi"}, headers=clerk).status_code == 403  # staff use the staff routes
    assert client.post(f"/api/v1/threads/{thread['id']}/replies", json={"body": ""}, headers=buyer).status_code == 422
    r = client.post(f"/api/v1/threads/{thread['id']}/replies", json={"body": "Yes, all arrived."}, headers=buyer)
    assert r.status_code == 201
    msgs = next(t for t in r.json()["data"]["threads"] if t["id"] == thread["id"])["messages"]
    assert msgs[-1]["direction"] == "in" and "Yes, all arrived." in msgs[-1]["body"]
    assert any(a["actor"] == "Sophie Martin" and a["role"] == "Requester" for a in r.json()["data"]["audit"] if a["invoiceId"] == inv)


@pytest.fixture()
def hook(monkeypatch):
    monkeypatch.setattr(settings, "mail_webhook_secret", "s3cret")
    return {"X-Mail-Secret": "s3cret"}


def inbound(**o):
    return {"messageId": "<in-1@supplier.com>", "fromEmail": "x@y.com", "fromName": "X", "subject": "RE: whatever", "body": "We will issue a credit note next week.", **o}


def test_inbound_webhook_needs_a_secret(client, monkeypatch):
    assert client.post("/api/v1/mail/inbound", json=inbound()).status_code == 503  # not configured
    monkeypatch.setattr(settings, "mail_webhook_secret", "s3cret")
    assert client.post("/api/v1/mail/inbound", json=inbound()).status_code == 401
    assert client.post("/api/v1/mail/inbound", json=inbound(), headers={"X-Mail-Secret": "nope"}).status_code == 401


def test_real_reply_is_attached_and_flagged_but_nothing_is_decided(client, clerk, hook):
    inv, thread, _ = send_one(client, clerk)
    sent = thread["messages"][-1]["delivery"]
    r = client.post("/api/v1/mail/inbound", json=inbound(fromEmail=thread["counterpartEmail"], inReplyTo=sent["providerMessageId"], threadId=sent["providerThreadId"]), headers=hook)
    assert r.status_code == 202 and r.json()["outcome"] == "attached"
    data = ws(client, clerk)["data"]
    t = next(x for x in data["threads"] if x["id"] == thread["id"])
    assert t["status"] == "Replied" and t["unread"] is True and t["messages"][-1]["direction"] == "in" and "credit note next week" in t["messages"][-1]["body"]
    i = data["invoices"][inv]
    assert i["awaitingReply"] is False and i["status"] == "Exception" and not i.get("creditNote") and not i.get("resolution")  # a human decides
    assert any(a["invoiceId"] == inv and a["action"] == "Reply received" and "review and decide" in a["reason"] for a in data["audit"])
    assert any(n["kind"] == "reply" and n["link"] == f"/communications/{thread['id']}" for n in data["notifications"])
    # the same email delivered again (webhook retry / repeated poll) changes nothing
    v = ws(client, clerk)["version"]
    assert client.post("/api/v1/mail/inbound", json=inbound(fromEmail=thread["counterpartEmail"], inReplyTo=sent["providerMessageId"]), headers=hook).json()["outcome"] == "duplicate"
    assert ws(client, clerk)["version"] == v


def test_inbound_matching_falls_back_to_sender_and_subject(client, clerk, hook):
    inv, thread, _ = send_one(client, clerk)
    r = client.post("/api/v1/mail/inbound", json=inbound(messageId="<in-2>", fromEmail=thread["counterpartEmail"].upper(), subject="Re: " + thread["subject"]), headers=hook)
    assert r.json()["outcome"] == "attached"
    assert client.post("/api/v1/mail/inbound", json=inbound(messageId="<in-3>", fromEmail="stranger@z.com", subject="Hello"), headers=hook).json()["outcome"] == "unmatched"
    assert client.post("/api/v1/mail/inbound", json=inbound(messageId="<in-4>", fromEmail=provider().sender), headers=hook).json()["outcome"] == "ignored"


def test_gmail_provider_refuses_to_start_without_credentials(monkeypatch):
    for k in ("gmail_client_id", "gmail_client_secret", "gmail_refresh_token", "gmail_sender"):
        monkeypatch.setattr(settings, k, "")  # independent of whatever is in backend/.env
    with pytest.raises(MailError, match="GMAIL_CLIENT_ID"):
        GmailProvider()
