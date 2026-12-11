from __future__ import annotations

import base64
from pathlib import Path

import pytest
from cryptography.exceptions import InvalidTag

from app.core.config import Settings
from app.core.logging import scrub_sensitive_text
from app.core.security import (
    decrypt_str,
    encrypt_str,
    load_or_create_master_key,
    mask_secret,
)


def test_aes_gcm_random_nonce_and_roundtrip(tmp_path: Path) -> None:
    settings = Settings(pingvault_data_dir=tmp_path / "data")
    plaintext = "sk-live-secret-token-1234567890"

    ct1 = encrypt_str(plaintext, settings=settings)
    ct2 = encrypt_str(plaintext, settings=settings)

    assert ct1.startswith("v1:")
    assert ct2.startswith("v1:")
    assert ct1 != ct2  # Random 12-byte nonce ensures distinct ciphertexts
    assert decrypt_str(ct1, settings=settings) == plaintext
    assert decrypt_str(ct2, settings=settings) == plaintext


def test_tampered_ciphertext_raises_invalid_tag(tmp_path: Path) -> None:
    settings = Settings(pingvault_data_dir=tmp_path / "data")
    ct = encrypt_str("sk-sensitive-value-abcdef", settings=settings)

    raw_b64 = ct.removeprefix("v1:")
    padded = raw_b64 + "=" * (-len(raw_b64) % 4)
    raw_bytes = bytearray(base64.urlsafe_b64decode(padded))
    raw_bytes[-1] ^= 0xFF
    tampered = "v1:" + base64.urlsafe_b64encode(bytes(raw_bytes)).decode("ascii")

    with pytest.raises(InvalidTag):
        decrypt_str(tampered, settings=settings)

    with pytest.raises(InvalidTag):
        decrypt_str("invalid_prefix:abcdef", settings=settings)


def test_master_key_persistence_and_env_override(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    settings = Settings(pingvault_data_dir=data_dir)

    key_first = load_or_create_master_key(settings)
    assert len(key_first) == 32
    assert settings.master_key_path.is_file()

    # Subsequent load reuses persisted data/.master_key
    key_second = load_or_create_master_key(settings)
    assert key_second == key_first

    # Explicit 64-char hex env key overrides file key
    hex_key = "ab" * 32
    env_settings = Settings(pingvault_data_dir=data_dir, pingvault_master_key=hex_key)
    assert load_or_create_master_key(env_settings) == bytes.fromhex(hex_key)

    # Invalid length key is rejected immediately
    bad_settings = Settings(pingvault_data_dir=data_dir, pingvault_master_key="dG9vLXNob3J0")
    with pytest.raises(ValueError, match="32"):
        load_or_create_master_key(bad_settings)


def test_mask_secret_rules() -> None:
    assert mask_secret(None) == ""
    assert mask_secret("") == ""
    assert mask_secret("   ") == ""
    # <= 8 chars
    assert mask_secret("12345678") == "********"
    assert mask_secret("short") == "********"
    # 9 ~ 14 chars -> s[:2] + **** + s[-2:]
    assert mask_secret("123456789") == "12****89"
    assert mask_secret("sk-123456789ab") == "sk****ab"
    # >= 15 chars -> s[:6] + **** + s[-4:]
    assert mask_secret("sk-proj-12345678908f2a") == "sk-pro****8f2a"
    # Webhook URL preserves origin + last 4 chars
    assert (
        mask_secret("https://open.feishu.cn/open-apis/bot/v2/hook/12345678-abcd-9c2e")
        == "https://open.feishu.cn/.../****9c2e"
    )


def test_sensitive_log_redaction() -> None:
    raw = (
        'Auth failed for key sk-proj_AbCdEf123456789, '
        'dingtalk SEC1234567890abcdef, '
        'url https://open.feishu.cn/open-apis/bot/v2/hook/9876543210-fedcba, '
        'payload {"password": "mySuperSecretPassword!"}'
    )
    scrubbed = scrub_sensitive_text(raw)
    assert "sk-proj_AbCdEf123456789" not in scrubbed
    assert "SEC1234567890abcdef" not in scrubbed
    assert "9876543210-fedcba" not in scrubbed
    assert "mySuperSecretPassword!" not in scrubbed
    assert "[REDACTED]" in scrubbed
