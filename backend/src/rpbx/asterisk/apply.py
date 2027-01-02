"""Apply the database to Asterisk: render, write, reload through ARI, verify, roll back on error.

Only one apply runs at a time (Redis lock). Changes to extensions and trunks call
``Applier.request()``,
which coalesces bursts (e.g. a CSV import) into one apply after a short debounce.
"""

import asyncio
import contextlib
import ipaddress
import logging
import secrets
import socket
from collections.abc import Awaitable, Callable, Collection
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal, Protocol

from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from rpbx import music as hold_music
from rpbx import own_voices, prompt_files, ready_music, voices
from rpbx.asterisk import files
from rpbx.asterisk.render import (
    NOTIFY_ENDPOINT,
    SENTENCES,
    SURVEY_SENTENCES,
    RenderedCallers,
    RenderedDest,
    RenderedExtension,
    RenderedGroup,
    RenderedInbound,
    RenderedMenu,
    RenderedMusic,
    RenderedPlace,
    RenderedQueue,
    RenderedRecording,
    RenderedRoute,
    RenderedSchedule,
    RenderedTrunk,
    RoutePattern,
    RouteTrunk,
    call_recording,
    render,
)
from rpbx.audit import audit
from rpbx.call_settings import (
    call_messages,
    call_waiting_default,
    inbound_default,
    max_outbound_calls,
    pbx_timezone,
    record_all_calls,
    survey_enabled,
)
from rpbx.config import Settings
from rpbx.crypto import SecretBox
from rpbx.models import (
    CallQueue,
    Extension,
    InboundRoute,
    Menu,
    Music,
    OutboundRoute,
    Phone,
    RingGroup,
    Schedule,
    Sound,
    Trunk,
    User,
)
from rpbx.network import public_address
from rpbx.networks import phone_networks
from rpbx.schedules import asterisk_times
from rpbx.sounds import current_recording

log = logging.getLogger(__name__)

LOCK_KEY = "rpbx:lock:asterisk_apply"
# Verification gives up after this long, so reload + verify + rollback stay well inside the lock.
VERIFY_DEADLINE_SECONDS = 60
# Longer than the worst case: 14 reloads (7 modules, again on rollback; 10 s ARI timeout each)
# + the verify deadline + margin.
LOCK_TTL_MS = 300_000
# A failed background apply is retried (the database is the truth: e.g. a deleted extension must
# disappear from Asterisk), with growing delays up to this many seconds.
RETRY_MAX_SECONDS = 300
RELOAD_MODULES = (
    "app_playback.so",  # say_rpbx.conf, before a call can have a new language code
    "app_voicemail.so",
    "res_musiconhold.so",  # before the endpoints and queues that name a class
    "res_pjsip.so",
    "res_pjsip_outbound_registration.so",
    "app_queue.so",
    "pbx_config.so",
)
RESOLVE_TIMEOUT_SECONDS = 3
VERIFY_ATTEMPTS = 10
UNVERIFIED_MARKER = ".unverified"
VERIFY_DELAY = 0.3

# Delete the lock only if we still own it.
# Set by another process that has changed something Asterisk's configuration depends on.
WANTED_KEY = "rpbx:asterisk:apply-wanted"
WANTED_LOOK_SECONDS = 5.0
_RELEASE = "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) end"


class Ari(Protocol):
    async def reload_module(self, module: str) -> None: ...
    async def pjsip_endpoints(self) -> set[str]: ...
    async def endpoint_configured(self, endpoint: str) -> bool: ...


class ApplyBusy(Exception):
    pass


class VerifyIncomplete(Exception):
    pass


class ApplyFailed(Exception):
    def __init__(self, message: str, rolled_back: bool) -> None:
        super().__init__(message)
        self.rolled_back = rolled_back


@dataclass
class ApplyResult:
    status: Literal["applied", "unchanged"]
    extensions: int
    trunks: int = 0


