"""Render the generated Asterisk files from extension and trunk rows."""

import hashlib
import ipaddress
import re
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from importlib.resources import files

from jinja2 import Environment, StrictUndefined

from rpbx import routes as route_rules
from rpbx import trunks as trunk_rules
from rpbx.errors import AppError
from rpbx.extensions import (
    FORBIDDEN_NAME_CHARS,
    RECORDING,
    SIP_PASSWORD_CONFIG_RE,
    VOICEMAIL_PIN_RE,
)
from rpbx.voices import Say

PJSIP_FILE = "pjsip_rpbx.conf"
DIALPLAN_FILE = "extensions_rpbx.conf"
QUEUES_FILE = "queues_rpbx.conf"
VOICEMAIL_FILE = "voicemail_rpbx.conf"
SAY_FILE = "say_rpbx.conf"
MUSIC_FILE = "musiconhold_rpbx.conf"
# Voicemail context of all mailboxes: <extension>@rpbx.
VOICEMAIL_CONTEXT = "rpbx"
QUEUE_STRATEGIES = ("ringall", "linear", "rrmemory", "leastrecent", "fewestcalls", "random")
# A call to a queue goes to its fallback after Queue() returns with one of these.
QUEUE_FALLBACK_STATUSES = ("TIMEOUT", "FULL", "JOINEMPTY", "LEAVEEMPTY", "JOINUNAVAIL",
                           "LEAVEUNAVAIL")  # fmt: skip
# Of these, the ones where the caller never waited in the queue.
QUEUE_REFUSED_STATUSES = ("FULL", "JOINEMPTY", "JOINUNAVAIL")

_env = Environment(
    autoescape=False,  # noqa: S701 - Asterisk config, not HTML; every value is validated below
    undefined=StrictUndefined,
    keep_trailing_newline=True,
    trim_blocks=True,
    lstrip_blocks=True,
)


@dataclass(frozen=True)
class RenderedPlace:
    """Where a caller goes who may not call an extension: another extension (target = its number),
    the voicemail of the extension itself, or an announcement (target = sound id, "" = the prompt
    of the voice)."""

    type: str
    target: str = ""

    def __post_init__(self) -> None:
        number = bool(re.fullmatch(r"[0-9]{1,9}", self.target, re.ASCII))
        ok = {
            "extension": number,
            "voicemail": not self.target,
            "announcement": number or not self.target,
        }
        if not ok.get(self.type):
            raise ValueError(f"invalid place for callers {self.type!r} {self.target!r}")

    @property
    def sound(self) -> str:
        return f"rpbx/sound-{self.target}" if self.target else "cannot-complete-as-dialed"


@dataclass(frozen=True)
class RenderedCallers:
    """Who may call an extension (rpbx.callers). ``allowed``: extensions; ``outside``: where calls
    from outside go, None = they are let through."""

    allowed: tuple[str, ...]
    other: RenderedPlace
    outside: RenderedPlace | None

    def __post_init__(self) -> None:
        if not all(re.fullmatch(r"[0-9]{1,8}", n, re.ASCII) for n in self.allowed):
            raise ValueError("invalid extension that may call")


