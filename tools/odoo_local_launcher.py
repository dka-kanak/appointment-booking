#!/usr/bin/env python3
"""Local-development Odoo launcher (no Keychain, no external secret service).

Reads the appointment-payment master encryption keys from designated options
in the protected (0600) Odoo config file, validates them with Fernet, injects
them into the child environment using the exact variable names understood by
``knk_appointment_booking_payment.services.encryption``, then execs Odoo with
the isolated configuration. The key is never printed, logged, or placed in
command-line arguments. Local-development simplification only; production
secret provisioning is a separate, future decision (see payment DEPLOYMENT.md).
"""

import argparse
import configparser
import os
import re
import stat
import sys

from cryptography.fernet import Fernet

REPO = "/Users/kanak/workspace/appointment-booking"
DEFAULT_CONFIG = "/Users/kanak/abook20-e2/conf/odoo-e2-appointment.conf"
PYTHON = REPO + "/.venv-odoo20/bin/python"
ODOO_BIN = "/Users/kanak/workspace/odoo/community/20.0/odoo-bin"

# Designated config-file options (in [options]). Odoo stores unknown options
# as-is with a name-only warning (odoo/tools/config.py _load_file_options),
# so these do not affect Odoo startup; only this launcher reads their values.
OPT_SECRET_V1 = "knk_abook_payment_credential_secret"
OPT_SECRET_PREFIX = "knk_abook_payment_credential_secret_v"
OPT_WRITE_VERSION = "knk_abook_payment_credential_write_version"

# Environment contract of knk_appointment_booking_payment.services.encryption.
ENV_SECRET_V1 = "KNK_ABOOK_PAYMENT_CREDENTIAL_SECRET"
ENV_SECRET_PREFIX = "KNK_ABOOK_PAYMENT_CREDENTIAL_SECRET_V"
ENV_WRITE_VERSION = "KNK_ABOOK_PAYMENT_CREDENTIAL_WRITE_VERSION"


class LauncherError(ValueError):
    """Sanitized failure; messages are fixed strings and never contain values."""

    def __init__(self, message="local Odoo launcher configuration failed"):
        super().__init__(message)


def _fail(message):
    raise LauncherError(message)


def load_keyring(config_path):
    """Read designated key options from the protected config file.

    Returns (keyring {version: key_str}, file_write_version_or_None).
    Fails closed if the file is missing, not owned by the current user, has
    any mode other than exactly 0600, is unparsable, designates a key option
    that is empty/malformed/aliased, has no keys, or any key is invalid.
    """
    try:
        st = os.stat(config_path)
    except OSError:
        _fail("Odoo config file not found")
    if st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) != 0o600:
        _fail("Odoo config file permissions must be exactly owner-only 0600")

    parser = configparser.ConfigParser(interpolation=None)
    try:
        with open(config_path, encoding="utf-8") as fh:
            parser.read_file(fh)
    except (OSError, configparser.Error):
        _fail("Odoo config file could not be read")
    if not parser.has_section("options"):
        _fail("Odoo config file has no [options] section")
    options = parser["options"]

    # Fail closed on ANY explicitly designated option that is empty,
    # malformed, or an alias of another version: a typo must never result
    # in Odoo starting with an silently incomplete keyring. Unrelated
    # options (not matching the designated names/prefix) are untouched.
    keyring = {}
    if OPT_SECRET_V1 in options:
        raw_v1 = (options.get(OPT_SECRET_V1) or "").strip()
        if not raw_v1:
            _fail("a designated payment encryption key option is empty")
        keyring[1] = raw_v1
    for name, value in options.items():  # ConfigParser lower-cases option names
        if not name.startswith(OPT_SECRET_PREFIX):
            continue
        suffix = name[len(OPT_SECRET_PREFIX):]
        value = (value or "").strip()
        if not suffix.isdigit() or int(suffix) < 1 or suffix != str(int(suffix)):
            _fail("a designated payment encryption key option is malformed")
        if not value:
            _fail("a designated payment encryption key option is empty")
        version = int(suffix)
        if version in keyring:
            _fail("duplicate payment encryption key version in config file")
        keyring[version] = value

    write_version = None
    if OPT_WRITE_VERSION in options:
        raw_write = (options.get(OPT_WRITE_VERSION) or "").strip()
        if not raw_write:
            _fail("configured write version is empty")
        if not raw_write.isdigit() or int(raw_write) < 1:
            _fail("configured write version is invalid")
        write_version = int(raw_write)

    if not keyring:
        _fail("no payment encryption key configured in the Odoo config file")
    for key in keyring.values():
        try:
            Fernet(key.encode("ascii"))
        except Exception:
            _fail("a payment encryption key in the config file has invalid format")
    return keyring, write_version


