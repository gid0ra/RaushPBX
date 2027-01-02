"""Administration CLI: ``rpbx-admin`` (run inside the rpbx_api container).

Examples:
  rpbx-admin setup-code                              # the code for the setup wizard
  rpbx-admin create-user admin --role admin          # prints a generated password
  rpbx-admin create-user ali --role operator --password-stdin < pw.txt
  rpbx-admin set-password admin
  rpbx-admin disable ali
  rpbx-admin set-role ali --role "Front desk"        # admin, operator or a role of your own
  rpbx-admin list-users
  rpbx-admin create-extension 1001 --name "Test 1001"   # prints a generated SIP password
  rpbx-admin apply-asterisk                             # write config and reload Asterisk now
  rpbx-admin create-trunk prov1 --type registration --host sip.example.net \
      --username 2100 --password-stdin < pw.txt          # trunk to a SIP provider
  rpbx-admin list-trunks
  rpbx-admin backup                  # encrypted backup into the backup directory
  rpbx-admin backup --saved-passphrase   # the same with the pass phrase saved in the panel
  rpbx-admin restore raushpbx-20270101-030000.tar.gz.age
  rpbx-admin firewall-sources        # provider IPv4 addresses, one per line (deploy/firewall)
"""

import argparse
import asyncio
import getpass
import ipaddress
import json
import os
import signal
import sys
from pathlib import Path

import redis.asyncio as aioredis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx import __version__, backup, backup_jobs, networks, roles, setup, trunks, voicemail
from rpbx.asterisk.ami import AmiClient, AmiError
from rpbx.asterisk.apply import Applier, ApplyBusy, ApplyFailed, resolve_ipv4
from rpbx.asterisk.ari import AriClient, AriError
from rpbx.audit import audit
from rpbx.auth.passwords import MIN_PANEL_PASSWORD_LENGTH, generate_password, hash_password
from rpbx.auth.sessions import delete_user_sessions
from rpbx.config import Settings, get_settings
from rpbx.crypto import SecretBox
from rpbx.db import make_engine, make_sessionmaker
from rpbx.errors import AppError
from rpbx.extensions import new_sip_password, validate_display_name, validate_number
from rpbx.models import Extension, PanelRole, Trunk, TrunkType, User

CLI_ACTOR = "cli"


class CliError(Exception):
    pass


def _password(args: argparse.Namespace) -> tuple[str, bool]:
    """Return (password, generated)."""
    if getattr(args, "password_stdin", False):
        pw = sys.stdin.readline().rstrip("\r\n")
        if len(pw) < MIN_PANEL_PASSWORD_LENGTH:
            raise CliError(f"password must be at least {MIN_PANEL_PASSWORD_LENGTH} characters")
        return pw, False
    return generate_password(), True


def _passphrase(args: argparse.Namespace, again: bool = False) -> str:
    if args.passphrase_stdin:
        return sys.stdin.readline().rstrip("\r\n")
    value = getpass.getpass("pass phrase: ")
    if again and getpass.getpass("pass phrase again: ") != value:
        raise CliError("the two pass phrases are not the same")
    return value


async def _backup(args: argparse.Namespace, settings: Settings, sessionmaker) -> str:
    if args.command == "backup":
        if args.saved_passphrase:
            jobs = backup_jobs.BackupJobs(settings, sessionmaker, SecretBox(settings.secret_key))
            try:
                return str(await jobs.make_now(CLI_ACTOR))
            except ValueError as exc:  # saved with another RPBX_SECRET_KEY
                raise CliError(str(exc)) from exc
        return str(await backup.create(settings, _passphrase(args, again=True)))
    source = Path(settings.backup_dir, args.file)  # an absolute path stays as it is
    if not source.is_file():
        raise CliError(f"no such file: {source}")
    if not args.yes:
        print("This replaces ALL settings, users, call records, sounds and voicemail here.")
        if input('Type "restore" to go on: ').strip() != "restore":
            raise CliError("nothing was changed")
    manifest = await backup.restore(settings, source, _passphrase(args), CLI_ACTOR)
    return f"restored the backup of {manifest['created']} (version {manifest['version']})"


def _restart_api() -> str:
    """In the container the API is process 1; Docker starts it again."""
    try:
        if b"rpbx-api" in Path("/proc/1/cmdline").read_bytes():
            os.kill(1, signal.SIGTERM)
            return "the API is starting again"
    except OSError:
        pass
    return "restart rpbx_api now"


