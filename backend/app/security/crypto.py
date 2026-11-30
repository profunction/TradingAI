"""API Key 加密存储接口（Phase 6）。

设计约束：
- 只定义 Fernet / AES-GCM 两种后端，密钥始终从环境变量读取，禁止硬编码或写进源码/配置模板。
- 可选依赖 cryptography 延迟 import；云端静态检查阶段不需要安装。
- 加密后的密文包装为 EncryptedSecret，其 repr/str 只显示占位符，绝不泄露明文或密文。
- 本模块不写入数据库、不打印日志、不产生任何真实密钥。
"""

from __future__ import annotations

import base64
import os
from typing import Protocol


class CryptoError(RuntimeError):
    """密钥缺失、后端不可用或密文损坏。"""


class CryptoBackend(Protocol):
    """可替换的加解密后端。"""

    def encrypt(self, plaintext: bytes) -> bytes: ...

    def decrypt(self, token: bytes) -> bytes: ...


class FernetBackend:
    """对称加密（cryptography.fernet.Fernet）；密钥环境变量必须存 URL-safe base64 32 字节。"""

    def __init__(self, key_env: str) -> None:
        self._key_env = key_env

    def __repr__(self) -> str:
        return f"<FernetBackend key_env={self._key_env}>"

    def _fernet(self):  # type: ignore[no-untyped-def]
        raw = os.environ.get(self._key_env)
        if not raw:
            raise CryptoError(f"缺少环境变量 {self._key_env}，禁止使用默认密钥")
        try:
            from cryptography.fernet import Fernet  # 延迟导入，云端未安装时不影响静态检查
        except ImportError as exc:  # pragma: no cover
            raise CryptoError("未安装可选依赖 cryptography，无法启用 Fernet 后端") from exc
        try:
            return Fernet(raw.encode("utf-8"))
        except (ValueError, TypeError) as exc:
            raise CryptoError("Fernet 密钥格式非法") from exc

    def encrypt(self, plaintext: bytes) -> bytes:
        return self._fernet().encrypt(plaintext)

    def decrypt(self, token: bytes) -> bytes:
        try:
            return self._fernet().decrypt(token)
        except Exception as exc:  # cryptography 的 InvalidToken 类型延迟导入，统一包装
            raise CryptoError("密文无法解密或已被篡改") from exc


class AesGcmBackend:
    """AES-GCM 认证加密；nonce 随机生成并与密文拼接，密钥从环境变量读取。"""

    def __init__(self, key_env: str) -> None:
        self._key_env = key_env

    def __repr__(self) -> str:
        return f"<AesGcmBackend key_env={self._key_env}>"

    def _key(self) -> bytes:
        raw = os.environ.get(self._key_env)
        if not raw:
            raise CryptoError(f"缺少环境变量 {self._key_env}，禁止使用默认密钥")
        try:
            key = base64.urlsafe_b64decode(raw.encode("ascii"))
        except Exception as exc:
            raise CryptoError("AES-GCM 密钥必须为 base64 编码") from exc
        if len(key) != 32:
            raise CryptoError("AES-GCM 密钥必须为 32 字节")
        return key

    def encrypt(self, plaintext: bytes) -> bytes:
        try:
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        except ImportError as exc:  # pragma: no cover
            raise CryptoError("未安装可选依赖 cryptography，无法启用 AES-GCM 后端") from exc
        nonce = os.urandom(12)
        return nonce + AESGCM(self._key()).encrypt(nonce, plaintext, None)

    def decrypt(self, token: bytes) -> bytes:
        if len(token) < 12:
            raise CryptoError("密文长度非法")
        try:
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        except ImportError as exc:  # pragma: no cover
            raise CryptoError("未安装可选依赖 cryptography，无法启用 AES-GCM 后端") from exc
        try:
            return AESGCM(self._key()).decrypt(token[:12], token[12:], None)
        except Exception as exc:
            raise CryptoError("密文认证失败或已被篡改") from exc


class EncryptedSecret:
    """密文包装：repr/str 永远只返回占位符，杜绝日志泄露。"""

    __slots__ = ("token",)

    def __init__(self, token: bytes) -> None:
        self.token = token

    def __repr__(self) -> str:
        return "<EncryptedSecret:hidden>"

    def __str__(self) -> str:
        return "<EncryptedSecret:hidden>"


class CryptoStore:
    """对上层提供的文本加解密入口；明文不落对象属性、不进日志。"""

    def __init__(self, backend: CryptoBackend) -> None:
        self._backend = backend

    def encrypt_text(self, plaintext: str) -> EncryptedSecret:
        return EncryptedSecret(self._backend.encrypt(plaintext.encode("utf-8")))

    def decrypt_text(self, secret: EncryptedSecret) -> str:
        return self._backend.decrypt(secret.token).decode("utf-8")
