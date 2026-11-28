# Automated Paper Distribution

A local web workbench for Catecash transparent paper wallets. Generate 1-50 independent wallets per batch, optionally fund each from a local Zingolib wallet, and download a printable PDF. **Each PDF contains live private spending keys.** Never upload, email, or commit it.

The app defaults to Catecash **testnet**. Mainnet support uses the current candidate network contract; review chain status before any mainnet use. Wallet addresses use compressed secp256k1 P2PKH keys and Catecash's distinct address and WIF prefixes. The funding wallet is a separate Zingolib wallet under the private data directory. It starts empty; you must send it CATE before a funded batch can succeed.

## Run locally

Python 3.12+ and the Catecash `zingolib-cli` are required. From this repository:

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
mkdir -m 700 data
export ZINGO_CLI=/absolute/path/to/catecash/zingolib-cli
export CATECASH_NETWORK=testnet
export CATECASH_INDEXER=https://your-catecash-testnet-indexer
export PAPER_PORT=18765
.venv/bin/python -m app.server
```

Open <http://127.0.0.1:18765>. Change `PAPER_PORT` if that port is occupied. Create a funding wallet, transfer CATE to the displayed address, wait for confirmations, then choose a count and amount. Leave **Fund these wallets now** unchecked to generate unfunded wallets. The app does not hold an API key or seed in environment variables. `CATECASH_INDEXER` is a nonsecret indexer URL.

This is a local operator tool, not a public hosted site. Keep it bound to loopback. A container deployment needs a separate signer design that mounts funding credentials read only; this repository does not include a deployment configuration yet.

## Storage and recovery

`data/` is Git ignored and should be backed up with restricted access. `data/funding-wallet/<network>/` holds the Zingolib wallet. `data/funding-address.json` holds only its public address. Each `data/batches/<id>/paper-wallets.pdf` holds private keys and is mode 0600; `record.json` holds addresses, funding status, and transaction IDs when reported. The app never puts private keys in its JSON responses, logs, or repository files. Printing through a browser or printer may make additional copies.

The server does **not** retry an uncertain funding send. If a funding operation reports an error, check the funding wallet's transaction history and the recipient addresses before deciding whether to send again. A PDF is created before broadcasting, so the keys remain available even when sending fails. The web interface is intended for one trusted local operator. Back up or print the PDF before deleting digital copies; without the WIF, the funds cannot be recovered from this app.

## Network contracts

The address and WIF prefixes and genesis identities come from Catecash's `testnet-network-v1.json` and `mainnet-network-candidate.json` in the Catecash Zebra source. They are deliberately different from Zcash prefixes. Testnet is the default. The mainnet contract is still marked `candidate-not-for-public-launch` in that source; do not treat this tool as a mainnet launch approval.

## Tests

```sh
.venv/bin/python -m unittest discover -s tests -v
```