Resolver = Callable[[str], Awaitable[list[str]]]


async def resolve_ipv4(host: str) -> list[str]:
    """IPv4 addresses of a trunk host (an IPv4 literal is returned as is)."""
    try:
        return [str(ipaddress.IPv4Address(host))]
    except ValueError:
        pass
    loop = asyncio.get_running_loop()
    infos = await asyncio.wait_for(
        loop.getaddrinfo(host, None, family=socket.AF_INET, type=socket.SOCK_DGRAM),
        RESOLVE_TIMEOUT_SECONDS,
    )
    return sorted({info[4][0] for info in infos})


async def _reload_and_verify(ari: Ari, expected: set[str], sleep=asyncio.sleep) -> None:
    expected = expected | {NOTIFY_ENDPOINT}  # in every configuration
    for module in RELOAD_MODULES:
        await ari.reload_module(module)
    # Every expected endpoint must be configured; every other one Asterisk knows (it keeps removed
    # endpoints in its list until a restart) must be gone from the configuration.
    to_check = {n: True for n in expected}
    to_check.update({n: False for n in await ari.pjsip_endpoints() - expected})
    wrong: dict[str, bool] = {}  # last check said: not as expected
    try:
        async with asyncio.timeout(VERIFY_DEADLINE_SECONDS):
            for _ in range(VERIFY_ATTEMPTS):
                for number, should_exist in list(to_check.items()):
                    if await ari.endpoint_configured(number) == should_exist:
                        del to_check[number]
                        wrong.pop(number, None)
                    else:
                        wrong[number] = should_exist
                if not to_check:
                    return
                await sleep(VERIFY_DELAY)
    except TimeoutError:
        if not wrong:
            # Nothing found wrong, only not finished: keep the new config (never bring back
            # removed extensions or old passwords for that) and let the caller retry.
            raise VerifyIncomplete(
                f"verification unfinished for {len(to_check)} endpoints"
            ) from None
    missing = sorted(n for n, want in wrong.items() if want)
    extra = sorted(n for n, want in wrong.items() if not want)
    raise RuntimeError(
        f"PJSIP endpoints differ after reload: missing {missing[:10]}, unexpected {extra[:10]}"
    )


async def write_and_reload(
    directory: Path,
    contents: dict[str, str],
    expected: set[str],
    ari: Ari,
    *,
    force: bool = False,
    sleep=asyncio.sleep,
) -> bool:
    """Write files and reload. Returns False when nothing changed (and not forced).
    On any reload/verify error the previous files are restored and reloaded, then ApplyFailed.
    """
    # The marker survives crashes, API restarts and CLI runs: while it exists, the files on disk
    # are not known to be loaded, so the next apply reloads and verifies even if nothing changed.
    # It is created before any file is replaced and removed only after a successful verification.
    marker = directory / UNVERIFIED_MARKER
    pending = marker.exists()
    marker.touch()
    snapshot = files.write_all(directory, contents)
    if snapshot is None and not force and not pending:
        marker.unlink(missing_ok=True)
        return False
    try:
        await _reload_and_verify(ari, expected, sleep)
    except VerifyIncomplete as exc:
        raise ApplyFailed(str(exc), rolled_back=False) from exc
    except Exception as exc:
        if not snapshot:
            raise ApplyFailed(str(exc), rolled_back=False) from exc
        log.error("asterisk apply failed, rolling back: %s", exc)
        files.restore(directory, snapshot)
        try:
            for module in RELOAD_MODULES:
                await ari.reload_module(module)
        except Exception as exc2:
            raise ApplyFailed(f"{exc}; rollback reload failed: {exc2}", rolled_back=True) from exc
        raise ApplyFailed(str(exc), rolled_back=True) from exc
    marker.unlink(missing_ok=True)
    return True


