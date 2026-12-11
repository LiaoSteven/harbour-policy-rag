from dataclasses import dataclass
import hashlib
import hmac
import os
import secrets
import time

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer


@dataclass(frozen=True)
class Login:
    password: str
    scope: str


class Auth:
    def __init__(self, prefix, defaults):
        self.demo = os.getenv(f"{prefix}_DEMO", "1") == "1"
        self.logins = {}
        for user, scope in defaults.items():
            password = f"{user}-demo" if self.demo else os.getenv(f"{prefix}_{user.upper()}_PASSWORD", "")
            if not self.demo and (len(password) < 14 or password == f"{user}-demo"):
                raise RuntimeError(f"Set a strong {prefix}_{user.upper()}_PASSWORD to disable demo mode.")
            self.logins[user] = Login(password, scope)
        key = os.getenv(f"{prefix}_SIGNING_KEY")
        if key and len(key) < 32:
            raise RuntimeError(f"{prefix}_SIGNING_KEY requires at least 32 characters.")
        self.key = key.encode() if key else secrets.token_bytes(32)
        bearer = HTTPBearer(auto_error=False)

        def dependency(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
            return self.authenticate(credentials.credentials if credentials else "")

        self.require = dependency

    def sign(self, payload):
        return hmac.new(self.key, payload.encode(), hashlib.sha256).hexdigest()

    def login(self, user, password):
        account = self.logins.get(user)
        expected = account.password if account else secrets.token_hex(16)
        if not hmac.compare_digest(expected.encode(), password.encode()) or account is None:
            raise HTTPException(401, "Invalid account or password.")
        payload = f"{user}.{int(time.time()) + 3600}"
        return {"token": f"{payload}.{self.sign(payload)}", "user": user, "scope": account.scope}

    def authenticate(self, token):
        user, _, tail = token.partition(".")
        expiry, _, signature = tail.partition(".")
        if (
            user not in self.logins or not expiry.isascii() or not expiry.isdecimal()
            or len(expiry) > 12 or not signature.isascii()
            or int(expiry) <= time.time()
            or not hmac.compare_digest(signature, self.sign(f"{user}.{expiry}"))
        ):
            raise HTTPException(401, "Sign in to continue.", headers={"WWW-Authenticate": "Bearer"})
        return self.logins[user].scope
