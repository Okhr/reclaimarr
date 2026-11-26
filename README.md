# Reclaimarr

A Python CLI tool to automatically manage disk space by intelligently deleting media from a Jellyfin media stack based on watch history, age, and usage patterns.

## Features

- **Intelligent Deletion:** Prioritizes media for deletion based on watch history (never watched, last watched date).
- **Multi-API Integration:** Fetches data from Jellyfin, Jellystat, Jellyseerr, Radarr, and Sonarr for a holistic view of your media.
- **Disk Space Management:** Automatically deletes media to keep disk usage below a configurable target percentage.
- **Safety First:** Includes a `DRY_RUN` mode to preview deletions without affecting your files.
- **Configurable:** Easily configure API endpoints, keys, and deletion thresholds via a `.env` file.
- **Dockerized:** Comes with a `Dockerfile` and `docker-compose.yml` for easy, containerized deployment.

## Prerequisites

- Python 3.12+
- Docker (for containerized deployment)
- Access to a Jellyfin media stack with the following services:
  - Jellyfin
  - Jellystat
  - Jellyseerr
  - Radarr
  - Sonarr

## Deployment

Reclaimarr is designed to run as a long-running container with a built-in scheduler. The easiest way to deploy it is by adding it to your existing media stack's `docker-compose.yml`.

### Docker Compose Example

Here is a sample `docker-compose.yml` configuration for Reclaimarr. You can add this service to your main compose file.

```yaml
version: '3.8'

services:
  reclaimarr:
    image: ghcr.io/okhr/reclaimarr:latest
    container_name: reclaimarr
    restart: on-failure
    environment:
      # --- Required API Settings ---
      # Assumes you are running Reclaimarr in the same Docker network as your other services.
      - JELLYFIN_URL=http://jellyfin:8096
      - JELLYFIN_API_KEY=${JELLYFIN_API_KEY} # Replace with your actual key or variable
      - JELLYSTAT_URL=http://jellystat:3000
      - JELLYSTAT_API_KEY=${JELLYSTAT_API_KEY}
      - JELLYSEERR_URL=http://jellyseerr:5055
      - JELLYSEERR_API_KEY=${JELLYSEERR_API_KEY}
      - RADARR_URL=http://radarr:7878
      - RADARR_API_KEY=${RADARR_API_KEY}
      - SONARR_URL=http://sonarr:8989
      - SONARR_API_KEY=${SONARR_API_KEY}
      
      # --- Optional second instances (4K) ---
      # - RADARR_4K_URL=http://radarr-4k:7878
      # - RADARR_4K_API_KEY=${RADARR_4K_API_KEY}
      # - SONARR_4K_URL=http://sonarr-4k:8989
      # - SONARR_4K_API_KEY=${SONARR_4K_API_KEY}

      # --- Required Path ---
      - MEDIA_PATH=/media

      # --- Optional Settings ---
      - TARGET_USAGE=80
      - MIN_AGE_DAYS=90
      - DRY_RUN=true
      - JELLYFIN_PROTECT_USERS=alice # Favorites of these Jellyfin users are never deleted ("*" = everyone)
      - SIZE_WEIGHT=0.5 # Weight of the size in the deletion score (0 = ignore the size)
      - VERBOSE=false
      - CRON_SCHEDULE="0 3 * * *" # Runs every day at 3 AM. If blank, runs once.
    volumes:
      # Keeps the playback record count of the last run (guard against a wiped Jellystat).
      - ./reclaimarr:/data
      # Mount your media library. This path must match the one used by your other services.
      # Example: /srv/media on your host machine.
      - /srv/media:/media
```

### Running the Service

The `restart: on-failure` policy is used to ensure the container behaves correctly in both modes:
- **With `CRON_SCHEDULE`:** The container runs continuously as a service. If it ever crashes, Docker will restart it.
- **Without `CRON_SCHEDULE`:** The script runs once and exits cleanly. The `on-failure` policy ensures Docker will **not** restart it, allowing it to act as a one-off task.

