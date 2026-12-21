"""Render the generated Asterisk files from extension rows."""

from collections.abc import Iterable
from dataclasses import dataclass
from importlib.resources import files

from jinja2 import Environment, StrictUndefined

from rpbx.extensions import FORBIDDEN_NAME_CHARS, SIP_PASSWORD_RE

PJSIP_FILE = "pjsip_rpbx.conf"
DIALPLAN_FILE = "extensions_rpbx.conf"

# Still defined statically in asterisk/config/pjsip.conf (Phase 0). Generating them as well would
# create duplicate sections, so they are skipped until they move to the database (#9).
STATIC_EXTENSIONS = frozenset({"1001", "1002"})

_env = Environment(
    autoescape=False,  # noqa: S701 - Asterisk config, not HTML; every value is validated below
    undefined=StrictUndefined,
    keep_trailing_newline=True,
    trim_blocks=True,
    lstrip_blocks=True,
)


@dataclass(frozen=True)
class RenderedExtension:
    number: str
    display_name: str
    password: str

    def __post_init__(self) -> None:
        # The API validates these on input; check again so a bad row can never inject config.
        if not (self.number.isascii() and self.number.isdigit()):
            raise ValueError(f"invalid extension number {self.number!r}")
        if not self.display_name or any(c in FORBIDDEN_NAME_CHARS for c in self.display_name):
            raise ValueError(f"invalid display name for extension {self.number}")
        if not SIP_PASSWORD_RE.match(self.password):
            raise ValueError(f"invalid SIP password for extension {self.number}")


def _template(name: str):
    source = files("rpbx.asterisk").joinpath("templates", f"{name}.j2").read_text("utf-8")
    return _env.from_string(source)


def render(extensions: Iterable[RenderedExtension]) -> dict[str, str]:
    """Return {file name: content} for all generated files, sorted by extension number."""
    rows = sorted(
        (e for e in extensions if e.number not in STATIC_EXTENSIONS), key=lambda e: int(e.number)
    )
    return {
        PJSIP_FILE: _template(PJSIP_FILE).render(extensions=rows),
        DIALPLAN_FILE: _template(DIALPLAN_FILE).render(extensions=rows),
    }