async def _health(db: AsyncSession, settings: Settings) -> str:
    """For the updater (deploy/update): is this installation working, and which trunks are up?"""
    ari = AriClient(settings.ari_url, settings.ari_user, settings.ari_password)
    ami = AmiClient(settings.ami_host, settings.ami_port, settings.ami_user, settings.ami_password)
    out = {"version": __version__, "error": None, "missing": [], "registered": []}
    try:
        numbers = await db.scalars(select(Extension.number).where(Extension.enabled.is_(True)))
        for number in sorted(numbers):
            if not await ari.endpoint_configured(number):
                out["missing"].append(number)
        for event in await ami.pjsip_registrations():
            if event.get("Status") == "Registered":
                out["registered"].append(event.get("ObjectName", ""))
    except (AriError, AmiError, OSError, TimeoutError) as exc:
        out["error"] = f"Asterisk does not answer: {exc!r}"[:200]
    return json.dumps(out)


async def _get_user(db: AsyncSession, username: str) -> User:
    user = await db.scalar(select(User).where(User.username == username.lower()))
    if user is None:
        raise CliError(f"user '{username}' not found")
    return user


async def _role(db: AsyncSession, text: str) -> PanelRole:
    role = await roles.find(db, text)
    if role is None:
        known = await db.scalars(select(PanelRole.name).order_by(PanelRole.id))
        raise CliError(f"no role '{text}'; there are: {', '.join(known)}")
    return role


async def _apply_asterisk(settings: Settings, redis: aioredis.Redis, sessionmaker) -> str:
    if not settings.asterisk_config_dir:
        return "asterisk config generator disabled (RPBX_ASTERISK_CONFIG_DIR not set)"
    applier = Applier(
        directory=Path(settings.asterisk_config_dir),
        ari=AriClient(settings.ari_url, settings.ari_user, settings.ari_password),
        redis=redis,
        sessionmaker=sessionmaker,
        secret_box=SecretBox(settings.secret_key),
        settings=settings,
    )
    try:
        result = await applier.apply(actor=CLI_ACTOR)
    except ApplyBusy as exc:
        raise CliError("another apply is running; the API applies the change shortly") from exc
    except ApplyFailed as exc:
        raise CliError(f"asterisk apply failed (rolled back: {exc.rolled_back}): {exc}") from exc
    return f"asterisk: {result.status}, {result.extensions} extensions, {result.trunks} trunks"


FIREWALL_CACHE_PREFIX = "rpbx:firewall:resolved:"
FIREWALL_CACHE_SECONDS = 7 * 24 * 3600


def _is_ipv4(value: object) -> bool:
    try:
        ipaddress.IPv4Address(value)
    except ValueError:
        return False
    return True


async def run(args: argparse.Namespace, settings: Settings) -> str:
    engine = make_engine(settings.database_url)
    redis = aioredis.from_url(settings.redis_url, decode_responses=True)
    sessionmaker = make_sessionmaker(engine)
    try:
        if args.command == "apply-asterisk":
            return await _apply_asterisk(settings, redis, sessionmaker)
        if args.command in ("backup", "restore"):
            return await _backup(args, settings, sessionmaker)
        async with sessionmaker() as db:
            out = await _dispatch(args, db, redis, settings)
        if args.command in ("create-extension", "create-trunk") or (
            args.command == "set-networks" and args.kind == "phone"
        ):
            out += "\n" + await _apply_asterisk(settings, redis, sessionmaker)
        return out
    finally:
        await redis.aclose()
        await engine.dispose()


