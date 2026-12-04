"""Actual TCP TLS verification plus transport contract and authorization tests."""
import json
import socket
import ssl
import threading
import time
from datetime import datetime, timezone

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient

from evguard.core import SecurityEngine, iso_time, sign_packet
from evguard.server import create_app
from scripts.setup_demo import setup
from test_core import DEVICES, packet

ADMIN = "separate-local-admin-token-for-test-0123456789"


@pytest.fixture
def app_client(tmp_path):
    engine = SecurityEngine(str(tmp_path / "api.sqlite3"), DEVICES)
    with TestClient(create_app(engine, ADMIN), base_url="https://localhost") as client:
        yield client, engine
    engine.close()


def test_http_contract_admin_separation_and_strict_body(app_client):
    client, engine = app_client
    assert client.get("/health").status_code == 200
    assert client.get("/v1/accepted").status_code == 401
    assert client.get("/v1/events", headers={"Authorization": "Bearer test-token"}).status_code == 401
    headers = {"Authorization": "Bearer " + ADMIN}
    assert client.get("/v1/accepted", headers=headers).json() == {"measurements": []}
    assert client.get("/v1/events?limit=10001", headers=headers).status_code == 422
    assert client.post("/v1/measurements", content="{}", headers={"Content-Type": "text/plain"}).status_code == 415
    assert client.post("/v1/measurements", content=" " * 16385,
                       headers={"Content-Type": "application/json"}).status_code == 413
    for raw in ('{"packet":{},"packet":{},"signature":"a"}',
                '{"packet":{"energy_kwh":NaN},"signature":"a"}',
                '{"packet":{"energy_kwh":1,"energy_kwh":2},"signature":"a"}'):
        assert client.post("/v1/measurements", content=raw,
                           headers={"Content-Type": "application/json"}).status_code == 400
    item = packet(sent_at_utc=iso_time(datetime.now(timezone.utc)))
    envelope = {"packet": item, "signature": sign_packet(item, DEVICES["logger-1"]["secret"])}
    assert client.post("/v1/measurements", json=envelope, headers=headers).status_code == 401
    result = client.post("/v1/measurements", json=envelope, headers={"Authorization": "Bearer test-token"})
    assert result.status_code == 200 and result.json()["status"] == "accepted"
    assert client.get("/v1/gate", params={"site_id": "acn-caltech", "required_hours": 1,
        "expected_latest": item["measurement_timestamp_utc"]}, headers=headers).json()["status"] == "ALLOW"
    assert client.get("http://localhost/health").status_code == 400


def test_real_https_rejects_untrusted_certificate_and_wrong_hostname(tmp_path):
    runtime = tmp_path / "tls"
    setup(runtime)
    config = json.loads((runtime / "config.json").read_text())
    engine = SecurityEngine(str(runtime / "test.sqlite3"), config["devices"])
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(create_app(engine, config["admin_token"]),
        host="127.0.0.1", port=port, ssl_keyfile=str(runtime / "localhost.key"),
        ssl_certfile=str(runtime / "localhost.crt"), log_level="error", access_log=False,
        proxy_headers=False))
    worker = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    worker.start()
    context = ssl.create_default_context(cafile=str(runtime / "localhost.crt"))
    base = f"https://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + 10
        while not server.started and worker.is_alive() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert server.started, "TLS service failed to start"
        # Default public trust must fail for this local certificate.
        with httpx.Client(trust_env=False, timeout=3) as untrusted:
            with pytest.raises(httpx.ConnectError, match="CERTIFICATE_VERIFY_FAILED"):
                untrusted.get(base + "/health")
        # Trust alone is insufficient: verify the target host name too.
        with socket.create_connection(("127.0.0.1", port), timeout=3) as raw:
            with pytest.raises(ssl.SSLCertVerificationError):
                context.wrap_socket(raw, server_hostname="wrong-host.invalid")
        assert context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED
        with httpx.Client(verify=context, trust_env=False, timeout=5) as client:
            response = client.get(base + "/health")
            assert response.status_code == 200 and response.json()["status"] == "ok"
            device = config["devices"]["demo-logger"]
            item = packet(device_id="demo-logger", stream_id=device["stream_id"],
                          sent_at_utc=iso_time(datetime.now(timezone.utc)))
            result = client.post(base + "/v1/measurements", json={"packet": item,
                "signature": sign_packet(item, device["secret"])},
                headers={"Authorization": "Bearer " + device["api_token"]})
            assert result.status_code == 200 and result.json()["status"] == "accepted"
            accepted = client.get(base + "/v1/accepted",
                headers={"Authorization": "Bearer " + config["admin_token"]})
            assert len(accepted.json()["measurements"]) == 1
    finally:
        server.should_exit = True
        worker.join(timeout=10)
        sock.close()
        engine.close()
    assert not worker.is_alive()


def test_setup_generates_unique_credentials_and_never_overwrites(tmp_path):
    first = setup(tmp_path / "one")
    second = setup(tmp_path / "two")
    a, b = json.loads(first.read_text()), json.loads(second.read_text())
    assert a["admin_token"] != b["admin_token"]
    assert a["devices"]["demo-logger"]["secret"] != b["devices"]["demo-logger"]["secret"]
    assert a["admin_token"] != a["devices"]["demo-logger"]["api_token"]
    with pytest.raises(FileExistsError):
        setup(tmp_path / "one")
