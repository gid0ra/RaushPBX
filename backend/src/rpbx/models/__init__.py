"""ORM models. Import every model module here so Alembic sees all tables."""

from rpbx.models.app_setting import AppSetting

__all__ = ["AppSetting"]
