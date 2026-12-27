# backend/tests/test_backup_encryption.py
"""Backup encryption and manifest signatures (Phase 8, security-guide gap 11).

No PostgreSQL needed: the files are made the way create_backup() leaves
them. tests/test_restore.py has the end-to-end encrypted restore.
"""
import io
import json
import os
import tarfile

import pytest

from services import backup_crypto
from services.backup_crypto import BackupCryptoError
from services.backup_service import sha256_file
from services.restore_service import RestoreError, authenticate_manifest, backup_health, extract_uploads, \
    load_manifest, verify_files


@pytest.fixture
def key(monkeypatch):
    value = backup_crypto.generate_key()
    monkeypatch.setenv('BACKUP_ENCRYPTION_KEY', value)
    monkeypatch.delenv('BACKUP_PREVIOUS_KEYS', raising=False)
    return value


def _encrypted_set(folder, master, uploads=None):
    """An encrypted, signed backup set as create_backup() writes it."""
    folder = str(folder)
    os.makedirs(folder, exist_ok=True)
    stem = os.path.join(folder, 'backup_20261227_013000')
    with open(stem + '.plain', 'wb') as handle:
        handle.write(b'PGDMP pretend dump')
    backup_crypto.encrypt_file(stem + '.plain', stem + '.dump', master)
    os.remove(stem + '.plain')
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode='w:gz') as archive:
        for name, data in (uploads or {'attachments/2026/a.pdf': b'%PDF-1 private'}).items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    with open(stem + '.tar', 'wb') as handle:
        handle.write(buffer.getvalue())
    backup_crypto.encrypt_file(stem + '.tar', stem + '_uploads.tar.gz', master)
    os.remove(stem + '.tar')
    manifest = {
        'manifest_version': 1, 'created_at': '2026-12-27T01:30:00Z',
        'database': {'file': 'backup_20261227_013000.dump', 'sha256': sha256_file(stem + '.dump')},
        'uploads': {'file': 'backup_20261227_013000_uploads.tar.gz', 'file_count': 1,
                    'sha256': sha256_file(stem + '_uploads.tar.gz')},
        'alembic_revision': '0009', 'row_counts': {'accounts': 46},
        'posted_base_debit': '100.00', 'posted_base_credit': '100.00',
        'encryption': {'algorithm': backup_crypto.FILE_ALGORITHM, 'key_id': backup_crypto.key_id(master)},
    }
    backup_crypto.sign_manifest(manifest, master)
    with open(stem + '.json', 'w', encoding='utf-8') as handle:
        json.dump(manifest, handle)
    return stem + '.json'


# --- the file format -------------------------------------------------------------

@pytest.mark.parametrize('size', [0, 1, 15, 16, 17, 64, 1000])
def test_files_of_any_size_round_trip(tmp_path, size):
    master = os.urandom(32)
    plain = os.urandom(size)
    (tmp_path / 'in').write_bytes(plain)
    backup_crypto.encrypt_file(str(tmp_path / 'in'), str(tmp_path / 'enc'), master, chunk_size=16)
    encrypted = (tmp_path / 'enc').read_bytes()
    assert encrypted.startswith(backup_crypto.MAGIC) and (size < 8 or plain not in encrypted)
    backup_crypto.decrypt_file(str(tmp_path / 'enc'), str(tmp_path / 'out'), master)
    assert (tmp_path / 'out').read_bytes() == plain


def _encrypt(tmp_path, data, master, chunk_size=16):
    (tmp_path / 'in').write_bytes(data)
    backup_crypto.encrypt_file(str(tmp_path / 'in'), str(tmp_path / 'enc'), master, chunk_size=chunk_size)
    return bytearray((tmp_path / 'enc').read_bytes())


def _decrypt_fails(tmp_path, data, master):
    (tmp_path / 'bad').write_bytes(bytes(data))
    with pytest.raises(BackupCryptoError):
        backup_crypto.decrypt_file(str(tmp_path / 'bad'), str(tmp_path / 'out'), master)
    assert not (tmp_path / 'out').exists()  # no partial plaintext left behind


def test_wrong_key_changed_byte_truncation_and_reordering_are_detected(tmp_path):
    master = os.urandom(32)
    data = _encrypt(tmp_path, os.urandom(100), master)  # 7 chunks of 16 bytes (+ tags)
    header, block = 19, 16 + 16
    _decrypt_fails(tmp_path, data, os.urandom(32))                      # wrong key
    changed = bytearray(data)
    changed[header + 5] ^= 1
    _decrypt_fails(tmp_path, changed, master)                            # one bit flipped
    _decrypt_fails(tmp_path, data[:header + 2 * block], master)          # cut at a chunk boundary
    _decrypt_fails(tmp_path, data[:-3], master)                          # cut inside the last chunk
    swapped = data[:header] + data[header + block:header + 2 * block] + data[header:header + block] \
        + data[header + 2 * block:]
    _decrypt_fails(tmp_path, swapped, master)                            # chunks reordered
    header_changed = bytearray(data)
    header_changed[10] ^= 1
    _decrypt_fails(tmp_path, header_changed, master)                     # header (nonce prefix) changed


