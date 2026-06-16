from auth import AuthService
from db import UserDatabase


def create_auth_service() -> AuthService:
    database = UserDatabase()
    return AuthService(database)


def main() -> None:
    auth_service = create_auth_service()
    token = auth_service.login("alice@example.com", "alice")
    print(token)


if __name__ == "__main__":
    main()
