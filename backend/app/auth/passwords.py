"""Password hashing (Argon2id) and policy.

- Argon2id, the OWASP-recommended algorithm, with argon2-cffi defaults (64 MiB, 3 passes,
  4 lanes): each guess costs an attacker memory and time. Salt per password, built in.
- Policy after NIST SP 800-63B: length matters, not composition rules. 10 to 128
  characters, not a well-known password, not the e-mail, not one repeated character.
- A hash made with older parameters is upgraded at the next successful sign-in.
"""

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

HASHER = PasswordHasher()
# Verified against when the e-mail is unknown: same cost, so timing does not tell.
DUMMY_HASH = HASHER.hash("careermatch-dummy-password")
MIN_LENGTH = 10
COMMON = {
    "azertyuiop", "qwertyuiop", "motdepasse", "password1", "password12", "password123",
    "1234567890", "0123456789", "123456789a", "azerty1234", "azerty12345", "qwerty1234",
    "iloveyou12", "bonjour123", "soleil1234", "motdepasse1", "motdepasse123", "admin12345",
    "welcome123", "careermatch", "careermatch1", "stagepfe2026", "tunisie123",
}  # fmt: skip


def policy_error(password: str, email: str) -> str | None:
    """Why the password is refused, in French, or None when it is acceptable."""
    if len(password) < MIN_LENGTH:
        return f"Le mot de passe doit contenir au moins {MIN_LENGTH} caractères."
    if len(password) > 128:
        return "Le mot de passe dépasse 128 caractères."
    lowered = password.lower()
    if lowered in COMMON or len(set(lowered)) < 4:
        return "Ce mot de passe est trop courant : choisissez-en un autre."
    local = email.split("@", 1)[0].lower()
    if lowered == email.lower() or (len(local) >= 4 and local in lowered):
        return "Le mot de passe ne doit pas reprendre votre adresse e-mail."
    return None


def hash_password(password: str) -> str:
    return HASHER.hash(password)


def verify(password_hash: str | None, password: str) -> bool:
    try:
        return HASHER.verify(password_hash or DUMMY_HASH, password) and password_hash is not None
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    return HASHER.check_needs_rehash(password_hash)