def test_plain_file_is_not_mistaken_for_an_encrypted_one(tmp_path):
    (tmp_path / 'plain').write_bytes(b'PGDMP plain dump')
    assert not backup_crypto.is_encrypted_file(str(tmp_path / 'plain'))
    with pytest.raises(BackupCryptoError, match='not an encrypted backup file'):
        backup_crypto.decrypt_file(str(tmp_path / 'plain'), str(tmp_path / 'out'), os.urandom(32))


def test_invalid_keys_are_refused(monkeypatch):
    for bad in ('short', 'not base64 !!', backup_crypto.generate_key()[:-8]):
        monkeypatch.setenv('BACKUP_ENCRYPTION_KEY', bad)
        with pytest.raises(BackupCryptoError, match='32 random bytes'):
            backup_crypto.current_key()
    monkeypatch.setenv('BACKUP_ENCRYPTION_KEY', '')
    assert backup_crypto.current_key() is None and backup_crypto.all_keys() == []


# --- manifests ----------------------------------------------------------------------

def test_signature_covers_every_field_but_not_runtime_ones(key):
    master = backup_crypto.current_key()
    manifest = backup_crypto.sign_manifest({'a': 1, 'database': {'sha256': 'x'}}, master)
    assert backup_crypto.verify_manifest(dict(manifest, _folder='/x', manifest='m.json')) == master
    for change in ({'a': 2}, {'database': {'sha256': 'y'}}, {'extra': True}):
        with pytest.raises(BackupCryptoError, match='signature is invalid'):
            backup_crypto.verify_manifest(dict(manifest, **change))
    with pytest.raises(BackupCryptoError, match='not signed'):
        backup_crypto.verify_manifest({'a': 1})


def test_encrypted_set_restores_its_uploads_with_the_key(tmp_path, key):
    path = _encrypted_set(tmp_path / 'b', backup_crypto.current_key())
    manifest = load_manifest(path)
    master = authenticate_manifest(manifest)
    assert verify_files(manifest) and master == backup_crypto.current_key()
    assert extract_uploads(manifest, str(tmp_path / 'restored'), master=master) == 1
    assert (tmp_path / 'restored' / 'attachments' / '2026' / 'a.pdf').read_bytes() == b'%PDF-1 private'
    assert backup_health(str(tmp_path / 'b'), max_age_hours=10 ** 6)['ok']


def test_edited_manifest_is_refused_even_with_matching_checksums(tmp_path, key):
    """Swapping the dump and fixing its checksum in the manifest breaks the signature."""
    path = _encrypted_set(tmp_path / 'b', backup_crypto.current_key())
    with open(path, encoding='utf-8') as handle:
        manifest = json.load(handle)
    manifest['row_counts']['accounts'] = 1
    with open(path, 'w', encoding='utf-8') as handle:
        json.dump(manifest, handle)
    with pytest.raises(RestoreError, match='signature is invalid'):
        authenticate_manifest(load_manifest(path))
    assert 'signature is invalid' in backup_health(str(tmp_path / 'b'), max_age_hours=10 ** 6)['problems'][0]


def test_unsigned_or_unknown_key_sets_are_refused(tmp_path, monkeypatch, key):
    path = _encrypted_set(tmp_path / 'b', os.urandom(32))  # made with a key we do not have
    with pytest.raises(RestoreError, match='no configured backup key'):
        authenticate_manifest(load_manifest(path))

    # An unsigned set is refused while a key is configured (it could be forged) ...
    unsigned = {'database': {'file': 'x'}, 'uploads': {'file': 'y'}}
    with pytest.raises(RestoreError, match='not signed although a backup key is configured'):
        authenticate_manifest(unsigned)
    assert authenticate_manifest(unsigned, allow_unsigned=True) is None
    # ... and an "encrypted" manifest without a signature is never accepted
    with pytest.raises(RestoreError, match='encrypted but its manifest is not signed'):
        authenticate_manifest(dict(unsigned, encryption={'algorithm': backup_crypto.FILE_ALGORITHM}),
                              allow_unsigned=True)
    # Without any key an old plain backup restores as before
    monkeypatch.delenv('BACKUP_ENCRYPTION_KEY')
    assert authenticate_manifest(unsigned) is None


def test_required_encryption_blocks_unencrypted_backups(tmp_path, monkeypatch):
    from services.backup_service import BackupError, create_backup
    monkeypatch.delenv('BACKUP_ENCRYPTION_KEY', raising=False)
    monkeypatch.setenv('BACKUP_REQUIRE_ENCRYPTION', 'true')
    monkeypatch.setattr('shutil.which', lambda tool: '/usr/bin/' + tool)
    with pytest.raises(BackupError, match='BACKUP_ENCRYPTION_KEY is not configured'):
        create_backup('postgresql://u:p@localhost/x', folder=str(tmp_path))

    from tests.test_restore import _write_backup  # a plain (old style) backup set
    _write_backup(tmp_path / 'plain')
    problems = backup_health(str(tmp_path / 'plain'), max_age_hours=10 ** 6)['problems']
    assert problems == ['latest backup is not encrypted (BACKUP_REQUIRE_ENCRYPTION is set)']
