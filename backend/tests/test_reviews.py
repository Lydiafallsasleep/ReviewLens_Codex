from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.main import MAX_CSV_BYTES, create_app
from backend.app.settings import ROOT

HEADER = b"source,store_id,source_review_id,review_date,review_text\n"


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path / "test.sqlite3")) as test_client:
        yield test_client


def upload(client, data):
    return client.post("/api/reviews/upload", files={"file": ("snapshot.csv", data, "text/csv")})


def counts(response):
    assert response.status_code == 200, response.text
    result = response.json()
    return tuple(result[key] for key in ("added", "duplicates", "invalid", "total"))


def test_incremental_demo_sync(client):
    assert client.get("/api/reviews").json()["total"] == 0
    assert counts(client.post("/api/reviews/sync", json={"snapshot": "baseline"})) == (100, 0, 0, 100)
    assert counts(client.post("/api/reviews/sync", json={"snapshot": "updated"})) == (100, 100, 0, 200)
    assert counts(client.post("/api/reviews/sync", json={"snapshot": "updated"})) == (0, 200, 0, 200)

    first = client.get("/api/reviews", params={"store_id": "store-01", "source": "mock_delivery", "limit": 2}).json()
    second = client.get("/api/reviews", params={"limit": 2, "offset": 2}).json()
    assert first["total"] == second["total"] == 200
    assert len(first["items"]) == len(second["items"]) == 2
    items = first["items"] + second["items"]
    assert len({row["review_id"] for row in items}) == len(items)
    assert items == sorted(items, key=lambda row: row["review_id"])
    assert all(row["review_date"] == "2026-12-14" for row in items)
    assert client.get("/api/reviews", params={"store_id": "unknown"}).json()["total"] == 0


def test_demo_validation_and_duplicate_retry(client):
    data = (ROOT / "demo_reviews.csv").read_bytes()
    response = upload(client, data)
    assert counts(response) == (6, 1, 2, 6)
    assert response.json()["invalid_rows"] == [
        {"line": 9, "reason": "missing required value"},
        {"line": 10, "reason": "review_date must be a valid date in YYYY-MM-DD format"},
    ]
    assert counts(upload(client, data)) == (0, 7, 2, 6)


def test_normalization_and_composite_identity(client):
    data = (
        HEADER
        + b" Platform , A , 1 , 2026-12-01 , Same wording  \n"
        + b"platform,A,1,2026-12-02,Duplicate\n"
        + b"platform,B,1,2026-12-01,Same wording\n"
        + b"other,A,1,2026-12-01,Same wording\n"
        + b"platform,A,2,2026-12-01,Same wording\n"
    )
    assert counts(upload(client, data)) == (4, 1, 0, 4)
    page = client.get("/api/reviews", params={"source": "platform", "store_id": "A"}).json()
    assert [item["review_id"] for item in page["items"]] == ["platform:A:1", "platform:A:2"]
    assert all(item["review_text"] == "Same wording" for item in page["items"])


@pytest.mark.parametrize(
    ("data", "detail"),
    [
        (b"wrong,header\n", "missing CSV columns"),
        (HEADER.rstrip() + b",source\n", "duplicate column names"),
        (HEADER + b"platform,A,1,2026-12-01,Valid\n" + b'platform,A,2,2026-12-01,"Broken', "unexpected end of data"),
        (HEADER + b"platform,A,1,2026-12-01,\xff\n", "UTF-8"),
    ],
)
def test_bad_upload_does_not_commit(client, data, detail):
    response = upload(client, data)
    assert response.status_code == 422
    assert detail in response.json()["detail"]
    assert client.get("/api/reviews").json()["total"] == 0


def test_oversized_upload(client):
    assert upload(client, b"x" * (MAX_CSV_BYTES + 1)).status_code == 413
    assert client.get("/api/reviews").json()["total"] == 0


def test_invalid_api_parameters(client):
    assert client.post("/api/reviews/sync", json={"snapshot": "../reviews_before.csv"}).status_code == 422
    assert client.get("/api/reviews", params={"offset": -1}).status_code == 422
    assert client.get("/api/reviews", params={"limit": 201}).status_code == 422


def test_fixture_database_is_protected():
    with pytest.raises(ValueError, match="original group data"):
        create_app(Path("reviewlens.db"))
