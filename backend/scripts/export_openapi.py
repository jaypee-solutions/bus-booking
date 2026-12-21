"""Export the browser contract without a running service or operator credentials."""

import json

from pathlib import Path
from tempfile import TemporaryDirectory

from resource_booking.application import Settings, create_app

with TemporaryDirectory() as directory:
    settings = Settings(data_dir=Path(directory), pocket_id=None, frontend_dir=None)
    print(json.dumps(create_app(settings).openapi()))
