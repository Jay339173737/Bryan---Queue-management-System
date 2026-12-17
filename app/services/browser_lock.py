from flask import request
from itsdangerous import URLSafeSerializer, BadSignature

from core.extensions import app


# ---------- IP / UA bound browser lock ----------
def _ser():
    return URLSafeSerializer(app.secret_key, salt='lock')


def _fingerprint():
    # simple fingerprint: IP + first 64 chars of UA
    return f"{request.remote_addr}|{request.headers.get('User-Agent', '')[:64]}"


def _set_lock(resp, tid):
    val = _ser().dumps({'tid': tid, 'fp': _fingerprint()})
    resp.set_cookie('lock', val, max_age=86400, httponly=True, samesite='Lax')


def _clear_lock(resp):
    resp.set_cookie('lock', '', expires=0)


def _get_lock():
    try:
        data = _ser().loads(request.cookies.get('lock', ''))
        if data.get('fp') != _fingerprint():
            return None          # wrong IP or UA
        return data['tid']
    except BadSignature:
        return None
