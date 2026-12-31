"""The sentence "all agents are busy" once for each caller, before the first position in a queue.

Asterisk has no place for a sound that plays only once there. So a caller enters the queue with
the language code ``<voice>_first``: in its folder (rpbx.prompt_files.publish_first) the
announcement of the position begins with this sentence. Asterisk starts the music when the caller
enters, and again after each announcement: at the second start this module changes the code to
``<voice>_queue``.
When it is not running, the caller hears the sentence again with the next position, nothing worse.
"""

import asyncio
import logging

from rpbx.asterisk.ami import AmiClient, AmiError, Message
from rpbx.voices import FIRST_SUFFIX, QUEUE_SUFFIX

log = logging.getLogger(__name__)

RETRY_SECONDS = 5


class FirstPosition:
    """Which callers have heard their first position."""

    def __init__(self) -> None:
        # {call id: where it waits}, from the first start of the music on.
        self.waiting: dict[str, str] = {}

    def __call__(self, event: Message) -> Message | None:
        """The action to send for this event."""
        call = event.get("Uniqueid", "")
        if event.get("Event") == "Hangup":
            self.waiting.pop(call, None)
            return None
        if event.get("Event") != "MusicOnHoldStart":
            return None
        language, queue = event.get("Language", ""), event.get("Context", "")
        if not language.endswith(FIRST_SUFFIX):
            self.waiting.pop(call, None)
            return None
        if self.waiting.get(call) != queue:
            self.waiting[call] = queue
            return None
        del self.waiting[call]
        return {
            "Action": "Setvar",
            "Channel": event.get("Channel", ""),
            "Variable": "CHANNEL(language)",
            "Value": language.removesuffix(FIRST_SUFFIX) + QUEUE_SUFFIX,
        }


async def first_position_loop(client: AmiClient) -> None:
    warned = False
    while True:
        try:
            await client.listen("call", FirstPosition())
        except AmiError as exc:
            if not warned:  # once, not every few seconds while Asterisk is away
                log.warning("queue announcements: %s", exc)
            warned = True
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("queue announcements: listening to Asterisk failed")
        else:
            warned = False
        await asyncio.sleep(RETRY_SECONDS)
