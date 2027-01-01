"""ORM models. Import every model module here so Alembic sees all tables."""

from rpbx.models.app_setting import AppSetting
from rpbx.models.audit import AuditLog
from rpbx.models.call_queue import CallQueue
from rpbx.models.call_record import CallRecord
from rpbx.models.call_recording import CallRecording
from rpbx.models.extension import Extension
from rpbx.models.inbound_route import InboundRoute
from rpbx.models.menu import Menu
from rpbx.models.music import Music, MusicTrack
from rpbx.models.outbound_route import OutboundRoute, OutboundRouteTrunk
from rpbx.models.phone import Phone, PhoneAccount
from rpbx.models.queue_event import QueueEvent
from rpbx.models.ring_group import RingGroup
from rpbx.models.role import PanelRole
from rpbx.models.schedule import Schedule
from rpbx.models.sound import Sound
from rpbx.models.survey_follow_up import SurveyFollowUp
from rpbx.models.trunk import Trunk, TrunkType
from rpbx.models.user import Role, User

__all__ = [
    "AppSetting",
    "AuditLog",
    "CallQueue",
    "CallRecord",
    "CallRecording",
    "Extension",
    "InboundRoute",
    "Menu",
    "Music",
    "MusicTrack",
    "OutboundRoute",
    "OutboundRouteTrunk",
    "PanelRole",
    "Phone",
    "PhoneAccount",
    "QueueEvent",
    "RingGroup",
    "Role",
    "Schedule",
    "Sound",
    "SurveyFollowUp",
    "Trunk",
    "TrunkType",
    "User",
]
