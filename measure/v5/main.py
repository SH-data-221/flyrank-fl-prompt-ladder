# main.py
from fastapi import FastAPI, Request, Response, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, EmailStr, ValidationError
import sqlite3
import hashlib
import time
import threading
from typing import Optional, Dict, Any

app = FastAPI()

# Database setup
DB_NAME = "newsletter.db"

def init_db():
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS widgets (
            widget_id TEXT PRIMARY KEY,
            allowed_origin TEXT NOT NULL
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS submissions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            widget_id TEXT NOT NULL,
            email TEXT NOT NULL,
            name TEXT,
            created_at REAL NOT NULL
        )
    """)
    # Insert a dummy widget for testing
    cursor.execute("INSERT OR IGNORE INTO widgets (widget_id, allowed_origin) VALUES (?, ?)", 
                   ("widget-123", "https://acme-books.example"))
    conn.commit()
    conn.close()

init_db()

# Rate limiting storage and lock
rate_limit_store: Dict[str, list] = {}
rate_limit_lock = threading.Lock()

MAX_BODY_SIZE = 16 * 1024  # 16 KB

class SubmissionFields(BaseModel):
    email: EmailStr
    name: Optional[str] = None

class SubmissionRequest(BaseModel):
    widget_id: str
    fields: SubmissionFields

@app.middleware("http")
async def check_payload_size(request: Request, call_next):
    if request.method in ["POST", "PUT", "PATCH"]:
        content_length = request.headers.get("content-length")
        if content_length and int(content_length) > MAX_BODY_SIZE:
            return JSONResponse(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                content={"detail": "Payload too large"}
            )
        body = await request.body()
        if len(body) > MAX_BODY_SIZE:
            return JSONResponse(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                content={"detail": "Payload too large"}
            )
    return await call_next(request)

@app.middleware("http")
async def dynamic_cors_middleware(request: Request, call_next):
    origin = request.headers.get("origin")
    
    # Handle preflight
    if request.method == "OPTIONS":
        if not origin:
            return Response(status_code=200)
        
        # Extract widget_id if possible (from path or query if relevant, but for POST /subscribe it's in body)
        # For CORS preflight, body is not present. We lookup origin in allowed_origins table.
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        cursor.execute("SELECT 1 FROM widgets WHERE allowed_origin = ?", (origin,))
        match = cursor.fetchone()
        conn.close()
        
        if match:
            headers = {
                "Access-Control-Allow-Origin": origin,
                "Access-Control-Allow-Methods": "POST, OPTIONS",
                "Access-Control-Allow-Headers": "Content-Type",
            }
            return Response(status_code=200, headers=headers)
        else:
            return Response(status_code=403)

    response = await call_next(request)
    if origin:
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        cursor.execute("SELECT 1 FROM widgets WHERE allowed_origin = ?", (origin,))
        match = cursor.fetchone()
        conn.close()
        if match:
            response.headers["Access-Control-Allow-Origin"] = origin
    return response

@app.exception_handler(ValidationError)
async def validation_exception_handler(request: Request, exc: ValidationError):
    return JSONResponse(
        status_code=status.HTTP_400_BAD_REQUEST,
        content={"detail": exc.errors()}
    )

@app.exception_handler(ValueError)
async def value_error_exception_handler(request: Request, exc: ValueError):
    return JSONResponse(
        status_code=status.HTTP_400_BAD_REQUEST,
        content={"detail": str(exc)}
    )

@app.post("/subscribe")
async def subscribe(request: Request):
    # Enforce JSON parsing error handling
    try:
        body_json = await request.json()
    except Exception:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"detail": "Malformed JSON"}
        )

    try:
        data = SubmissionRequest(**body_json)
    except ValidationError as e:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"detail": e.errors()}
        )

    # Check Origin against Widget
    origin = request.headers.get("origin")
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("SELECT allowed_origin FROM widgets WHERE widget_id = ?", (data.widget_id,))
    row = cursor.fetchone()
    
    if not row or (origin and row[0] != origin):
        conn.close()
        raise HTTPException(status_code=403, detail="Forbidden origin or widget")
    
    allowed_origin = row[0]

    # Rate Limiting: 5 submissions per IP hash per 10 seconds
    client_ip = request.client.host if request.client else "unknown"
    ip_hash = hashlib.sha256(client_ip.encode()).hexdigest()
    now = time.time()

    with rate_limit_lock:
        timestamps = rate_limit_store.get(ip_hash, [])
        timestamps = [t for t in timestamps if now - t < 10]
        if len(timestamps) >= 5:
            conn.close()
            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                headers={"Retry-After": "10"},
                content={"detail": "Rate limit exceeded"}
            )
        timestamps.append(now)
        rate_limit_store[ip_hash] = timestamps

    # Store submission (Never store raw IP)
    cursor.execute(
        "INSERT INTO submissions (widget_id, email, name, created_at) VALUES (?, ?, ?, ?)",
        (data.widget_id, data.fields.email, data.fields.name, now)
    )
    conn.commit()
    conn.close()

    response = JSONResponse(status_code=200, content={"status": "success"})
    if origin == allowed_origin:
        response.headers["Access-Control-Allow-Origin"] = allowed_origin
    return response
