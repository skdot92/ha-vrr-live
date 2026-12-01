"""Constants for VRR Live."""

DOMAIN = "vrr_live"

CONF_STOP_ID = "stop_id"
CONF_STOP_NAME = "stop_name"
CONF_DIRECTIONS = "directions"  # stable ids of stop sides, e.g. de:05914:2040:0:2
CONF_NUMBER = "number"
CONF_LINES = "lines"
CONF_PRODUCTS = "products"
CONF_DESTINATIONS = "destinations"
CONF_EXCLUDE_DESTINATIONS = "exclude_destinations"
CONF_PLATFORMS = "platforms"  # legacy (v0.1 free text), still honoured
CONF_OFFSET = "offset"
CONF_SCAN_INTERVAL = "scan_interval"
CONF_HIDE_CANCELLED = "hide_cancelled"
CONF_DELAY_THRESHOLD = "delay_threshold"

DEFAULT_NUMBER = 6
DEFAULT_OFFSET = 0
DEFAULT_SCAN_INTERVAL = 60
MIN_SCAN_INTERVAL = 60
DEFAULT_DELAY_THRESHOLD = 5

# Keep showing the last good data this long when the API hiccups.
STALE_AFTER_SECONDS = 300

CARD_URL = "/vrr_live/vrr-live-card.js"
