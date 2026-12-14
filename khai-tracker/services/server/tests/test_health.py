from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_reports_service() -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["ok"] is True
    assert response.json()["service"] == "khai-tracker-server"


def test_records_round_trip() -> None:
    created = client.post(
        "/v1/records/",
        json={"patient_ref": "patient-1", "kind": "vital", "value": "120/80"},
    )

    assert created.status_code == 201
    body = created.json()
    assert body["id"].startswith("rec_")

    fetched = client.get(f"/v1/records/{body['id']}")
    assert fetched.status_code == 200
    assert fetched.json()["value"] == "120/80"
    assert fetched.json()["patient_ref"] == "patient-1"


def test_missing_record_returns_404() -> None:
    response = client.get("/v1/records/rec_missing")

    assert response.status_code == 404