def _fixed_port(phones: Collection[Phone]) -> set[str]:
    """Extensions of Cisco 79xx phones (see endpoint-fixed-port in pjsip.conf). One that such a
    phone had before stays until the phone has fetched its new file (rpbx.phone_refresh): it goes
    on working with it. Unless another phone has the extension now."""
    cisco = [p for p in phones if p.vendor == "cisco-79xx"]
    now = {n for p in phones for n in p.numbers}
    before = {n for p in cisco for n in p.prov_fetched_extensions or []}
    return {n for p in cisco for n in p.numbers} | (before - now)


async def _callers(db: AsyncSession, rows: Collection[Extension]) -> dict[str, RenderedCallers]:
    """Who may call which extension, for those that not everybody may call. ``rows``: the enabled
    extensions. A place that is not available becomes the announcement of the voice."""
    limited = [e for e in rows if e.callers]
    if not limited:
        return {}
    members = {g.number: g.members for g in await db.scalars(select(RingGroup))}
    with_audio = set(await db.scalars(select(Sound.id).where(Sound.duration_ms.is_not(None))))
    enabled = {e.number for e in rows}

    def place(ext: Extension, value: dict) -> RenderedPlace:
        kind, target = value["type"], value.get("target") or ""
        if (
            (kind == "extension" and target not in enabled)
            or (kind == "voicemail" and not (ext.voicemail and ext.voicemail_pin_enc))
            or (kind == "announcement" and target and int(target) not in with_audio)
        ):
            log.warning(
                "extension %s: %s %s for other callers is not available, they hear an announcement",
                ext.number,
                kind,
                target,
            )
            return RenderedPlace("announcement")
        return RenderedPlace(kind, target)

    out = {}
    for e in limited:
        rule = e.callers
        allowed = {*rule["extensions"], *(n for g in rule["groups"] for n in members.get(g, ()))}
        other = place(e, rule["other"])
        outside = rule["outside"]
        out[e.number] = RenderedCallers(
            tuple(sorted(allowed, key=int)),
            other,
            None
            if outside == {"type": "allow"}
            else place(e, outside)
            if outside is not None
            else other,
        )
    return out


def _names(language: str) -> frozenset[str]:
    """The prompts of a language that have words to say."""
    return frozenset(p.name for p in prompt_files.listed(language))


def _resolver(
    enabled_numbers: set[str],
    menu_numbers: set[str],
    group_numbers: frozenset[str] = frozenset(),
    queue_numbers: frozenset[str] = frozenset(),
    voicemail_numbers: frozenset[str] = frozenset(),
) -> Callable[[dict], RenderedDest | None]:
    """Stored destination -> RenderedDest; None when its extension is not enabled, its menu,
    ring group or queue does not exist, or its mailbox is off (or the value is broken)."""

    def resolve(value: dict) -> RenderedDest | None:
        kind, target = value.get("type"), str(value.get("target") or "")
        if (
            (kind == "extension" and target not in enabled_numbers)
            or (kind == "menu" and target not in menu_numbers)
            or (kind == "group" and target not in group_numbers)
            or (kind == "queue" and target not in queue_numbers)
            or (kind == "voicemail" and target not in voicemail_numbers)
        ):
            return None
        try:
            return RenderedDest(kind, "" if kind in ("hangup", "repeat") else target)
        except ValueError:
            return None

    return resolve


async def _menus(
    db: AsyncSession, resolve: Callable[[dict], RenderedDest | None]
) -> list[RenderedMenu]:
    """Voice menus for rendering. A key leading to a disabled or deleted extension (or a menu
    that no longer exists) hangs up; a sound without audio is left out."""
    rows = list(await db.scalars(select(Menu)))
    with_audio = set(await db.scalars(select(Sound.id).where(Sound.duration_ms.is_not(None))))

    def dest(menu: str, value: dict) -> RenderedDest:
        found = resolve(value)
        if found is None:
            log.warning(
                "menu %s: %s %s is not available, the call is ended",
                menu,
                value.get("type"),
                value.get("target", ""),
            )
            return RenderedDest("hangup")
        return found

    return [
        RenderedMenu(
            number=m.number,
            greeting=m.greeting_sound_id if m.greeting_sound_id in with_audio else None,
            invalid=m.invalid_sound_id if m.invalid_sound_id in with_audio else None,
            timeout=m.timeout,
            tries=m.tries,
            direct_dial=m.direct_dial,
            options=tuple((o["key"], dest(m.number, o)) for o in m.options),
            fallback=dest(m.number, m.fallback),
        )
        for m in rows
    ]


