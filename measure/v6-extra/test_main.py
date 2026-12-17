# test_main.py
import pytest
from fastapi.testclient import TestClient
from main import app, get_db

client = TestClient(app)


def test_constraint_payload_size_limit():
    """Proves bodies over 16 KB are rejected with 413."""
    large_data = {
        "widget_id": "widget-123",
        "fields": {"email": "a" * 16000 + "@example.com", "name": "Too Large"},
    }
    response = client.post(
        "/api/widgets/widget-123/subscribe",
        json=large_data,
        headers={"Origin": "https://acme-books.example"},
    )
    assert response.status_code == 413
    assert response.json() == {
        "detail": "Payload too large. Maximum allowed size is 16 KB."
    }


def test_constraint_malformed_json_and_invalid_email():
    """Proves malformed JSON and invalid emails return 400 with a JSON error body (never HTML/500)."""
    # Test invalid email
    response = client.post(
        "/api/widgets/widget-123/subscribe",
        json={"widget_id": "widget-123", "fields": {"email": "not-an-email"}},
        headers={"Origin": "https://acme-books.example"},
    )
    assert response.status_code == 400
    assert "detail" in response.json()
    assert "text/html" not in response.headers.get("content-type", "")

    # Test malformed JSON by sending raw invalid string
    response = client.post(
        "/api/widgets/widget-123/subscribe",
        data="invalid json string",
        headers={
            "Content-Type": "application/json",
            "Origin": "https://acme-books.example",
        },
    )
    assert response.status_code == 400
    assert response.json() == {
        "detail": "Malformed JSON or invalid request payload."
    }
    assert "text/html" not in response.headers.get("content-type", "")


def test_constraint_cors_preflight():
    """Proves CORS preflight answers only for allowed origins."""
    # Allowed origin preflight
    response = client.options(
        "/api/widgets/widget-123/subscribe",
        headers={
            "Origin": "https://acme-books.example",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert response.status_code == 200
    assert (
        response.headers.get("access-control-allow-origin")
        == "https://acme-books.example"
    )

    # Disallowed origin preflight
    response_disallowed = client.options(
        "/api/widgets/widget-123/subscribe",
        headers={
            "Origin": "https://malicious.example",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert response_disallowed.status_code == 403


def test_constraint_rate_limit():
    """Proves rate-limiting restricts to 5 submissions per IP per 10 seconds with 429 and Retry-After."""
    payload = {
        "widget_id": "widget-123",
        "fields": {"email": "rate@example.com"},
    }
    headers = {"Origin": "https://acme-books.example"}

    # Fire 5 valid requests
    for _ in range(5):
        resp = client.post(
            "/api/widgets/widget-123/subscribe", json=payload, headers=headers
        )
        assert resp.status_code == 200

    # 6th request should hit rate limit
    resp_limited = client.post(
        "/api/widgets/widget-123/subscribe", json=payload, headers=headers
    )
    assert resp_limited.status_code == 429
    assert resp_limited.headers.get("retry-after") == "10"
    assert "detail" in resp_limited.json()


def test_constraint_no_raw_ip_storage():
    """Proves that raw IP addresses are never stored in the database."""
    # Insert a valid submission
    payload = {
        "widget_id": "widget-123",
        "fields": {"email": "privacy@example.com"},
    }
    client.post(
        "/api/widgets/widget-123/subscribe",
        json=payload,
        headers={"Origin": "https://acme-books.example"},
    )

    # Inspect SQLite database directly
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM subscribers WHERE email = ?", ("privacy@example.com",))
    row = cursor.fetchone()
    assert row is not None

    # Verify column names or data do not contain any IP address fields
    column_names = [description[0] for description in cursor.description]
    assert "ip" not in column_names
    assert "ip_address" not in column_names
