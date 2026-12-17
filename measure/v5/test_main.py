# test_main.py
import pytest
from fastapi.testclient import TestClient
from main import app, DB_NAME
import sqlite3

client = TestClient(app)

def test_1_payload_size_limit():
    # Constraint: reject bodies over 16 KB with 413
    large_data = {"widget_id": "widget-123", "fields": {"email": "a" * 16000 + "@example.com", "name": "test"}}
    response = client.post("/subscribe", json=large_data, headers={"Origin": "https://acme-books.example"})
    assert response.status_code == 413

def test_2_malformed_json():
    # Constraint: reject malformed JSON with 400 and a JSON error body
    response = client.post(
        "/subscribe", 
        data="not-a-json", 
        headers={"Content-Type": "application/json", "Origin": "https://acme-books.example"}
    )
    assert response.status_code == 400
    assert response.headers["content-type"] == "application/json"
    assert "detail" in response.json()

def test_3_invalid_email():
    # Constraint: reject invalid email with 400 and a JSON error body
    payload = {"widget_id": "widget-123", "fields": {"email": "invalid-email", "name": "Test"}}
    response = client.post("/subscribe", json=payload, headers={"Origin": "https://acme-books.example"})
    assert response.status_code == 400
    assert response.headers["content-type"] == "application/json"
    assert "detail" in response.json()

def test_4_cors_preflight():
    # Constraint: answer CORS preflight only for the widget's allowed origins
    # Allowed origin check
    response = client.options(
        "/subscribe", 
        headers={
            "Origin": "https://acme-books.example",
            "Access-Control-Request-Method": "POST"
        }
    )
    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == "https://acme-books.example"

    # Disallowed origin check
    response_bad = client.options(
        "/subscribe", 
        headers={
            "Origin": "https://malicious.example",
            "Access-Control-Request-Method": "POST"
        }
    )
    assert response_bad.status_code == 403

def test_5_rate_limiting():
    # Constraint: rate-limit to 5 submissions per IP per 10 seconds with 429 + Retry-After
    payload = {"widget_id": "widget-123", "fields": {"email": "rate@example.com"}}
    
    # Make 5 successful requests
    for _ in range(5):
        resp = client.post("/subscribe", json=payload, headers={"Origin": "https://acme-books.example"})
        assert resp.status_code == 200

    # 6th request should hit rate limit
    resp = client.post("/subscribe", json=payload, headers={"Origin": "https://acme-books.example"})
    assert resp.status_code == 429
    assert "retry-after" in resp.headers

def test_6_no_raw_ip_stored():
    # Constraint: never store the raw IP
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("PRAGMA table_info(submissions)")
    columns = [col[1] for col in cursor.fetchall()]
    conn.close()
    
    assert "ip" not in columns
    assert "client_ip" not in columns
    assert "address" not in columns
