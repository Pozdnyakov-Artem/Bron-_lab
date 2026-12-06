import json

from conftest import login


def ask(client, headers, query, **fields):
    return client.post("/api/assistant", json={"query": query, **fields}, headers=headers)


def test_assistant_requires_login_and_csrf(client):
    token = client.get("/api/session").json["csrf_token"]
    assert ask(client, {"X-CSRF-Token": token}, "Нужна камера").status_code == 401
    login(client)
    assert ask(client, {}, "Нужна камера").status_code == 403


def test_rejects_code_requests_before_calling_provider(client, app):
    app.config["ASSISTANT_API_KEY"] = "test-key"
    response = ask(client, login(client), "Напиши код на Python для бронирования камеры")
    assert response.status_code == 200
    assert response.json["kind"] == "off_topic"


def test_results_use_current_booking_data_and_ignore_model_prose(client, app, booking, monkeypatch, lab_clock):
    from bronylab import assistant

    app.config["ASSISTANT_API_KEY"] = "test-key"
    headers = login(client)
    assert client.post("/api/bookings", json=booking, headers=headers).status_code == 201
    lab_clock["now"] = lab_clock["now"].replace(hour=2, minute=31, second=5)

    def fake_provider(key, context):
        assert key == "test-key"
        assert "student-01" not in json.dumps(context)
        assert [row["id"] for row in context["catalog"]] == ["camera-01"]
        return {"intent": "equipment", "ids": ["hidden-01", "camera-01", "fake", "camera-01"],
                "date_from": "2026-10-06", "date_to": "2026-10-06", "duration_minutes": 30,
                "answer": "untrusted model output"}

    monkeypatch.setattr(assistant, "interpret", fake_provider)
    response = ask(client, headers, "Камера сегодня на полчаса")
    assert response.status_code == 200
    assert "untrusted model output" not in response.get_data(as_text=True)
    assert [row["equipment"]["id"] for row in response.json["results"]] == ["camera-01"]
    assert response.json["results"][0]["days"] == [
        {"date": "2026-10-06", "slots": [["12:00", "18:00"]]}
    ]


def test_requested_time_window_and_minimum_duration(client, app, booking, monkeypatch):
    from bronylab import assistant

    app.config["ASSISTANT_API_KEY"] = "test-key"
    headers = login(client)
    assert client.post("/api/bookings", json=booking, headers=headers).status_code == 201
    plan = {"intent": "equipment", "ids": ["camera-01"], "date_from": "2026-10-07",
            "date_to": "2026-10-07", "time_from": "09:30", "time_to": "13:30", "duration_minutes": 60}
    monkeypatch.setattr(assistant, "interpret", lambda key, context: plan)
    response = ask(client, headers, "Камера на час утром", date="2026-10-06")
    assert response.json["results"][0]["days"] == [
        {"date": "2026-10-06", "slots": [["12:00", "13:30"]]},
    ]


def test_only_known_intents_can_produce_site_responses(client, app, monkeypatch):
    from bronylab import assistant

    app.config["ASSISTANT_API_KEY"] = "test-key"
    headers = login(client)
    monkeypatch.setattr(assistant, "interpret", lambda key, context: {
        "intent": "generate", "answer": "raw provider output",
    })
    response = ask(client, headers, "Расскажи стихи про проектор")
    assert response.json == {"kind": "off_topic", "message": assistant.OFF_TOPIC}


def test_assistant_request_budget_is_enforced(client, app, monkeypatch):
    from bronylab import assistant

    app.config["ASSISTANT_API_KEY"] = "test-key"
    headers = login(client)
    monkeypatch.setattr(assistant, "interpret", lambda key, context: {"intent": "mine"})
    for _ in range(8):
        assert ask(client, headers, "Где мои брони?").json["kind"] == "help"
    assert ask(client, headers, "Где мои брони?").status_code == 429