@dataclass(frozen=True)
class RenderedExtension:
    number: str
    display_name: str
    password: str
    outbound_caller_id: str | None = None
    call_permission: str = route_rules.DEFAULT_PERMISSION
    # PIN of the extension's voicemail box; None = no voicemail.
    voicemail_pin: str | None = None
    # The extension's phone is a Cisco 79xx: it sends from a random port but wants answers on
    # the port in its Via and Contact (5060), so no force_rport / rewrite_contact for it.
    fixed_port: bool = False
    # False: a second call to the extension gets "busy" while it is in a call.
    call_waiting: bool = True
    # Recording of its calls, one of RECORDING.
    record: str = "default"
    # None: everybody may call it.
    callers: RenderedCallers | None = None

    def __post_init__(self) -> None:
        # The API validates these on input; check again so a bad row can never inject config.
        if not (self.number.isascii() and self.number.isdigit()):
            raise ValueError(f"invalid extension number {self.number!r}")
        if not self.display_name or any(c in FORBIDDEN_NAME_CHARS for c in self.display_name):
            raise ValueError(f"invalid display name for extension {self.number}")
        if not SIP_PASSWORD_CONFIG_RE.match(self.password):
            raise ValueError(f"invalid SIP password for extension {self.number}")
        if self.outbound_caller_id is not None and not route_rules.CALLER_ID_RE.match(
            self.outbound_caller_id
        ):
            raise ValueError(f"invalid caller ID for extension {self.number}")
        if self.call_permission not in route_rules.PERMISSIONS:
            raise ValueError(f"invalid call permission for extension {self.number}")
        if self.voicemail_pin is not None and not VOICEMAIL_PIN_RE.match(self.voicemail_pin):
            raise ValueError(f"invalid voicemail PIN for extension {self.number}")
        if self.record not in RECORDING:
            raise ValueError(f"invalid recording rule for extension {self.number}")
        places = (self.callers.other, self.callers.outside) if self.callers else ()
        for place in places:
            if place and (
                (place.type == "voicemail" and not self.voicemail)
                or (place.type == "extension" and place.target == self.number)
            ):
                raise ValueError(f"invalid place for other callers of extension {self.number}")

    @property
    def last_place(self) -> RenderedPlace:
        """For a caller who was sent on already, or is at the other place themselves."""
        if self.voicemail:
            return RenderedPlace("voicemail")
        other = self.callers.other if self.callers else None
        return other if other and other.type == "announcement" else RenderedPlace("announcement")

    @property
    def voicemail(self) -> bool:
        return self.voicemail_pin is not None

    @property
    def voicemail_name(self) -> str:
        """The display name for voicemail.conf, where commas separate fields."""
        return " ".join(self.display_name.replace(",", " ").replace("|", " ").split())


TRUNK_PREFIX = "trunk-"
# The endpoint a NOTIFY to a phone is sent from (see the template).
NOTIFY_ENDPOINT = "rpbx-notify"


# What a caller hears when an extension without voicemail cannot be reached. A voice that does not
# have a sentence uses the prompts of Asterisk ("extension 1 0 0 1 is on the phone") when it is
# English; in other languages these pieces do not fit together, so only the tone is left.
SENTENCES = ("rpbx-busy", "rpbx-no-answer", "rpbx-offline")
# A survey needs all of these (rpbx.survey).
SURVEY_SENTENCES = ("rpbx-survey-ask", "rpbx-survey-thanks", "rpbx-survey-invalid")
# Option of Dial and Queue, see [rpbx-one-call] in the template.
_ONE_CALL = "b(rpbx-one-call^s^1(${CHANNEL}))"
# The same place without that limit, when calls may be recorded: [rpbx-rec-from].
_FROM_CALLER = "b(rpbx-rec-from^s^1(${CHANNEL}))"


@dataclass(frozen=True)
class RenderedTrunk:
    name: str
    type: str
    host: str
    port: int
    username: str | None
    auth_username: str | None
    password: str | None
    from_user: str | None
    from_domain: str | None
    codecs: str

    @property
    def id(self) -> str:
        """PJSIP object id; extension ids are digits, so they never collide."""
        return TRUNK_PREFIX + self.name

    @property
    def auth_id(self) -> str:
        """Auth section id. It changes with the credentials, so the registration object changes
        too and Asterisk registers again at once on reload (an unchanged registration would keep
        the old state until its next refresh)."""
        user = self.auth_username or self.username or ""
        digest = hashlib.sha256(f"{user}:{self.password}".encode()).hexdigest()[:8]
        return f"{self.id}-auth-{digest}"

    def __post_init__(self) -> None:
        # Same rules as the API; a bad row must never inject config.
        try:
            checks = [
                trunk_rules.validate_name(self.name) == self.name,
                self.type in ("registration", "ip"),
                trunk_rules.validate_host(self.host) == self.host,
                isinstance(self.port, int) and 1 <= self.port <= 65535,
                trunk_rules.validate_sip_user(self.username, "username") == self.username,
                trunk_rules.validate_sip_user(self.auth_username, "auth_username")
                == self.auth_username,
                self.password is None
                or trunk_rules.validate_password(self.password) == self.password,
                trunk_rules.validate_sip_user(self.from_user, "from_user") == self.from_user,
                self.from_domain is None
                or trunk_rules.validate_host(self.from_domain) == self.from_domain,
                trunk_rules.validate_codecs(self.codecs.split(",")) == self.codecs,
            ]
            trunk_rules.check_credentials(self.type, self.username, self.password is not None)
        except AppError as exc:
            raise ValueError(f"invalid trunk {self.name!r}: {exc.code}") from exc
        if not all(checks):
            raise ValueError(f"invalid trunk {self.name!r}")


