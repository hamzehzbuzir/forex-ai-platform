from app.core import security


def test_generated_hosting_secret_derives_stable_fernet_key(monkeypatch):
    monkeypatch.setattr(
        security.settings,
        "app_encryption_key",
        "render-generated-high-entropy-secret-not-fernet-formatted",
    )

    encrypted = security.encrypt_text("12345678")

    assert encrypted != "12345678"
    assert security.decrypt_text(encrypted) == "12345678"
