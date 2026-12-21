"""Loopback-only Playwright fixture using the built client and an isolated Pocket ID boundary."""

import html
import json
import subprocess
import time

from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlencode

import requests_mock
import uvicorn

from fastapi.responses import HTMLResponse, PlainTextResponse
from jwt.algorithms import RSAAlgorithm
from requests_mock.request import _RequestObjectProxy

from resource_booking.application import Settings, create_app
from tests.resource_booking.test_identity import CLIENT, ISSUER, KEY, signed_token


def issue(request: _RequestObjectProxy, context: object) -> dict[str, str]:
    role, nonce = parse_qs(request.text)['code'][0].split(':', 1)
    token = signed_token(
        sub=role,
        nonce=nonce,
        groups=[role],
        auth_time=int(time.time()),
        email=f'{role}@example.org',
        email_verified=True,
    )
    return {'access_token': 'opaque', 'token_type': 'Bearer', 'id_token': token}


ORIGIN = 'https://127.0.0.1:8412'


def authorize(state: str, nonce: str) -> HTMLResponse:
    links = []
    for role in ('operators', 'unassigned', 'rejected', 'guest', 'caretaker'):
        code = f'{role}:{nonce}' if role != 'rejected' else 'rejected:wrong'
        query = urlencode({'code': code, 'state': state})
        links.append(f'<a href="/admin/callback?{html.escape(query)}">{role}</a>')
    return HTMLResponse(' '.join(links))


def signed_out() -> PlainTextResponse:
    return PlainTextResponse('Signed out')


if __name__ == '__main__':
    with TemporaryDirectory() as directory, requests_mock.Mocker() as provider:
        data = Path(directory)
        key = data / 'key.pem'
        cert = data / 'cert.pem'
        subprocess.run(
            [
                'openssl',
                'req',
                '-x509',
                '-newkey',
                'rsa:2048',
                '-nodes',
                '-days',
                '1',
                '-subj',
                '/CN=localhost',
                '-keyout',
                str(key),
                '-out',
                str(cert),
            ],
            check=True,
            stderr=subprocess.PIPE,
        )
        provider.get(
            ISSUER + '/.well-known/openid-configuration',
            json={
                'issuer': ISSUER,
                'authorization_endpoint': ORIGIN + '/authorize',
                'token_endpoint': ISSUER + '/token',
                'jwks_uri': ISSUER + '/keys',
                'end_session_endpoint': ORIGIN + '/end-session',
            },
        )
        provider.get(
            ISSUER + '/keys', json={'keys': [dict(json.loads(RSAAlgorithm.to_jwk(KEY.public_key())), kid='one')]}
        )
        provider.post(ISSUER + '/token', json=issue)
        settings = Settings.model_validate(
            {
                'data_dir': data,
                'frontend_dir': Path('../frontend/dist'),
                'pocket_id': {
                    'origin': ORIGIN,
                    'issuer': ISSUER,
                    'client_id': CLIENT,
                    'client_secret': 'test-only',
                    'admin_group': 'operators',
                },
            }
        )
        app = create_app(settings)
        app.get('/authorize')(authorize)
        app.get('/end-session')(signed_out)
        uvicorn.run(
            app,
            host='127.0.0.1',
            port=8412,
            ssl_keyfile=str(key),
            ssl_certfile=str(cert),
            access_log=False,
        )
