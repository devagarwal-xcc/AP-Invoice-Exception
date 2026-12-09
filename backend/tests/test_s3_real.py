"""The S3 storage adapter against a REAL S3-compatible server (MinIO from docker-compose).
Skipped unless S3_TEST_ENDPOINT is set:  S3_TEST_ENDPOINT=http://localhost:9000 pytest tests/test_s3_real.py"""
import os
import uuid

import boto3
import pytest

from app import storage
from app.config import settings

ENDPOINT = os.environ.get("S3_TEST_ENDPOINT")
pytestmark = pytest.mark.skipif(not ENDPOINT, reason="set S3_TEST_ENDPOINT (e.g. http://localhost:9000) to test against a real S3 server")

from .test_documents import INVOICE, post, text_pdf  # noqa: E402


@pytest.fixture()
def s3(monkeypatch):
    bucket = f"ap-test-{uuid.uuid4().hex[:10]}"
    for k, v in {"storage_backend": "s3", "s3_endpoint_url": ENDPOINT, "s3_bucket": bucket, "s3_access_key": os.environ.get("S3_TEST_KEY", "minioadmin"),
                 "s3_secret_key": os.environ.get("S3_TEST_SECRET", "minioadmin")}.items():
        monkeypatch.setattr(settings, k, v)
    storage.set_storage(None)  # build a fresh S3 client from the settings above
    client = boto3.client("s3", endpoint_url=ENDPOINT, aws_access_key_id=settings.s3_access_key, aws_secret_access_key=settings.s3_secret_key, region_name=settings.s3_region)
    yield client, bucket
    for o in client.list_objects_v2(Bucket=bucket).get("Contents", []):
        client.delete_object(Bucket=bucket, Key=o["Key"])
    client.delete_bucket(Bucket=bucket)
    storage.set_storage(None)


def test_put_get_overwrite_and_missing_key_on_a_real_server(s3):
    client, bucket = s3
    st = storage.get_storage()
    assert isinstance(st, storage.S3Storage)
    blob = bytes(range(256)) * 400  # binary, ~100 KB
    st.put("documents/DOC-0001", blob, "application/pdf")
    assert st.get("documents/DOC-0001") == blob
    st.put("documents/DOC-0001", b"v2", "application/pdf")
    assert st.get("documents/DOC-0001") == b"v2"
    assert st.get("documents/DOC-9999") is None  # a missing key is None, not an exception
    head = client.head_object(Bucket=bucket, Key="documents/DOC-0001")
    assert head["ContentType"] == "application/pdf" and head["ContentLength"] == 2


def test_the_bucket_is_created_on_first_use_and_stays_private(s3):
    client, bucket = s3
    storage.get_storage()
    assert bucket in [b["Name"] for b in client.list_buckets()["Buckets"]]
    with pytest.raises(Exception):  # an unauthenticated request must not be able to read it
        import urllib.request

        urllib.request.urlopen(f"{ENDPOINT}/{bucket}/documents/DOC-0001", timeout=10)


def test_uploaded_documents_land_in_the_bucket_and_download_back(client, clerk, s3):
    s3_client, bucket = s3
    pdf = text_pdf(INVOICE)
    doc = post(client, clerk, "inv.pdf", pdf).json()
    keys = [o["Key"] for o in s3_client.list_objects_v2(Bucket=bucket).get("Contents", [])]
    assert keys == [f"documents/{doc['id']}"]  # the original is in object storage, not on disk
    r = client.get(f"/api/v1/documents/{doc['id']}/file", headers=clerk)
    assert r.status_code == 200 and r.content == pdf and r.headers["content-security-policy"] == "sandbox"
