import shutil

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.api.deps import get_now
from app.db.base import Base
from app.db.seed import seed
from app.db.session import get_session, make_engine
from app.main import create_app

# The parity fixtures' clock (2026-12-08 09:00 UTC): API figures can be compared with the TypeScript output.
NOW = 1_796_720_400_000


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app())


@pytest.fixture(scope="module")
def seeded_engine(tmp_path_factory):
    """A database seeded at NOW, shared by the read-only API tests of one module."""
    path = tmp_path_factory.mktemp("db") / "api.db"
    engine = make_engine(f"sqlite:///{path.as_posix()}")
    Base.metadata.create_all(engine)
    seed(engine, NOW)
    yield engine
    engine.dispose()


def api_client(engine, clock=lambda: NOW) -> "ApiClient":
    app = create_app()
    factory = sessionmaker(bind=engine, expire_on_commit=False)

    def session_override():
        with factory() as session:
            yield session

    app.dependency_overrides[get_session] = session_override
    app.dependency_overrides[get_now] = clock
    client = ApiClient(app)
    client.engine = engine
    return client


@pytest.fixture(scope="module")
def api(seeded_engine):
    """A client on the seeded database with the clock fixed at NOW. ``api.as_(role)`` adds the identity header."""
    return api_client(seeded_engine)


@pytest.fixture(scope="session")
def seed_template(tmp_path_factory):
    """One database file seeded at NOW; tests that change data each get a copy (much faster than seeding)."""
    path = tmp_path_factory.mktemp("template") / "seed.db"
    engine = make_engine(f"sqlite:///{path.as_posix()}")
    Base.metadata.create_all(engine)
    seed(engine, NOW)
    engine.dispose()
    return path


@pytest.fixture
def fresh_engine(seed_template, tmp_path):
    path = tmp_path / "api.db"
    shutil.copyfile(seed_template, path)
    engine = make_engine(f"sqlite:///{path.as_posix()}")
    yield engine
    engine.dispose()


class Clock:
    """A settable clock for the API (epoch ms)."""

    def __init__(self, now: float = NOW):
        self.now = now

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def wapi(fresh_engine, clock):
    """A client on its own freshly seeded database (for commands that change data), with a settable clock."""
    return api_client(fresh_engine, clock)


class ApiClient(TestClient):
    def as_(self, role: str) -> "RoleClient":
        return RoleClient(self, role)


class RoleClient:
    def __init__(self, client: TestClient, role: str):
        self.client, self.role = client, role

    def _headers(self, kwargs) -> dict:
        return {"X-User-Role": self.role, **kwargs.pop("headers", {})}

    def get(self, url: str, **kwargs):
        return self.client.get(url, headers=self._headers(kwargs), **kwargs)

    def post(self, url: str, **kwargs):
        return self.client.post(url, headers=self._headers(kwargs), **kwargs)

    def patch(self, url: str, **kwargs):
        return self.client.patch(url, headers=self._headers(kwargs), **kwargs)

    def put(self, url: str, **kwargs):
        return self.client.put(url, headers=self._headers(kwargs), **kwargs)

    def delete(self, url: str, **kwargs):
        return self.client.delete(url, headers=self._headers(kwargs), **kwargs)
