# Automated Paper Distribution

An open-source marketing operations app that any Catecash operator can run for their own distribution campaign. Choose the website's devnet, testnet, or mainnet candidate; denomination artwork (1, 2, 5, 10, 20, 50, or 100 CATE); folding layouts of 1, 4, or 16 wallets per landscape US Letter sheet; or six single-sided banknotes per sheet. Set the number of sheets (up to 50 wallets per batch), print a note on every wallet, generate an unfunded PDF, view it locally, and fund those saved addresses later from your own wallet. A banknote sheet uses one PDF page with full-bleed artwork, public and private QR seals on the front, and cut guides dividing the full-bleed page into two columns and three rows. The reverse is blank; anyone who sees the private QR can spend the funds. Refreshing the page reads batch status; it never generates new keys. The public repository contains only application code; every operator's funding wallet, generated keys, and PDFs stay in their own private data directory. **Each PDF contains live private spending keys.** Never upload, email, or commit it.

The app defaults to Catecash **testnet**. Devnet uses provisional parameters; mainnet uses the current candidate network contract. Verify the recovery and spending path before depositing funds, especially on mainnet. Wallet addresses use compressed secp256k1 P2PKH keys and Catecash's distinct address and WIF prefixes. Each network has a separate Zingolib funding wallet under the private data directory. It starts empty; you must send it CATE before a funded batch can succeed. Denomination changes artwork and labels only; the saved batch’s CATE-per-wallet field controls actual funding.

## Set up your own instance

Python 3.12+, Rust, and the Catecash fork of `zingolib-cli` are required. Build the CLI and its `nym-proxy` companion from the public [Catecash Zingolib fork](https://github.com/catecash/zingolib/tree/integration/catecash-devnet). Follow that fork's `bin/cli/README.md` prerequisites for your operating system; its build task is `makers run-cli --build-only`. A plain `cargo build -p zingolib-cli` does not produce the proxy needed for an online wallet session.

```sh
git clone --branch integration/catecash-devnet https://github.com/catecash/zingolib.git
cd zingolib
makers run-cli --build-only
```

Then clone this repository into a **separate** directory and run it with your own data directory:

```sh
git clone https://github.com/armenmerikyan/automated-paper-distribution.git
cd automated-paper-distribution
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
mkdir -m 700 data
export ZINGO_CLI=/absolute/path/to/zingolib/target/release/zingolib-cli
export CATECASH_NETWORK=testnet
export CATECASH_TESTNET_INDEXER=https://wallet-testnet.catecash.com:443
# Optional when funding other networks:
export CATECASH_DEVNET_INDEXER=https://wallet-devnet.catecash.com:443
export CATECASH_MAINNET_INDEXER=https://wallet.catecash.com:443
export PAPER_PORT=18765
.venv/bin/python -m app.server
```

Open <http://127.0.0.1:18765>. Change `PAPER_PORT` if that port is occupied. The app can generate unfunded PDFs immediately. To fund a batch, set the selected network's `CATECASH_<NETWORK>_INDEXER` to a Catecash Zaino gateway URL that you trust and restart the app. The older `CATECASH_INDEXER` also works for the default network. Create the selected network's funding wallet, transfer CATE to its displayed address, wait for confirmations, then generate an unfunded PDF and review it. The saved batch has separate View PDF and Fund this batch actions; choose the amount per wallet when funding. The explicit Check funding balance button shows the public funding address's on-chain balance and the wallet's last saved confirmed and unconfirmed balances; it does not sync the wallet or create a new one. If the saved shielded balance cannot cover the batch and confirmed transparent deposits can, the Fund this batch action broadcasts one shield transaction and stops without sending to the paper wallets. Wait for it to confirm, sync the funding wallet, then fund the same saved batch. An uncertain shield result is recorded locally and never retried automatically; inspect wallet history before resolving it. The explorer can be overridden with `CATECASH_<NETWORK>_EXPLORER` if an operator runs their own CateScan. The confirmation shows the batch total before any shield or send broadcast. The app does not hold an API key or seed in environment variables. Each operator chooses their own gateway; this repository has no shared funding wallet or distribution budget.

The **code is public** so anyone can use it. Each running instance is private to its operator and binds to loopback. A shared hosted instance would expose private keys across users and is outside this design. A container deployment needs a separate signer design that mounts funding credentials read only; this repository does not include a deployment configuration yet.

## Storage and recovery

`data/` is Git ignored and should be backed up with restricted access. `data/funding-wallet/<network>/` holds each Zingolib wallet. `data/funding-address.json` holds the original testnet public address; `data/funding-address-<network>.json` holds other networks' public addresses. Each `data/batches/<id>/paper-wallets.pdf` holds private keys and is mode 0600; `record.json` holds addresses, print settings, funding status, and transaction IDs when reported. The app never puts private keys in its JSON responses, logs, or repository files. Printing through a browser or printer may make additional copies.

The server does **not** retry an uncertain funding send. If a funding operation reports an error, check the funding wallet's transaction history and the recipient addresses before deciding whether to send again. The PDF and pending batch record are written and synced to disk before the wallet send starts, so the keys remain available even when sending fails. The batch card's Check wallet balances button reads each public paper-wallet address from CateScan and shows its confirmed on-chain balance without generating keys or syncing the funding wallet. The page shows the saved PDF and polls the batch status while funding runs; an interrupted pending transfer is marked `unknown` on server restart and is never retried automatically. The web interface is intended for one trusted local operator. Back up or print the PDF before deleting digital copies; without the WIF, the funds cannot be recovered from this app.

## Network contracts

The address and WIF prefixes and genesis identities come from Catecash's `devnet-wallet-contract.json`, `testnet-network-v1.json`, and `mainnet-network-candidate.json` in the Catecash Zebra source. They are deliberately different from Zcash prefixes. Testnet is the default. The mainnet contract is still marked `candidate-not-for-public-launch` in that source; do not treat this tool as a mainnet launch approval.

## Tests

```sh
.venv/bin/python -m unittest discover -s tests -v
```
