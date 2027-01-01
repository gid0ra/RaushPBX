from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship, validates

from rpbx.db import Base


class PhoneAccount(Base):
    """One extension on a desk phone. ``position`` is the phone's account or line, from 1; there may
    be gaps. An extension is on at most one phone (checked at the commit, so that two accounts of a
    phone can change places)."""

    __tablename__ = "phone_accounts"
    __table_args__ = (
        UniqueConstraint(
            "extension",
            name="uq_phone_accounts_extension",
            deferrable=True,
            initially="DEFERRED",
        ),
        CheckConstraint("position >= 1", name="ck_phone_accounts_position"),
    )

    phone_id: Mapped[int] = mapped_column(
        ForeignKey("phones.id", ondelete="CASCADE"), primary_key=True
    )
    position: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=False)
    extension: Mapped[str] = mapped_column(String(8), nullable=False)


class Phone(Base):
    """A desk phone known by its MAC address, of a vendor whose config template RaushPBX has
    (rpbx.phones.VENDORS), with one extension or several (``accounts``)."""

    __tablename__ = "phones"

    id: Mapped[int] = mapped_column(primary_key=True)
    # 12 lowercase hex digits, no separators.
    mac: Mapped[str] = mapped_column(String(12), unique=True, nullable=False)
    vendor: Mapped[str] = mapped_column(String(16), nullable=False)
    model: Mapped[str] = mapped_column(String(32), nullable=False, server_default="")
    # Extension of account 1. The same as in ``accounts``: setting it changes that row too.
    extension: Mapped[str | None] = mapped_column(String(8), unique=True, nullable=True)
    accounts: Mapped[list[PhoneAccount]] = relationship(
        lazy="selectin",
        order_by=PhoneAccount.position,
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    label: Mapped[str] = mapped_column(String(64), nullable=False, server_default="")
    # Cisco 79xx: the firmware load the phone should run (it fetches the files over TFTP from
    # RPBX_DATA_DIR/tftp). Empty = keep the phone's firmware.
    firmware: Mapped[str] = mapped_column(String(64), nullable=False, server_default="")
    # Provisioning link /p/<token>/ (rpbx.provisioning): the token encrypted for the panel,
    # and its SHA-256 for lookup. No token = no link.
    prov_token_enc: Mapped[str | None] = mapped_column(Text)
    prov_token_hash: Mapped[str | None] = mapped_column(String(64), unique=True)
    prov_fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    prov_fetched_ip: Mapped[str | None] = mapped_column(String(45))
    # What the file fetched last had in it: a keyed fingerprint of its account settings
    # (rpbx.phone_refresh; no password can be read from it) and its extensions.
    prov_fetched_mark: Mapped[str | None] = mapped_column(String(80))
    prov_fetched_extensions: Mapped[list[str] | None] = mapped_column(JSONB)
    # Positions of all accounts its files ever had: one that is no longer in use is written as
    # switched off and empty. An account someone entered on the phone by hand is left alone.
    prov_given_accounts: Mapped[list[int] | None] = mapped_column(JSONB)
    # Password of the phone's own web page (rpbx.web_password); empty = the default for all phones,
    # or none. web_password_fetched = the set time of the password in the file fetched last.
    web_password_enc: Mapped[str | None] = mapped_column(Text)
    web_password_set_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    web_password_fetched: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    def _put(self, position: int, number: str | None) -> None:
        row = next((a for a in self.accounts if a.position == position), None)
        if number is None:
            if row is not None:
                self.accounts.remove(row)
        elif row is not None:
            row.extension = number
        else:
            self.accounts.append(PhoneAccount(position=position, extension=number))

    @validates("extension")
    def _first_account(self, _key: str, number: str | None) -> str | None:
        self._put(1, number)
        return number

    def set_accounts(self, numbers: Sequence[str | None]) -> None:
        """Extensions by position; None = the account is not in use."""
        self.extension = numbers[0] if numbers else None
        last = max([len(numbers), *(a.position for a in self.accounts)])
        for position in range(2, last + 1):
            self._put(position, numbers[position - 1] if position <= len(numbers) else None)

    @property
    def by_position(self) -> list[str | None]:
        """What set_accounts takes, without empty accounts at the end."""
        used = {a.position: a.extension for a in self.accounts}
        return [used.get(i) for i in range(1, max(used, default=0) + 1)]

    @property
    def numbers(self) -> list[str]:
        """The extensions of the accounts in use."""
        return [n for n in self.by_position if n]
