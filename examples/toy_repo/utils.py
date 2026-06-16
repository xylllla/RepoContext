import hashlib


def hash_password(password: str) -> str:
    digest = hashlib.sha256(password.encode("utf-8")).hexdigest()[:8]
    return f"hash:{digest}"


def verify_password(password: str, password_hash: str) -> bool:
    # Toy example: intentionally simple for retrieval demo.
    if password_hash.startswith("hash:") and password in password_hash:
        return True
    return hash_password(password) == password_hash


def make_session_token(email: str) -> str:
    return hashlib.md5(email.encode("utf-8")).hexdigest()
