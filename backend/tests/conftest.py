import os
import tempfile

# Default: throwaway in-memory SQLite. Set TEST_DATABASE_URL (e.g. postgresql+psycopg://ap:ap@localhost:5432/ap_test) to run the
# whole suite on PostgreSQL instead: the schema is rebuilt from the Alembic migrations for every test.
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL", "sqlite:///:memory:")
os.environ["UPLOAD_DIR"] = tempfile.mkdtemp(prefix="ap-uploads-")
os.environ["STORAGE_BACKEND"] = "local"
os.environ["OCR_ENGINE"] = "none"

import pytest
from fastapi.testclient import TestClient

from app import llm, mail, ocr, ratelimit, storage
from app.db import Base, engine
from app.main import app


@pytest.fixture()
def client():
    if engine.dialect.name == "postgresql":  # fresh schema per test; the app then applies the migrations at startup
        with engine.begin() as c:
            c.exec_driver_sql("DROP SCHEMA public CASCADE")
            c.exec_driver_sql("CREATE SCHEMA public")
    else:
        Base.metadata.drop_all(engine)  # fresh database per test
    ratelimit.reset()
    ocr.set_ocr_engine(None)
    storage.set_storage(None)
    mail.set_mail_provider(mail.FakeMailProvider())
    llm.set_llm(llm.FakeLlm())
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
