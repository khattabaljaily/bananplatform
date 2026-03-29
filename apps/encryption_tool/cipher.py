import os
import base64
import gzip
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from django.utils.translation import gettext as _

SECURE_PREFIX = 'RZ2'
SECURE_AAD = b'ENCRYPTION-TOOL-SECURE-V2'
FILE_AAD = b'ENCRYPTION-TOOL-FILE-V2'
FILE_HEADER = b'ENCRYPTIONTOOL2\n'


def _derive_secure_key(passphrase, salt):
    kdf = Scrypt(
        salt=salt,
        length=32,
        n=2**14,
        r=8,
        p=1
    )
    return kdf.derive(passphrase.encode('utf-8'))


def encode(text, secret_key=None):
    if not secret_key or not secret_key.strip():
        raise ValueError(_("Secret key is required for encryption"))
    
    text_bytes = text.encode('utf-8')
    compressed = gzip.compress(text_bytes, compresslevel=9)
    
    salt = os.urandom(16)
    nonce = os.urandom(12)
    key = _derive_secure_key(secret_key.strip(), salt)
    
    aes_gcm = AESGCM(key)
    ciphertext = aes_gcm.encrypt(
        nonce,
        compressed,
        SECURE_AAD
    )
    
    salt_b64 = _base64url_encode(salt)
    nonce_b64 = _base64url_encode(nonce)
    ciphertext_b64 = _base64url_encode(ciphertext)
    return f"{SECURE_PREFIX}.{salt_b64}.{nonce_b64}.{ciphertext_b64}"


def decode(text, secret_key=None):
    if not secret_key or not secret_key.strip():
        raise ValueError(_("Secret key is required for decryption"))
    
    text = text.strip()
    if not text.startswith(SECURE_PREFIX + '.'):
        raise ValueError(_("Invalid Encryption Tool format - must start with RZ2"))
    
    parts = text.split('.')
    if len(parts) != 4:
        raise ValueError(_("Invalid Encryption Tool format - wrong parts count"))
    
    try:
        salt = _base64url_decode(parts[1])
        nonce = _base64url_decode(parts[2])
        ciphertext = _base64url_decode(parts[3])
    except Exception:
        raise ValueError(_("Decode failed - corrupted Encryption Tool payload"))
    
    key = _derive_secure_key(secret_key.strip(), salt)
    
    aes_gcm = AESGCM(key)
    try:
        compressed = aes_gcm.decrypt(
            nonce,
            ciphertext,
            SECURE_AAD
        )
    except Exception:
        raise ValueError(_("Decryption failed - wrong secret key"))
    
    try:
        text_bytes = gzip.decompress(compressed)
        return text_bytes.decode('utf-8')
    except Exception:
        raise ValueError(_("Decompression failed - corrupted data"))


def _base64url_encode(data):
    return base64.urlsafe_b64encode(data).decode('ascii').rstrip('=')


def _base64url_decode(s):
    padding = '=' * (4 - len(s) % 4) if len(s) % 4 else ''
    return base64.urlsafe_b64decode(s + padding)


def get_letter_map():
    return {}


def get_word_shortcuts():
    return {}


def get_suffixes():
    return []


def encode_file(file_content, secret_key=None):
    if not secret_key or not secret_key.strip():
        raise ValueError(_("Secret key is required for encryption"))
    
    compressed = gzip.compress(file_content, compresslevel=9)
    
    salt = os.urandom(16)
    nonce = os.urandom(12)
    
    key = _derive_secure_key(secret_key.strip(), salt)
    
    aes_gcm = AESGCM(key)
    ciphertext = aes_gcm.encrypt(nonce, compressed, FILE_AAD)

    return FILE_HEADER + salt + nonce + ciphertext


def decode_file(encrypted_content, secret_key=None):
    if not secret_key or not secret_key.strip():
        raise ValueError(_("Secret key is required for decryption"))
    
    if not encrypted_content.startswith(FILE_HEADER):
        raise ValueError(_("Invalid Encryption Tool file format"))

    data = encrypted_content[len(FILE_HEADER):]
    if len(data) < 28:
        raise ValueError(_("Corrupted Encryption Tool file"))
    
    salt = data[:16]
    nonce = data[16:28]
    ciphertext = data[28:]
    
    key = _derive_secure_key(secret_key.strip(), salt)
    
    aes_gcm = AESGCM(key)
    try:
        compressed = aes_gcm.decrypt(nonce, ciphertext, FILE_AAD)
    except Exception:
        raise ValueError(_("Decryption failed - wrong secret key"))
    
    try:
        return gzip.decompress(compressed)
    except Exception:
        raise ValueError(_("Decompression failed - corrupted file"))


def hash_key(key):
    """تشفير المفتاح للتخزين في قاعدة البيانات"""
    salt = os.urandom(16)
    derived_key = _derive_secure_key(key, salt)
    salt_b64 = base64.b64encode(salt).decode('utf-8')
    key_b64 = base64.b64encode(derived_key).decode('utf-8')
    return f"{salt_b64}${key_b64}"


def verify_key(key, stored_hash):
    """التحقق من المفتاح المدخل مع المخزن"""
    try:
        parts = stored_hash.split('$')
        if len(parts) != 2:
            return False
        
        salt = base64.b64decode(parts[0])
        stored_key = base64.b64decode(parts[1])
        
        derived_key = _derive_secure_key(key, salt)
        return derived_key == stored_key
    except:
        return False
