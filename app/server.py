"""Loopback-only paper wallet workbench."""
import json
import os
import re
import secrets
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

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


def cli_args(offline, command):
    args = [CLI, "--chain", NETWORKS[NETWORK]["chain"], "--data-dir", str(DATA / "funding-wallet" / NETWORK)]
    if offline:
        args.append("--offline")
    else:
        if not INDEXER:
            raise ValueError("CATECASH_INDEXER is required for funding")
        args.extend(["--server", INDEXER, "--waitsync"])
    return args + command


def run_cli(offline, command):
    try:
        result = subprocess.run(cli_args(offline, command), capture_output=True, text=True, timeout=240, check=False, env={**os.environ, "RUST_LOG": "error"})
    except FileNotFoundError:
        raise ValueError("Zingolib CLI was not found; set ZINGO_CLI")
    except subprocess.TimeoutExpired:
        raise ValueError("Wallet command timed out; inspect wallet history before retrying")
    if result.returncode or "Error:" in result.stdout:
        # The CLI can print sensitive wallet data; never return its full output.
        raise ValueError("Wallet command failed; inspect local Zingolib logs and wallet history")
    return result.stdout


def funding_address():
    path = DATA / "funding-address.json"
    if path.exists():
        record = json.loads(path.read_text())
        if record["network"] != NETWORK:
            raise ValueError("Existing funding wallet belongs to another network; use a separate data directory")
        return record["address"]
    private_dir(DATA / "funding-wallet" / NETWORK)
    output = run_cli(True, ["new_taddress_allow_gap"])
    matches = re.findall(r'"encoded_address"\s*:\s*"([A-Za-z0-9]+)"', output)
    if len(matches) != 1:
        raise ValueError("Could not read the newly created funding address")
    address = matches[0]
    expected = "EM" if NETWORK == "testnet" else "Ca"
    if not address.startswith(expected):
        raise ValueError("Funding address network mismatch")
    save_json(path, {"network": NETWORK, "address": address})
    return address


def generate(count, amount, fund):
    if type(count) is not int or not 1 <= count <= 50:
        raise ValueError("Choose 1 to 50 wallets")
    units = parse_amount(amount) if fund else 0
    if fund and not (DATA / "funding-address.json").exists():
        raise ValueError("Create and fund the funding wallet first")
    if fund and not INDEXER:
        raise ValueError("Configure CATECASH_INDEXER before funding a batch")
    batch_id = secrets.token_hex(12)
    batch_dir = DATA / "batches" / batch_id
    private_dir(batch_dir)
    wallets = [make_wallet(NETWORK) for _ in range(count)]
    pdf_path = batch_dir / "paper-wallets.pdf"
    old_mask = os.umask(0o077)
    try:
        draw(pdf_path, wallets, NETWORK, amount if fund else None)
    finally:
        os.umask(old_mask)
    os.chmod(pdf_path, 0o600)
    record = {"id": batch_id, "network": NETWORK, "count": count, "amount": amount if fund else None,
              "addresses": [item["address"] for item in wallets], "funding": "pending" if fund else "unfunded"}
    save_json(batch_dir / "record.json", record)
    # No private keys survive in the record. The PDF is the only retained copy.
    del wallets
    if fund:
        try:
            payments = [{"address": address, "amount": units} for address in record["addresses"]]
            output = run_cli(False, ["quicksend", json.dumps(payments, separators=(",", ":"))])
            txids = list(dict.fromkeys(re.findall(r"\b[0-9a-f]{64}\b", output)))
            if not txids:
                raise ValueError("Funding command returned no transaction ID")
            record["funding"] = "broadcast"
            record["txids"] = txids
        except Exception:
            record["funding"] = "unknown"
            save_json(batch_dir / "record.json", record)
            raise ValueError(f"Funding result is uncertain. Batch {batch_id} PDF is saved. Inspect wallet history before sending again")
        save_json(batch_dir / "record.json", record)
    return {"id": batch_id, "count": count, "network": NETWORK, "addresses": record["addresses"], "funding": record["funding"], "download": f"/api/batches/{batch_id}/pdf"}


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
            address = None
            addr_file = DATA / "funding-address.json"
            if addr_file.exists():
                record = json.loads(addr_file.read_text())
                if record["network"] == NETWORK:
                    address = record["address"]
            return self.reply(200, {"network": NETWORK, "funding_address": address, "indexer_configured": bool(INDEXER)})
        match = re.fullmatch(r"/api/batches/([0-9a-f]{24})/pdf", path)
        if match:
            pdf = DATA / "batches" / match[1] / "paper-wallets.pdf"
            if not pdf.is_file():
                return self.reply(404, {"error": "Batch not found"})
            body = pdf.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/pdf")
            self.send_header("Content-Disposition", f'attachment; filename="catecash-paper-{match[1]}.pdf"')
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
            with LOCK:
                if self.path == "/api/funding-wallet":
                    result = {"address": funding_address()}
                elif self.path == "/api/generate":
                    result = generate(payload.get("count"), payload.get("amount", ""), payload.get("fund", False) is True)
                else:
                    return self.reply(404, {"error": "Not found"})
            self.reply(200, result)
        except (ValueError, KeyError, json.JSONDecodeError) as error:
            self.reply(400, {"error": str(error)})


def main():
    if NETWORK not in NETWORKS:
        raise SystemExit("CATECASH_NETWORK must be testnet or mainnet")
    if HOST not in ("127.0.0.1", "::1"):
        raise SystemExit("For safety, PAPER_HOST must be loopback")
    private_dir(DATA)
    private_dir(DATA / "batches")
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"Paper wallet workbench: http://{HOST}:{PORT} ({NETWORK})", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
