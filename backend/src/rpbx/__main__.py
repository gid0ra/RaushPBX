"""Entry point: ``rpbx-api`` / ``python -m rpbx``."""

import uvicorn

from rpbx.config import get_settings


def main() -> None:
    settings = get_settings()
    uvicorn.run(
        "rpbx.main:create_app",
        factory=True,
        host=settings.api_host,
        port=settings.api_port,
        log_level=settings.log_level,
        proxy_headers=False,
    )


if __name__ == "__main__":
    main()