async def _groups(
    db: AsyncSession, enabled_numbers: set[str], resolve: Callable[[dict], RenderedDest | None]
) -> list[RenderedGroup]:
    """Ring groups for rendering: disabled extensions do not ring; a fallback that is not
    available hangs up."""
    out = []
    for g in await db.scalars(select(RingGroup)):
        fallback = resolve(g.fallback)
        if fallback is None:
            log.warning("ring group %s: fallback not available, unanswered calls are ended",
                        g.number)  # fmt: skip
            fallback = RenderedDest("hangup")
        members = tuple(m for m in g.members if m in enabled_numbers)
        if not members:
            log.warning("ring group %s has no enabled member: calls go to the fallback", g.number)
        out.append(RenderedGroup(g.number, members, g.strategy, g.ring_time, fallback))
    return out


async def _music(
    db: AsyncSession, sounds_dir: str | None, tunes: Collection[ready_music.Tune] = ()
) -> list[RenderedMusic]:
    """Music classes for rendering. Tracks without their file are left out, and so is music
    without any: who has chosen it plays the music of the image."""
    if not sounds_dir:
        return []
    await asyncio.to_thread(ready_music.publish, tunes, Path(sounds_dir))
    ready = {t.id: t for t in tunes}
    out = []
    for m in await db.scalars(select(Music)):
        if m.ready:
            if tune := ready.get(m.ready):
                out.append(RenderedMusic(m.id, (tune.file,), folder=ready_music.FOLDER))
            continue
        found = tuple(
            f
            for f in hold_music.play_order(m)
            if hold_music.file_path(Path(sounds_dir), f).exists()
        )
        if len(found) < len(m.tracks):
            log.warning("music %s: %d files are missing", m.id, len(m.tracks) - len(found))
        if found:
            out.append(RenderedMusic(m.id, found, any_start=m.shuffle))
    return out


async def _queues(
    db: AsyncSession,
    enabled_numbers: set[str],
    resolve: Callable[[dict], RenderedDest | None],
    music_ids: Collection[int] = (),
    surveys: bool = False,
) -> list[RenderedQueue]:
    """Call queues for rendering: disabled extensions are left out; a fallback that is not
    available hangs up. ``surveys``: the main switch."""
    out = []
    for q in await db.scalars(select(CallQueue)):
        fallback = resolve(q.fallback)
        if fallback is None:
            log.warning("queue %s: fallback not available, calls are ended instead", q.number)
            fallback = RenderedDest("hangup")
        members = tuple(m for m in q.members if m in enabled_numbers)
        if not members:
            log.warning("queue %s has no enabled member: calls go to the fallback", q.number)
        out.append(
            RenderedQueue(
                q.number,
                members,
                q.strategy,
                q.ring_time,
                q.max_wait,
                q.max_callers,
                q.wrapup_time,
                q.music,
                q.announce,
                fallback,
                q.music_id if q.music_id in music_ids else None,
                q.recording,
                surveys and q.survey,
            )
        )
    return out


