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

# Commute (Pendelstrecke) entries
CONF_KIND = "kind"
KIND_COMMUTE = "commute"
CONF_ORIGIN_ID = "origin_id"
CONF_ORIGIN_NAME = "origin_name"
CONF_ORIGIN_TYPE = "origin_type"
CONF_DESTINATION_ID = "destination_id"
CONF_DESTINATION_NAME = "destination_name"
CONF_DESTINATION_TYPE = "destination_type"
CONF_ACCESS_TIME = "access_time"
CONF_CONNECTIONS = "connections"
CONF_LEAD_TIME = "lead_time"
CONF_WINDOW_DAYS = "window_days"
CONF_WINDOW_START = "window_start"
CONF_WINDOW_END = "window_end"
CONF_IDLE_INTERVAL = "idle_interval"

DEFAULT_COMMUTE_SCAN_INTERVAL = 120
MIN_SCAN_INTERVAL_NO_WINDOW = 600
DEFAULT_CONNECTIONS = 3
DEFAULT_LEAD_TIME = 2
DEFAULT_ACCESS_TIME_STOP = 3
DEFAULT_IDLE_INTERVAL = 0
MIN_IDLE_INTERVAL = 300
COMMUTE_ORIGIN_TYPES = ("stop", "address", "poi")

# Keep showing the last good data this long when the API hiccups.
STALE_AFTER_SECONDS = 300

CARD_URL = "/vrr_live/vrr-live-card.js"
