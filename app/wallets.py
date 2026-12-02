"""Catecash transparent P2PKH paper wallets."""
import hashlib
import secrets
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives import serialization

ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
ORDER = int("FFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141", 16)
NETWORKS = {
    "devnet": {"address": bytes.fromhex("1fc0"), "wif": bytes.fromhex("f0"), "genesis": "6b9c4d783359202111571c123309b2c0511d1bf9036f74dee4921f04e1f0a9cf", "chain": "catecash-devnet"},
    "testnet": {"address": bytes.fromhex("0784"), "wif": bytes.fromhex("d3"), "genesis": "15999c77e978a180c2f3fe2ec8478f8123e5c923f20bedaaf1b156fc38c4dda2", "chain": "catecash-testnet"},
    "mainnet": {"address": bytes.fromhex("0684"), "wif": bytes.fromhex("d2"), "genesis": "050bf7476db81684aeb38337fc931bd8bc4480fde43fb0a14fef172f85c5c323", "chain": "catecash-mainnet"},
}


def sha256(data):
    return hashlib.sha256(data).digest()


def b58check(payload):
    raw = payload + sha256(sha256(payload))[:4]
    number = int.from_bytes(raw, "big")
    chars = []
    while number:
        number, digit = divmod(number, 58)
        chars.append(ALPHABET[digit])
    return "1" * (len(raw) - len(raw.lstrip(b"\0"))) + "".join(reversed(chars))


def make_wallet(network):
    spec = NETWORKS[network]
    while True:
        secret = secrets.token_bytes(32)
        integer = int.from_bytes(secret, "big")
        if 0 < integer < ORDER:
            break
    key = ec.derive_private_key(integer, ec.SECP256K1())
    public = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.CompressedPoint)
    hash160 = hashlib.new("ripemd160", sha256(public)).digest()
    return {"address": b58check(spec["address"] + hash160), "wif": b58check(spec["wif"] + secret + b"\x01")}


def parse_amount(value):
    if not isinstance(value, str) or not value or value.count(".") > 1:
        raise ValueError("Enter a positive CATE amount with up to 8 decimal places")
    whole, _, fraction = value.partition(".")
    if not whole.isascii() or not whole.isdecimal() or (fraction and (not fraction.isascii() or not fraction.isdecimal())) or len(fraction) > 8:
        raise ValueError("Enter a positive CATE amount with up to 8 decimal places")
    units = int(whole) * 100_000_000 + int(fraction.ljust(8, "0") or "0")
    if not 0 < units <= 2_100_000_000_000_000:
        raise ValueError("CATE amount is out of range")
    return units
