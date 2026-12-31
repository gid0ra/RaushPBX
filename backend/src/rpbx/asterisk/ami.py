"""Minimal Asterisk Manager Interface client: one connection per call, or one that listens.

Used for what ARI does not expose: PJSIP contacts (IP, user agent, round-trip time), trunk
registrations, call queue status and calls in progress. AMI listens on 127.0.0.1 only
(asterisk/config/manager.conf.tmpl).
"""

import asyncio
import contextlib
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass


class AmiError(Exception):
    pass


Message = dict[str, str]


def parse_message(block: str) -> Message:
    msg: Message = {}
    for line in block.split("\r\n"):
        key, sep, value = line.partition(":")
        if sep and key and key not in msg:
            msg[key.strip()] = value.strip()
    return msg


@dataclass
class AmiClient:
    host: str
    port: int
    user: str
    password: str
    timeout: float = 5.0

    async def _read_message(self, reader: asyncio.StreamReader) -> Message:
        data = await reader.readuntil(b"\r\n\r\n")
        return parse_message(data.decode("utf-8", errors="replace"))

    @contextlib.asynccontextmanager
    async def _session(
        self, events: str
    ) -> AsyncIterator[tuple[asyncio.StreamReader, asyncio.StreamWriter]]:
        """A connection that is logged in; ``events``: classes of events to get, or off."""
        reader, writer = await asyncio.open_connection(self.host, self.port)
        try:
            banner = await reader.readline()
            if not banner.startswith(b"Asterisk Call Manager"):
                raise AmiError("not an Asterisk manager interface")
            login = {
                "Action": "Login",
                "Username": self.user,
                "Secret": self.password,
                "Events": events,
                "ActionID": "rpbx-login",
            }
            writer.write(_encode(login))
            await writer.drain()
            resp = await self._read_message(reader)
            if resp.get("Response") != "Success":
                raise AmiError("AMI login failed")
            yield reader, writer
        finally:
            writer.close()
            with contextlib.suppress(OSError):
                await writer.wait_closed()

    async def _exchange(self, action: Message) -> list[Message]:
        async with self._session("off") as (reader, writer):
            writer.write(_encode({**action, "ActionID": "rpbx-1"}))
            await writer.drain()
            messages = []
            while True:
                msg = await self._read_message(reader)
                if msg.get("ActionID") != "rpbx-1":
                    continue
                messages.append(msg)
                if msg.get("Response") == "Error" or msg.get("EventList") == "Complete":
                    break
                if msg.get("Response") == "Success" and msg.get("EventList") != "start":
                    break
            writer.write(_encode({"Action": "Logoff"}))
            await writer.drain()
            return messages

    async def listen(self, events: str, react: Callable[[Message], Message | None]) -> None:
        """Every event of these classes to ``react``, and the action it returns to Asterisk, until
        the connection ends."""
        try:
            async with contextlib.AsyncExitStack() as stack:
                async with asyncio.timeout(self.timeout):
                    reader, writer = await stack.enter_async_context(self._session(events))
                while True:
                    try:
                        event = await self._read_message(reader)
                    except asyncio.IncompleteReadError:  # Asterisk stops or restarts
                        return
                    if action := react(event):
                        writer.write(_encode(action))
                        await writer.drain()
        except (OSError, TimeoutError, asyncio.IncompleteReadError) as exc:
            raise AmiError(f"AMI events: {exc.__class__.__name__}") from exc

    async def action(self, action: Message) -> list[Message]:
        try:
            return await asyncio.wait_for(self._exchange(action), self.timeout)
        except AmiError:
            raise
        except (OSError, TimeoutError, asyncio.IncompleteReadError) as exc:
            raise AmiError(f"AMI {action.get('Action')}: {exc.__class__.__name__}") from exc

    async def pjsip_contacts(self) -> list[Message]:
        """ContactList events, one per registered contact."""
        messages = await self.action({"Action": "PJSIPShowContacts"})
        first = messages[0] if messages else {}
        if first.get("Response") == "Error":
            if "no contacts" in first.get("Message", "").lower():
                return []
            raise AmiError(f"PJSIPShowContacts: {first.get('Message', 'error')}")
        return [m for m in messages if m.get("Event") == "ContactList"]

    async def pjsip_registrations(self) -> list[Message]:
        """OutboundRegistrationDetail events, one per trunk registration."""
        messages = await self.action({"Action": "PJSIPShowRegistrationsOutbound"})
        first = messages[0] if messages else {}
        if first.get("Response") == "Error":
            if "no " in first.get("Message", "").lower():
                return []
            raise AmiError(f"PJSIPShowRegistrationsOutbound: {first.get('Message', 'error')}")
        return [m for m in messages if m.get("Event") == "OutboundRegistrationDetail"]

    async def queue_status(self) -> list[Message]:
        """QueueParams, QueueMember and QueueEntry (waiting caller) events of all queues."""
        messages = await self.action({"Action": "QueueStatus"})
        first = messages[0] if messages else {}
        if first.get("Response") == "Error":
            raise AmiError(f"QueueStatus: {first.get('Message', 'error')}")
        return [m for m in messages if m.get("Event") in QUEUE_EVENTS]

    async def channels(self) -> list[Message]:
        """CoreShowChannel events, one per channel (a call has one for each side)."""
        messages = await self.action({"Action": "CoreShowChannels"})
        first = messages[0] if messages else {}
        if first.get("Response") == "Error":
            raise AmiError(f"CoreShowChannels: {first.get('Message', 'error')}")
        return [m for m in messages if m.get("Event") == "CoreShowChannel"]

    async def active_calls(self) -> int:
        messages = await self.action({"Action": "CoreStatus"})
        count = (messages[0] if messages else {}).get("CoreCurrentCalls", "")
        if not count.isdigit():
            raise AmiError("CoreStatus: unexpected answer")
        return int(count)

    async def _voicemail(self, action: Message) -> None:
        messages = await self.action(action)
        first = messages[0] if messages else {}
        if first.get("Response") != "Success":
            raise AmiError(f"{action['Action']}: {first.get('Message', 'error')}")

    async def voicemail_move(
        self, context: str, mailbox: str, folder: str, msg_id: str, to_folder: str
    ) -> None:
        """Move a message between folders (INBOX = new, Old = heard); Asterisk updates MWI."""
        await self._voicemail(
            {
                "Action": "VoicemailMove",
                "Context": context,
                "Mailbox": mailbox,
                "Folder": folder,
                "ID": msg_id,
                "ToFolder": to_folder,
            }
        )

    async def voicemail_remove(self, context: str, mailbox: str, folder: str, msg_id: str) -> None:
        """Delete a message; Asterisk renumbers the folder and updates MWI."""
        await self._voicemail(
            {
                "Action": "VoicemailRemove",
                "Context": context,
                "Mailbox": mailbox,
                "Folder": folder,
                "ID": msg_id,
            }
        )


QUEUE_EVENTS = ("QueueParams", "QueueMember", "QueueEntry")


def _encode(msg: Message) -> bytes:
    return ("".join(f"{k}: {v}\r\n" for k, v in msg.items()) + "\r\n").encode("utf-8")
