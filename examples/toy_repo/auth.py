from db import UserDatabase
from utils import make_session_token, verify_password


class AuthService:
    def __init__(self, database: UserDatabase):
        self.database = database

    def login(self, email: str, password: str) -> str | None:
        user = self.database.find_user_by_email(email)
        if user is None:
            return None
        if not verify_password(password, user["password_hash"]):
            return None
        token = make_session_token(email)
        self.database.save_user_session(email, token)
        return token

    def is_admin(self, email: str) -> bool:
        user = self.database.find_user_by_email(email)
        return bool(user and user.get("role") == "admin")
