"""API responses are never cacheable: the app showed stale Decisions data when iOS URLCache replayed a stored GET."""

from __future__ import annotations

import unittest
from pathlib import Path

from fastapi import FastAPI, Response
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient

from app.http_cache import NoStoreAPIResponses

ROOT = Path(__file__).resolve().parents[1]


def _app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(NoStoreAPIResponses)

    @app.get("/api/v1/thing")
    def thing():
        return {"ok": True}

    @app.get("/api/v1/own-policy")
    def own_policy(response: Response):
        response.headers["Cache-Control"] = "private, max-age=5"
        return {"ok": True}

    @app.get("/api/v1/stream")
    def stream():
        return StreamingResponse(iter([b"a", b"b"]), media_type="text/plain")

    @app.get("/health")
    def health():
        return {"status": "ok"}

    return app


class NoStoreAPIResponsesTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(_app())

    def test_api_responses_are_no_store(self):
        r = self.client.get("/api/v1/thing")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers["cache-control"], "no-store")
        self.assertEqual(r.json(), {"ok": True})

    def test_errors_are_no_store_too(self):
        r = self.client.get("/api/v1/missing")
        self.assertEqual(r.status_code, 404)
        self.assertEqual(r.headers["cache-control"], "no-store")

    def test_a_route_that_sets_its_own_policy_keeps_it(self):
        r = self.client.get("/api/v1/own-policy")
        self.assertEqual(r.headers["cache-control"], "private, max-age=5")
        self.assertEqual(r.headers.get_list("cache-control"), ["private, max-age=5"])

    def test_streaming_responses_pass_through(self):
        r = self.client.get("/api/v1/stream")
        self.assertEqual(r.text, "ab")
        self.assertEqual(r.headers["cache-control"], "no-store")

    def test_non_api_paths_are_untouched(self):
        self.assertNotIn("cache-control", self.client.get("/health").headers)

    def test_the_real_app_installs_it_and_the_ios_client_disables_its_cache(self):
        main = (ROOT / "app" / "main.py").read_text(encoding="utf-8")
        self.assertIn("app.add_middleware(NoStoreAPIResponses)", main)
        client = (ROOT / "ios" / "EVIntelligence" / "EVIntelligence" / "APIClient.swift").read_text(encoding="utf-8")
        self.assertIn("configuration.urlCache = nil", client)
        self.assertIn("configuration.requestCachePolicy = .reloadIgnoringLocalCacheData", client)


if __name__ == "__main__":
    unittest.main(verbosity=2)
