#!/usr/bin/env python3
"""Create, sign and check the custom.txt of a custom client.

custom.txt is base64(signature || json), the libsodium crypto_sign format that
read_custom_client() in src/common.rs verifies against the public key the build
patches in (CUSTOM_CONFIG_PUBLIC_KEY).

Needs the `cryptography` package: pip install cryptography

  client_config.py keygen KEY_FILE          new signing key; prints the public key
  client_config.py sign KEY_FILE CONFIG     prints custom.txt for CONFIG (json)
  client_config.py verify PUBLIC_KEY        checks custom.txt read from stdin or
                                            $CUSTOM_CLIENT_CONFIG, prints its json;
                                            --quicksupport, --technician, --host
                                            or --desk also checks it is a config
                                            of that variant
"""

import argparse
import base64
import json
import os
import re
import sys
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

SIGNATURE_LEN = 64

# Top-level keys read_custom_client() handles; anything else ends up in
# HARD_SETTINGS, where only string values are kept.
NESTED_KEYS = {"default-settings", "override-settings"}

# What makes a client a QuickSupport client: started on demand, never installed,
# accepts connections but cannot make any.
QUICKSUPPORT_REQUIRED = {"conn-type": "incoming", "disable-installation": "Y"}
# A technician client only makes connections and cannot be reached.
TECHNICIAN_REQUIRED = {"conn-type": "outgoing"}
# A host is installed on a managed machine and only accepts connections.
HOST_REQUIRED = {"conn-type": "incoming"}
# "app-name" also names the exe and the folders the client uses, as in patch.py.
APP_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,31}$")


def fail(msg):
    print(f"error: {msg}", file=sys.stderr)
    sys.exit(1)


def public_key_b64(private_key):
    raw = private_key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    return base64.b64encode(raw).decode()


def load_private_key(key_file):
    try:
        seed = base64.b64decode(Path(key_file).read_text().strip(), validate=True)
    except (OSError, ValueError) as e:
        fail(f"cannot read {key_file}: {e}")
    if len(seed) != 32:
        fail(f"{key_file} does not hold a 32-byte key")
    return Ed25519PrivateKey.from_private_bytes(seed)


def check_config(config):
    if not isinstance(config, dict):
        fail("the config must be a json object")
    for k, v in config.items():
        if k in NESTED_KEYS:
            if not isinstance(v, dict) or not all(isinstance(x, str) for x in v.values()):
                fail(f"{k} must be an object with string values")
        elif not isinstance(v, str):
            fail(f"{k} must be a string, the client ignores other values")
    name = config.get("app-name")
    if name is not None and (not APP_NAME_RE.match(name) or name.lower() == "rustdesk"):
        fail("app-name needs 1-32 letters, digits, - or _, starting with a letter, and not RustDesk")


def cmd_keygen(args):
    path = Path(args.key_file)
    if path.exists():
        fail(f"{path} already exists, refusing to overwrite a signing key")
    key = Ed25519PrivateKey.generate()
    seed = key.private_bytes(
        serialization.Encoding.Raw,
        serialization.PrivateFormat.Raw,
        serialization.NoEncryption(),
    )
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(base64.b64encode(seed).decode() + "\n")
    print(public_key_b64(key))


def cmd_sign(args):
    key = load_private_key(args.key_file)
    try:
        config = json.loads(Path(args.config).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        fail(f"cannot read {args.config}: {e}")
    check_config(config)
    message = json.dumps(config, separators=(",", ":"), ensure_ascii=False).encode()
    signed = key.sign(message) + message
    print(base64.b64encode(signed).decode())
    print(f"signed for public key {public_key_b64(key)}", file=sys.stderr)


def cmd_verify(args):
    blob = os.environ.get("CUSTOM_CLIENT_CONFIG") or sys.stdin.read()
    if not blob.strip():
        fail("no config given")
    try:
        signed = base64.b64decode(blob.strip(), validate=True)
        public_key = Ed25519PublicKey.from_public_bytes(
            base64.b64decode(args.public_key, validate=True)
        )
    except ValueError as e:
        fail(f"invalid base64: {e}")
    signature, message = signed[:SIGNATURE_LEN], signed[SIGNATURE_LEN:]
    try:
        public_key.verify(signature, message)
    except InvalidSignature:
        fail("the config is not signed with this public key, the client would ignore it")
    config = json.loads(message)
    check_config(config)
    if args.quicksupport:
        for k, v in QUICKSUPPORT_REQUIRED.items():
            if config.get(k) != v:
                fail(f'a QuickSupport config needs "{k}": "{v}"')
    if args.technician:
        for k, v in TECHNICIAN_REQUIRED.items():
            if config.get(k) != v:
                fail(f'a technician config needs "{k}": "{v}"')
    if args.host:
        for k, v in HOST_REQUIRED.items():
            if config.get(k) != v:
                fail(f'a host config needs "{k}": "{v}"')
        if config.get("disable-installation") == "Y":
            fail('a host config must allow installing, without "disable-installation": "Y"')
    if args.desk:
        if config.get("conn-type", "") != "":
            fail('a desk config makes and accepts connections, without "conn-type"')
    print(json.dumps(config, indent=2, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(
        description=__doc__.splitlines()[0],
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("keygen")
    p.add_argument("key_file")
    p.set_defaults(func=cmd_keygen)
    p = sub.add_parser("sign")
    p.add_argument("key_file")
    p.add_argument("config")
    p.set_defaults(func=cmd_sign)
    p = sub.add_parser("verify")
    p.add_argument("public_key")
    variant = p.add_mutually_exclusive_group()
    variant.add_argument("--quicksupport", action="store_true")
    variant.add_argument("--technician", action="store_true")
    variant.add_argument("--host", action="store_true")
    variant.add_argument("--desk", action="store_true")
    p.set_defaults(func=cmd_verify)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
