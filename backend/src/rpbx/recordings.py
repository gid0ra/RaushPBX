"""Prepare a speaker's recording for the telephone: same loudness, no silence at the ends.

It works on 8 kHz, 16 bit, mono. Loudness is the mean power of the parts with sound, in dB below
full scale. That is right for a word of a third of a second too, where the usual measure for
broadcasting (LUFS) has too little to work with. The packages of RaushPBX have the same level.
What looks wrong is only reported.
"""

import math
import sys
from array import array
from dataclasses import dataclass

RATE = 8000
FRAME = RATE // 100  # 10 ms
TARGET_DB = -20.2
PEAK_DB = -1.0
LEAD_MS, TAIL_MS = 40, 60
FADE_MS = 5
# Sound is what is less than this below the loudest part, but never a hiss like that.
RANGE_DB = 30.0
FLOOR_DB = -55.0
# The same steady noise at both ends (200 ms, changes less than this) is the room, not a word.
STEADY_DB, ABOVE_ROOM_DB = 10.0, 6.0
EDGE = 20

QUIET_DB = -40.0
NOISE_DISTANCE_DB = 25.0
FULL_SCALE = 32_000
CLIPPED_SHARE = 0.001


@dataclass(frozen=True)
class Report:
    duration_ms: int
    level_db: float
    problems: tuple[str, ...]


def _db(power: float) -> float:
    return 10 * math.log10(power) if power > 0 else -120.0


def samples(pcm: bytes) -> array:
    out = array("h")
    out.frombytes(pcm[: len(pcm) // 2 * 2])
    if sys.byteorder == "big":
        out.byteswap()
    return out


def _bytes(audio: array) -> bytes:
    if sys.byteorder == "big":
        audio = array("h", audio)
        audio.byteswap()
    return audio.tobytes()


def _powers(audio: array) -> list[float]:
    return [
        sum(x * x for x in audio[i : i + FRAME]) / FRAME / 32768**2
        for i in range(0, len(audio) - FRAME + 1, FRAME)
    ]


def _loud(powers: list[float]) -> list[int]:
    """The frames with sound; empty for silence."""
    top = _db(max(powers, default=0.0))
    limit = max(top - RANGE_DB, FLOOR_DB)
    room = [_db(power) for power in powers[:EDGE] + powers[-EDGE:]]
    if len(powers) > 3 * EDGE and max(room) - min(room) < STEADY_DB and max(room) < top - 12:
        limit = max(limit, max(room) + ABOVE_ROOM_DB)
    return [i for i, power in enumerate(powers) if _db(power) > limit]


def examine(audio: array, usual_ms: int | None = None) -> Report:
    """``usual_ms``: length of the same words in the package, without silence at the ends."""
    powers = _powers(audio)
    loud = _loud(powers)
    duration = round(len(audio) * 1000 / RATE)
    if not loud:
        return Report(duration, -120.0, ("silent",))
    level = _db(sum(powers[i] for i in loud) / len(loud))
    first, last = loud[0], loud[-1]
    # Room noise is what is heard before and after the words.
    around = powers[: max(first - 2, 0)] + powers[last + 3 :]
    problems = []
    if level < QUIET_DB:
        problems.append("quiet")
    if sum(abs(x) >= FULL_SCALE for x in audio) > max(CLIPPED_SHARE * len(audio), 8):
        problems.append("distorted")
    if len(around) >= 10 and level - _db(sum(around) / len(around)) < NOISE_DISTANCE_DB:
        problems.append("noisy")
    # A word that is not cut begins and ends softly.
    if _db(max(powers[0], powers[-1])) > level - 10:
        problems.append("cut_off")
    if usual_ms:
        length = (last - first + 1) * 10
        if length > 2 * usual_ms + 300:
            problems.append("long")
        elif length < usual_ms / 2 - 50:
            problems.append("short")
    return Report(duration, round(level, 1), tuple(problems))


def spoken_ms(audio: array) -> int:
    loud = _loud(_powers(audio))
    return (loud[-1] - loud[0] + 1) * 10 if loud else 0


def prepare(audio: array) -> array:
    """The ends cut to a short, equal rest, and the usual loudness. Pauses inside stay."""
    powers = _powers(audio)
    loud = _loud(powers)
    if not loud:
        return audio
    per_ms = RATE // 1000
    start = max(loud[0] * FRAME - LEAD_MS * per_ms, 0)
    end = min((loud[-1] + 1) * FRAME + TAIL_MS * per_ms, len(audio))
    cut = audio[start:end]
    level = _db(sum(powers[i] for i in loud) / len(loud))
    peak = max(max(cut), -min(cut), 1)
    gain = min(10 ** ((TARGET_DB - level) / 20), 32768 * 10 ** (PEAK_DB / 20) / peak)
    fade = min(FADE_MS * per_ms, len(cut) // 2)
    out = array("h", bytes(2 * len(cut)))
    for i, x in enumerate(cut):
        edge = min(i + 1, len(cut) - i)
        out[i] = round(x * gain * (edge / fade if edge < fade else 1.0))
    return out


def to_pcm(audio: array) -> bytes:
    return _bytes(audio)
