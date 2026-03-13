from django.test import SimpleTestCase
from translator.cipher import encode, decode


class RimazSecureTests(SimpleTestCase):
    def test_round_trip_with_secret_key(self):
        original = "مرحباً بك في رِماز - نظام التشفير القوي!"
        secret_key = "MySecurePassword123!"
        
        encrypted = encode(original, secret_key)
        decrypted = decode(encrypted, secret_key)
        
        self.assertEqual(original, decrypted)
        self.assertTrue(encrypted.startswith('RZ2.'))
        parts = encrypted.split('.')
        self.assertEqual(len(parts), 4)

    def test_wrong_secret_key_fails(self):
        original = "رسالة سرية"
        correct_key = "CorrectKey"
        wrong_key = "WrongKey"
        
        encrypted = encode(original, correct_key)
        
        with self.assertRaises(ValueError):
            decode(encrypted, wrong_key)

    def test_missing_secret_key_fails(self):
        with self.assertRaises(ValueError):
            encode("نص", "")
        
        with self.assertRaises(ValueError):
            encode("نص", None)

    def test_compression_works(self):
        long_text = "السلام عليكم " * 50
        secret_key = "TestKey"
        
        encrypted = encode(long_text, secret_key)
        
        self.assertLess(len(encrypted), len(long_text))

    def test_unique_encryption_per_message(self):
        text = "نفس النص"
        key = "نفس المفتاح"
        
        encrypted1 = encode(text, key)
        encrypted2 = encode(text, key)
        
        self.assertNotEqual(encrypted1, encrypted2)
        
        self.assertEqual(decode(encrypted1, key), text)
        self.assertEqual(decode(encrypted2, key), text)

    def test_invalid_format_fails(self):
        secret_key = "Test"
        
        with self.assertRaises(ValueError):
            decode("invalid_format", secret_key)
        
        with self.assertRaises(ValueError):
            decode("RZ1.old.format.test", secret_key)
