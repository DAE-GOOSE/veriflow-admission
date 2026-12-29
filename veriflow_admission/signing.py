"""Offline signatures for complete vf/0.1 evidence bundles."""
import argparse
import os
import sys
from getpass import getpass
from pathlib import Path

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization as ser
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from . import canonical, digest, parse, verify_chain
from .core import require, shape

FORMAT = "vf/signed-bundle/1"


def replay(bundle, head):
    shape(bundle, ["policy", "initial", "history", "head"])
    require(type(bundle["history"]) is list and bundle["head"] == head, "wrong history or head")
    return verify_chain(bundle["policy"], bundle["initial"], bundle["history"], head)


def message(bundle):
    return canonical([FORMAT, bundle]).encode("utf-8")


def sign(bundle, key, head):
    require(isinstance(key, Ed25519PrivateKey), "expected Ed25519 private key")
    bundle = parse(canonical(bundle))
    replay(bundle, head)
    return canonical(dict(format=FORMAT, bundle=bundle, signature=key.sign(message(bundle)).hex()))


def verify_signed(raw, public, expected_head=None):
    require(isinstance(public, Ed25519PublicKey), "expected Ed25519 public key")
    envelope = parse(raw)
    shape(envelope, ["format", "bundle", "signature"])
    require(envelope["format"] == FORMAT and canonical(envelope) == raw, "noncanonical envelope")
    signature = envelope["signature"]
    require(type(signature) is str and len(signature) == 128, "invalid signature")
    sig = bytes.fromhex(signature)
    require(signature == sig.hex(), "noncanonical signature")
    bundle = envelope["bundle"]
    try:
        public.verify(sig, message(bundle))
    except InvalidSignature as exc:
        raise ValueError("signature mismatch") from exc
    require(type(bundle) is dict, "bad bundle")
    state = replay(bundle, bundle.get("head") if expected_head is None else expected_head)
    return dict(verified=state["version"], head=state["head"], policy=digest(bundle["policy"]))


def create(path, data):
    # No replacement, including when the output already exists as a symlink.
    with open(path, "xb", opener=lambda p, flags: os.open(p, flags, 0o600)) as f:
        f.write(data)


def main():
    parser = argparse.ArgumentParser(prog="veriflow-sign")
    sub = parser.add_subparsers(dest="cmd", required=True)
    gen = sub.add_parser("keygen")
    gen.add_argument("private", type=Path)
    gen.add_argument("public", type=Path)
    seal = sub.add_parser("sign")
    seal.add_argument("bundle", type=Path)
    seal.add_argument("private", type=Path)
    seal.add_argument("output", type=Path)
    seal.add_argument("--head", required=True)
    verify = sub.add_parser("verify")
    verify.add_argument("file", type=Path)
    verify.add_argument("public", type=Path)
    verify.add_argument("--head")
    args = parser.parse_args()
    try:
        if args.cmd == "keygen":
            require(args.public.resolve() != args.private.resolve() and not args.public.exists(),
                    "choose new, distinct key paths")
            password = getpass("New private key passphrase: ").encode()
            require(password and password == getpass("Repeat passphrase: ").encode(),
                    "empty or mismatched passphrases")
            key = Ed25519PrivateKey.generate()
            create(args.private, key.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8,
                                                  ser.BestAvailableEncryption(password)))
            create(args.public, key.public_key().public_bytes(ser.Encoding.PEM,
                                                             ser.PublicFormat.SubjectPublicKeyInfo))
            print("Created Ed25519 key pair")
        elif args.cmd == "sign":
            bundle = parse(args.bundle.read_text(encoding="utf-8-sig"))
            key = ser.load_pem_private_key(args.private.read_bytes(), getpass("Passphrase: ").encode())
            create(args.output, sign(bundle, key, args.head).encode())
            print("SIGNED", args.head)
        else:
            public = ser.load_pem_public_key(args.public.read_bytes())
            print(canonical(verify_signed(args.file.read_bytes().decode("utf-8"), public, args.head)))
    except (ValueError, TypeError, OSError, UnsupportedAlgorithm, EOFError) as exc:
        print("FAILED", exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
