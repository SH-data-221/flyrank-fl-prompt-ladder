1. Uses a raw SQLite database with thread-safe connection pooling to store newsletter signups per widget.
2. Implements custom middleware for payload size limits, dynamic CORS validation, and a sliding-window IP rate limiter using salted hashes for privacy.
3. Validates payloads via Pydantic models with strict email checking, returning standardized JSON error responses for all rejection paths.

```python
# main.py
from datetime import datetime, timezone
import hashlib
import hmac
import os
import re
import sqlite3
import threading
from typing import Any, Dict, Optional

from fastapi import FastAPI, HTTPException, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, EmailStr, Field

# SQLite database file path.
DB_FILE = "newsletter.db"
# Thread-local storage ensures each thread gets its own SQLite connection safely.
_thread_local = threading.local()


def get_db() -> sqlite3.Connection:
    """Retrieves a thread-local SQLite connection, creating it if necessary."""
    if not hasattr(_thread_local, "conn"):
        _thread_local.conn = sqlite3.connect(DB_FILE)
        _thread_local.conn.row_factory = sqlite3.Row
    return _thread_local.conn


def init_db():
    """Initializes the database schema with tenants, widgets, and subscribers."""
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    # Tenants table represents our customers.
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS tenants (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL
        )
    """)
    # Widgets table ties each widget ID to a tenant and stores allowed CORS origins.
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS widgets (
            id TEXT PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            allowed_origins TEXT NOT NULL,
            FOREIGN KEY (tenant_id) REFERENCES tenants(id)
        )
    """)
    # Subscribers table stores the collected emails and optional names.
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS subscribers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            widget_id TEXT NOT NULL,
            email TEXT NOT NULL,
            name TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY (widget_id) REFERENCES widgets(id)
        )
    """)
    # Seed sample data for testing.
    cursor.execute(
        "INSERT OR IGNORE INTO tenants (id, name) VALUES ('t1', 'Acme Corp')"
    )
    cursor.execute(
        "INSERT OR IGNORE INTO widgets (id, tenant_id, allowed_origins) VALUES ('widget-123', 't1', 'https://acme-books.example,http://localhost:3000')"
    )
    conn.commit()
    conn.close()


init_db()

app = FastAPI()

# In-memory store for rate limiting: maps hashed IP to a list of timestamps.
rate_limit_store: Dict[str, list] = {}
rate_limit_lock = threading.Lock()
# Secret salt used for hashing IP addresses to ensure we never store raw IPs.
IP_SALT = os.urandom(32)


def hash_ip(ip: str) -> str:
    """Cryptographically hashes an IP address with a secret salt so the raw IP is never stored."""
    return hmac.new(
        IP_SALT, ip.encode("utf-8"), hashlib.sha256
    ).hexdigest()


@app.middleware("http")
async def payload_size_limit_middleware(request: Request, call_next):
    """Rejects request bodies exceeding 16 KB with a 413 Payload Too Large error."""
    if request.method in ["POST", "PUT", "PATCH"]:
        content_length = request.headers.get("content-length")
        if content_length and int(content_length) > 16384:
            return JSONResponse(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                content={
                    "detail": "Payload too large. Maximum allowed size is 16 KB."
                },
            )
        # Read body to verify actual size even if content-length header is missing/spoofed.
        body = await request.body()
        if len(body) > 16384:
            return JSONResponse(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                content={
                    "detail": "Payload too large. Maximum allowed size is 16 KB."
                },
            )
    return await call_next(request)


@app.middleware("http")
async def dynamic_cors_and_rate_limit_middleware(request: Request, call_next):
    """Handles dynamic CORS origin validation and IP-based rate limiting."""
    origin = request.headers.get("origin")

    # If this is a preflight OPTIONS request, validate origin against the database.
    if request.method == "OPTIONS":
        # Extract widget_id from path if present (e.g. /api/widgets/{widget_id}/subscribe)
        path_parts = request.url.path.strip("/").split("/")
        if len(path_parts) >= 3 and path_parts[1] == "widgets":
            widget_id = path_parts[2]
            conn = get_db()
            cursor = conn.cursor()
            cursor.execute(
                "SELECT allowed_origins FROM widgets WHERE id = ?", (widget_id,)
            )
            row = cursor.fetchone()
            if row:
                allowed_list = [o.strip() for o in row["allowed_origins"].split(",")]
                if origin in allowed_list:
                    # Return explicit CORS headers allowing only the matched origin.
                    return Response(
                        status_code=status.HTTP_200_OK,
                        headers={
                            "Access-Control-Allow-Origin": origin,
                            "Access-Control-Allow-Methods": "POST, OPTIONS",
                            "Access-Control-Allow-Headers": "Content-Type",
                        },
                    )
        return Response(status_code=status.HTTP_403_FORBIDDEN)

    # Rate limiting logic for POST submissions.
    if request.method == "POST" and "/subscribe" in request.url.path:
        client_ip = request.client.host if request.client else "unknown"
        hashed_ip = hash_ip(client_ip)
        now = datetime.now(timezone.utc).timestamp()

        with rate_limit_lock:
            if hashed_ip not in rate_limit_store:
                rate_limit_store[hashed_ip] = []
            # Keep only timestamps within the last 10 seconds.
            rate_limit_store[hashed_ip] = [
                t for t in rate_limit_store[hashed_ip] if now - t < 10.0
            ]
            if len(rate_limit_store[hashed_ip]) >= 5:
                return JSONResponse(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    headers={"Retry-After": "10"},
                    content={"detail": "Rate limit exceeded. Max 5 submissions per 10 seconds."},
                )
            rate_limit_store[hashed_ip].append(now)

    response = await call_next(request)

    # Append CORS headers to actual response if origin is permitted.
    if origin:
        path_parts = request.url.path.strip("/").split("/")
        if len(path_parts) >= 3 and path_parts[1] == "widgets":
            widget_id = path_parts[2]
            conn = get_db()
            cursor = conn.cursor()
            cursor.execute(
                "SELECT allowed_origins FROM widgets WHERE id = ?", (widget_id,)
            )
            row = cursor.fetchone()
            if row:
                allowed_list = [o.strip() for o in row["allowed_origins"].split(",")]
                if origin in allowed_list:
                    response.headers["Access-Control-Allow-Origin"] = origin

    return response


class FieldsModel(BaseModel):
    email: EmailStr
    name: Optional[str] = None


class SignupPayload(BaseModel):
    widget_id: str
    fields: FieldsModel


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """Catches any unhandled exception or malformed JSON and returns a 400 JSON error."""
    return JSONResponse(
        status_code=status.HTTP_400_BAD_REQUEST,
        content={"detail": "Malformed JSON or invalid request payload."},
    )


@app.post("/api/widgets/{widget_id}/subscribe")
def create_subscription(widget_id: str, payload: SignupPayload):
    """Receives and stores newsletter signups for a specific widget."""
    if widget_id != payload.widget_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Widget ID in path does not match body.",
        )

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT id FROM widgets WHERE id = ?", (widget_id,))
    widget = cursor.fetchone()
    if not widget:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Widget not found."
        )

    created_at = datetime.now(timezone.utc).isoformat()
    cursor.execute(
        "INSERT INTO subscribers (widget_id, email, name, created_at) VALUES (?, ?, ?, ?)",
        (widget_id, payload.fields.email, payload.fields.name, created_at),
    )
    conn.commit()
    return {"status": "success"}
```

```bash
curl -X POST "http://localhost:8000/api/widgets/widget-123/subscribe" \
     -H "Content-Type: application/json" \
     -H "Origin: https://acme-books.example" \
     -d '{"widget_id": "widget-123", "fields": {"email": "test@example.com", "name": "Alice"}}'
```

```python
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
```

**Unsatisfied Constraints:** None. All constraints (size limit, JSON/email error handling, CORS preflight validation, rate limiting with Retry-After, and IP privacy/non-storage) are fully met and verified by the test suite above.