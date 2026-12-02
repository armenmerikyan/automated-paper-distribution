"""Loopback-only paper wallet workbench."""
import json
import os
import re
import secrets
import subprocess
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .pdf import draw
from .wallets import NETWORKS, make_wallet, parse_amount

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("PAPER_DATA_DIR", ROOT / "data")).resolve()
CLI = os.environ.get("ZINGO_CLI", "zingolib-cli")
INDEXER = os.environ.get("CATECASH_INDEXER", "")
NETWORK = os.environ.get("CATECASH_NETWORK", "testnet")
HOST = os.environ.get("PAPER_HOST", "127.0.0.1")
PORT = int(os.environ.get("PAPER_PORT", "8765"))
LOCK = threading.Lock()
MAX_WALLETS = 50
DENOMINATIONS = {"1", "2", "5", "10", "20", "50", "100"}
EXPLORERS = {"devnet": "https://scan-devnet.catecash.com", "testnet": "https://scan-testnet.catecash.com",
             "mainnet": "https://scan.catecash.com"}


def format_cate(units):
    return f"{units // 100_000_000}.{units % 100_000_000:08d}"


def indexer_for(network):
    return os.environ.get(f"CATECASH_{network.upper()}_INDEXER", INDEXER if network == NETWORK else "")


def address_file(network):
    # Preserve the original testnet wallet's metadata and private data path.
    return DATA / ("funding-address.json" if network == "testnet" else f"funding-address-{network}.json")


def private_dir(path):
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(path, 0o700)


