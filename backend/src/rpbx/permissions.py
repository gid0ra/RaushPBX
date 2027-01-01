"""What each user may do. One table for both sides: the API asks for a permission on every route
(``rpbx.auth.deps.require``), and the panel gets the user's list from ``/api/auth/me`` to build its
menu, pages and buttons. The panel's list is for comfort only; the API decides.

A permission is ``<section>.view`` (read) or ``<section>.manage`` (change). What is secret has
permissions of its own (``SECRETS``): "change" does not bring them. The system settings are split
by subject. ``ADMIN_ONLY`` cannot be given to a role that an admin makes (``rpbx.roles``).

A permission that a later version adds belongs to ``admin`` alone until somebody gives it."""

from collections.abc import Iterable

AREAS = (
    "extensions",
    "phones",
    "trunks",
    "routes",
    "menus",
    "groups",
    "queues",
    "voicemail",
    "sounds",
    "hours",
)

VIEW = frozenset(
    {
        "dashboard.view",  # live state of the phone system
        "reports.view",  # call records and reports
        "settings.view",  # the settings below, without secrets
        *(f"{area}.view" for area in AREAS),
    }
)
MANAGE = frozenset(
    {
        "reports.manage",  # marks on calls: "call back" after a low score
        *(f"{area}.manage" for area in AREAS),
    }
)
SECRETS = frozenset(
    {
        "extensions.secrets",  # SIP passwords and voicemail PINs
        "phones.secrets",  # settings files and links of phones (they hold SIP passwords)
        "trunks.secrets",  # passwords at the providers
        "voicemail.listen",
    }
)
SYSTEM = frozenset(
    {
        "system.settings",  # state, calls and phones
        "system.network",  # networks, address and certificate
        "system.backups",
        "system.update",
        "users.manage",  # users and roles
    }
)
ADMIN_ONLY = frozenset(
    {
        # Whoever knows the pass phrase of a backup can read everything in it, and a restore
        # replaces everything, users too.
        "backups.restore",
        # Calls are more private than anything else here.
        "recordings.settings",
        "recordings.listen",
        "recordings.download",
        "recordings.delete",
    }
)
GRANTABLE = VIEW | MANAGE | SECRETS | SYSTEM
ALL = GRANTABLE | ADMIN_ONLY

# These two cannot be changed. The operator is read-only ("Product decisions" in CLAUDE.md).
ROLES: dict[str, frozenset[str]] = {"admin": ALL, "operator": VIEW}


def complete(permissions: Iterable[str]) -> frozenset[str]:
    """With what each of them needs: who changes a section, or sees its secrets, sees it too."""
    out = set(permissions)
    for permission in tuple(out):
        area, _, what = permission.partition(".")
        if area == "system":
            out.add("settings.view")
        elif what != "view" and f"{area}.view" in VIEW:
            out.add(f"{area}.view")
    return frozenset(out)


def of_role(key: str, stored: Iterable[str]) -> frozenset[str]:
    """What a role may do. ``stored`` counts only for a role that an admin made."""
    if key in ROLES:
        return ROLES[key]
    return complete(GRANTABLE.intersection(stored))
