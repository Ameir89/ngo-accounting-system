# backend/services/backup_crypto.py
"""Encryption of backup files and signing of backup manifests (Phase 8).

One secret, BACKUP_ENCRYPTION_KEY (32 random bytes, URL-safe base64), gives
two independent keys through HKDF-SHA256:

* a file key: the dump and the uploads archive are encrypted with AES-256-GCM
  in chunks (the "STREAM" construction): every chunk has its own nonce
  (random prefix + chunk counter + last-chunk flag) and authentication tag,
  and the file header is authenticated with every chunk. Changing, removing,
  reordering or cutting off chunks makes decryption fail. Files of any size
  are handled with constant memory.
* a signing key: the manifest is signed with HMAC-SHA256 over its canonical
  JSON. The checksums of both files are inside the manifest, so a valid
  signature covers the whole backup set; without the key nobody can swap a
  dump or edit the recorded row counts and ledger totals unnoticed.

The manifest names the key by key_id (a hash, not the key). Old keys stay
usable for restores through BACKUP_PREVIOUS_KEYS (comma-separated), so the key
can be rotated without losing older backups.

Keep the key OUTSIDE the backup storage (a password manager or vault): a
backup copied off the server is useless without it, and a lost key means
the encrypted backups cannot be restored.
"""
import base64
import binascii
import hashlib
import hmac
import json
import os
import struct

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

MAGIC = b'NGOBAK1\n'
NONCE_PREFIX_BYTES = 7
TAG_BYTES = 16
DEFAULT_CHUNK = 1024 * 1024
FILE_ALGORITHM = 'AES-256-GCM-STREAM'
SIGNATURE_ALGORITHM = 'HMAC-SHA256'
_HEADER = struct.Struct('>8s7sI')  # magic, nonce prefix, chunk size


class BackupCryptoError(Exception):
    """A key is invalid or a file/manifest failed authentication; safe to show."""


def _decode_key(value):
    try:
        raw = base64.urlsafe_b64decode(value.strip().encode() + b'=' * (-len(value.strip()) % 4))
    except (binascii.Error, ValueError):
        raw = b''
    if len(raw) != 32:
        raise BackupCryptoError('BACKUP_ENCRYPTION_KEY must be 32 random bytes in URL-safe base64 '
                                '(python -c "import base64,secrets; '
                                'print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())")')
    return raw


def generate_key():
    return base64.urlsafe_b64encode(os.urandom(32)).decode()


def current_key():
    """The master key backups are made with, or None when encryption is off."""
    value = os.environ.get('BACKUP_ENCRYPTION_KEY', '').strip()
    return _decode_key(value) if value else None


def all_keys():
    """Current key first, then BACKUP_PREVIOUS_KEYS: every key a restore may use."""
    keys = []
    current = current_key()
    if current:
        keys.append(current)
    for value in os.environ.get('BACKUP_PREVIOUS_KEYS', '').split(','):
        if value.strip():
            keys.append(_decode_key(value))
    return keys


def encryption_required():
    return os.environ.get('BACKUP_REQUIRE_ENCRYPTION', '').strip().lower() in ('1', 'true', 'yes', 'on')


def _derive(master, purpose):
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None,
                info=b'ngo-backup-' + purpose).derive(master)


def key_id(master):
    return hashlib.sha256(b'ngo-backup-key-id' + master).hexdigest()[:16]


def find_key(wanted_id, keys=None):
    for master in (all_keys() if keys is None else keys):
        if key_id(master) == wanted_id:
            return master
    return None


# --- files ---------------------------------------------------------------------

def _nonce(prefix, counter, last):
    return prefix + struct.pack('>I', counter) + (b'\x01' if last else b'\x00')


def encrypt_file(source, destination, master, chunk_size=DEFAULT_CHUNK):
    aead = AESGCM(_derive(master, b'file-encryption'))
    prefix = os.urandom(NONCE_PREFIX_BYTES)
    header = _HEADER.pack(MAGIC, prefix, chunk_size)
    with open(source, 'rb') as reader, open(destination, 'wb') as writer:
        writer.write(header)
        counter = 0
        chunk = reader.read(chunk_size)
        while True:
            following = reader.read(chunk_size)
            last = not following
            writer.write(aead.encrypt(_nonce(prefix, counter, last), chunk, header))
            if last:
                break
            chunk = following
            counter += 1
            if counter >= 2 ** 32:
                raise BackupCryptoError('file too large to encrypt')


def decrypt_file(source, destination, master):
    aead = AESGCM(_derive(master, b'file-encryption'))
    with open(source, 'rb') as reader:
        header = reader.read(_HEADER.size)
        if len(header) != _HEADER.size or not header.startswith(MAGIC):
            raise BackupCryptoError(f'{os.path.basename(source)} is not an encrypted backup file')
        _magic, prefix, chunk_size = _HEADER.unpack(header)
        block = chunk_size + TAG_BYTES
        try:
            with open(destination, 'wb') as writer:
                counter = 0
                data = reader.read(block)
                while True:
                    following = reader.read(block)
                    last = not following
                    try:
                        writer.write(aead.decrypt(_nonce(prefix, counter, last), data, header))
                    except InvalidTag:
                        raise BackupCryptoError(f'{os.path.basename(source)} failed authentication: '
                                                'wrong key, or the file was changed or cut off')
                    if last:
                        break
                    data = following
                    counter += 1
        except BackupCryptoError:
            try:
                os.remove(destination)
            except OSError:
                pass
            raise


def is_encrypted_file(path):
    with open(path, 'rb') as handle:
        return handle.read(len(MAGIC)) == MAGIC


# --- manifests -----------------------------------------------------------------

def _canonical(manifest):
    signed = {k: v for k, v in manifest.items()
              if k not in ('signature', 'manifest') and not k.startswith('_')}
    return json.dumps(signed, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode()


def sign_manifest(manifest, master):
    """Add manifest['signature'] (in place) and return the manifest."""
    manifest.pop('signature', None)
    value = hmac.new(_derive(master, b'manifest-signature'), _canonical(manifest), hashlib.sha256).hexdigest()
    manifest['signature'] = {'algorithm': SIGNATURE_ALGORITHM, 'key_id': key_id(master), 'value': value}
    return manifest


def verify_manifest(manifest, keys=None):
    """Return the master key that signed the manifest; raise BackupCryptoError otherwise."""
    signature = manifest.get('signature') or {}
    if signature.get('algorithm') != SIGNATURE_ALGORITHM or not signature.get('value'):
        raise BackupCryptoError('the manifest is not signed')
    master = find_key(signature.get('key_id'), keys)
    if master is None:
        raise BackupCryptoError(f"no configured backup key matches key_id {signature.get('key_id')} "
                                '(set BACKUP_ENCRYPTION_KEY or BACKUP_PREVIOUS_KEYS)')
    expected = hmac.new(_derive(master, b'manifest-signature'), _canonical(manifest), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, str(signature['value'])):
        raise BackupCryptoError('the manifest signature is invalid: the manifest was changed')
    return master
