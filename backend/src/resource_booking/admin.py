"""Personal administrator access through Pocket ID."""

import hashlib
import html
import logging
import secrets
import threading
import time

from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Annotated, cast
from urllib.parse import urlencode

import jwt
import requests
import sqlalchemy as sa

from authlib.integrations.base_client import OAuthError
from authlib.integrations.requests_client import OAuth2Session
from cachetools import TLRUCache, TTLCache
from fastapi import APIRouter, Form, Request, Response
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from pydantic import BaseModel, Field, SecretStr

Origin = Annotated[str, Field(pattern=r'^https://[a-zA-Z0-9.-]+(:\d+)?$')]
Endpoint = Annotated[str, Field(pattern=r'^https://[a-zA-Z0-9.-]+(:\d+)?/[^?#\s]*$')]
_logger = logging.getLogger(__name__)
_ADMIN_COOKIE = '__Host-admin'
_LOGIN_COOKIE = '__Host-login'
_PRIVATE_HEADERS = {
    'Cache-Control': 'no-store',
    'Referrer-Policy': 'same-origin',
    'Content-Security-Policy': "default-src 'none'; frame-ancestors 'none'; base-uri 'none'",
}


class _Metadata(BaseModel):
    authorization_endpoint: Endpoint
    token_endpoint: Endpoint
    jwks_uri: Endpoint
    end_session_endpoint: Endpoint


def _get_json(url: str) -> dict[str, object]:
    response = requests.get(url, timeout=5)
    response.raise_for_status()
    return response.json()


class PocketID(BaseModel):
    """Trusted provider and application origins; never infer these from request headers."""

    issuer: Origin
    origin: Origin
    client_id: str = Field(min_length=1)
    client_secret: SecretStr = Field(min_length=1)

    @contextmanager
    def client(self) -> Generator[OAuth2Session]:
        """Create a fresh confidential client for one protocol exchange."""
        client = OAuth2Session(
            self.client_id,
            self.client_secret.get_secret_value(),
            redirect_uri=self.origin + '/admin/callback',
            scope='openid groups',
            code_challenge_method='S256',
        )
        # Authlib's typeshed stub omits its requests.Session base.
        with cast(requests.Session, client):
            yield client


@dataclass(frozen=True)
class _Login:
    state: str
    nonce: str
    verifier: str


@dataclass(frozen=True)
class _Session:
    subject: str
    sid: str | None
    expires: int
    id_token: str

    def matches(self, subject: str | None, sid: str | None) -> bool:
        return (subject is None or subject == self.subject) and (sid is None or sid == self.sid)


def _deny() -> Response:
    return PlainTextResponse('Kein Zugriff', status_code=403, headers=_PRIVATE_HEADERS)


class _Claims(BaseModel):
    sub: str | None = Field(default=None, pattern=r'\S')
    sid: str | None = Field(default=None, min_length=1)
    exp: int
    jti: str | None = None
    events: dict[str, object] | None = None
    nonce: str | None = None
    groups: list[str] = Field(default_factory=list)


class _Provider:
    """Verify signed claims only against the configured Pocket ID issuer."""

    def __init__(self, config: PocketID) -> None:
        self.config = config
        discovery = _get_json(config.issuer + '/.well-known/openid-configuration')
        if discovery.get('issuer') != config.issuer:
            raise ValueError('Pocket ID issuer mismatch')
        self.metadata = _Metadata.model_validate(discovery)
        self.keys: jwt.PyJWKSet | None = None
        self.refresh_at = 0.0
        self.retry_at = 0.0
        self.lock = threading.Lock()

    def verify(self, token: str) -> _Claims:
        kid = jwt.get_unverified_header(token)['kid']
        key = self.signing_key(kid)
        claims = jwt.decode(
            token,
            key.key,
            algorithms=['RS256'],
            issuer=self.config.issuer,
            audience=self.config.client_id,
            options={'require': ['exp', 'iat']},
        )
        client = self.config.client_id
        if claims.get('azp', client) != client or claims['aud'] not in (client, [client]):
            raise ValueError('Unexpected authorized party or additional audience')
        return _Claims.model_validate(claims)

    def signing_key(self, kid: str) -> jwt.PyJWK:
        with self.lock:
            now = time.monotonic()
            if self.keys is None or now >= self.refresh_at:
                self.keys = jwt.PyJWKSet.from_dict(_get_json(self.metadata.jwks_uri))
                self.refresh_at = now + 60
            try:
                return self.keys[kid]
            except KeyError:
                # A rotated key should work immediately; arbitrary key IDs must not flood Pocket ID.
                if now < self.retry_at:
                    raise
                self.retry_at = now + 10
                self.keys = jwt.PyJWKSet.from_dict(_get_json(self.metadata.jwks_uri))
                return self.keys[kid]


def _first_logout(engine: sa.Engine, jti: str, expiry: int) -> bool:
    """Remember signed event IDs until expiry, including across worker restarts."""
    with engine.begin() as db:
        db.exec_driver_sql('DELETE FROM admin_logout WHERE expires <= unixepoch()')
        result = db.exec_driver_sql(
            'INSERT INTO admin_logout (digest, expires) VALUES (?, ?) ON CONFLICT DO NOTHING',
            (hashlib.sha256(jti.encode()).digest(), expiry),
        )
        return result.rowcount == 1


