class UserDatabase:
    def __init__(self):
        self.users = {
            "alice@example.com": {"password_hash": "hash:alice", "role": "admin"},
            "bob@example.com": {"password_hash": "hash:bob", "role": "member"},
        }

    def find_user_by_email(self, email: str):
        return self.users.get(email)

    def save_user_session(self, email: str, token: str) -> None:
        print(f"session saved for {email}: {token}")