@dataclass(frozen=True)
class RouteTrunk:
    name: str
    caller_id: str | None = None
    max_channels: int | None = None

    @property
    def id(self) -> str:
        return TRUNK_PREFIX + self.name

    def __post_init__(self) -> None:
        if not trunk_rules.NAME_RE.match(self.name):
            raise ValueError(f"invalid trunk name {self.name!r}")
        if self.caller_id is not None and not route_rules.CALLER_ID_RE.match(self.caller_id):
            raise ValueError(f"invalid caller ID for trunk {self.name}")
        if self.max_channels is not None and not (
            type(self.max_channels) is int and 1 <= self.max_channels <= trunk_rules.MAX_CHANNELS
        ):
            raise ValueError(f"invalid call limit for trunk {self.name}")


@dataclass(frozen=True)
class RoutePattern:
    prefix: str
    match: str
    prepend: str = ""

    def __post_init__(self) -> None:
        try:
            ok = route_rules.validate_pattern(self.prefix, self.match, self.prepend) == {
                "prefix": self.prefix,
                "match": self.match,
                "prepend": self.prepend,
            }
        except AppError as exc:
            raise ValueError(f"invalid dial pattern: {exc.code}") from exc
        if not ok:
            raise ValueError("invalid dial pattern")


@dataclass(frozen=True)
class RenderedRoute:
    """An enabled outbound route with its enabled trunks, in failover order. A route whose
    trunks are all disabled is still rendered with no trunks: its numbers are refused instead
    of falling through to a later route."""

    name: str
    patterns: tuple[RoutePattern, ...]
    trunks: tuple[RouteTrunk, ...]

    def __post_init__(self) -> None:
        if not route_rules.NAME_RE.match(self.name):
            raise ValueError(f"invalid route name {self.name!r}")
        if not self.patterns:
            raise ValueError(f"route {self.name} needs patterns")


@dataclass(frozen=True)
class RenderedRecording:
    """Recording a sound by phone: only ``extension`` may dial *77, until ``until`` (epoch)."""

    sound_id: int
    extension: str
    until: int
    token: str

    def __post_init__(self) -> None:
        if not (len(self.token) == 9 and self.token.isascii() and self.token.isdigit()):
            raise ValueError("invalid recording token")
        if not (type(self.sound_id) is int and self.sound_id > 0):
            raise ValueError("invalid sound for recording")
        if not (self.extension.isascii() and self.extension.isdigit()):
            raise ValueError("invalid extension for recording")
        if not (type(self.until) is int and self.until > 0):
            raise ValueError("invalid recording time")


