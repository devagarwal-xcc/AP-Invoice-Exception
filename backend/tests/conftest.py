import os
import tempfile

os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["UPLOAD_DIR"] = tempfile.mkdtemp(prefix="ap-uploads-")
os.environ["STORAGE_BACKEND"] = "local"
os.environ["OCR_ENGINE"] = "none"

import pytest
from fastapi.testclient import TestClient

from app import mail, ocr, ratelimit, storage
from app.db import Base, engine
from app.main import app


@pytest.fixture()
def client():
    Base.metadata.drop_all(engine)  # fresh database per test
    ratelimit.reset()
    ocr.set_ocr_engine(None)
    storage.set_storage(None)
    mail.set_mail_provider(mail.FakeMailProvider())
    with TestClient(app) as c:  # lifespan creates tables + seeds
        yield c


def login(client, email, password):
    r = client.post("/api/v1/sessions", json={"email": email, "password": password})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture()
def manager(client):
    return login(client, "daniel.weber@northwind-mfg.com", "Manager@123")


@pytest.fixture()
def clerk(client):
    return login(client, "priya.sharma@northwind-mfg.com", "Clerk@123")


@pytest.fixture()
def buyer(client):
    return login(client, "sophie.martin@northwind-mfg.com", "Buyer@123")
