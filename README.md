# Automated Paper Distribution

An open-source marketing operations app that any Catecash operator can run for their own distribution campaign. Generate 1-50 independent transparent paper wallets per batch, optionally fund each from your own Catecash wallet, and download a printable PDF. The public repository contains only application code; every operator's funding wallet, generated keys, and PDFs stay in their own private data directory. **Each PDF contains live private spending keys.** Never upload, email, or commit it.

The app defaults to Catecash **testnet**. Mainnet support uses the current candidate network contract; review chain status before any mainnet use. Wallet addresses use compressed secp256k1 P2PKH keys and Catecash's distinct address and WIF prefixes. The funding wallet is a separate Zingolib wallet under the private data directory. It starts empty; you must send it CATE before a funded batch can succeed.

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
export PAPER_PORT=18765
.venv/bin/python -m app.server
```

Open <http://127.0.0.1:18765>. Change `PAPER_PORT` if that port is occupied. The app can generate unfunded PDFs immediately. To fund a batch, set `CATECASH_INDEXER` to a Catecash Zaino gateway URL that you trust and restart the app. Create a funding wallet, transfer CATE to its displayed address, wait for confirmations, then choose a count and amount. The app does not hold an API key or seed in environment variables. Each operator chooses their own gateway; this repository has no shared funding wallet or distribution budget.

The **code is public** so anyone can use it. Each running instance is private to its operator and binds to loopback. A shared hosted instance would expose private keys across users and is outside this design. A container deployment needs a separate signer design that mounts funding credentials read only; this repository does not include a deployment configuration yet.

## Storage and recovery

`data/` is Git ignored and should be backed up with restricted access. `data/funding-wallet/<network>/` holds the Zingolib wallet. `data/funding-address.json` holds only its public address. Each `data/batches/<id>/paper-wallets.pdf` holds private keys and is mode 0600; `record.json` holds addresses, funding status, and transaction IDs when reported. The app never puts private keys in its JSON responses, logs, or repository files. Printing through a browser or printer may make additional copies.

The server does **not** retry an uncertain funding send. If a funding operation reports an error, check the funding wallet's transaction history and the recipient addresses before deciding whether to send again. A PDF is created before broadcasting, so the keys remain available even when sending fails. The web interface is intended for one trusted local operator. Back up or print the PDF before deleting digital copies; without the WIF, the funds cannot be recovered from this app.

## Network contracts

The address and WIF prefixes and genesis identities come from Catecash's `testnet-network-v1.json` and `mainnet-network-candidate.json` in the Catecash Zebra source. They are deliberately different from Zcash prefixes. Testnet is the default. The mainnet contract is still marked `candidate-not-for-public-launch` in that source; do not treat this tool as a mainnet launch approval.

## Tests

```sh
.venv/bin/python -m unittest discover -s tests -v
```
