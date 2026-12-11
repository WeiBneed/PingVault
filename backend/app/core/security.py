"""主密钥持久化管理、AES-256-GCM 加解密与敏感凭证掩码工具。"""

from __future__ import annotations

import base64
import binascii
import os
import secrets
from pathlib import Path
from urllib.parse import urlsplit

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import Settings, get_settings

_CIPHERTEXT_PREFIX = "v1:"
_KEY_BYTES_LEN = 32
_NONCE_BYTES_LEN = 12
_GCM_TAG_BYTES_LEN = 16


def _decode_key_material(raw: str, source_label: str) -> bytes:
    """解析主密钥字符串（支持 64 位 Hex 或 URL-safe/标准 Base64），强制校验解码长度为 32 字节。"""
    cleaned = raw.strip()
    if not cleaned:
        raise ValueError(f"{source_label} 为空，无法加载主密钥")

    # 1) 优先尝试 64 字符十六进制格式
    if len(cleaned) == 64:
        try:
            key = bytes.fromhex(cleaned)
            if len(key) == _KEY_BYTES_LEN:
                return key
        except ValueError:
            pass

    # 2) 兼容带或不带 '=' 填充的 Base64 编码
    padded = cleaned + "=" * (-len(cleaned) % 4)
    try:
        key = base64.urlsafe_b64decode(padded.encode("ascii"))
    except (binascii.Error, ValueError) as exc:
        raise ValueError(
            f"{source_label} 格式非法：请提供 32 字节的 Base64 编码密钥或 64 位 Hex 字符串"
        ) from exc

    if len(key) != _KEY_BYTES_LEN:
        raise ValueError(
            f"{source_label} 解码后长度为 {len(key)} 字节，必须严格为 32 字节（AES-256）"
        )
    return key


def load_or_create_master_key(settings: Settings | None = None) -> bytes:
    """按 ENV PINGVAULT_MASTER_KEY > data/.master_key 优先级加载主密钥；首次启动自动生成落盘。"""
    cfg = settings or get_settings()
    if cfg.pingvault_master_key.strip():
        return _decode_key_material(cfg.pingvault_master_key, "PINGVAULT_MASTER_KEY")

    key_path: Path = cfg.master_key_path
    key_path.parent.mkdir(parents=True, exist_ok=True)

    if key_path.exists():
        stored = key_path.read_text(encoding="utf-8").strip()
        return _decode_key_material(stored, str(key_path))

    # 首次运行自动生成密码学安全 32B 随机主密钥并限制文件权限（类 Unix 0600）
    new_key = secrets.token_bytes(_KEY_BYTES_LEN)
    encoded = base64.urlsafe_b64encode(new_key).decode("ascii")
    key_path.write_text(encoded + "\n", encoding="utf-8")
    if os.name != "nt":
        os.chmod(key_path, 0o600)
    return new_key


class SecurityManager:
    """主密钥内存缓存器：当配置源路径或环境变量变化时自动重新加载。"""

    def __init__(self) -> None:
        self._cached_key: bytes | None = None
        self._cached_source: tuple[str, str] | None = None

    def get_master_key(self, settings: Settings | None = None) -> bytes:
        cfg = settings or get_settings()
        source_sig = (cfg.pingvault_master_key.strip(), str(cfg.master_key_path))
        if self._cached_key is None or self._cached_source != source_sig:
            self._cached_key = load_or_create_master_key(cfg)
            self._cached_source = source_sig
        return self._cached_key

    def reset_cache(self) -> None:
        self._cached_key = None
        self._cached_source = None


security_manager = SecurityManager()


def encrypt_str(
    plaintext: str,
    *,
    master_key: bytes | None = None,
    settings: Settings | None = None,
) -> str:
    """使用 AES-256-GCM 加密字符串，每次生成全新 12B Nonce，输出格式为 'v1:<base64>'。"""
    if plaintext == "":
        return ""
    key = master_key if master_key is not None else security_manager.get_master_key(settings)
    if len(key) != _KEY_BYTES_LEN:
        raise ValueError("Master key must be exactly 32 bytes")

    nonce = os.urandom(_NONCE_BYTES_LEN)
    ciphertext = AESGCM(key).encrypt(nonce, plaintext.encode("utf-8"), None)
    token = base64.urlsafe_b64encode(nonce + ciphertext).decode("ascii")
    return f"{_CIPHERTEXT_PREFIX}{token}"


def decrypt_str(
    token: str,
    *,
    master_key: bytes | None = None,
    settings: Settings | None = None,
) -> str:
    """解密 'v1:<base64>' 密文；前缀损坏、密文被篡改或异机密钥不匹配均统一抛出 InvalidTag。"""
    if token == "":
        return ""
    if not token.startswith(_CIPHERTEXT_PREFIX):
        raise InvalidTag("Unsupported or corrupted ciphertext version prefix")

    b64_part = token[len(_CIPHERTEXT_PREFIX) :]
    padded = b64_part + "=" * (-len(b64_part) % 4)
    try:
        raw = base64.urlsafe_b64decode(padded.encode("ascii"))
    except (binascii.Error, ValueError) as exc:
        raise InvalidTag("Malformed base64 ciphertext") from exc

    if len(raw) < _NONCE_BYTES_LEN + _GCM_TAG_BYTES_LEN:
        raise InvalidTag("Ciphertext shorter than nonce + GCM tag")

    key = master_key if master_key is not None else security_manager.get_master_key(settings)
    nonce = raw[:_NONCE_BYTES_LEN]
    ciphertext = raw[_NONCE_BYTES_LEN:]
    plaintext_bytes = AESGCM(key).decrypt(nonce, ciphertext, None)
    return plaintext_bytes.decode("utf-8")


def mask_secret(secret: str | None) -> str:
    """按长度与类型生成前端脱敏掩码（如 sk-pro****8f2a 或 https://open.feishu.cn/.../****9c2e）。"""
    if not secret:
        return ""
    val = secret.strip()
    if not val:
        return ""

    # URL 类型（如飞书/钉钉 Webhook）保留协议域名与末尾 4 位字符
    if val.startswith(("http://", "https://")):
        parsed = urlsplit(val)
        if parsed.scheme and parsed.netloc:
            origin = f"{parsed.scheme}://{parsed.netloc}"
            tail_source = parsed.path.rstrip("/") + (f"?{parsed.query}" if parsed.query else "")
            if len(tail_source) > 4:
                return f"{origin}/.../****{val[-4:]}"
            return f"{origin}/****"

    length = len(val)
    if length <= 8:
        return "********"
    if length <= 14:
        return f"{val[:2]}****{val[-2:]}"
    return f"{val[:6]}****{val[-4:]}"
