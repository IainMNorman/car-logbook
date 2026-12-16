"""Constants for Car Logbook."""

DOMAIN = "car_logbook"

CONF_NAME = "name"
CONF_IGNITION = "ignition_entity"
CONF_ODOMETER = "odometer_entity"
CONF_FUEL = "fuel_entity"
CONF_TRACKER = "tracker_entity"
CONF_TANK = "tank_litres"
CONF_FALLBACK_PRICE = "fallback_price_ppl"
CONF_IGNITION_ON_ABOVE = "ignition_on_above"
CONF_END_DELAY = "end_delay_seconds"
CONF_AWAY_END_DELAY = "away_end_delay_seconds"
CONF_FILLUP_THRESHOLD = "fillup_threshold_pct"
CONF_CLIENT_ID = "fuel_finder_client_id"
CONF_CLIENT_SECRET = "fuel_finder_client_secret"
CONF_FUEL_TYPE = "fuel_type"
CONF_RADIUS = "station_radius_m"
CONF_LEASE = "lease_enabled"

DEFAULT_NAME = "Car"
DEFAULT_TANK = 50.0
DEFAULT_FALLBACK_PRICE = 145.0
DEFAULT_IGNITION_ON_ABOVE = 1
DEFAULT_END_DELAY = 300
DEFAULT_AWAY_END_DELAY = 2700
DEFAULT_FILLUP_THRESHOLD = 5
DEFAULT_FUEL_TYPE = "E10"
DEFAULT_RADIUS = 400

FUEL_TYPES = ["E10", "E5", "B7_STANDARD", "B7_PREMIUM", "B10", "HVO"]

FILLUP_WINDOW_SECONDS = 300
ODOMETER_SETTLE_SECONDS = 300
MIN_JOURNEY_MILES = 0.1
NEARBY_COUNT = 5
NEARBY_REFRESH_SECONDS = 15 * 60
NEARBY_MIN_MOVE_M = 300
RELABEL_DELAY_SECONDS = 10

STORAGE_VERSION = 1
SIGNAL_UPDATED = f"{DOMAIN}_updated_" + "{}"

EVENT_JOURNEY = f"{DOMAIN}_journey_recorded"
EVENT_FILLUP = f"{DOMAIN}_fillup_recorded"

PURPOSES = ["private", "business", "commute"]

LEASE_YEARS = 3
LEASE_DEFAULTS = {
    "start_odometer": 0.0,
    "annual_allowance": 15000.0,
    "tier1_rate": 12.0,
    "tier1_limit": 18000.0,
    "tier2_rate": 24.0,
    "projection_days": 30.0,
}
