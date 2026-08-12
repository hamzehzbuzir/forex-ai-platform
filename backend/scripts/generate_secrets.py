from __future__ import annotations

import argparse
import secrets
from pathlib import Path

from cryptography.fernet import Fernet


def replace_or_append(
    text: str,
    key: str,
    value: str,
) -> str:
    lines = text.splitlines()
    updated = False
    output: list[str] = []

    for line in lines:
        if line.startswith(f"{key}="):
            output.append(f"{key}={value}")
            updated = True
        else:
            output.append(line)

    if not updated:
        output.append(f"{key}={value}")

    return "\n".join(output).rstrip() + "\n"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--write-env",
        action="store_true",
        help="Create or update the local .env file.",
    )
    args = parser.parse_args()

    jwt_secret = secrets.token_urlsafe(64)
    encryption_key = (
        Fernet.generate_key().decode("utf-8")
    )

    print(f"JWT_SECRET_KEY={jwt_secret}")
    print(
        f"APP_ENCRYPTION_KEY={encryption_key}"
    )

    if not args.write_env:
        return

    root = Path(__file__).resolve().parents[1]
    env_path = root / ".env"
    example_path = root / ".env.example"

    if env_path.exists():
        env_text = env_path.read_text(
            encoding="utf-8"
        )
    else:
        env_text = example_path.read_text(
            encoding="utf-8"
        )

    env_text = replace_or_append(
        env_text,
        "JWT_SECRET_KEY",
        jwt_secret,
    )
    env_text = replace_or_append(
        env_text,
        "APP_ENCRYPTION_KEY",
        encryption_key,
    )

    env_path.write_text(
        env_text,
        encoding="utf-8",
    )

    print(f"Updated {env_path}")


if __name__ == "__main__":
    main()
