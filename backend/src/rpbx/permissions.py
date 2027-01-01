"""What each user may do. One table for both sides: the API asks for a permission on every route
(``rpbx.auth.deps.require``), and the panel gets the user's list from ``/api/auth/me`` to build its
menu, pages and buttons. The panel's list is for comfort only; the API decides.

A permission is ``<area>.view`` (read) or ``<area>.manage`` (change, and read what is secret).
Recordings of calls have three of their own: they are more private than anything else here."""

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
        "reports.view",  # call records
        "settings.view",  # settings that other pages show, without secrets
        *(f"{area}.view" for area in AREAS),
    }
)
MANAGE = frozenset(
    {
        "system.manage",  # settings, backups, updates, certificate, networks
        *(f"{area}.manage" for area in AREAS),
    }
)
RECORDINGS = frozenset({"recordings.listen", "recordings.download", "recordings.delete"})
ALL = VIEW | MANAGE | RECORDINGS

# The operator is read-only (see "Product decisions" in CLAUDE.md).
ROLES: dict[str, frozenset[str]] = {"admin": ALL, "operator": VIEW}
