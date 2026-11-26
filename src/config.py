import os
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()


class ConfigError(Exception):
    """Custom exception for missing configuration."""
    pass


def get_env_variable(var_name: str, default: str | None = None) -> str:
    """Get an environment variable or return a default value."""
    value = os.getenv(var_name)
    if value is None:
        if default is not None:
            return default
        raise ConfigError(f"Required environment variable '{var_name}' not found. Please set it in your .env file.")
    return value


# --- Jellyfin Configuration ---
JELLYFIN_URL = get_env_variable("JELLYFIN_URL")
JELLYFIN_API_KEY = get_env_variable("JELLYFIN_API_KEY")

# Jellyfin usernames (comma separated, or "*" for every user) whose favorites are never deleted.
# A favorite on a movie, a series, a season or an episode protects the whole movie or series. Empty = off.
JELLYFIN_PROTECT_USERS = [u.strip() for u in get_env_variable("JELLYFIN_PROTECT_USERS", "").split(",") if u.strip()]

# --- Jellystat Configuration ---
JELLYSTAT_URL = get_env_variable("JELLYSTAT_URL")
JELLYSTAT_API_KEY = get_env_variable("JELLYSTAT_API_KEY")

# --- Jellyseerr Configuration ---
JELLYSEERR_URL = get_env_variable("JELLYSEERR_URL")
JELLYSEERR_API_KEY = get_env_variable("JELLYSEERR_API_KEY")

# --- Radarr Configuration ---
RADARR_URL = get_env_variable("RADARR_URL")
RADARR_API_KEY = get_env_variable("RADARR_API_KEY")

# --- Sonarr Configuration ---
SONARR_URL = get_env_variable("SONARR_URL")
SONARR_API_KEY = get_env_variable("SONARR_API_KEY")

# --- Optional second instances (4K), same roles as above ---
RADARR_4K_URL = get_env_variable("RADARR_4K_URL", "")
RADARR_4K_API_KEY = get_env_variable("RADARR_4K_API_KEY", "")
SONARR_4K_URL = get_env_variable("SONARR_4K_URL", "")
SONARR_4K_API_KEY = get_env_variable("SONARR_4K_API_KEY", "")

# name -> (url, api key) of every configured instance
RADARR_INSTANCES = {"radarr": (RADARR_URL, RADARR_API_KEY)}
if RADARR_4K_URL and RADARR_4K_API_KEY:
    RADARR_INSTANCES["radarr-4k"] = (RADARR_4K_URL, RADARR_4K_API_KEY)
SONARR_INSTANCES = {"sonarr": (SONARR_URL, SONARR_API_KEY)}
if SONARR_4K_URL and SONARR_4K_API_KEY:
    SONARR_INSTANCES["sonarr-4k"] = (SONARR_4K_URL, SONARR_4K_API_KEY)

# --- Media Path ---
MEDIA_PATH = get_env_variable("MEDIA_PATH")

# --- Deletion Settings ---
TARGET_USAGE = int(get_env_variable("TARGET_USAGE", "80"))
MIN_AGE_DAYS = int(get_env_variable("MIN_AGE_DAYS", "90"))
DRY_RUN = get_env_variable("DRY_RUN", "true").lower() in ('true', '1', 'yes')
VERBOSE = get_env_variable("VERBOSE", "false").lower() in ('true', '1', 'yes')

# Weight of the size in the deletion score: 0 ignores it, 1 makes a 4x bigger item 4x more likely to go.
SIZE_WEIGHT = float(get_env_variable("SIZE_WEIGHT", "0.5"))

# Where the playback record count of the last run is kept (guard against a wiped Jellystat). Empty = no memory.
STATE_FILE = get_env_variable("STATE_FILE", "/data/state.json")

# --- Scheduler Settings ---
# A cron-style string to schedule runs (e.g., "0 3 * * *" for 3 AM daily).
# If not set, the script will run only once.
CRON_SCHEDULE = get_env_variable("CRON_SCHEDULE", None)


if __name__ == '__main__':
    # A simple check to print the loaded configuration for verification
    print("--- Configuration Loaded ---")
    print(f"JELLYFIN_URL: {JELLYFIN_URL}")
    print(f"JELLYSTAT_URL: {JELLYSTAT_URL}")
    print(f"JELLYSEERR_URL: {JELLYSEERR_URL}")
    print(f"RADARR_URL: {RADARR_URL}")
    print(f"SONARR_URL: {SONARR_URL}")
    print(f"MEDIA_PATH: {MEDIA_PATH or 'Not Set'}")
    print(f"JELLYFIN_PROTECT_USERS: {JELLYFIN_PROTECT_USERS or 'Not Set'}")
    print("--- Deletion Settings ---")
    print(f"TARGET_USAGE: {TARGET_USAGE}%")
    print(f"MIN_AGE_DAYS: {MIN_AGE_DAYS}")
    print(f"DRY_RUN: {DRY_RUN}")
    print(f"VERBOSE: {VERBOSE}")
    print("--- Scheduler Settings ---")
    print(f"CRON_SCHEDULE: {CRON_SCHEDULE or 'Not Set'}")
    print("--------------------------")
