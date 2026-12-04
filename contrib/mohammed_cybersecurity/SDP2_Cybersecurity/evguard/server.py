"""Loopback HTTPS application; no unauthenticated data or bypass routes."""
import json
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from .core import SecurityEngine, constant_equal

MAX_BODY_BYTES = 16384


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON property")
        result[key] = value
    return result


def token_from(request):
    value = request.headers.get("authorization", "")
    if not value.startswith("Bearer "):
        return ""
    return value[7:]


def create_app(engine: SecurityEngine, admin_token: str):
    if not isinstance(admin_token, str) or len(admin_token) < 32:
        raise ValueError("A separately generated administrator token is required")
    if any(constant_equal(admin_token, d["api_token"]) for d in engine.devices.values()):
        raise ValueError("Administrator token must differ from logger tokens")
    app = FastAPI(title="EVGuard controlled local prototype", docs_url=None,
                  redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def require_tls(request, call_next):
        if request.url.scheme != "https":
            return JSONResponse({"detail": "HTTPS is required"}, status_code=400)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    def admin(request):
        if not constant_equal(token_from(request), admin_token):
            raise HTTPException(401, "Administrator authentication required",
                                headers={"WWW-Authenticate": "Bearer"})

    @app.get("/health")
    def health():
        return {"status": "ok", "service": "evguard", "mode": "local_prototype"}

    @app.post("/v1/measurements")
    async def ingest(request: Request):
        if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
            raise HTTPException(415, "Content-Type application/json is required")
        if request.headers.get("content-encoding", "identity").lower() != "identity":
            raise HTTPException(415, "Compressed request bodies are not supported")
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > MAX_BODY_BYTES:
                raise HTTPException(413, "Request body exceeds 16384 bytes")
        try:
            envelope = json.loads(body.decode("utf-8"), object_pairs_hook=unique_object,
                                  parse_constant=lambda _: (_ for _ in ()).throw(ValueError("Nonfinite JSON")))
        except (ValueError, UnicodeDecodeError, RecursionError):
            raise HTTPException(400, "Malformed or ambiguous JSON") from None
        if type(envelope) is not dict or set(envelope) != {"packet", "signature"}:
            raise HTTPException(400, "Exactly packet and signature are required")
        result = engine.ingest(envelope["packet"], envelope["signature"], token_from(request))
        auth_failures = {"UNKNOWN_DEVICE", "DEVICE_REVOKED", "AUTH_FAILED", "INTEGRITY_FAILED"}
        code = 200 if result["status"] in ("accepted", "duplicate") else (
            401 if auth_failures.intersection(result["reason_codes"]) else 422)
        return JSONResponse(result, status_code=code)

    @app.get("/v1/events")
    def events(request: Request, limit: int = 100):
        admin(request)
        try:
            return {"events": engine.events(limit)}
        except ValueError as error:
            raise HTTPException(422, str(error)) from None

    @app.get("/v1/accepted")
    def accepted(request: Request, site_id: str | None = None):
        admin(request)
        return {"measurements": engine.accepted(site_id)}

    @app.get("/v1/gate")
    def gate(request: Request, site_id: str, expected_latest: str | None = None, required_hours: int = 24):
        admin(request)
        try:
            return engine.gate(site_id, expected_latest, required_hours)
        except (ValueError, OverflowError) as error:
            raise HTTPException(422, str(error)) from None

    return app