def admin_router(config: PocketID, engine: sa.Engine) -> APIRouter:
    """Keep the authorization flow bound to this browser and application process."""
    router = APIRouter(prefix='/admin')
    provider = _Provider(config)
    metadata = provider.metadata
    pending: TTLCache[str, _Login] = TTLCache(maxsize=1024, ttl=300)
    sessions: TLRUCache[str, _Session] = TLRUCache(1024, lambda _, session, now: session.expires, timer=time.time)
    lock = threading.Lock()
    with engine.begin() as db:
        db.exec_driver_sql(
            'CREATE TABLE IF NOT EXISTS admin_logout (digest BLOB PRIMARY KEY, expires INTEGER NOT NULL)'
        )

    @router.get('')
    def admin(request: Request) -> Response:
        with lock:
            session = sessions.get(request.cookies.get(_ADMIN_COOKIE, ''))
        if session:
            return HTMLResponse(
                '<!doctype html><html lang="de"><meta charset="utf-8"><title>Resource Booking</title>'
                '<main><h1>Resource Booking – Verwaltung</h1>'
                f'<p>Angemeldet: {html.escape(session.subject)}</p>'
                '<form method="post" action="/admin/logout"><button>Abmelden</button></form></main></html>',
                headers=_PRIVATE_HEADERS,
            )
        login = _Login(secrets.token_urlsafe(32), secrets.token_urlsafe(32), secrets.token_urlsafe(48))
        with config.client() as client:
            url, _ = client.create_authorization_url(
                metadata.authorization_endpoint, state=login.state, nonce=login.nonce, code_verifier=login.verifier
            )
        handle = secrets.token_urlsafe(32)
        with lock:
            pending[handle] = login
        response = RedirectResponse(url, status_code=303, headers=_PRIVATE_HEADERS)
        response.set_cookie(_LOGIN_COOKIE, handle, secure=True, httponly=True, max_age=300)
        return response

    @router.get('/callback')
    def callback(request: Request, code: str = '', state: str = '') -> Response:
        with lock:
            login = pending.pop(request.cookies.get(_LOGIN_COOKIE, ''), None)
        if not login or not code or not secrets.compare_digest(login.state.encode(), state.encode()):
            return _deny()
        try:
            with config.client() as client:
                token = client.fetch_token(
                    metadata.token_endpoint,
                    code=code,
                    code_verifier=login.verifier,
                    grant_type='authorization_code',
                    timeout=5,
                    allow_redirects=False,
                )['id_token']
            claims = provider.verify(token)
        except (OAuthError, jwt.PyJWTError, requests.RequestException, KeyError, ValueError) as error:
            _logger.warning('Pocket ID sign-in rejected: %s', type(error).__name__)
            return _deny()
        if not claims.sub or claims.nonce != login.nonce or 'bus-booking-admins' not in claims.groups:
            return _deny()
        handle = secrets.token_urlsafe(32)
        with lock:
            sessions.pop(request.cookies.get(_ADMIN_COOKIE, ''), None)
            sessions[handle] = _Session(claims.sub, claims.sid, claims.exp, token)
        response = RedirectResponse('/admin', status_code=303, headers=_PRIVATE_HEADERS)
        response.delete_cookie(_LOGIN_COOKIE, secure=True, httponly=True)
        response.set_cookie(_ADMIN_COOKIE, handle, secure=True, httponly=True)
        return response

    @router.post('/logout')
    def logout(request: Request) -> Response:
        if request.headers.get('origin') != config.origin:
            return _deny()
        with lock:
            session = sessions.pop(request.cookies.get(_ADMIN_COOKIE, ''), None)
        if not session:
            return _deny()
        query = urlencode({'id_token_hint': session.id_token, 'client_id': config.client_id})
        response = RedirectResponse(
            metadata.end_session_endpoint + '?' + query, status_code=303, headers=_PRIVATE_HEADERS
        )
        response.delete_cookie(_ADMIN_COOKIE, secure=True, httponly=True)
        return response

    @router.post('/backchannel-logout')
    def backchannel_logout(logout_token: Annotated[str, Form()] = '') -> Response:
        try:
            if jwt.get_unverified_header(logout_token).get('typ') != 'logout+jwt':
                return Response(status_code=400)
            claims = provider.verify(logout_token)
        except requests.RequestException:
            return Response(status_code=503)
        except jwt.PyJWTError, KeyError, ValueError:
            return Response(status_code=400)
        event = 'http://schemas.openid.net/event/backchannel-logout'
        if (
            'nonce' in claims.model_fields_set
            or not claims.jti
            or not (claims.sub or claims.sid)
            or claims.events != {event: {}}
        ):
            return Response(status_code=400)
        if _first_logout(engine, claims.jti, claims.exp):
            with lock:
                for handle, session in list(sessions.items()):
                    if session.matches(claims.sub, claims.sid):
                        sessions.pop(handle, None)
        return Response(status_code=200)

    return router
