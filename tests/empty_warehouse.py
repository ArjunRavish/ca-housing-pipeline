"""Create a warehouse with every raw table present but empty. Used by the dbt step in CI."""

import os
from pathlib import Path

from housing.build import load_raw
from housing.config import Settings
from housing.sources import SOURCES


class EmptySettings(Settings):
    @property
    def warehouse(self) -> Path:
        return Path(os.environ["HOUSING_WAREHOUSE"])


load_raw(EmptySettings(Path("."), None), SOURCES, {})