To start the service, create a `.env` file for your secrets and run:
```bash
docker-compose up -d
```
The container will start in the background. You can view its logs with `docker-compose logs -f reclaimarr`.

### Important Considerations

#### Network Shares and Snapshots

If your media library sits on a snapshotting filesystem (ZFS, Btrfs), deleted files stay held by the snapshots that contain them and their space does not come back.

Reclaimarr reads the real disk usage after every deletion. When the space of a deleted item has not come back after two minutes, it stops the run instead of deleting more for nothing. The simplest setup is to keep the media dataset out of your snapshot tasks.

#### Playback history guard

Everything is ranked on the Jellystat playback history, so a wiped or out of sync Jellystat would make the whole library look never watched. A run deletes nothing when Jellystat returns no record, has recorded nothing for 30 days, matches no item of the library, or holds less than half the records of the previous run. The count of the previous run is kept in `STATE_FILE` (default `/data/state.json`): mount `/data` on a volume to keep it across container recreations, and remove the file to accept a new baseline.

## Deletion Algorithm

1.  **Favorites:** what the users of `JELLYFIN_PROTECT_USERS` flagged as favorite is never deleted.
2.  **Idle time:** an item is eligible once it has had no activity for `MIN_AGE_DAYS` (default: 90). The last activity is the most recent of the date it was added (for a series, the date of its most recent episode) and the last time anyone watched it.
3.  **Score:** `idle_days * size_gb ** SIZE_WEIGHT` (default weight: 0.5). The longer untouched and the bigger, the sooner it goes. `SIZE_WEIGHT=0` ignores the size.

Items are deleted by descending score, through Radarr and Sonarr, until the disk usage of the media library drops below `TARGET_USAGE`. A deleted item is also cleared from Jellyseerr, so that it can be requested again.

### Several versions of a title

With a second Radarr or Sonarr (`RADARR_4K_*`, `SONARR_4K_*`), each Jellyfin file is attached to the instance that owns its folder, so the paths must be the same in Jellyfin and in Radarr/Sonarr. The 1080p and the 4K of a title are two separate candidates with their own size, sharing playbacks and favorites: watching either one counts for both. Jellyseerr is cleared once the last version is gone. An item that cannot be attached to exactly one entry is never deleted.

## Configuration

All configuration is handled via the `.env` file. Copy the `.env.example` to `.env` and fill in the values for your environment.

### Required API Settings
```
# Jellyfin
JELLYFIN_URL=http://your-jellyfin-url:8096
JELLYFIN_API_KEY=your-jellyfin-api-key

# Jellystat
JELLYSTAT_URL=http://your-jellystat-url:3791
JELLYSTAT_API_KEY=your-jellystat-api-key

# Jellyseerr
JELLYSEERR_URL=http://your-jellyseerr-url:5055
JELLYSEERR_API_KEY=your-jellyseerr-api-key

# Radarr
RADARR_URL=http://your-radarr-url:7878
RADARR_API_KEY=your-radarr-api-key

# Sonarr
SONARR_URL=http://your-sonarr-url:8989
SONARR_API_KEY=your-sonarr-api-key
```

### Deletion & Scheduler Settings
```
# The target disk usage percentage (e.g., 80 for 80%).
TARGET_USAGE=80
# The minimum age in days before a media item can be deleted.
MIN_AGE_DAYS=90
# The path to your media library inside the Docker container.
MEDIA_PATH=/media
# Set to "true" to run in dry-run mode (no files deleted), or "false" to perform deletions.
DRY_RUN=true
# Jellyfin users (comma separated, or "*") whose favorites are never deleted. A favorite movie, series,
# season or episode protects the whole movie or series. Unknown user or API error: nothing is deleted.
JELLYFIN_PROTECT_USERS=
# Set to "true" for verbose logging.
VERBOSE=false
# A cron-style string to schedule runs (e.g., "0 3 * * *"). If blank, runs once.
CRON_SCHEDULE="0 3 * * *"
