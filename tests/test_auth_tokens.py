"""Login tokens: a missing or weak server secret must never make forged tokens valid."""
import base64
import hashlib
import hmac
import json
import time

import pytest
from fastapi import HTTPException


@pytest.fixture
def M():
    # Imported here, not at module level: other test modules set their test logins and SQLite files before the app is
    # first imported, and collecting this module must not import it earlier.
    import app.main
    return app.main


def _forge(secret: str, organization: str = "MALL") -> str:
    raw = json.dumps({"organization": organization, "email": "x", "expires_at": int(time.time()) + 3600},
                     separators=(",", ":")).encode()
    body = base64.urlsafe_b64encode(raw).decode().rstrip("=")
    return body + "." + hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()


@pytest.mark.parametrize("secret", ["", "short-secret", "REPLACE_WITH_A_RANDOM_SECRET_AT_LEAST_32_CHARACTERS"])
def test_weak_or_missing_secret_rejects_every_token(monkeypatch, M, secret):
    monkeypatch.setattr(M, "TOKEN_SECRET", secret)
    with pytest.raises(HTTPException) as err:
        M._decode_token(_forge(secret))
    assert err.value.status_code == 503


def test_valid_secret_round_trip_and_tampering(monkeypatch, M):
    monkeypatch.setattr(M, "TOKEN_SECRET", "unit-test-secret-" + "x" * 32)
    token = M._encode_token("MALL", "mall@example.test")
    assert M._decode_token(token)["organization"] == "MALL"
    with pytest.raises(HTTPException) as err:
        M._decode_token(_forge("some-other-secret-that-is-long-enough-123"))
    assert err.value.status_code == 401
