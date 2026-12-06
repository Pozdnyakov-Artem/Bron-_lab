from io import BytesIO

from conftest import login
from test_registration_equipment import ITEM, admin_headers
from werkzeug.security import generate_password_hash


def image_file(color="orange"):
    from PIL import Image

    data = BytesIO()
    Image.new("RGB", (32, 24), color).save(data, format="PNG")
    data.seek(0)
    return data, "camera.png"


def test_add_replace_and_remove_photo(app):
    client, headers = admin_headers(app)
    result = client.post("/api/equipment", data={**ITEM, "photo": image_file()}, headers=headers)
    assert result.status_code == 201
    item = result.json["equipment"]
    path = f"/api/equipment/{item['id']}"
    student = app.test_client()
    student_headers = login(student)
    photo = student.get(item["photo_url"])
    assert photo.status_code == 200 and photo.mimetype == "image/jpeg"
    assert photo.data.startswith(b"\xff\xd8")
    assert student.patch(path, json=ITEM, headers=student_headers).status_code == 403
    invalid = client.patch(path, data={**ITEM, "photo": (BytesIO(b"<svg/>"), "fake.jpg")}, headers=headers)
    assert invalid.status_code == 400
    assert student.get(item["photo_url"]).data == photo.data
    oversized = client.patch(path, data={**ITEM, "photo": (BytesIO(b"0" * (5 * 1024 * 1024 + 1)), "large.jpg")}, headers=headers)
    assert oversized.status_code == 413
    replaced = client.patch(path, data={**ITEM, "photo": image_file("blue")}, headers=headers)
    assert replaced.status_code == 200 and replaced.json["equipment"]["photo_url"] != item["photo_url"]
    assert student.get(replaced.json["equipment"]["photo_url"]).data != photo.data
    updated = client.patch(path, data={**ITEM, "remove_photo": "1"}, headers=headers,
                           content_type="multipart/form-data")
    assert updated.status_code == 200 and updated.json["equipment"]["photo_url"] is None
    assert student.get(item["photo_url"]).status_code == 404


def test_hide_restore_and_keep_booking_after_config_sync(app, booking):
    client, headers = admin_headers(app)
    student = app.test_client()
    student_headers = login(student)
    assert student.post("/api/bookings", json=booking, headers=student_headers).status_code == 201
    payload = {**ITEM, "status": "hidden"}
    assert client.patch("/api/equipment/camera-01", json=payload, headers=headers).status_code == 200
    app.extensions["lab_repository"].initialize(app.extensions["lab_config"])
    assert student.get("/api/equipment?include_hidden=1").status_code == 403
    assert student.get("/api/equipment").json["equipment"] == []
    hidden = client.get("/api/equipment?include_hidden=1").json["equipment"]
    assert next(item for item in hidden if item["id"] == "camera-01")["name"] == ITEM["name"]
    assert student.get("/api/bookings").json["bookings"][0]["id"]
    later = {**booking, "date": "2026-10-07"}
    assert student.post("/api/bookings", json=later, headers=student_headers).status_code == 404
    assert client.patch("/api/equipment/camera-01", json={**payload, "status": "available"}, headers=headers).status_code == 200
    assert student.post("/api/bookings", json=later, headers=student_headers).status_code == 201


def test_public_demo_can_manage_only_own_cards(app):
    config = app.extensions["lab_config"]
    config["all_users"].append({"id": "admin-demo", "name": "Демо", "role": "admin",
                                "password_hash": generate_password_hash("demo-password", method="pbkdf2:sha256:1000")})
    app.extensions["lab_repository"].initialize(config)
    client = app.test_client()
    headers = login(client, "admin-demo", "demo-password")
    assert client.patch("/api/equipment/camera-01", json=ITEM, headers=headers).status_code == 403
    result = client.post("/api/equipment", json=ITEM, headers=headers)
    assert result.status_code == 201
    uid = result.json["equipment"]["id"]
    assert client.patch(f"/api/equipment/{uid}", json={**ITEM, "status": "hidden"}, headers=headers).status_code == 200
    cards = client.get("/api/equipment?include_hidden=1").json["equipment"]
    assert {row["id"] for row in cards} == {"camera-01", uid}
