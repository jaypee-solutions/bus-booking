"""Entry point for `python -m resource_booking`."""

import logging
import sys

import uvicorn

from pythonjsonlogger.json import JsonFormatter

from resource_booking.application import Settings, create_app


def main() -> None:
    """Run one application process with structured logs and no request URLs."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter('%(asctime)s %(levelname)s %(name)s %(message)s'))
    logging.basicConfig(level=logging.INFO, handlers=[handler])
    settings = Settings()
    uvicorn.run(
        create_app(settings),
        host=settings.host,
        port=settings.port,
        workers=1,
        access_log=False,
        log_config=None,
    )


if __name__ == '__main__':
    main()
