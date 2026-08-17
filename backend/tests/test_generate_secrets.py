from scripts.generate_secrets import (
    configured_value,
    needs_secret,
    replace_or_append,
)


def test_configured_value_reads_existing_secret():
    text = "JWT_SECRET_KEY=keep-this-value\n"
    assert configured_value(text, "JWT_SECRET_KEY") == "keep-this-value"


def test_existing_secret_is_preserved():
    assert needs_secret("already-configured") is False


def test_placeholder_or_missing_secret_is_generated():
    assert needs_secret(None) is True
    assert needs_secret("CHANGE_ME_WITH_A_LONG_RANDOM_SECRET") is True
    assert needs_secret("REPLACE_WITH_A_FERNET_KEY") is True


def test_replace_or_append_does_not_duplicate_key():
    updated = replace_or_append(
        "A=1\nJWT_SECRET_KEY=old\n",
        "JWT_SECRET_KEY",
        "new",
    )
    assert updated.count("JWT_SECRET_KEY=") == 1
    assert "JWT_SECRET_KEY=new" in updated
