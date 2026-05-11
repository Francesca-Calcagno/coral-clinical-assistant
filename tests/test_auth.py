import os
import sys
import types
import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

sys.modules.setdefault(
    "anthropic",
    types.SimpleNamespace(AsyncAnthropic=object, APIError=Exception),
)

from app.auth import build_auth_context, create_test_jwt, decode_verify_jwt
from app.main import app


class TestJwtAuth(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        app.state.anthropic = object()
        app.state.mcp = object()

    def test_missing_jwt_returns_401(self):
        response = self.client.post("/query", json={"question": "Domanda generale"})

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["detail"], "Authorization header mancante.")

    def test_openapi_declares_bearer_auth_security_scheme(self):
        schema = self.client.get("/openapi.json").json()

        self.assertEqual(
            schema["components"]["securitySchemes"]["BearerAuth"],
            {"type": "http", "scheme": "bearer"},
        )
        query_security = schema["paths"]["/query"]["post"]["security"]
        stream_security = schema["paths"]["/query/stream"]["get"]["security"]
        self.assertIn({"BearerAuth": []}, query_security)
        self.assertIn({"BearerAuth": []}, stream_security)

    @patch.dict(os.environ, {"JWT_SECRET": "test-secret", "JWT_ALGORITHM": "HS256"}, clear=False)
    def test_invalid_jwt_returns_401(self):
        response = self.client.post(
            "/query",
            json={"question": "Domanda generale"},
            headers={"Authorization": "Bearer not-a-valid-token"},
        )

        self.assertEqual(response.status_code, 401)

    @patch.dict(os.environ, {"JWT_SECRET": "test-secret", "JWT_ALGORITHM": "HS256"}, clear=False)
    def test_valid_jwt_accepts_query(self):
        token = create_test_jwt("doctor-1", secret="test-secret")
        with patch(
            "app.main.run_query",
            new=AsyncMock(return_value=("Ok", [], 1, "test-model", 0.9, ["Ok"])),
        ) as run_query:
            response = self.client.post(
                "/query",
                json={"question": "Domanda generale", "conversation_id": "chat-1"},
                headers={"Authorization": f"Bearer {token}"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["answer"], "Ok")
        self.assertEqual(run_query.await_args.kwargs["doctor_id"], "doctor-1")
        self.assertEqual(run_query.await_args.kwargs["conversation_id"], "chat-1")

    @patch.dict(os.environ, {"JWT_SECRET": "test-secret", "JWT_ALGORITHM": "HS256"}, clear=False)
    def test_auth_context_extracts_flexible_claims_without_exposing_api_token(self):
        token = create_test_jwt("doctor-2", secret="test-secret", api_token="azienda-secret")
        claims = decode_verify_jwt(token)
        context = build_auth_context(claims)

        self.assertEqual(context.doctor_id, "doctor-2")
        self.assertEqual(context.role, "doctor")
        self.assertEqual(context.api_token, "azienda-secret")


if __name__ == "__main__":
    unittest.main()
