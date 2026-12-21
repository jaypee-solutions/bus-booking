"""One Pocket ID sign-in for every user."""

import hashlib
import logging
import secrets
import threading
import time

from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Annotated, Literal, cast
from urllib.parse import urlencode

import jwt
import requests
import sqlalchemy as sa

from authlib.integrations.base_client import OAuthError
from authlib.integrations.requests_client import OAuth2Session
from cachetools import TLRUCache, TTLCache
from fastapi import APIRouter, Form, HTTPException, Request, Response
from fastapi.responses import PlainTextResponse, RedirectResponse
from pydantic import BaseModel, Field, SecretStr, StrictInt

from resource_booking.booking_groups import booking_groups_router
from resource_booking.bookings import bookings_router
from resource_booking.calendar import calendar_router
from resource_booking.fields import fields_router
from resource_booking.permissions import has_access, permissions_router, refresh_memberships
from resource_booking.publication import Viewer, publication_router
from resource_booking.resources import resources_router, scrub_resource_audit
from resource_booking.users import Actor, bind, migrate, scrub_user_audit, users_router

Origin = Annotated[str, Field(pattern=r'^https://[a-zA-Z0-9.-]+(:\d+)?$')]
Endpoint = Annotated[str, Field(pattern=r'^https://[a-zA-Z0-9.-]+(:\d+)?/[^?#\s]*$')]
_logger = logging.getLogger(__name__)
_SESSION_COOKIE = '__Host-session'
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
    admin_group: str = Field(pattern=r'^\S(.*\S)?$')

    @contextmanager
    def client(self) -> Generator[OAuth2Session]:
        """Create a fresh confidential client for one protocol exchange."""
        client = OAuth2Session(
            self.client_id,
            self.client_secret.get_secret_value(),
            redirect_uri=self.origin + '/admin/callback',
            scope='openid email groups',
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
    started: int
    previous: str | None


@dataclass(frozen=True)
class _Identity:
    issuer: str
    subject: str


class SessionView(BaseModel):
    """The browser needs capabilities, not provider identifiers or tokens."""

    state: Literal['disabled', 'anonymous', 'expired', 'unassigned', 'assigned', 'admin']
    verified: bool = False


@dataclass(frozen=True)
class _Session:
    identity: _Identity
    user_id: str
    admin: bool
    verified_until: int
    sid: str | None
    expires: int
    id_token: str

    def matches(self, subject: str | None, sid: str | None) -> bool:
        return (subject is None or subject == self.identity.subject) and (sid is None or sid == self.sid)


def _deny() -> Response:
    return PlainTextResponse('Kein Zugriff', status_code=403, headers=_PRIVATE_HEADERS)


class _Claims(BaseModel):
    sub: str | None = Field(default=None, pattern=r'\S')
    sid: str | None = Field(default=None, min_length=1)
    exp: StrictInt
    iat: StrictInt
    auth_time: StrictInt | None = None
    jti: str | None = None
    events: dict[str, object] | None = None
    nonce: str | None = None
    groups: list[str] = Field(default_factory=list)
    email: str | None = None
    email_verified: object = None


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


def _first_logout(db: sa.Connection, jti: str, expiry: int) -> bool:
    """Remember signed event IDs until expiry, including across worker restarts."""
    db.exec_driver_sql('DELETE FROM admin_logout WHERE expires <= unixepoch()')
    result = db.exec_driver_sql(
        'INSERT INTO admin_logout (digest, expires) VALUES (?, ?) ON CONFLICT DO NOTHING',
        (hashlib.sha256(jti.encode()).digest(), expiry),
    )
    return result.rowcount == 1


def _scrub_audit(db: sa.Connection) -> None:
    db.exec_driver_sql(
        'UPDATE identity_audit SET issuer = NULL, subject = NULL '
        "WHERE subject IS NOT NULL AND occurred <= unixepoch('now', '-3 years', 'floor')"
    )


def _audit(db: sa.Connection, action: str, identity: _Identity) -> None:
    _scrub_audit(db)
    db.exec_driver_sql(
        'INSERT INTO identity_audit (action, issuer, subject) VALUES (?, ?, ?)',
        (action, identity.issuer, identity.subject),
    )


def identity_router(config: PocketID | None, engine: sa.Engine, site: Path | None) -> APIRouter:
    """Keep the authorization flow bound to this browser and application process."""
    router = APIRouter()
    sessions: TLRUCache[str, _Session] = TLRUCache(1024, lambda _, session, now: session.expires, timer=time.time)
    lock = threading.Lock()
    migrate(engine)
    origin = config.origin if config else None

    def revoke(user_id: str) -> None:
        for handle, session in list(sessions.items()):
            if session.user_id == user_id:
                sessions.pop(handle, None)

    @contextmanager
    def authorize(request: Request, *, scoped: bool = False) -> Generator[Actor]:
        with lock:
            current = sessions.get(request.cookies.get(_SESSION_COOKIE, ''))
            if not current:
                raise HTTPException(401, 'expired')
            if not (current.admin or scoped) or (request.method != 'GET' and request.headers.get('origin') != origin):
                raise HTTPException(403, 'denied')
            with engine.begin() as db:
                if request.method != 'GET':
                    db.exec_driver_sql('PRAGMA foreign_keys=ON')
                    db.exec_driver_sql('BEGIN IMMEDIATE')
                    scrub_user_audit(db)
                    scrub_resource_audit(db)
                elif scoped:
                    db.exec_driver_sql('BEGIN')
                yield Actor(db, current.user_id, current.verified_until > time.time(), revoke, current.admin)

    @contextmanager
    def read_publication(request: Request) -> Generator[Viewer]:
        with lock, engine.connect() as db:
            current = sessions.get(request.cookies.get(_SESSION_COOKIE, ''))
            db.exec_driver_sql('BEGIN')
            yield Viewer(db, current.user_id if current else None, bool(current and current.admin))

    router.include_router(users_router(authorize))
    router.include_router(permissions_router(authorize))
    scoped_access = partial(authorize, scoped=True)
    router.include_router(publication_router(scoped_access, read_publication, site))
    router.include_router(booking_groups_router(authorize, scoped_access))
    router.include_router(bookings_router(scoped_access))
    router.include_router(calendar_router(scoped_access, read_publication))
    router.include_router(resources_router(authorize, site, scoped_access))
    router.include_router(fields_router(authorize, scoped_access))

    @router.get('/api/v1/session')
    def session_view(request: Request, response: Response) -> SessionView:
        response.headers['Cache-Control'] = 'no-store'
        if config is None:
            return SessionView(state='disabled')
        handle = request.cookies.get(_SESSION_COOKIE)
        with lock:
            current = sessions.get(handle or '')
            if not current:
                return SessionView(state='expired' if handle else 'anonymous')
            if current.admin:
                return SessionView(state='admin', verified=current.verified_until > time.time())
            with engine.connect() as db:
                return SessionView(state='assigned' if has_access(db, current.user_id) else 'unassigned')

    with engine.begin() as db:
        db.exec_driver_sql(
            'CREATE TABLE IF NOT EXISTS identity_audit (occurred INTEGER NOT NULL DEFAULT (unixepoch()), '
            'action TEXT NOT NULL, issuer TEXT, subject TEXT)'
        )
        db.exec_driver_sql(
            'CREATE INDEX IF NOT EXISTS identity_audit_expiry ON identity_audit(occurred) WHERE subject IS NOT NULL'
        )
        _scrub_audit(db)
        scrub_resource_audit(db)

    if config is None:
        return router

    provider = _Provider(config)
    metadata = provider.metadata
    pending: TTLCache[str, _Login] = TTLCache(maxsize=1024, ttl=300)
    with engine.begin() as db:
        db.exec_driver_sql(
            'CREATE TABLE IF NOT EXISTS admin_logout (digest BLOB PRIMARY KEY, expires INTEGER NOT NULL)'
        )

    def challenge(previous: str | None = None) -> Response:
        login = _Login(
            secrets.token_urlsafe(32), secrets.token_urlsafe(32), secrets.token_urlsafe(48), int(time.time()), previous
        )
        with provider.config.client() as client:
            url, _ = client.create_authorization_url(
                metadata.authorization_endpoint,
                state=login.state,
                nonce=login.nonce,
                code_verifier=login.verifier,
                **({'max_age': '0'} if previous else {}),
            )
        handle = secrets.token_urlsafe(32)
        with lock:
            pending[handle] = login
        response = RedirectResponse(url, status_code=303, headers=_PRIVATE_HEADERS)
        response.set_cookie(_LOGIN_COOKIE, handle, secure=True, httponly=True, max_age=300)
        return response

    @router.get('/login', include_in_schema=False)
    def login() -> Response:
        return challenge()

    @router.post('/admin/reauthenticate', include_in_schema=False)
    def reauthenticate(request: Request) -> Response:
        handle = request.cookies.get(_SESSION_COOKIE, '')
        with lock:
            current = sessions.get(handle)
        if request.headers.get('origin') != provider.config.origin or not current or not current.admin:
            return _deny()
        return challenge(handle)

    @router.get('/admin/callback', include_in_schema=False)
    def callback(request: Request, code: str = '', state: str = '') -> Response:
        with lock:
            login = pending.pop(request.cookies.get(_LOGIN_COOKIE, ''), None)
        if not login or not code or not secrets.compare_digest(login.state.encode(), state.encode()):
            return _deny()
        try:
            with provider.config.client() as client:
                token = client.fetch_token(
                    metadata.token_endpoint,
                    code=code,
                    code_verifier=login.verifier,
                    grant_type='authorization_code',
                    timeout=5,
                    allow_redirects=False,
                )['id_token']
            claims = provider.verify(token)
        except (OAuthError, jwt.PyJWTError, requests.RequestException, KeyError, TypeError, ValueError) as error:
            _logger.warning('Pocket ID sign-in rejected: %s', type(error).__name__)
            return _deny()
        if not claims.sub or claims.nonce != login.nonce or claims.events is not None:
            return _deny()
        return establish_session(request, login, claims, _Identity(provider.config.issuer, claims.sub), token)

    def establish_session(
        request: Request, login: _Login, claims: _Claims, identity: _Identity, token: str
    ) -> Response:
        admin = provider.config.admin_group in claims.groups
        old = request.cookies.get(_SESSION_COOKIE, '')
        handle = secrets.token_urlsafe(32)
        verified_until = 0
        with lock:
            if login.previous:
                previous = sessions.get(old)
                if old != login.previous or not previous or previous.identity != identity:
                    return _deny()
                if not admin or claims.auth_time is None or not login.started <= claims.auth_time <= claims.iat:
                    sessions.pop(old, None)
                    with engine.begin() as db:
                        if not admin:
                            revoke(previous.user_id)
                            db.exec_driver_sql('UPDATE users SET admin_until=0 WHERE id=?', (previous.user_id,))
                        _audit(db, 'reauthenticate.denied', identity)
                    return _deny()
                verified_until = login.started + 300
            with engine.begin() as db:
                db.exec_driver_sql('BEGIN IMMEDIATE')
                scrub_user_audit(db)
                user_id = bind(
                    db,
                    identity.issuer,
                    identity.subject,
                    claims.email if claims.email_verified is True else None,
                    claims.exp if admin else 0,
                )
                if user_id is None:
                    _audit(db, 'login.suspended', identity)
                    return _deny()
                refresh_memberships(db, user_id, claims.groups)
                action = 'login.admin' if admin else 'login.assigned' if has_access(db, user_id) else 'login.unassigned'
                _audit(db, 'reauthenticate' if login.previous else action, identity)
            if not admin:
                for key, session in list(sessions.items()):
                    if session.user_id == user_id and session.admin:
                        sessions.pop(key, None)
            sessions.pop(old, None)
            sessions[handle] = _Session(identity, user_id, admin, verified_until, claims.sid, claims.exp, token)
        response = RedirectResponse('/', status_code=303, headers=_PRIVATE_HEADERS)
        response.delete_cookie(_LOGIN_COOKIE, secure=True, httponly=True)
        response.set_cookie(_SESSION_COOKIE, handle, secure=True, httponly=True)
        return response

    @router.post('/admin/logout', include_in_schema=False)
    def logout(request: Request) -> Response:
        if request.headers.get('origin') != provider.config.origin:
            return _deny()
        with lock:
            session = sessions.pop(request.cookies.get(_SESSION_COOKIE, ''), None)
            pending.pop(request.cookies.get(_LOGIN_COOKIE, ''), None)
        if not session:
            return _deny()
        with engine.begin() as db:
            _audit(db, 'logout', session.identity)
        query = urlencode({'id_token_hint': session.id_token, 'client_id': provider.config.client_id})
        response = RedirectResponse(
            metadata.end_session_endpoint + '?' + query, status_code=303, headers=_PRIVATE_HEADERS
        )
        response.headers['Clear-Site-Data'] = '"storage"'
        response.delete_cookie(_SESSION_COOKIE, secure=True, httponly=True)
        response.delete_cookie(_LOGIN_COOKIE, secure=True, httponly=True)
        return response

    @router.post('/admin/backchannel-logout', include_in_schema=False)
    def backchannel_logout(logout_token: Annotated[str, Form()] = '') -> Response:
        try:
            if jwt.get_unverified_header(logout_token).get('typ') != 'logout+jwt':
                return Response(status_code=400)
            claims = provider.verify(logout_token)
        except requests.RequestException:
            return Response(status_code=503)
        except jwt.PyJWTError, KeyError, TypeError, ValueError:
            return Response(status_code=400)
        event = 'http://schemas.openid.net/event/backchannel-logout'
        if (
            'nonce' in claims.model_fields_set
            or not claims.jti
            or not (claims.sub or claims.sid)
            or claims.events != {event: {}}
        ):
            return Response(status_code=400)
        with lock, engine.begin() as db:
            if _first_logout(db, claims.jti, claims.exp):
                for handle, session in list(sessions.items()):
                    if session.matches(claims.sub, claims.sid):
                        sessions.pop(handle, None)
                        _audit(db, 'logout.provider', session.identity)
        return Response(status_code=200)

    return router