async def _dispatch(
    args: argparse.Namespace, db: AsyncSession, redis: aioredis.Redis, settings: Settings
) -> str:
    if args.command == "create-extension":
        try:
            number = validate_number(args.number, settings.extension_min, settings.extension_max)
            name = validate_display_name(args.name)
        except AppError as exc:
            raise CliError(exc.message) from exc
        if await db.scalar(select(Extension.id).where(Extension.number == number)):
            raise CliError(f"extension {number} already exists")
        try:
            voicemail.purge_mailbox(settings.voicemail_dir, number)
        except AppError as exc:
            raise CliError(exc.message) from exc
        pw = new_sip_password()
        db.add(
            Extension(
                number=number,
                display_name=name,
                secret_enc=SecretBox(settings.secret_key).encrypt(pw),
                enabled=True,
            )
        )
        audit(db, "extension.create", actor=CLI_ACTOR, target=number)
        await db.commit()
        return f"created extension {number}\nsip password: {pw}"

    if args.command == "create-trunk":
        try:
            name = trunks.validate_name(args.name)
            username = trunks.validate_sip_user(args.username, "username")
            password = None
            if args.password_stdin:
                password = trunks.validate_password(sys.stdin.readline().rstrip("\r\n"))
            trunks.check_credentials(args.type, username, password is not None)
            trunk = Trunk(
                name=name,
                label=trunks.validate_label(args.label or name),
                type=TrunkType(args.type),
                host=trunks.validate_host(args.host),
                port=args.port,
                username=username,
                secret_enc=SecretBox(settings.secret_key).encrypt(password) if password else None,
                codecs=trunks.DEFAULT_CODECS,
            )
        except AppError as exc:
            raise CliError(exc.message) from exc
        if not 1 <= args.port <= 65535:
            raise CliError("port: 1-65535")
        if await db.scalar(select(Trunk.id).where(Trunk.name == name)):
            raise CliError(f"trunk {name} already exists")
        db.add(trunk)
        audit(db, "trunk.create", actor=CLI_ACTOR, target=name, details={"type": args.type})
        await db.commit()
        return f"created {args.type} trunk {name} ({trunk.host}:{trunk.port})"

    if args.command == "firewall-sources":
        # Same addresses as the SIP ACL: enabled trunks, host names resolved to IPv4. The last
        # good answer per host is kept, so a DNS outage keeps the enabled providers allowed,
        # while removed or disabled providers always drop out of the list.
        hosts = sorted(set((await db.scalars(select(Trunk.host).where(Trunk.enabled))).all()))
        addresses: set[str] = set()
        for host in hosts:
            key = FIREWALL_CACHE_PREFIX + host
            try:
                found = await resolve_ipv4(host)
            except (OSError, TimeoutError, ValueError) as exc:
                cached = await redis.get(key)
                found = json.loads(cached) if cached else []
                note = "using the last known address" if found else "left out"
                print(f"warning: cannot resolve {host} ({exc}): {note}", file=sys.stderr)
            else:
                await redis.set(key, json.dumps(found), ex=FIREWALL_CACHE_SECONDS)
            addresses.update(a for a in found if _is_ipv4(a))
        return "\n".join(sorted(addresses, key=lambda a: tuple(int(x) for x in a.split("."))))

    if args.command == "list-networks":
        if args.kind == "phone":
            read = networks.phone_networks
        elif args.confirmed:
            read = networks.confirmed_management_networks
        else:
            read = networks.management_networks
        return "\n".join(networks.as_strings(await read(db, settings)))

    if args.command == "set-networks":
        # On the server itself nobody can be locked out: no confirmation, in force at once.
        try:
            new = networks.as_strings(networks.parse_networks(args.subnets))
        except AppError as exc:
            raise CliError(exc.message) from exc
        await networks.lock(db)
        if args.kind == "phone":
            old = await networks.phone_networks(db, settings)
            await networks.store(db, networks.PHONE_KEY, new)
        else:
            old = await networks.confirmed_management_networks(db, settings)
            await networks.store(db, networks.MANAGEMENT_KEY, new)
            await networks.store(db, networks.PENDING_KEY, None)
        audit(
            db,
            "settings.update",
            actor=CLI_ACTOR,
            target="network",
            details={args.kind: {"from": networks.as_strings(old), "to": new}},
        )
        await db.commit()
        return f"{args.kind} networks: {', '.join(new)}"

    if args.command == "health":
        return await _health(db, settings)

    if args.command == "list-trunks":
        rows = (await db.scalars(select(Trunk).order_by(Trunk.name))).all()
        lines = [f"{'NAME':<20}{'TYPE':<14}{'HOST':<32}{'ENABLED':<8}LABEL"]
        for t in rows:
            host = f"{t.host}:{t.port}"
            lines.append(
                f"{t.name:<20}{t.type.value:<14}{host:<32}{'yes' if t.enabled else 'no':<8}"
                f"{t.label}"
            )
        return "\n".join(lines)

    if args.command == "setup-code":
        if not await setup.needed(db):
            raise CliError("this device is set up already; sign in to the panel")
        code = await setup.device_code(db, SecretBox(settings.secret_key))
        await db.commit()
        return code

    if args.command == "create-user":
        username = args.username.lower()
        if not setup.USERNAME_RE.match(username):
            raise CliError("username: 3-64 chars, a-z 0-9 . _ - , starting with a letter or digit")
        if await db.scalar(select(User.id).where(User.username == username)):
            raise CliError(f"user '{username}' already exists")
        role = await _role(db, args.role)
        pw, generated = _password(args)
        user = User(username=username, password_hash=hash_password(pw), role=role.key)
        db.add(user)
        await db.flush()
        audit(db, "user.create", actor=CLI_ACTOR, target=username, details={"role": role.name})
        await db.commit()
        out = f"created {role.name} '{username}'"
        return out + (f"\npassword: {pw}" if generated else "")

    if args.command == "set-password":
        user = await _get_user(db, args.username)
        pw, generated = _password(args)
        user.password_hash = hash_password(pw)
        user.must_change_password = False  # whoever is on the server knows what they do
        audit(db, "user.set_password", actor=CLI_ACTOR, target=user.username)
        await db.commit()
        await delete_user_sessions(redis, user.id)
        return f"password changed for '{user.username}'" + (
            f"\npassword: {pw}" if generated else ""
        )

    if args.command in ("disable", "enable"):
        user = await _get_user(db, args.username)
        if args.command == "disable":
            await roles.keep_an_admin(db, user)
        user.is_active = args.command == "enable"
        audit(db, f"user.{args.command}", actor=CLI_ACTOR, target=user.username)
        await db.commit()
        if not user.is_active:
            await delete_user_sessions(redis, user.id)
        return f"user '{user.username}' {args.command}d"

    if args.command == "set-role":
        user = await _get_user(db, args.username)
        role = await _role(db, args.role)
        before = user.role_row.name
        if role.key != user.role:
            await roles.keep_an_admin(db, user)
        user.role = role.key
        audit(
            db,
            "user.set_role",
            actor=CLI_ACTOR,
            target=user.username,
            details={"from": before, "role": role.name},
        )
        await db.commit()
        await delete_user_sessions(redis, user.id)
        return f"user '{user.username}' is now {role.name}"

    if args.command == "list-users":
        users = (await db.scalars(select(User).order_by(User.username))).all()
        lines = [f"{'USERNAME':<24}{'ROLE':<20}{'ACTIVE':<8}LAST LOGIN"]
        for u in users:
            last = u.last_login_at.isoformat(timespec="seconds") if u.last_login_at else "-"
            lines.append(
                f"{u.username:<24}{u.role_row.name:<20}{'yes' if u.is_active else 'no':<8}{last}"
            )
        return "\n".join(lines)

    raise CliError(f"unknown command {args.command}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="rpbx-admin", description="RaushPBX administration")
    sub = parser.add_subparsers(dest="command", required=True)

    role_help = "admin, operator or the name of a role made in the panel"

    sub.add_parser("setup-code", help="show the one-time code for the panel's setup wizard")

    p = sub.add_parser("create-user", help="create a panel user (password generated by default)")
    p.add_argument("username")
    p.add_argument("--role", required=True, help=role_help)
    p.add_argument("--password-stdin", action="store_true", help="read password from stdin")

    p = sub.add_parser("set-password", help="set a new password and log the user out")
    p.add_argument("username")
    p.add_argument("--password-stdin", action="store_true")

    for name in ("disable", "enable"):
        sub.add_parser(name, help=f"{name} a user").add_argument("username")

    p = sub.add_parser("set-role", help="change role and log the user out")
    p.add_argument("username")
    p.add_argument("--role", required=True, help=role_help)

    sub.add_parser("list-users", help="list panel users")

    p = sub.add_parser("create-extension", help="create an extension with a generated password")
    p.add_argument("number")
    p.add_argument("--name", required=True, help="display name (caller ID)")

    p = sub.add_parser("create-trunk", help="create a trunk to a SIP provider")
    p.add_argument("name", help="short id: a-z 0-9 _ -, starting with a letter")
    p.add_argument("--type", choices=[t.value for t in TrunkType], required=True)
    p.add_argument("--host", required=True, help="provider DNS name or IPv4 address")
    p.add_argument("--port", type=int, default=5060)
    p.add_argument("--label", help="display name (default: the id)")
    p.add_argument("--username", help="account at the provider (registration trunks)")
    p.add_argument("--password-stdin", action="store_true", help="read the password from stdin")

    sub.add_parser("list-trunks", help="list trunks")
    sub.add_parser(
        "firewall-sources", help="print the providers' IPv4 addresses for the host firewall"
    )

    p = sub.add_parser("list-networks", help="print the phone or management networks in force")
    p.add_argument("kind", choices=("phone", "management"))
    p.add_argument(
        "--confirmed", action="store_true", help="without a management list that is only tried"
    )
    p = sub.add_parser(
        "set-networks", help="set the phone or management networks (also when locked out)"
    )
    p.add_argument("kind", choices=("phone", "management"))
    p.add_argument("subnets", nargs="+", metavar="SUBNET", help="e.g. 192.168.1.0/24")

    p = sub.add_parser("backup", help="write an encrypted backup into the backup directory")
    how = p.add_mutually_exclusive_group()
    how.add_argument("--passphrase-stdin", action="store_true")
    how.add_argument(
        "--saved-passphrase",
        action="store_true",
        help="use the pass phrase saved in the panel for the schedule; it is never shown",
    )
    p = sub.add_parser("restore", help="replace everything with the content of a backup")
    p.add_argument("file", help="name in the backup directory, or a path in the container")
    p.add_argument("--passphrase-stdin", action="store_true")
    p.add_argument("--yes", action="store_true", help="do not ask")

    sub.add_parser("health", help="version, extensions and trunks as Asterisk knows them (JSON)")
    sub.add_parser("apply-asterisk", help="write the Asterisk config and reload Asterisk now")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        print(asyncio.run(run(args, get_settings())), flush=True)
        if args.command == "restore":
            print(_restart_api(), flush=True)
    except (CliError, AppError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
