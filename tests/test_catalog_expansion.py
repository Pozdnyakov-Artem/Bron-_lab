from pathlib import Path

from conftest import login
from bronylab.config import load_config


def test_catalog_returns_one_days_occupancy_without_customer_data(client, booking):
    headers = login(client)
    assert client.post("/api/bookings", json=booking, headers=headers).status_code == 201
    result = client.get("/api/equipment?date=" + booking["date"])
    assert result.status_code == 200
    assert result.json["availability"] == {"camera-01": [{"start_time": "10:00", "end_time": "12:00"}]}
    assert "student-01" not in result.get_data(as_text=True)
    assert client.get("/api/equipment?date=invalid").status_code == 400


def test_demo_equipment_has_descriptions_and_local_illustrations(app):
    config = app.extensions["lab_config"]
    bundled = load_config(Path(__file__).resolve().parents[1] / "config.yaml")
    items = [item for item in bundled["equipment"] if item.get("demo")]
    assert len(items) >= 12 and len([item for item in items if item.get("description")]) >= 12
    config["equipment"] += items
    app.extensions["lab_repository"].initialize(config)
    client = app.test_client()
    login(client)
    rows = client.get("/api/equipment").json["equipment"]
    images = [item["illustration_url"] for item in rows if item["demo"] and item["illustration_url"]]
    assert len(images) >= 4
    for image in images:
        result = client.get(image)
        assert result.status_code == 200 and result.mimetype == "image/webp"
