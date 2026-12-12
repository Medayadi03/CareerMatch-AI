"""Sign-up, sign-in, sessions and account deletion: the rules, without HTTP.

- Session token: 32 random bytes (secrets), given to the browser in an HttpOnly cookie.
  Only its SHA-256 is stored. Lifetime: `session_hours`, or `remember_days` when the
  candidate ticks « Se souvenir de moi ». Sign-out deletes it server-side.
- Lockout: 5 wrong passwords in a row lock the account for 15 minutes (counted per
  account, on top of the per-IP rate limit of the API). A success resets the counter.
- Unknown e-mail and wrong password give the same answer and the same cost (a dummy
  Argon2 verification), so sign-in does not reveal which e-mails have an account.
- Personal token (for the MCP server): same mechanism, kind "token", 90 days, one per
  account (a new one revokes the previous one), shown once.
"""

import hashlib
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from app.auth import passwords
from app.auth.models import Credentials, SignUp, User
from app.auth.repository import AccountRecord, AccountRepository, SessionKind, SessionRecord

MAX_FAILURES = 5
LOCK = timedelta(minutes=15)
TOKEN_LIFETIME = timedelta(days=90)


class AuthError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(code)
        self.status, self.code, self.message = status, code, message


BAD_CREDENTIALS = AuthError(401, "bad_credentials", "Adresse e-mail ou mot de passe incorrect.")


@dataclass(frozen=True)
class Session:
    user: User
    token: str
    expires_at: datetime
    persistent: bool  # « Se souvenir de moi »: the cookie outlives the browser


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _user(record: AccountRecord) -> User:
    return User(id=record.id, email=record.email, name=record.name, created_at=record.created_at)


class AuthService:
    def __init__(
        self,
        accounts: AccountRepository,
        session_hours: int = 12,
        remember_days: int = 30,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.accounts = accounts
        self.session_lifetime = timedelta(hours=session_hours)
        self.remember_lifetime = timedelta(days=remember_days)
        self.clock = clock

    def signup(self, form: SignUp) -> Session:
        problem = passwords.policy_error(form.password, form.email)
        if problem:
            raise AuthError(422, "weak_password", problem)
        record = AccountRecord(
            id=secrets.token_urlsafe(16),
            email=form.email,
            name=form.name,
            password_hash=passwords.hash_password(form.password),
            created_at=self.clock(),
        )
        if not self.accounts.create(record):
            raise AuthError(
                409, "email_taken", "Un compte existe déjà avec cette adresse : connectez-vous."
            )
        return self._open(record, "session", form.remember)

    def login(self, form: Credentials) -> Session:
        now = self.clock()
        record = self.accounts.by_email(form.email)
        if record and record.locked_until and record.locked_until > now:
            passwords.verify(None, form.password)  # same cost as a real attempt
            minutes = max(1, int((record.locked_until - now).total_seconds() // 60) + 1)
            raise AuthError(
                423,
                "account_locked",
                f"Trop d'essais : compte verrouillé, réessayez dans {minutes} min.",
            )
        if record is None or not passwords.verify(record.password_hash, form.password):
            if record is not None:
                failures = record.failed_attempts + 1
                locked = now + LOCK if failures >= MAX_FAILURES else None
                self.accounts.record_attempt(record.id, 0 if locked else failures, locked)
            raise BAD_CREDENTIALS
        if record.failed_attempts or record.locked_until:
            self.accounts.record_attempt(record.id, 0, None)
        if passwords.needs_rehash(record.password_hash):
            self.accounts.set_password_hash(record.id, passwords.hash_password(form.password))
        return self._open(record, "session", form.remember)

    def _open(self, record: AccountRecord, kind: SessionKind, remember: bool) -> Session:
        now = self.clock()
        if kind == "token":
            lifetime = TOKEN_LIFETIME
        else:
            lifetime = self.remember_lifetime if remember else self.session_lifetime
        token = secrets.token_urlsafe(32)
        expires = now + lifetime
        self.accounts.drop_expired(now)  # housekeeping, cheap at this scale
        self.accounts.add_session(SessionRecord(token_hash(token), record.id, kind, now, expires))
        return Session(_user(record), token, expires, remember)

    def lookup(self, token: str) -> User | None:
        if not token or len(token) > 128:
            return None
        session = self.accounts.session(token_hash(token))
        if session is None:
            return None
        if session.expires_at <= self.clock():
            self.accounts.drop_session(session.token_hash)
            return None
        record = self.accounts.by_id(session.user_id)
        return _user(record) if record else None

    def logout(self, token: str) -> None:
        if token and len(token) <= 128:
            self.accounts.drop_session(token_hash(token))

    def personal_token(self, user: User) -> Session:
        record = self.accounts.by_id(user.id)
        if record is None:
            raise BAD_CREDENTIALS
        self.accounts.drop_sessions(user.id, "token")
        return self._open(record, "token", remember=False)

    def check_password(self, user: User, password: str) -> None:
        record = self.accounts.by_id(user.id)
        if record is None or not passwords.verify(record.password_hash, password):
            raise AuthError(403, "bad_password", "Mot de passe incorrect.")

    def delete_account(self, user: User) -> None:
        self.accounts.delete_user(user.id)  # sessions and items follow (cascade)
