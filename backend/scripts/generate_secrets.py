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


def configured_value(text: str, key: str) -> str | None:
    prefix = f"{key}="
    for line in text.splitlines():
        if line.startswith(prefix):
            value = line[len(prefix):].strip()
            return value or None
    return None


def needs_secret(value: str | None) -> bool:
    if value is None:
        return True
    normalized = value.strip().upper()
    return normalized.startswith("CHANGE_ME") or normalized.startswith(
        "REPLACE_WITH"
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--write-env",
        action="store_true",
        help="Create or update the local .env file.",
    )
    args = parser.parse_args()

    if not args.write_env:
        jwt_secret = secrets.token_urlsafe(64)
        encryption_key = Fernet.generate_key().decode("utf-8")
        print(f"JWT_SECRET_KEY={jwt_secret}")
        print(f"APP_ENCRYPTION_KEY={encryption_key}")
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

    jwt_secret = configured_value(env_text, "JWT_SECRET_KEY")
    encryption_key = configured_value(env_text, "APP_ENCRYPTION_KEY")

    jwt_changed = needs_secret(jwt_secret)
    encryption_changed = needs_secret(encryption_key)

    if jwt_changed:
        env_text = replace_or_append(
            env_text,
            "JWT_SECRET_KEY",
            secrets.token_urlsafe(64),
        )

    if encryption_changed:
        env_text = replace_or_append(
            env_text,
            "APP_ENCRYPTION_KEY",
            Fernet.generate_key().decode("utf-8"),
        )

    env_path.write_text(
        env_text,
        encoding="utf-8",
    )

    print(f"Updated {env_path}")
    print(
        "JWT secret: "
        + ("generated" if jwt_changed else "preserved")
    )
    print(
        "Encryption key: "
        + ("generated" if encryption_changed else "preserved")
    )


if __name__ == "__main__":
    main()
