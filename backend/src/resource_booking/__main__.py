"""Entry point for `python -m resource_booking`."""

import logging
import sys
import threading

import uvicorn

from pydantic import ValidationError
from pydantic_settings import SettingsError

from resource_booking.application import Settings, create_app
from resource_booking.maintenance import offline
from resource_booking.monitoring import LogFormatter

_logger = logging.getLogger('resource_booking')


def _log_thread_failure(failure: threading.ExceptHookArgs) -> None:
    _logger.critical('Background thread failed', exc_info=failure.exc_value)


def main() -> None:
    """Run one application process with structured logs and no request URLs."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(LogFormatter('%(asctime)s %(levelname)s %(name)s %(message)s'))
    logging.basicConfig(level=logging.INFO, handlers=[handler])
    logging.captureWarnings(True)
    threading.excepthook = _log_thread_failure
    # The interpreter's own traceback output would bypass the redacting formatter.
    try:
        settings = Settings()
        with offline(settings.data_dir):
            uvicorn.run(
                create_app(settings),
                host=settings.host,
                port=settings.port,
                workers=1,
                access_log=False,
                log_config=None,
                # There are no WebSocket routes, and Uvicorn logs their client address and query string.
                ws='none',
            )
    except ValidationError as error:
        # Pydantic messages quote the rejected input, which may be a credential: name the fields only.
        fields = ', '.join('.'.join(map(str, detail['loc'])) for detail in error.errors())
        _logger.critical('Invalid configuration: %s', fields)
        sys.exit(1)
    except SettingsError as error:
        # Names the unparsable setting without its value.
        _logger.critical('Invalid configuration: %s', str(error))
        sys.exit(1)
    except Exception:
        _logger.critical('Service failed', exc_info=True)
        sys.exit(1)


if __name__ == '__main__':
    main()
