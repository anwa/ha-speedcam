"""Constants for the Speedcam integration."""

from datetime import timedelta
from typing import Final

DOMAIN: Final = "speedcam"

DEFAULT_PORT: Final = 8020
DEFAULT_SCAN_INTERVAL: Final = 5
MIN_SCAN_INTERVAL: Final = 2
MAX_SCAN_INTERVAL: Final = 60

# Polls in a row that may fail before the entities become unavailable.
MAX_FAILED_POLLS: Final = 3

# Older cars are not reported any more, e.g. after an outage.
MAX_EVENT_AGE: Final = timedelta(minutes=5)

DIRECTIONS: Final = ("to_left", "to_right")
# A car whose direction the speedcam does not know is still reported.
UNKNOWN_DIRECTION: Final = "unknown_direction"

# From (included) and to (not included), as in the statistics of the speedcam.
SPEED_CLASSES: Final = {
    "below_30": (0, 30),
    "30_to_40": (30, 40),
    "40_to_50": (40, 50),
    "50_to_60": (50, 60),
    "60_to_70": (60, 70),
    "from_70": (70, float("inf")),
}
