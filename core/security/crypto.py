"""Cryptographic primitives: streaming SHA-256, AES-256-GCM AEAD, and PBKDF2 key derivation."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

AES_KEY_SIZE: int = 32
AES_GCM_NONCE_SIZE: int = 12
AES_GCM_TAG_SIZE: int = 16


def sha256_file(path: Path, chunk_size: int = 65536) -> str:
    """Compute lowercase SHA-256 hex digest of a file using streaming reads."""
    digest = hashlib.sha256()
    with open(Path(path), "rb") as fh:
        while True:
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest().lower()


def sha256_bytes(data: bytes) -> str:
    """Compute lowercase SHA-256 hex digest of an in-memory byte buffer."""
    return hashlib.sha256(data).hexdigest().lower()


def generate_aes_key() -> bytes:
    """Generate a cryptographically secure 256-bit (32-byte) AES key."""
    return os.urandom(AES_KEY_SIZE)


def derive_key_from_passphrase(
    passphrase: str,
    salt: bytes,
    iterations: int = 200_000,
) -> bytes:
    """Derive a 256-bit AES key from a passphrase and salt using PBKDF2-HMAC-SHA256."""
    if not passphrase:
        raise ValueError("Passphrase must not be empty.")
    if len(salt) < 8:
        raise ValueError("Salt must be at least 8 bytes.")
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=AES_KEY_SIZE,
        salt=salt,
        iterations=iterations,
    )
    return kdf.derive(passphrase.encode("utf-8"))


def encrypt_aes_gcm(key: bytes, plaintext: bytes, aad: bytes = b"") -> bytes:
    """Encrypt plaintext with AES-256-GCM, returning nonce (12B) + ciphertext + tag."""
    if len(key) != AES_KEY_SIZE:
        raise ValueError(f"AES-256 key must be {AES_KEY_SIZE} bytes, got {len(key)}")
    nonce = os.urandom(AES_GCM_NONCE_SIZE)
    aesgcm = AESGCM(key)
    ct_with_tag = aesgcm.encrypt(nonce, plaintext, aad or None)
    return nonce + ct_with_tag


def decrypt_aes_gcm(key: bytes, blob: bytes, aad: bytes = b"") -> bytes:
    """Decrypt and authenticate AES-256-GCM blob (nonce + ciphertext + tag).

    Raises cryptography.exceptions.InvalidTag if tampered or wrong key/AAD.
    """
    if len(key) != AES_KEY_SIZE:
        raise ValueError(f"AES-256 key must be {AES_KEY_SIZE} bytes, got {len(key)}")
    if len(blob) < AES_GCM_NONCE_SIZE + AES_GCM_TAG_SIZE:
        raise ValueError("Ciphertext blob is too short to contain nonce and GCM tag.")
    nonce = blob[:AES_GCM_NONCE_SIZE]
    ct_with_tag = blob[AES_GCM_NONCE_SIZE:]
    aesgcm = AESGCM(key)
    return aesgcm.decrypt(nonce, ct_with_tag, aad or None)
