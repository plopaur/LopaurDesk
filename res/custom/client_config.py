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

ROOT = Path(__file__).resolve().parents[2]
SIGNATURE_LEN = 64

NESTED_KEYS = {"default-settings", "override-settings"}
# Top-level keys the client reads: "app-name", the HARD_SETTINGS in hbb_common
# and the two support texts patch.py adds.
TOP_LEVEL_KEYS = {
    "app-name",
    "conn-type",
    "disable-ab",
    "disable-account",
    "disable-installation",
    "disable-settings",
    "disable-tcp-listen",
    "password",
    "salt",
    "support-hint",
    "support-phone",
}
# Where the keys of NESTED_KEYS are defined. hbb_common is a submodule, so its
# file can be missing in a local checkout.
OPTION_SOURCES = [
    "libs/base/src/config/keys.rs",
    "libs/hbb_common/src/config.rs",
    "flutter/lib/consts.dart",
]
OPTION_RE = re.compile(
    r"""const\s+(?:OPTION_\w+\s*:\s*&str|(?:String\s+)?kOption\w+)\s*=\s*["']([^"']+)["']"""
)

# What makes a client a QuickSupport client: started on demand, never installed,
# accepts connections but cannot make any.
QUICKSUPPORT_REQUIRED = {"conn-type": "incoming", "disable-installation": "Y"}
# What the technician must not be able to do on a customer's machine.
QUICKSUPPORT_LOCKED = [
    "enable-block-input",
    "enable-camera",
    "enable-privacy-mode",
    "enable-terminal",
    "enable-tunnel",
]
# A technician client only makes connections and cannot be reached.
TECHNICIAN_REQUIRED = {"conn-type": "outgoing"}
# A host is installed on a managed machine and only accepts connections.
HOST_REQUIRED = {"conn-type": "incoming"}
# "app-name" also names the exe and the folders the client uses, as in patch.py.
APP_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,31}$")
# Own server of the config, as in patch.py. A wrong value cuts off the client.
SERVER_KEYS = {
    "custom-rendezvous-server": re.compile(r"^[A-Za-z0-9.\-]+(:[0-9]{1,5})?$"),
    "key": re.compile(r"^[A-Za-z0-9+/]{43}=$"),
}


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


def known_options():
    """Option keys the client knows, and the source files that are missing."""
    keys, missing = set(), []
    for rel_path in OPTION_SOURCES:
        path = ROOT / rel_path
        if not path.is_file():
            missing.append(rel_path)
            continue
        found = OPTION_RE.findall(path.read_text(encoding="utf-8"))
        if not found:
            fail(f"no option keys found in {rel_path}, OPTION_RE needs an update")
        keys.update(k.replace("_", "-") for k in found)
    return keys, missing


def check_keys(config):
    options, missing = known_options()
    for k in config:
        if k in TOP_LEVEL_KEYS or k in NESTED_KEYS:
            continue
        if k.replace("_", "-") in options:
            fail(f"{k} has no effect at the top level, move it to override-settings or default-settings")
        fail(f"unknown key {k}, the client would ignore it")
    for section in sorted(NESTED_KEYS & config.keys()):
        for k in config[section]:
            if k.replace("_", "-") in options:
                continue
            if k in TOP_LEVEL_KEYS:
                fail(f"{k} has no effect in {section}, move it to the top level")
            if not missing:
                fail(f"unknown key {k} in {section}, the client would ignore it")
            print(
                f"warning: cannot check {k} in {section} without {', '.join(missing)}"
                " (git submodule update --init), the build checks it",
                file=sys.stderr,
            )


def check_server(config):
    for k in SERVER_KEYS:
        if k in config.get("default-settings", {}):
            fail(f"{k} belongs in override-settings, so the client cannot lose its server")
    override = config.get("override-settings", {})
    if not SERVER_KEYS.keys() & override.keys():
        return
    for k, pattern in SERVER_KEYS.items():
        if k not in override:
            fail(f"custom-rendezvous-server and key belong together, {k} is missing")
        if not pattern.fullmatch(override[k]):
            fail(f"{k} has an invalid format")


def check_config(config):
    if not isinstance(config, dict):
        fail("the config must be a json object")
    for k, v in config.items():
        if k in NESTED_KEYS:
            if not isinstance(v, dict) or not all(isinstance(x, str) for x in v.values()):
                fail(f"{k} must be an object with string values")
        elif not isinstance(v, str):
            fail(f"{k} must be a string, the client ignores other values")
    check_keys(config)
    check_server(config)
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
        override = config.get("override-settings", {})
        for k in QUICKSUPPORT_LOCKED:
            if override.get(k) != "N":
                fail(f'a QuickSupport config needs "{k}": "N" in override-settings')
        # Full access makes the client ignore every enable-* option.
        for section in NESTED_KEYS:
            for k in ("access-mode", "access_mode"):
                if config.get(section, {}).get(k) == "full":
                    fail('a QuickSupport config must not set "access-mode": "full", it lifts all locks')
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
