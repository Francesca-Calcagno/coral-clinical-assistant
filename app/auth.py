"""JWT authentication helpers for SISCA backend requests."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from dataclasses import dataclass
from typing import Any

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

try:  # Optional, but useful for RSA/ECDSA enterprise tokens.
    import jwt as pyjwt
except ImportError:  # pragma: no cover - exercised when PyJWT is unavailable.
    pyjwt = None


@dataclass(frozen=True)
class AuthContext:
    doctor_id: str
    role: str | None = None
    api_token: str | None = None


bearer_scheme = HTTPBearer(auto_error=False, scheme_name="BearerAuth")


def read_authorization_header(authorization: str | None) -> str:
    if not authorization:
        raise _unauthorized("Authorization header mancante.")

    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise _unauthorized("Authorization header non valido.")

    return token.strip()


def decode_verify_jwt(token: str) -> dict[str, Any]:
    algorithm = os.getenv("JWT_ALGORITHM", "HS256")
    secret = os.getenv("JWT_SECRET")
    public_key = os.getenv("JWT_PUBLIC_KEY")

    key = public_key or secret
    if not key:
        raise HTTPException(status_code=500, detail="Configurazione JWT mancante.")

    if pyjwt is not None:
        try:
            return dict(pyjwt.decode(token, key, algorithms=[algorithm]))
        except Exception as exc:
            if exc.__class__.__name__ in {"ExpiredSignatureError", "InvalidTokenError", "DecodeError"}:
                raise _unauthorized("Token JWT invalido o scaduto.") from exc
            raise _unauthorized("Token JWT invalido o scaduto.") from exc

    if algorithm not in {"HS256", "HS384", "HS512"}:
        raise HTTPException(
            status_code=500,
            detail="PyJWT e richiesto per algoritmi JWT non-HMAC.",
        )

    return _decode_verify_hmac_jwt(token, secret or "", algorithm)


def build_auth_context(claims: dict[str, Any]) -> AuthContext:
    doctor_id = _first_claim(claims, "doctor_id", "user_id", "sub")
    if not doctor_id:
        raise _unauthorized("Token JWT privo di doctor_id/user_id.")

    role = _first_claim(claims, "role", "roles")
    if isinstance(role, list):
        role = ",".join(str(item) for item in role)

    api_token = _first_claim(claims, "api_token", "apiToken", "azienda_api_token")

    return AuthContext(
        doctor_id=str(doctor_id),
        role=str(role) if role is not None else None,
        api_token=str(api_token) if api_token is not None else None,
    )


def get_auth_context(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> AuthContext:
    if credentials is None:
        raise _unauthorized("Authorization header mancante.")
    if credentials.scheme.lower() != "bearer":
        raise _unauthorized("Authorization header non valido.")

    token = credentials.credentials
    claims = decode_verify_jwt(token)
    return build_auth_context(claims)


require_auth_context = get_auth_context


def create_test_jwt(
    doctor_id: str,
    *,
    secret: str = "test-secret",
    algorithm: str = "HS256",
    expires_in: int = 3600,
    role: str = "doctor",
    api_token: str | None = None,
) -> str:
    """Create a signed HMAC JWT for automated tests and local examples."""
    now = int(time.time())
    payload: dict[str, Any] = {
        "doctor_id": doctor_id,
        "role": role,
        "iat": now,
        "exp": now + expires_in,
    }
    if api_token is not None:
        payload["api_token"] = api_token
    return _encode_hmac_jwt(payload, secret, algorithm)


def _first_claim(claims: dict[str, Any], *names: str) -> Any:
    for name in names:
        value = claims.get(name)
        if value not in (None, ""):
            return value
    return None


def _unauthorized(message: str) -> HTTPException:
    return HTTPException(
        status_code=401,
        detail=message,
        headers={"WWW-Authenticate": "Bearer"},
    )


def _decode_verify_hmac_jwt(token: str, secret: str, algorithm: str) -> dict[str, Any]:
    try:
        header_b64, payload_b64, signature_b64 = token.split(".")
        header = json.loads(_b64decode(header_b64))
        payload = json.loads(_b64decode(payload_b64))
    except Exception as exc:
        raise _unauthorized("Token JWT invalido o scaduto.") from exc

    if header.get("alg") != algorithm:
        raise _unauthorized("Token JWT invalido o scaduto.")

    signed_part = f"{header_b64}.{payload_b64}".encode("ascii")
    expected = _sign(signed_part, secret, algorithm)
    received = _b64decode(signature_b64)
    if not hmac.compare_digest(expected, received):
        raise _unauthorized("Token JWT invalido o scaduto.")

    now = int(time.time())
    if "exp" in payload and now >= int(payload["exp"]):
        raise _unauthorized("Token JWT invalido o scaduto.")
    if "nbf" in payload and now < int(payload["nbf"]):
        raise _unauthorized("Token JWT invalido o scaduto.")

    return payload


def _encode_hmac_jwt(payload: dict[str, Any], secret: str, algorithm: str) -> str:
    header = {"typ": "JWT", "alg": algorithm}
    header_b64 = _b64encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    payload_b64 = _b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signed_part = f"{header_b64}.{payload_b64}".encode("ascii")
    signature_b64 = _b64encode(_sign(signed_part, secret, algorithm))
    return f"{header_b64}.{payload_b64}.{signature_b64}"


def _sign(data: bytes, secret: str, algorithm: str) -> bytes:
    digest = {
        "HS256": hashlib.sha256,
        "HS384": hashlib.sha384,
        "HS512": hashlib.sha512,
    }[algorithm]
    return hmac.new(secret.encode("utf-8"), data, digest).digest()


def _b64encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)