# Menus a call may pass (they can lead to each other); then it is ended.
MAX_MENU_STEPS = 20
_MENU_KEYS = ("1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "*", "#")


def _digits(value: str) -> bool:
    return bool(value) and value.isascii() and value.isdigit()


@dataclass(frozen=True)
class RenderedDest:
    """Where a call goes: extension / menu / group / queue / voicemail (target = number), hangup,
    or repeat (menus)."""

    type: str
    target: str = ""

    def __post_init__(self) -> None:
        if self.type in ("extension", "menu", "group", "queue", "voicemail"):
            if not (_digits(self.target) and len(self.target) <= 8):
                raise ValueError(f"invalid {self.type} destination {self.target!r}")
        elif self.type not in ("hangup", "repeat") or self.target:
            raise ValueError(f"invalid destination {self.type!r}")

    def app(self) -> str:
        if self.type == "extension":
            return f"Goto(rpbx-extensions,{self.target},1)"
        if self.type == "menu":
            return f"Goto(rpbx-ivr-{self.target},s,1)"
        if self.type == "group":
            return f"Goto(rpbx-group-{self.target},s,1)"
        if self.type == "queue":
            return f"Goto(rpbx-queue-{self.target},s,1)"
        if self.type == "voicemail":
            return f"Goto(rpbx-voicemail,{self.target},1)"
        if self.type == "repeat":
            return "Goto(s,play)"
        return "Hangup()"


# "en", or the path to the folder of a voice (rpbx.voices). At most 32 characters: Asterisk allows
# 39, and "_queue" or "_first" is added.
_LANGUAGE_RE = re.compile(r"en|(?=.{1,33}\Z)rpbx/voices/[a-z]{2,3}_[a-z0-9-]+")
_MUSIC_FILE_RE = re.compile(r"[0-9a-f]{32}")
_TZ_RE = re.compile(r"[A-Za-z0-9_+-]+(/[A-Za-z0-9_+-]+)*")
_TIMES_RE = re.compile(r"([01][0-9]|2[0-3]):[0-5][0-9]-([01][0-9]|2[0-3]):[0-5][0-9]")
_DAYS = ("sun", "mon", "tue", "wed", "thu", "fri", "sat")


@dataclass(frozen=True)
class RenderedSchedule:
    """Office hours: ``ranges`` are (days, "HH:MM-HH:MM" with the last minute included),
    ``holidays`` are YYYYMMDD dates, all in time zone ``tz``."""

    id: int
    tz: str
    ranges: tuple[tuple[tuple[str, ...], str], ...]
    holidays: tuple[str, ...]

    def __post_init__(self) -> None:
        if not (type(self.id) is int and self.id > 0):
            raise ValueError("invalid office hours id")
        if not _TZ_RE.fullmatch(self.tz):
            raise ValueError(f"invalid time zone {self.tz!r}")
        for days, times in self.ranges:
            if not days or any(d not in _DAYS for d in days) or not _TIMES_RE.fullmatch(times):
                raise ValueError(f"invalid time range in office hours {self.id}")
        for day in self.holidays:
            if not (len(day) == 8 and day.isascii() and day.isdigit()):
                raise ValueError(f"invalid holiday in office hours {self.id}")


@dataclass(frozen=True)
class RenderedInbound:
    """An enabled inbound route whose destination exists (an extension must be enabled). With
    office hours (``schedule``, an id) calls go to ``closed`` outside them."""

    did: str
    dest: RenderedDest
    schedule: int | None = None
    closed: RenderedDest | None = None

    def __post_init__(self) -> None:
        if not route_rules.DID_RE.match(self.did):
            raise ValueError(f"invalid inbound number {self.did!r}")
        if self.dest.type == "repeat" or (self.closed and self.closed.type == "repeat"):
            raise ValueError(f"inbound number {self.did}: repeat is only for menus")
        if (self.schedule is None) != (self.closed is None):
            raise ValueError(f"inbound number {self.did}: office hours need both values")
        if self.schedule is not None and not (type(self.schedule) is int and self.schedule > 0):
            raise ValueError(f"inbound number {self.did}: invalid office hours")


@dataclass(frozen=True)
class RenderedMenu:
    number: str
    greeting: int | None  # sound id
    invalid: int | None  # sound id
    timeout: int
    tries: int
    direct_dial: bool
    options: tuple[tuple[str, RenderedDest], ...]
    fallback: RenderedDest

    def __post_init__(self) -> None:
        if not (_digits(self.number) and len(self.number) <= 8):
            raise ValueError(f"invalid menu number {self.number!r}")
        for sound in (self.greeting, self.invalid):
            if sound is not None and not (type(sound) is int and sound > 0):
                raise ValueError(f"invalid sound for menu {self.number}")
        if not (type(self.timeout) is int and 1 <= self.timeout <= 30):
            raise ValueError(f"invalid timeout for menu {self.number}")
        if not (type(self.tries) is int and 1 <= self.tries <= 5):
            raise ValueError(f"invalid tries for menu {self.number}")
        keys = [k for k, _ in self.options]
        if len(set(keys)) != len(keys) or any(k not in _MENU_KEYS for k in keys):
            raise ValueError(f"invalid keys for menu {self.number}")
        if self.fallback.type == "repeat":
            raise ValueError(f"menu {self.number}: the fallback cannot repeat")

    @property
    def greeting_name(self) -> str | None:
        return None if self.greeting is None else f"rpbx/sound-{self.greeting}"

    @property
    def invalid_name(self) -> str | None:
        return None if self.invalid is None else f"rpbx/sound-{self.invalid}"


@dataclass(frozen=True)
class RenderedGroup:
    """A ring group; ``members`` are the enabled extensions in ring order (may be empty: then
    calls go straight to ``fallback``)."""

    number: str
    members: tuple[str, ...]
    strategy: str  # ringall or hunt
    ring_time: int
    fallback: RenderedDest

    def __post_init__(self) -> None:
        if not (_digits(self.number) and len(self.number) <= 8):
            raise ValueError(f"invalid ring group number {self.number!r}")
        if any(not (_digits(m) and len(m) <= 8) for m in self.members):
            raise ValueError(f"invalid member of ring group {self.number}")
        if len(set(self.members)) != len(self.members):
            raise ValueError(f"ring group {self.number}: a member is listed twice")
        if self.strategy not in ("ringall", "hunt"):
            raise ValueError(f"invalid strategy for ring group {self.number}")
        if not (type(self.ring_time) is int and 5 <= self.ring_time <= 120):
            raise ValueError(f"invalid ring time for ring group {self.number}")
        if self.fallback.type == "repeat":
            raise ValueError(f"ring group {self.number}: the fallback cannot repeat")


@dataclass(frozen=True)
class RenderedQueue:
    """A call queue; ``members`` are the enabled extensions (may be empty: then calls go
    straight to ``fallback``)."""

    number: str
    members: tuple[str, ...]
    strategy: str
    ring_time: int
    max_wait: int
    max_callers: int
    wrapup_time: int
    music: bool
    announce: str
    fallback: RenderedDest
    # Id of a RenderedMusic; None: the music of the image.
    music_id: int | None = None
    record: str = "default"
    # Ask callers from outside for a score after the call.
    survey: bool = False

    def __post_init__(self) -> None:
        if not (_digits(self.number) and len(self.number) <= 8):
            raise ValueError(f"invalid queue number {self.number!r}")
        if any(not (_digits(m) and len(m) <= 8) for m in self.members):
            raise ValueError(f"invalid member of queue {self.number}")
        if len(set(self.members)) != len(self.members):
            raise ValueError(f"queue {self.number}: a member is listed twice")
        if self.announce not in ("off", "busy", "always"):
            raise ValueError(f"invalid announcement for queue {self.number}")
        if self.record not in RECORDING:
            raise ValueError(f"invalid recording rule for queue {self.number}")
        if self.strategy not in QUEUE_STRATEGIES:
            raise ValueError(f"invalid strategy for queue {self.number}")
        for value, low, high in (
            (self.ring_time, 5, 120),
            (self.max_wait, 10, 3600),
            (self.max_callers, 0, 100),
            (self.wrapup_time, 0, 300),
        ):
            if not (type(value) is int and low <= value <= high):
                raise ValueError(f"invalid time or limit for queue {self.number}")
        if self.fallback.type == "repeat":
            raise ValueError(f"queue {self.number}: the fallback cannot repeat")


@dataclass(frozen=True)
class RenderedMusic:
    """A music class; ``files`` are names in ``folder`` of the sounds directory, in the order
    they play. ``any_start``: each caller begins at one of them by chance."""

    id: int
    files: tuple[str, ...]
    any_start: bool = False
    folder: str = "music"

    def __post_init__(self) -> None:
        if not (type(self.id) is int and self.id > 0):
            raise ValueError(f"invalid music id {self.id!r}")
        if not self.files or any(not _MUSIC_FILE_RE.fullmatch(f) for f in self.files):
            raise ValueError(f"invalid files of music {self.id}")
        if self.folder not in ("music", ".ready-music"):
            raise ValueError(f"invalid folder of music {self.id}")


@dataclass(frozen=True)
class RenderedCallRecording:
    """Recording of calls. ``all``: the main switch. The dialplan is there also when nothing is
    recorded, so that switching off reaches calls that are going on; calls enter it only while it is
    ``active``."""

    all: bool
    active: bool  # the switch is on, or a rule can start a recording
    queue_key: bool = False  # a queue records on request
    folder: str = "/var/lib/rpbx/recordings/calls"  # in the Asterisk container
    fresh: int = 900  # seconds: how long the sign of the API (the file "on") counts

    def has_key(self, extension: RenderedExtension) -> bool:
        return extension.record != "never" and (self.queue_key or extension.record == "ask")

    def queue(self, queue: RenderedQueue) -> str:
        return "" if queue.record == "default" else queue.record


def call_recording(
    switch: bool, extensions: Iterable[RenderedExtension], queues: Iterable[RenderedQueue]
) -> RenderedCallRecording:
    starts = ("always", "ask")
    queues = list(queues)
    return RenderedCallRecording(
        all=switch,
        active=switch or any(x.record in starts for x in (*extensions, *queues)),
        queue_key=any(q.record == "ask" for q in queues),
    )


def _template(name: str):
    source = files("rpbx.asterisk").joinpath("templates", f"{name}.j2").read_text("utf-8")
    return _env.from_string(source)


def render(
    extensions: Iterable[RenderedExtension],
    trunks: Iterable[RenderedTrunk] = (),
    acl_permits: Iterable[str] = (),
    routes: Iterable[RenderedRoute] = (),
    max_outbound: int | None = None,
    inbound: Iterable[RenderedInbound] = (),
    inbound_default: RenderedDest | None = None,
    public_address: str | None = None,
    recording: RenderedRecording | None = None,
    menus: Iterable[RenderedMenu] = (),
    schedules: Iterable[RenderedSchedule] = (),
    groups: Iterable[RenderedGroup] = (),
    queues: Iterable[RenderedQueue] = (),
    phone_networks: Iterable[ipaddress.IPv4Network | str] = (),
    timezone: str = "UTC",
    language: str = "en",
    busy_sentence: bool = False,
    messages: bool = False,
    sentences: Collection[str] = (),
    english: bool = True,
    say: Say = Say(),  # noqa: B008 - frozen
    music: Iterable[RenderedMusic] = (),
    hold_music: int | None = None,
    calls: RenderedCallRecording | None = None,
) -> dict[str, str]:
    """Return {file name: content} for all generated files, sorted for stable output.

    ``acl_permits`` are provider IPv4 addresses added to the LAN-only ACL. ``inbound`` maps
    numbers called from outside to destinations; other numbers go to ``inbound_default``
    (None or hang up = refused). ``public_address`` is announced to providers behind NAT.
    ``routes`` are used in the order given (the caller sorts them by position). ``max_outbound``
    limits outside calls at the same time over all trunks (None = no limit). ``recording``
    lets one extension record a sound with *77. ``menus`` are voice menus, ``schedules`` office
    hours (an inbound route may only use one of them), ``groups`` ring groups, ``queues`` call
    queues. ``phone_networks`` are the IPv4 subnets SIP is accepted from (besides the providers).
    ``timezone`` is used for the time of a voicemail message. ``busy_sentence``: the
    voice has "all agents are busy" (rpbx.queue_voice). ``messages``: callers
    hear why an extension or a full trunk could not be reached. ``sentences`` are those of
    SENTENCES the voice has, ``english`` whether it speaks English. ``language`` is the
    language code of every call and ``say`` how numbers are spoken (rpbx.voices).
    ``music`` is what queues may play, ``hold_music`` the one for calls on hold (None = the
    music of the image). ``calls``: recording of calls (see ``call_recording``).
    """
    if max_outbound is not None and not (
        type(max_outbound) is int and 1 <= max_outbound <= route_rules.MAX_OUTBOUND_CALLS
    ):
        raise ValueError("invalid total call limit")
    if not _TZ_RE.fullmatch(timezone):
        raise ValueError(f"invalid time zone {timezone!r}")
    if not _LANGUAGE_RE.fullmatch(language):
        raise ValueError(f"invalid language {language!r}")
    if not set(sentences) <= set(SENTENCES):
        raise ValueError(f"invalid sentences {sorted(sentences)}")
    if inbound_default is not None:
        if not isinstance(inbound_default, RenderedDest) or inbound_default.type == "repeat":
            raise ValueError("invalid default destination for inbound calls")
        if inbound_default.type == "hangup":
            inbound_default = None
    if public_address is not None:
        public_address = str(ipaddress.IPv4Address(public_address))
    inbound_rows = sorted(inbound, key=lambda i: i.did)
    schedule_rows = sorted(schedules, key=lambda s: s.id)
    known = {s.id for s in schedule_rows}
    for i in inbound_rows:
        if i.schedule is not None and i.schedule not in known:
            raise ValueError(f"inbound number {i.did}: office hours {i.schedule} are missing")
    rows = sorted(extensions, key=lambda e: int(e.number))
    single = [e for e in rows if not e.call_waiting]
    limited = [e for e in rows if e.callers]
    queue_rows = sorted(queues, key=lambda q: int(q.number))
    music_rows = sorted(music, key=lambda m: m.id)
    chosen = {q.music_id for q in queue_rows} | {hold_music}
    if not chosen - {None} <= {m.id for m in music_rows}:
        raise ValueError("music that was chosen is missing")
    trunk_rows = sorted(trunks, key=lambda t: t.name)
    addresses = {ipaddress.IPv4Address(ip) for ip in acl_permits}
    permits = [str(ip) for ip in sorted(addresses)]
    active = calls is not None and calls.active
    phone_nets = [str(ipaddress.IPv4Network(n)) for n in phone_networks]
    return {
        PJSIP_FILE: _template(PJSIP_FILE).render(
            extensions=rows,
            notify_endpoint=NOTIFY_ENDPOINT,
            trunks=trunk_rows,
            acl_permits=permits,
            phone_networks=phone_nets,
            public_address=public_address,
            language=language,
            hold_music=hold_music,
            calls=calls,
        ),
        DIALPLAN_FILE: _template(DIALPLAN_FILE).render(
            extensions=rows,
            routes=list(routes),
            max_outbound=max_outbound,
            inbound=inbound_rows,
            inbound_default=inbound_default,
            recording=recording,
            menus=sorted(menus, key=lambda m: int(m.number)),
            max_steps=MAX_MENU_STEPS,
            schedules=schedule_rows,
            groups=sorted(groups, key=lambda g: int(g.number)),
            queues=queue_rows,
            queue_fallback="|".join(f"^{s}$" for s in QUEUE_FALLBACK_STATUSES),
            busy_sentence=busy_sentence,
            single=single,
            limited=limited,
            limited_numbers={e.number for e in limited},
            single_numbers={e.number for e in single},
            one_call=_ONE_CALL,
            told_busy=[e for e in rows if not e.voicemail and (messages or not e.call_waiting)],
            messages=messages,
            sentences=sentences,
            english=english,
            queue_refused="|".join(f"^{s}$" for s in QUEUE_REFUSED_STATUSES),
            language=language,
            calls=calls,
            record=calls if active else None,
            picked_up="rpbx-rec-picked-up" if active else "rpbx-picked-up",
            from_caller=_FROM_CALLER if active else "",
        ),
        QUEUES_FILE: _template(QUEUES_FILE).render(queues=queue_rows),
        VOICEMAIL_FILE: _template(VOICEMAIL_FILE).render(
            context=VOICEMAIL_CONTEXT,
            extensions=[e for e in rows if e.voicemail],
            timezone=timezone,
        ),
        SAY_FILE: _template(SAY_FILE).render(say=say),
        MUSIC_FILE: _template(MUSIC_FILE).render(music=music_rows),
    }