class Applier:
    def __init__(
        self,
        *,
        directory: Path,
        ari: Ari,
        redis: Redis,
        sessionmaker: async_sessionmaker[AsyncSession],
        secret_box: SecretBox,
        settings: Settings,
        debounce: float = 2.0,
        resolve: Resolver = resolve_ipv4,
    ) -> None:
        self.directory = directory
        self.resolve = resolve
        self.ari = ari
        self.redis = redis
        self.sessionmaker = sessionmaker
        self.secret_box = secret_box
        self.settings = settings
        self.debounce = debounce
        self._pending = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    # ------------------------------------------------------------------ background
    def start(self) -> None:
        self._task = asyncio.create_task(self._run(), name="asterisk-apply")
        self.request()  # bring Asterisk in line with the database after every API start

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)

    def request(self) -> None:
        """Ask for an apply soon. Cheap; call it after every committed extension change."""
        self._pending.set()

    async def _wait(self) -> None:
        """Until an apply is asked for here or, through Redis, by rpbx_prov."""
        while True:
            try:
                return await asyncio.wait_for(self._pending.wait(), timeout=WANTED_LOOK_SECONDS)
            except TimeoutError:
                with contextlib.suppress(RedisError):
                    if await self.redis.getdel(WANTED_KEY):
                        return

    async def _run(self) -> None:
        failures = 0
        while True:
            if failures:
                # Retry after a failure, sooner if another change arrives meanwhile.
                delay = min(RETRY_MAX_SECONDS, 5 * 2 ** (failures - 1))
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self._pending.wait(), timeout=delay)
            else:
                await self._wait()
            await asyncio.sleep(self.debounce)
            self._pending.clear()
            try:
                await self.apply(actor="system")
                failures = 0
            except ApplyBusy:
                self._pending.set()  # someone else is applying: try again after the debounce
            except ApplyFailed:
                failures += 1  # logged and audited in apply(); retried with backoff
            except Exception:
                failures += 1
                log.exception("asterisk apply crashed")

    # ------------------------------------------------------------------ apply
    async def _render(self) -> tuple[dict[str, str], set[str], int]:
        async with self.sessionmaker() as db:
            rows = (await db.scalars(select(Extension).where(Extension.enabled))).all()
            fixed_port = _fixed_port((await db.scalars(select(Phone))).all())
            waiting = await call_waiting_default(db)
            messages = await call_messages(db)
            callers = await _callers(db, rows)
            exts = [
                RenderedExtension(
                    number=e.number,
                    display_name=e.display_name,
                    password=self.secret_box.decrypt(e.secret_enc),
                    outbound_caller_id=e.outbound_caller_id,
                    call_permission=e.call_permission,
                    voicemail_pin=(
                        self.secret_box.decrypt(e.voicemail_pin_enc)
                        if e.voicemail and e.voicemail_pin_enc
                        else None
                    ),
                    fixed_port=e.number in fixed_port,
                    call_waiting=waiting if e.call_waiting == "default" else e.call_waiting == "on",
                    record=e.recording,
                    callers=callers.get(e.number),
                )
                for e in rows
            ]
            trunk_rows = (await db.scalars(select(Trunk).where(Trunk.enabled))).all()
            trunks = [
                RenderedTrunk(
                    name=t.name,
                    type=t.type.value,
                    host=t.host,
                    port=t.port,
                    username=t.username,
                    auth_username=t.auth_username,
                    password=self.secret_box.decrypt(t.secret_enc) if t.secret_enc else None,
                    from_user=t.from_user,
                    from_domain=t.from_domain,
                    codecs=t.codecs,
                )
                for t in trunk_rows
            ]
            route_rows = await db.scalars(
                select(OutboundRoute)
                .where(OutboundRoute.enabled)
                .order_by(OutboundRoute.position, OutboundRoute.id)
            )
            routes = []
            for r in route_rows:
                route_trunks = tuple(
                    RouteTrunk(rt.trunk.name, rt.trunk.caller_id, rt.trunk.max_channels)
                    for rt in r.trunks
                    if rt.trunk.enabled
                )
                if not route_trunks:
                    log.warning("outbound route %s has no enabled trunk: calls refused", r.name)
                routes.append(
                    RenderedRoute(
                        name=r.name,
                        patterns=tuple(RoutePattern(**p) for p in r.patterns),
                        trunks=route_trunks,
                    )
                )
            max_outbound = await max_outbound_calls(db)
            enabled_numbers = {e.number for e in exts}
            menu_numbers = set(await db.scalars(select(Menu.number)))
            group_numbers = frozenset(await db.scalars(select(RingGroup.number)))
            queue_numbers = frozenset(await db.scalars(select(CallQueue.number)))
            voicemail_numbers = frozenset(e.number for e in exts if e.voicemail)
            resolve = _resolver(
                enabled_numbers, menu_numbers, group_numbers, queue_numbers, voicemail_numbers
            )
            tz = await pbx_timezone(db)
            packages = own_voices.installed(self.settings)
            voice = await voices.chosen(db, packages)
            schedules = [
                RenderedSchedule(
                    s.id,
                    tz,
                    tuple(
                        (tuple(r["days"]), asterisk_times(r["start"], r["end"])) for r in s.ranges
                    ),
                    tuple(h["date"].replace("-", "") for h in s.holidays),
                )
                for s in await db.scalars(select(Schedule))
            ]
            inbound = []
            for i in await db.scalars(select(InboundRoute).where(InboundRoute.enabled)):
                # A route to a disabled or deleted extension (or a deleted menu) falls back to
                # the default.
                dest = resolve(i.destination)
                if dest is None:
                    log.warning("inbound route %s: destination not available", i.did)
                    continue
                closed = None
                if i.schedule_id is not None:
                    closed = resolve(i.closed_destination or {})
                    if closed is None:
                        log.warning(
                            "inbound route %s: destination for closed times not available, "
                            "those calls are ended",
                            i.did,
                        )
                        closed = RenderedDest("hangup")
                inbound.append(RenderedInbound(i.did, dest, i.schedule_id, closed))
            default = await inbound_default(db)
            default_dest = resolve(default)
            if default_dest is None:
                log.warning(
                    "default destination %s %s for inbound calls is not available: calls to "
                    "numbers without a route are refused",
                    default["type"],
                    default.get("target", ""),
                )
            nat_address = await public_address(db)
            phone_nets = await phone_networks(db, self.settings)
            menus = await _menus(db, resolve)
            groups = await _groups(db, enabled_numbers, resolve)
            music = await _music(
                db, self.settings.sounds_dir, ready_music.installed(self.settings.music_dir)
            )
            music_ids = {m.id for m in music}
            hold = await hold_music.hold_music(db)
            queues = await _queues(
                db,
                # Queues ring their members for every caller (rpbx.callers.check_no_queue).
                enabled_numbers - callers.keys(),
                resolve,
                music_ids,
                await survey_enabled(db),
            )
            record_all = await record_all_calls(db)
            armed = await current_recording(db)
            recording = (
                RenderedRecording(
                    armed.sound_id, armed.extension, int(armed.until.timestamp()), armed.token
                )
                if armed and armed.extension in enabled_numbers
                else None
            )
        voice, say, busy_sentence, sentences = await asyncio.to_thread(self._voice, voice, packages)
        if not sentences.issuperset(SURVEY_SENTENCES):
            queues = [replace(q, survey=False) for q in queues]
        permits: set[str] = set()
        for t in trunks:
            try:
                permits.update(await self.resolve(t.host))
            except (OSError, TimeoutError, ValueError) as exc:
                # The trunk is still configured; its calls are refused by the ACL until the
                # name resolves again (the next apply tries again).
                log.warning("trunk %s: cannot resolve %s: %s", t.name, t.host, exc)
        expected = {e.number for e in exts} | {t.id for t in trunks}
        contents = render(
            exts,
            trunks,
            permits,
            routes,
            max_outbound,
            inbound=inbound,
            inbound_default=default_dest,
            public_address=nat_address,
            recording=recording,
            menus=menus,
            schedules=schedules,
            groups=groups,
            queues=queues,
            phone_networks=phone_nets,
            timezone=tz,
            language=voice.channel_language,
            busy_sentence=busy_sentence,
            messages=messages,
            sentences=sentences.intersection(SENTENCES),
            english=voice.language == "en",
            say=say,
            music=music,
            hold_music=hold if hold in music_ids else None,
            calls=call_recording(record_all, exts, queues),
        )
        return contents, expected, len(trunks)

    def _voice(
        self, voice: voices.Voice, packages: tuple[voices.Voice, ...]
    ) -> tuple[voices.Voice, voices.Say, bool, set[str]]:
        """The folders and rules Asterisk needs for the chosen voice, whether it can say that all
        agents are busy, and which of render.SENTENCES and SURVEY_SENTENCES it has. All installed
        voices get theirs: a call that began before a change goes on with the former one."""
        if not self.settings.sounds_dir:
            return voices.ENGLISH_VOICE, voices.Say(), False, set()
        directory = Path(self.settings.sounds_dir)
        rules = voices.english_rules(self.settings)
        own_voices.tidy_published(directory, packages)
        folders = [v for v in packages if v.folder]
        # When no own prompt is left the folder stays: a call may still be using it.
        if own := prompt_files.own_files(directory, voices.ENGLISH):
            english = voices.english_with(own, prompt_files.own_dir(directory, voices.ENGLISH))
            folders.insert(0, replace(english, rules=rules))
            if voice.id == voices.ENGLISH:
                voice = english
        numbers, busy = set(), set()
        english_dir = Path(self.settings.voices_dir, voices.ENGLISH_FOLDER)
        for v in folders:
            files = prompt_files.own_files(directory, v.id)
            # What is missing in an English folder comes from Asterisk itself, the numbers too.
            if voices.publish(v, packages, directory, files, _names(v.language)) or (
                v.language == "en"
            ):
                numbers.add(v.id)
            if prompt_files.publish_first(directory, v, english_dir):
                busy.add(v.id)
        published = directory / voices.FOLDER / voice.folder_name
        wanted = (*SENTENCES, *SURVEY_SENTENCES)
        sentences = {s for s in wanted if voice.folder and (published / f"{s}.wav").is_file()}
        say = voices.Say()
        if voice.language != "en":
            say = voices.say_rules(folders, numbers, rules)
        return voice, say, voice.id in busy, sentences

    async def _audit(self, actor: User | str, action: str, details: dict) -> None:
        async with self.sessionmaker() as db:
            audit(db, action, actor=actor, target="asterisk", details=details)
            await db.commit()

    async def apply(self, *, actor: User | str, force: bool = False) -> ApplyResult:
        token = secrets.token_hex(16)
        if not await self.redis.set(LOCK_KEY, token, nx=True, px=LOCK_TTL_MS):
            raise ApplyBusy
        try:
            contents, expected, trunk_count = await self._render()
            try:
                changed = await write_and_reload(
                    self.directory,
                    contents,
                    expected,
                    self.ari,
                    force=force,
                )
            except ApplyFailed as exc:
                await self._audit(
                    actor,
                    "asterisk.apply_failed",
                    {"error": str(exc)[:500], "rolled_back": exc.rolled_back},
                )
                raise
            if changed:
                await self._audit(
                    actor,
                    "asterisk.apply",
                    {"extensions": len(expected) - trunk_count, "trunks": trunk_count},
                )
                log.info(
                    "asterisk config applied: %d extensions, %d trunks",
                    len(expected) - trunk_count,
                    trunk_count,
                )
            return ApplyResult(
                "applied" if changed else "unchanged", len(expected) - trunk_count, trunk_count
            )
        finally:
            await self.redis.eval(_RELEASE, 1, LOCK_KEY, token)
