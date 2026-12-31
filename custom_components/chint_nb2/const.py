"""Constants for the CHINT NB2 integration."""

from typing import Final

DOMAIN: Final = "chint_nb2"
MANUFACTURER: Final = "CHINT"

CONF_SERIAL: Final = "serial"

SUBENTRY_SCHEDULE: Final = "schedule"
CONF_BREAKER: Final = "breaker"
CONF_ACTION: Final = "action"
CONF_TIME: Final = "time"
CONF_WEEKDAYS: Final = "weekdays"
CONF_ENABLED: Final = "enabled"

DEFAULT_SCAN_INTERVAL: Final = 30
MIN_SCAN_INTERVAL: Final = 10
MAX_SCAN_INTERVAL: Final = 600

# Only reachable from the Wi-Fi network of the gateway in configuration mode.
GATEWAY_SETUP_URL: Final = "http://192.168.4.1"
