import tempfile
import unittest
import json
import re
import stat
from pathlib import Path
from unittest.mock import Mock, patch

from app import server
from app.pdf import banknote_guides, draw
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

    def test_sheet_layouts_and_page_counts(self):
        for style, layout, expected_pages in (("fold", 1, 2), ("fold", 4, 2),
                                               ("fold", 16, 2), ("banknote", 6, 2)):
            with self.subTest(style=style, layout=layout), tempfile.TemporaryDirectory() as directory:
                with patch.object(server, "DATA", Path(directory)):
                    result = server.generate(None, "5", False, style=style, layout=layout,
                                             pages=2, denomination="5", note="A gift")
                    pdf = Path(directory) / "batches" / result["id"] / "paper-wallets.pdf"
                    self.assertEqual(result["count"], 2 * layout)
                    self.assertEqual(len(set(result["addresses"])), 2 * layout)
                    self.assertEqual(len(re.findall(rb"/Type\s*/Page\b", pdf.read_bytes())), expected_pages)

    def test_funding_covers_every_wallet_on_every_sheet(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            (data / "funding-address.json").write_text('{"network":"testnet","address":"example"}')
            sent = []
            def fake_cli(offline, command, network=None):
                batch_dir = next((data / "batches").iterdir())
                pdf = batch_dir / "paper-wallets.pdf"
                self.assertTrue(pdf.read_bytes().startswith(b"%PDF"))
                self.assertEqual(stat.S_IMODE(pdf.stat().st_mode), 0o600)
                self.assertEqual(json.loads((batch_dir / "record.json").read_text())["funding"], "pending")
                sent.extend(json.loads(command[1]))
                return "a" * 64
            with patch.object(server, "DATA", data), patch.object(server, "INDEXER", "https://example.invalid"), \
                 patch.object(server, "on_chain_funding_balance", return_value=10_000_000_000), \
                 patch.object(server, "saved_pool_balances", return_value={"confirmed": {"ironwood": 10_000_000_000, "orchard": 0, "sapling": 0, "transparent": 0}}), \
                 patch.object(server, "run_cli", side_effect=fake_cli):
                result = server.generate(None, "2", True, style="fold", layout=4, pages=2)
            self.assertEqual(result["funding"], "broadcast")
            self.assertEqual(len(sent), 8)
            self.assertEqual([item["address"] for item in sent], result["addresses"])
            self.assertEqual({item["amount"] for item in sent}, {200_000_000})

    def test_saved_unfunded_batch_can_be_funded_without_new_keys(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            with patch.object(server, "DATA", data):
                batch = server.generate(None, "", False, network="testnet", style="banknote", layout=6, pages=1)
            batch_dir = data / "batches" / batch["id"]
            original_pdf = (batch_dir / "paper-wallets.pdf").read_bytes()
            (data / "funding-address.json").write_text('{"network":"testnet","address":"example"}')
            sent = []
            def fake_cli(offline, command, network=None):
                sent.extend(json.loads(command[1]))
                self.assertEqual(network, "testnet")
                self.assertEqual((batch_dir / "paper-wallets.pdf").read_bytes(), original_pdf)
                self.assertEqual(json.loads((batch_dir / "record.json").read_text())["funding"], "pending")
                return "a" * 64
            with patch.object(server, "DATA", data), patch.object(server, "INDEXER", "https://example.invalid"), \
                 patch.object(server, "ensure_spendable_funding") as preflight, \
                 patch.object(server, "make_wallet") as make_wallet, \
                 patch.object(server, "run_cli", side_effect=fake_cli) as cli:
                funded = server.fund_batch(batch["id"], "2.5")
                with self.assertRaisesRegex(ValueError, "Only an unfunded batch"):
                    server.fund_batch(batch["id"], "2.5")
            self.assertEqual(funded["funding"], "broadcast")
            self.assertEqual(funded["amount"], "2.50000000")
            self.assertEqual([item["address"] for item in sent], batch["addresses"])
            self.assertEqual({item["amount"] for item in sent}, {250_000_000})
            preflight.assert_called_once_with("testnet", 1_500_000_000)
            make_wallet.assert_not_called()
            cli.assert_called_once()

    def test_saved_batch_waits_for_shielding_without_sending(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            with patch.object(server, "DATA", data):
                batch = server.generate(None, "", False, network="testnet", pages=1)
            (data / "funding-address.json").write_text('{"network":"testnet","address":"example"}')
            with patch.object(server, "DATA", data), patch.object(server, "INDEXER", "https://example.invalid"), \
                 patch.object(server, "ensure_spendable_funding", side_effect=ValueError("Shielding was broadcast")), \
                 patch.object(server, "run_cli") as cli:
                with self.assertRaisesRegex(ValueError, "Shielding was broadcast"):
                    server.fund_batch(batch["id"], "1")
            self.assertEqual(json.loads((data / "batches" / batch["id"] / "record.json").read_text())["funding"], "unfunded")
            cli.assert_not_called()

    def test_uncertain_saved_batch_send_cannot_be_retried(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            with patch.object(server, "DATA", data):
                batch = server.generate(None, "", False, network="testnet", pages=1)
            (data / "funding-address.json").write_text('{"network":"testnet","address":"example"}')
            with patch.object(server, "DATA", data), patch.object(server, "INDEXER", "https://example.invalid"), \
                 patch.object(server, "ensure_spendable_funding"), \
                 patch.object(server, "run_cli", side_effect=ValueError("timeout")) as cli:
                with self.assertRaisesRegex(ValueError, "Funding result is uncertain"):
                    server.fund_batch(batch["id"], "1")
                with self.assertRaisesRegex(ValueError, "Only an unfunded batch"):
                    server.fund_batch(batch["id"], "1")
            self.assertEqual(json.loads((data / "batches" / batch["id"] / "record.json").read_text())["funding"], "unknown")
            cli.assert_called_once()

    def test_transparent_funding_shields_once_before_wallet_generation(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            (data / "funding-address.json").write_text('{"network":"testnet","address":"example"}')
            with patch.object(server, "DATA", data), patch.object(server, "INDEXER", "https://example.invalid"), \
                 patch.object(server, "on_chain_funding_balance", return_value=101_000_000_000), \
                 patch.object(server, "saved_pool_balances", return_value={"confirmed": {"ironwood": 0, "orchard": 0, "sapling": 0, "transparent": 101_000_000_000}}), \
                 patch.object(server, "run_cli", return_value="a" * 64) as cli, \
                 patch.object(server, "make_wallet") as make_wallet:
                with self.assertRaisesRegex(ValueError, "Shielding was broadcast"):
                    server.generate(None, "20", True, pages=3, layout=4)
                cli.assert_called_once_with(False, ["quickshield"], "testnet")
                with self.assertRaisesRegex(ValueError, "Shielding was broadcast"):
                    server.generate(None, "20", True, pages=3, layout=4)
                cli.assert_called_once()
            make_wallet.assert_not_called()
            self.assertFalse((data / "batches").exists())

    def test_uncertain_shield_is_never_retried(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            (data / "funding-address.json").write_text('{"network":"testnet","address":"example"}')
            with patch.object(server, "DATA", data), patch.object(server, "INDEXER", "https://example.invalid"), \
                 patch.object(server, "on_chain_funding_balance", return_value=101_000_000_000), \
                 patch.object(server, "saved_pool_balances", return_value={"confirmed": {"ironwood": 0, "orchard": 0, "sapling": 0, "transparent": 101_000_000_000}}), \
                 patch.object(server, "run_cli", side_effect=ValueError("timeout")) as cli:
                for _ in range(2):
                    with self.assertRaisesRegex(ValueError, "Shielding result is uncertain"):
                        server.generate(None, "20", True, pages=3, layout=4)
                cli.assert_called_once()

    def test_confirmed_shield_allows_later_batch(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            marker = data / "shield-status-testnet.json"
            marker.write_text('{"state":"broadcast","network":"testnet","txids":["example"]}')
            with patch.object(server, "DATA", data), \
                 patch.object(server, "saved_pool_balances", return_value={"confirmed": {"ironwood": 500_000_000, "orchard": 0, "sapling": 0, "transparent": 0}}), \
                 patch.object(server, "run_cli") as cli:
                server.ensure_spendable_funding("testnet", 200_000_000)
                self.assertFalse(marker.exists())
                cli.assert_not_called()

    def test_empty_funding_address_is_rejected_before_wallet_generation(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            (data / "funding-address.json").write_text('{"network":"testnet","address":"example"}')
            with patch.object(server, "DATA", data), patch.object(server, "INDEXER", "https://example.invalid"), \
                 patch.object(server, "on_chain_funding_balance", return_value=0), \
                 patch.object(server, "saved_pool_balances", return_value={"confirmed": {"ironwood": 0, "orchard": 0, "sapling": 0, "transparent": 0}}), \
                 patch.object(server, "make_wallet") as make_wallet, patch.object(server, "run_cli") as cli:
                with self.assertRaisesRegex(ValueError, "needs 40.00000000 CATE"):
                    server.generate(None, "5", True, pages=2, layout=4)
            make_wallet.assert_not_called()
            cli.assert_not_called()
            self.assertFalse((data / "batches").exists())

    def test_unconfirmed_shielded_balance_explains_why_funded_generation_waits(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            (data / "funding-address-mainnet.json").write_text('{"network":"mainnet","address":"example"}')
            balances = {"confirmed": {"ironwood": 0, "orchard": 0, "sapling": 0, "transparent": 0},
                        "unconfirmed": {"ironwood": 769_999_82000, "orchard": 0, "sapling": 0, "transparent": 0}}
            with patch.object(server, "DATA", data), patch.dict(server.os.environ, {"CATECASH_MAINNET_INDEXER": "https://example.invalid"}), \
                 patch.object(server, "saved_pool_balances", return_value=balances), \
                 patch.object(server, "on_chain_funding_balance") as explorer, \
                 patch.object(server, "make_wallet") as make_wallet:
                with self.assertRaisesRegex(ValueError, "unconfirmed shielded funds"):
                    server.generate(None, "20", True, network="mainnet", pages=1, layout=1)
                explorer.assert_not_called()
                make_wallet.assert_not_called()

    def test_interrupted_pending_batch_never_retries(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            batch = data / "batches" / ("a" * 24)
            batch.mkdir(parents=True)
            record = batch / "record.json"
            record.write_text(json.dumps({"id": "a" * 24, "network": "testnet", "funding": "pending"}))
            with patch.object(server, "DATA", data), patch.object(server, "run_cli") as cli:
                server.mark_interrupted_batches()
            cli.assert_not_called()
            self.assertEqual(json.loads(record.read_text())["funding"], "unknown")

    def test_banknote_cut_guides_reach_paper_edges(self):
        sheet = Mock()
        banknote_guides(sheet)
        self.assertEqual(sheet.line.call_count, 3)
        edges = [call.args for call in sheet.line.call_args_list]
        self.assertIn((396, 0, 396, 612), edges)
        self.assertIn((0, 204, 792, 204), edges)
        self.assertIn((0, 408, 792, 408), edges)

    def test_saved_funding_balance_is_read_offline_without_creating_a_wallet(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            with patch.object(server, "DATA", data), patch.object(server, "run_cli") as cli, \
                 patch.object(server, "on_chain_funding_balance", return_value=101_000_000_000):
                with self.assertRaisesRegex(ValueError, "Create this network"):
                    server.funding_balance("mainnet")
                cli.assert_not_called()
                (data / "funding-wallet" / "mainnet").mkdir(parents=True)
                (data / "funding-address-mainnet.json").write_text('{"network":"mainnet","address":"example"}')
                cli.return_value = "\n".join(
                    f"{kind}_{pool}_balance: {101_000_000_000 if kind == 'confirmed' and pool == 'transparent' else 0}"
                    for kind in ("confirmed", "unconfirmed")
                    for pool in ("ironwood", "orchard", "sapling", "transparent")
                )
                balance = server.funding_balance("mainnet")
                self.assertEqual(balance["confirmed_cate"], "1010.00000000")
                self.assertEqual(balance["unconfirmed_cate"], "0.00000000")
                self.assertEqual(balance["on_chain_address_cate"], "1010.00000000")
                cli.assert_called_once_with(True, ["balance"], "mainnet")

    def test_batch_balance_check_reads_only_public_addresses(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            batch_id = "b" * 24
            batch = data / "batches" / batch_id
            batch.mkdir(parents=True)
            addresses = ["E" * 35, "M" * 35]
            (batch / "record.json").write_text(json.dumps({"id": batch_id, "network": "testnet", "addresses": addresses}))
            def balance(network, address):
                self.assertEqual(network, "testnet")
                return 500_000_000 if address == addresses[0] else 0
            with patch.object(server, "DATA", data), patch.object(server, "on_chain_address_balance", side_effect=balance), \
                 patch.object(server, "make_wallet") as make_wallet, patch.object(server, "run_cli") as cli:
                result = server.batch_balances(batch_id)
            make_wallet.assert_not_called()
            cli.assert_not_called()
            self.assertEqual([item["balance_cate"] for item in result["wallets"]],
                             ["5.00000000", "0.00000000"])


if __name__ == "__main__":
    unittest.main()