def build_child_env(base_env, keyring, write_version):
    """Copy base_env, strip inherited payment vars, set validated keyring."""
    env = dict(base_env)
    for name in list(env):
        if name in (ENV_SECRET_V1, ENV_WRITE_VERSION) or name.startswith(ENV_SECRET_PREFIX):
            del env[name]
    expected = set()
    for version, key in keyring.items():
        name = ENV_SECRET_V1 if version == 1 else f"{ENV_SECRET_PREFIX}{version}"
        env[name] = key
        expected.add(name)
    env[ENV_WRITE_VERSION] = str(write_version)
    expected.add(ENV_WRITE_VERSION)
    present = {n for n in env
               if n in (ENV_SECRET_V1, ENV_WRITE_VERSION) or n.startswith(ENV_SECRET_PREFIX)}
    if present != expected:
        _fail("child environment construction failed validation")
    return env


_MODULE_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")


def validate_module_name(name):
    """Accept exactly one plain Odoo technical module name (no fragments)."""
    if not isinstance(name, str) or not _MODULE_NAME_RE.fullmatch(name):
        raise LauncherError("invalid module name")
    return name


def odoo_argv(config_path, test_enable=False, test_tags=None, upgrade_module=None):
    argv = [PYTHON, ODOO_BIN,
            "-c", config_path,
            "-d", "abook20_e2_base",
            "--db-filter=^abook20_e2_base$"]
    if upgrade_module:
        validate_module_name(upgrade_module)
        argv += ["-u", upgrade_module]
    elif test_enable:
        # Test-only mode: no -i/-u, so already-installed modules are loaded
        # as-is and at_install tests run via Odoo's test-tags path.
        argv.append("--test-enable")
        if test_tags:
            argv.append(f"--test-tags={test_tags}")
    else:
        argv.append("-i")
        argv.append("knk_appointment_booking_payment")
    argv.append("--stop-after-init")
    return argv


class _Parser(argparse.ArgumentParser):
    def error(self, message):  # fixed text; never echoes arguments
        print("launcher: invalid arguments", file=sys.stderr)
        raise SystemExit(2)


class _SingleWriteVersion(argparse.Action):
    def __call__(self, parser, ns, values, option_string=None):
        if getattr(ns, "_write_seen", False):
            parser.error("duplicate --write-version")
        ns._write_seen = True
        setattr(ns, self.dest, values)


def _positive_int(text):
    if not text.isdigit() or int(text) < 1:
        raise argparse.ArgumentTypeError("positive integer required")
    return int(text)


def main(argv=None, environ=None, exec_fn=None):
    parser = _Parser(allow_abbrev=False)
    parser.add_argument("--config", default=DEFAULT_CONFIG)
    parser.add_argument("--write-version", type=_positive_int, default=None,
                        action=_SingleWriteVersion,
                        help="override config write version (default: config value, else 1)")
    parser.add_argument("--test-enable", action="store_true",
                        help="test-only mode: run tests without -i/-u (no install)")
    parser.add_argument("--test-tags", default=None,
                        help="Odoo test-tags spec for test-only mode")
    parser.add_argument("--upgrade-module", default=None,
                        help="upgrade exactly this one module via -u (mutually "
                             "exclusive with --test-enable; never combines with -i)")
    args = parser.parse_args(argv)
    if args.upgrade_module and args.test_enable:
        _fail("upgrade mode cannot be combined with test mode")
    if args.upgrade_module:
        validate_module_name(args.upgrade_module)

    keyring, file_write = load_keyring(args.config)
    write_version = args.write_version if args.write_version is not None else (file_write or 1)
    if write_version not in keyring:
        _fail("selected write version has no key in the configured keyring")

    env = build_child_env(os.environ if environ is None else environ, keyring, write_version)
    if not (os.path.isfile(PYTHON) and os.access(PYTHON, os.X_OK)
            and os.path.isfile(ODOO_BIN)):
        _fail("Odoo executable unavailable")
    argv_odoo = odoo_argv(args.config, test_enable=args.test_enable,
                          test_tags=args.test_tags,
                          upgrade_module=args.upgrade_module)
    try:
        os.chdir(REPO)
        (exec_fn or os.execvpe)(PYTHON, argv_odoo, env)
    except OSError:
        _fail("failed to launch Odoo")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main() or 0)
    except LauncherError as exc:
        print(f"launcher: {exc}", file=sys.stderr)
        sys.exit(2)
    except SystemExit:
        raise
    except Exception:
        print("launcher: unexpected failure", file=sys.stderr)
        sys.exit(2)
