import os

from mongo_app import app, initialize_database


def main():
    initial_password = initialize_database()
    print("Default admin username: admin")
    if initial_password is not None:
        print(f"One-time admin password (change after first sign-in): {initial_password}")
    host = os.environ.get("DIGIBAYELSA_HOST", "127.0.0.1")
    port = int(os.environ.get("DIGIBAYELSA_PORT", "8000"))
    print(f"DIGIBAYELSA is available at http://{host}:{port}")
    app.run(host=host, port=port)


if __name__ == "__main__":
    main()