def save_json(path, value):
    tmp = path.with_name(path.name + ".tmp-" + secrets.token_hex(5))
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump(value, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def cli_args(offline, command, network=None):
    network = network or NETWORK
    args = [CLI, "--chain", NETWORKS[network]["chain"], "--data-dir", str(DATA / "funding-wallet" / network)]
    if offline:
        args.append("--offline")
    else:
        indexer = indexer_for(network)
        if not indexer:
            raise ValueError("CATECASH_INDEXER is required for funding")
        # Funding is preflighted against the wallet's saved spendable balance.
        # A send must not silently start a potentially long sync.
        args.extend(["--server", indexer, "--nosync"])
    return args + command


def run_cli(offline, command, network=None):
    try:
        result = subprocess.run(cli_args(offline, command, network), capture_output=True, text=True, timeout=30 if offline else 900, check=False, env={**os.environ, "RUST_LOG": "error"})
    except FileNotFoundError:
        raise ValueError("Zingolib CLI was not found; set ZINGO_CLI")
    except subprocess.TimeoutExpired:
        raise ValueError("Wallet command timed out; inspect wallet history before retrying")
    if result.returncode or "Error:" in result.stdout:
        # The CLI can print sensitive wallet data; never return its full output.
        raise ValueError("Wallet command failed; inspect local Zingolib logs and wallet history")
    return result.stdout


def funding_address(network=None):
    network = network or NETWORK
    if not isinstance(network, str) or network not in NETWORKS:
        raise ValueError("Choose a valid network")
    path = address_file(network)
    if path.exists():
        record = json.loads(path.read_text())
        if record["network"] != network:
            raise ValueError("Existing funding wallet belongs to another network; use a separate data directory")
        return record["address"]
    private_dir(DATA / "funding-wallet" / network)
    output = run_cli(True, ["new_taddress_allow_gap"], network)
    matches = re.findall(r'"encoded_address"\s*:\s*"([A-Za-z0-9]+)"', output)
    if len(matches) != 1:
        raise ValueError("Could not read the newly created funding address")
    address = matches[0]
    from .wallets import b58check
    expected = b58check(NETWORKS[network]["address"] + bytes(20))[:2]
    if not address.startswith(expected):
        raise ValueError("Funding address network mismatch")
    save_json(path, {"network": network, "address": address})
    return address


def saved_pool_balances(network):
    """Read the wallet's saved pool balances without starting network sync."""
    if not isinstance(network, str) or network not in NETWORKS:
        raise ValueError("Choose a valid network")
    if not address_file(network).is_file() or not (DATA / "funding-wallet" / network).is_dir():
        raise ValueError("Create this network's funding wallet first")
    output = run_cli(True, ["balance"], network)
    balances = {kind: {pool: int(value.replace("_", "")) for pool, value in
                       re.findall(rf"\b{kind}_(ironwood|orchard|sapling|transparent)_balance:\s*([0-9_]+)", output)}
                for kind in ("confirmed", "unconfirmed")}
    if any(len(pools) != 4 for pools in balances.values()):
        raise ValueError("Could not read the saved wallet balances")
    return balances


def funding_balance(network):
    """Report public address funds and the wallet's saved spendable pools."""
    balances = saved_pool_balances(network)
    shielded = sum(value for pool, value in balances["confirmed"].items() if pool != "transparent")
    result = {"network": network, "confirmed_cate": format_cate(sum(balances["confirmed"].values())),
              "unconfirmed_cate": format_cate(sum(balances["unconfirmed"].values())), "cached": True}
    result["shielded_cate"] = format_cate(shielded)
    result["transparent_cate"] = format_cate(balances["confirmed"]["transparent"])
    try:
        result["on_chain_address_cate"] = format_cate(on_chain_funding_balance(network))
    except ValueError:
        result["on_chain_address_cate"] = None
    return result


def on_chain_address_balance(network, address):
    """Return a transparent address's confirmed balance from CateScan."""
    if network not in NETWORKS or not re.fullmatch(r"[A-Za-z0-9]{20,80}", address):
        raise ValueError("Invalid network or transparent address")
    explorer = os.environ.get(f"CATECASH_{network.upper()}_EXPLORER", EXPLORERS[network]).rstrip("/")
    request = urllib.request.Request(f"{explorer}/api/address/{address}",
                                     headers={"User-Agent": "CatecashPaperStudio/1.0", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=8) as response:
            data = json.loads(response.read(65536))
    except (OSError, ValueError, urllib.error.HTTPError) as error:
        raise ValueError("Could not read the on-chain address balance") from error
    if data.get("address") != address or data.get("unit") != "catemoto":
        raise ValueError("Explorer returned an unexpected funding address or unit")
    balance = data.get("balance")
    if isinstance(balance, bool) or not re.fullmatch(r"[0-9]+", str(balance)):
        raise ValueError("Explorer returned an invalid funding balance")
    return int(balance)


def on_chain_funding_balance(network):
    """Read the public funding address before starting a long wallet sync."""
    record = json.loads(address_file(network).read_text())
    try:
        return on_chain_address_balance(network, record["address"])
    except ValueError as error:
        raise ValueError("Could not verify the funding address balance; try again before funding") from error


def shield_status_file(network):
    return DATA / f"shield-status-{network}.json"


def ensure_spendable_funding(network, required):
    """Shield confirmed transparent funds once, then require a later confirmed sync."""
    balances = saved_pool_balances(network)
    pools = balances["confirmed"]
    spendable = sum(value for pool, value in pools.items() if pool != "transparent")
    marker = shield_status_file(network)
    if marker.exists():
        status = json.loads(marker.read_text())
        if status.get("state") == "unknown":
            raise ValueError("Shielding result is uncertain. Inspect wallet history before any retry; no paper wallets were generated.")
        if pools["transparent"] == 0 and spendable > required:
            marker.unlink()
        else:
            raise ValueError("Shielding was broadcast. Wait for confirmation and sync the funding wallet before creating the batch; no paper wallets were generated.")
    if spendable > required:
        return
    if pools["transparent"] == 0:
        unconfirmed = sum(value for pool, value in balances.get("unconfirmed", {}).items() if pool != "transparent")
        if unconfirmed:
            raise ValueError(f"Funding wallet has {format_cate(unconfirmed)} CATE in unconfirmed shielded funds. Wait for confirmations and sync the funding wallet; no new paper wallets were generated.")
        raise ValueError(f"Funding wallet has only {format_cate(spendable)} CATE in confirmed shielded funds; this batch needs {format_cate(required)} CATE plus fees. No new paper wallets were generated.")
    available = on_chain_funding_balance(network)
    if available < pools["transparent"] or available + spendable <= required:
        raise ValueError(f"Funding wallet has only {format_cate(spendable)} CATE in saved shielded funds; this batch needs {format_cate(required)} CATE plus fees. Sync or fund the wallet before generating a funded batch.")
    save_json(marker, {"state": "unknown", "network": network, "created_at": time.time()})
    try:
        output = run_cli(False, ["quickshield"], network)
        txids = list(dict.fromkeys(re.findall(r"\b[0-9a-f]{64}\b", output)))
        if not txids:
            raise ValueError("Shield command returned no transaction ID")
        save_json(marker, {"state": "broadcast", "network": network, "txids": txids, "created_at": time.time()})
    except Exception as error:
        raise ValueError("Shielding result is uncertain. Inspect wallet history before any retry; no paper wallets were generated.") from error
    raise ValueError("Shielding was broadcast. Wait for confirmation and sync the funding wallet before creating the batch; no paper wallets were generated.")


def batch_balances(batch_id):
    record_path = DATA / "batches" / batch_id / "record.json"
    if not record_path.is_file():
        raise ValueError("Batch not found")
    record = json.loads(record_path.read_text())
    network = record["network"]
    addresses = record["addresses"]
    def check(address):
        try:
            return {"address": address, "balance_cate": format_cate(on_chain_address_balance(network, address))}
        except ValueError:
            return {"address": address, "balance_cate": None}
    with ThreadPoolExecutor(max_workers=4) as executor:
        wallets = list(executor.map(check, addresses))
    return {"id": batch_id, "network": network, "checked_at": time.time(), "wallets": wallets,
            "available": sum(item["balance_cate"] is not None for item in wallets)}


def generate(count, amount, fund, *, network=None, style="fold", layout=1, pages=None, denomination="1", note="", back_flip="short"):
    network = network or NETWORK
    if not isinstance(network, str) or network not in NETWORKS:
        raise ValueError("Choose a valid network")
    if style not in ("fold", "banknote") or type(layout) is not int or layout not in (1, 4, 6, 16):
        raise ValueError("Choose a valid wallet style and layout")
    if style == "banknote" and layout != 6:
        raise ValueError("Banknotes require six wallets per sheet")
    if style == "fold" and layout == 6:
        raise ValueError("Folding wallets require 1, 4, or 16 wallets per sheet")
    if pages is None:
        pages = count
        layout = 1
    if type(pages) is not int or pages < 1 or pages * layout > MAX_WALLETS:
        raise ValueError(f"Choose pages for 1 to {MAX_WALLETS} total wallets")
    count = pages * layout
    if not isinstance(denomination, str) or denomination not in DENOMINATIONS or not isinstance(note, str) or back_flip not in ("short", "long"):
        raise ValueError("Invalid print settings")
    note_limit = 48 if style == "banknote" else {1: 150, 4: 80, 16: 32}[layout]
    if len(note.strip()) > note_limit or (style == "banknote" and len(note.splitlines()) > 3):
        raise ValueError(f"Note must fit within {note_limit} characters")
    units = parse_amount(amount) if fund else 0
    if fund and not address_file(network).exists():
        raise ValueError("Create and fund the funding wallet first")
    if fund and not indexer_for(network):
        raise ValueError("Configure CATECASH_INDEXER before funding a batch")
    if fund:
        required = units * count
        ensure_spendable_funding(network, required)
    batch_id = secrets.token_hex(12)
    batch_dir = DATA / "batches" / batch_id
    private_dir(batch_dir)
    wallets = [make_wallet(network) for _ in range(count)]
    pdf_path = batch_dir / "paper-wallets.pdf"
    old_mask = os.umask(0o077)
    try:
        draw(pdf_path, wallets, network, amount if fund else None, style=style, layout=layout,
             denomination=denomination, note=note.strip(), back_flip=back_flip)
    finally:
        os.umask(old_mask)
    os.chmod(pdf_path, 0o600)
    # The only retained private keys must be durable before any send starts.
    with pdf_path.open("rb") as pdf_stream:
        os.fsync(pdf_stream.fileno())
    record = {"id": batch_id, "network": network, "style": style, "layout": layout, "pages": pages,
              "denomination": denomination, "note": note.strip(), "back_flip": back_flip,
              "created_at": time.time(),
              "count": count, "amount": amount if fund else None,
              "addresses": [item["address"] for item in wallets], "funding": "pending" if fund else "unfunded"}
    save_json(batch_dir / "record.json", record)
    for directory in (batch_dir, batch_dir.parent):
        directory_fd = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    # No private keys survive in the record. The PDF is the only retained copy.
    del wallets
    if fund:
        return broadcast_batch(record, units)
    return public_batch(record)


def broadcast_batch(record, units):
    """Persist a pending state before sending to the saved batch addresses."""
    batch_id = record["id"]
    record_path = DATA / "batches" / batch_id / "record.json"
    record["funding"] = "pending"
    record["amount"] = format_cate(units)
    save_json(record_path, record)
    directory_fd = os.open(record_path.parent, os.O_RDONLY)
    try:
        os.fsync(directory_fd)
    finally:
        os.close(directory_fd)
    try:
        payments = [{"address": address, "amount": units} for address in record["addresses"]]
        output = run_cli(False, ["quicksend", json.dumps(payments, separators=(",", ":"))], record["network"])
        txids = list(dict.fromkeys(re.findall(r"\b[0-9a-f]{64}\b", output)))
        if not txids:
            raise ValueError("Funding command returned no transaction ID")
        record["funding"] = "broadcast"
        record["txids"] = txids
    except Exception:
        record["funding"] = "unknown"
        save_json(record_path, record)
        raise ValueError(f"Funding result is uncertain. Batch {batch_id} PDF is saved. Inspect wallet history before sending again")
    save_json(record_path, record)
    return public_batch(record)


def fund_batch(batch_id, amount):
    """Fund an existing unfunded PDF without generating new keys or addresses."""
    record_path = DATA / "batches" / batch_id / "record.json"
    pdf_path = record_path.with_name("paper-wallets.pdf")
    if not record_path.is_file() or not pdf_path.is_file():
        raise ValueError("Saved batch PDF not found")
    record = json.loads(record_path.read_text())
    if record.get("id") != batch_id or record.get("funding") != "unfunded":
        raise ValueError("Only an unfunded batch can be funded. Check its status and wallet history before retrying")
    network = record.get("network")
    addresses = record.get("addresses")
    if network not in NETWORKS or not isinstance(addresses, list) or len(addresses) != record.get("count") or not addresses:
        raise ValueError("Saved batch record is incomplete")
    units = parse_amount(amount)
    if not address_file(network).exists():
        raise ValueError("Create and fund the funding wallet first")
    if not indexer_for(network):
        raise ValueError("Configure CATECASH_INDEXER before funding this batch")
    ensure_spendable_funding(network, units * len(addresses))
    return broadcast_batch(record, units)


def public_batch(record):
    """Expose batch progress without reading or returning the private PDF."""
    return {key: record[key] for key in ("id", "network", "style", "layout", "pages", "count", "addresses", "funding", "funding_note", "amount", "created_at") if key in record} | {
        "txids": record.get("txids", []),
        "download": f"/api/batches/{record['id']}/pdf",
        "view": f"/api/batches/{record['id']}/view",
    }


def latest_batch():
    records = (DATA / "batches").glob("*/record.json")
    newest = max(records, key=lambda path: path.stat().st_mtime, default=None)
    if not newest:
        return None
    record = json.loads(newest.read_text())
    record.setdefault("created_at", newest.stat().st_mtime)
    return public_batch(record)


def saved_batches():
    paths = sorted((DATA / "batches").glob("*/record.json"), key=lambda path: path.stat().st_mtime, reverse=True)
    return [{key: record[key] for key in ("id", "network", "count", "funding") if key in record}
            for path in paths for record in (json.loads(path.read_text()),)]


def mark_interrupted_batches():
    """Never resume a transfer automatically after a server restart."""
    for path in (DATA / "batches").glob("*/record.json"):
        record = json.loads(path.read_text())
        if record.get("funding") == "pending":
            record["funding"] = "unknown"
            save_json(path, record)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def valid_host(self):
        return self.headers.get("Host") == f"{HOST}:{PORT}"

    def headers_no_cache(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; frame-ancestors 'none'")
        self.send_header("X-Frame-Options", "DENY")

    def reply(self, code, payload):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.headers_no_cache()
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self.valid_host():
            return self.reply(403, {"error": "Host rejected"})
        path = urlparse(self.path).path
        if path == "/":
            return self.static("index.html", "text/html")
        if path == "/app.js":
            return self.static("app.js", "text/javascript")
        if path == "/style.css":
            return self.static("style.css", "text/css")
        if path == "/api/status":
            networks = {}
            for network in NETWORKS:
                addr_file = address_file(network)
                record = json.loads(addr_file.read_text()) if addr_file.exists() else {}
                networks[network] = {"funding_address": record.get("address") if record.get("network") == network else None,
                                     "indexer_configured": bool(indexer_for(network))}
            return self.reply(200, {"network": NETWORK, "networks": networks, "max_wallets": MAX_WALLETS})
        if path == "/api/funding-balance":
            network = parse_qs(urlparse(self.path).query).get("network", [NETWORK])[0]
            if not LOCK.acquire(blocking=False):
                return self.reply(409, {"error": "Funding wallet is busy; check the balance when the current operation finishes"})
            try:
                return self.reply(200, funding_balance(network))
            except ValueError as error:
                return self.reply(400, {"error": str(error)})
            finally:
                LOCK.release()
        if path == "/api/latest-batch":
            return self.reply(200, {"batch": latest_batch()})
        if path == "/api/batches":
            return self.reply(200, {"batches": saved_batches()})
        progress = re.fullmatch(r"/api/batches/([0-9a-f]{24})/status", path)
        if progress:
            record_path = DATA / "batches" / progress[1] / "record.json"
            if not record_path.is_file():
                return self.reply(404, {"error": "Batch not found"})
            return self.reply(200, public_batch(json.loads(record_path.read_text())))
        balances = re.fullmatch(r"/api/batches/([0-9a-f]{24})/balances", path)
        if balances:
            try:
                return self.reply(200, batch_balances(balances[1]))
            except ValueError as error:
                return self.reply(404, {"error": str(error)})
        match = re.fullmatch(r"/api/batches/([0-9a-f]{24})/(pdf|view)", path)
        if match:
            pdf = DATA / "batches" / match[1] / "paper-wallets.pdf"
            if not pdf.is_file():
                return self.reply(404, {"error": "Batch not found"})
            body = pdf.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/pdf")
            disposition = "inline" if match[2] == "view" else "attachment"
            self.send_header("Content-Disposition", f'{disposition}; filename="catecash-paper-{match[1]}.pdf"')
            self.send_header("Content-Length", str(len(body)))
            self.headers_no_cache()
            self.end_headers()
            self.wfile.write(body)
            return
        self.reply(404, {"error": "Not found"})

    def static(self, filename, mime):
        body = (ROOT / "app" / "static" / filename).read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.headers_no_cache()
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if not self.valid_host():
            return self.reply(403, {"error": "Host rejected"})
        origin = self.headers.get("Origin", "")
        host = self.headers.get("Host", "")
        if origin != f"http://{host}" or self.headers.get("X-Paper-Request") != "1":
            return self.reply(403, {"error": "Request origin rejected"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length < 2 or length > 4096:
                raise ValueError("Invalid request size")
            payload = json.loads(self.rfile.read(length))
            if self.path == "/api/generate" and payload.get("fund") is True:
                current = latest_batch()
                if current and current["funding"] == "pending":
                    return self.reply(409, {"error": "A funding batch is already pending. Check its status before starting another."})
            with LOCK:
                if self.path == "/api/funding-wallet":
                    result = {"address": funding_address(payload.get("network", NETWORK))}
                elif self.path == "/api/generate":
                    result = generate(payload.get("count"), payload.get("amount", ""), payload.get("fund", False) is True,
                                      network=payload.get("network", NETWORK), style=payload.get("style", "fold"),
                                      layout=payload.get("layout", 1), pages=payload.get("pages"),
                                      denomination=payload.get("denomination", "1"), note=payload.get("note", ""),
                                      back_flip=payload.get("back_flip", "short"))
                elif match := re.fullmatch(r"/api/batches/([0-9a-f]{24})/fund", self.path):
                    result = fund_batch(match[1], payload.get("amount", ""))
                else:
                    return self.reply(404, {"error": "Not found"})
            self.reply(200, result)
        except (ValueError, KeyError, json.JSONDecodeError) as error:
            self.reply(400, {"error": str(error)})


def main():
    if NETWORK not in NETWORKS:
        raise SystemExit("CATECASH_NETWORK must be devnet, testnet, or mainnet")
    if HOST not in ("127.0.0.1", "::1"):
        raise SystemExit("For safety, PAPER_HOST must be loopback")
    private_dir(DATA)
    private_dir(DATA / "batches")
    mark_interrupted_batches()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"Paper wallet workbench: http://{HOST}:{PORT} ({NETWORK})", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
