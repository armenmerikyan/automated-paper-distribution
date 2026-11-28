import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import server
from app.pdf import draw
from app.wallets import NETWORKS, b58check, make_wallet, parse_amount


class WalletTests(unittest.TestCase):
    def test_catecash_network_vectors(self):
        payload = bytes([42]) * 20
        self.assertEqual(b58check(NETWORKS["mainnet"]["address"] + payload), "CaEc4FqUjYtEXPycCEDjvayy4bKLGBSQWN8")
        self.assertEqual(b58check(NETWORKS["testnet"]["address"] + payload), "EMF8UKdnVK4rpkwJNVd1Wj5eTiTHk82FXdW")

    def test_private_wallet_and_pdf(self):
        wallets = [make_wallet("testnet"), make_wallet("testnet")]
        self.assertNotEqual(wallets[0]["address"], wallets[1]["address"])
        self.assertTrue(all(w["address"].startswith("EM") and w["wif"].startswith("Y") for w in wallets))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "wallets.pdf"
            draw(path, wallets, "testnet", "1")
            self.assertTrue(path.read_bytes().startswith(b"%PDF"))
            self.assertGreater(path.stat().st_size, 2000)

    def test_amounts(self):
        self.assertEqual(parse_amount("1.00000001"), 100000001)
        for value in ("0", "-1", "1.123456789", "1e3", "abc"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_amount(value)

    def test_funding_requires_indexer_before_keys_are_written(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            (data / "funding-address.json").write_text('{"network":"testnet","address":"example"}')
            with patch.object(server, "DATA", data), patch.object(server, "INDEXER", ""):
                with self.assertRaisesRegex(ValueError, "CATECASH_INDEXER"):
                    server.generate(1, "1", True)
            self.assertFalse((data / "batches").exists())


if __name__ == "__main__":
    unittest.main()
