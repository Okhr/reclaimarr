from datetime import datetime, timedelta, timezone
from ..config import SIZE_WEIGHT
from ..models.media import Media
from ..utils.logger import setup_logger

logger = setup_logger()


class MediaAnalyzer:
    """
    Analyzes and sorts media based on deletion priority rules.
    """

    def __init__(self, min_age_days: int):
        """
        Initializes the MediaAnalyzer.

        Args:
            min_age_days (int): The minimum age in days for a media item to be considered for deletion.
        """
        if min_age_days < 0:
            raise ValueError("Minimum age must be a non-negative number.")
        self.min_age_days = min_age_days
        logger.info(f"MediaAnalyzer initialized with a minimum media age of {min_age_days} days.")

    def analyze_and_sort(self, media_list: list[Media]) -> list[Media]:
        """
        Keeps what may be deleted and sorts it, first to go first.

        An item is eligible when it is not a favorite, has files, and has had no activity
        (added or watched) for min_age_days. Its score is idle_days * size_gb ** SIZE_WEIGHT:
        the longer untouched and the bigger, the sooner it goes.
        """
        logger.info("Starting media analysis and sorting...")
        now = datetime.now(timezone.utc)

        protected = [m for m in media_list if m.protected]
        if protected:
            logger.info(f"{len(protected)} items protected by Jellyfin favorites, excluded from deletion.")

        eligible = []
        for media in media_list:
            if media.protected or not media.arr_id or not media.file_size or not media.last_activity:
                continue
            media.idle_days = (now - media.last_activity).total_seconds() / 86400
            if media.idle_days < self.min_age_days:
                continue
            media.score = media.idle_days * (media.file_size / 1024**3) ** SIZE_WEIGHT
            eligible.append(media)

        eligible.sort(key=lambda m: m.score, reverse=True)
        logger.info(f"Analysis complete. {len(eligible)} of {len(media_list)} media items are eligible for deletion.")
        return eligible


if __name__ == '__main__':
    from ..models.media import Movie

    now = datetime.now(timezone.utc)
    items = [
        Movie("a", "Recent", now - timedelta(days=10), 20 * 1024**3),
        Movie("b", "Old and small", now - timedelta(days=900), 2 * 1024**3),
        Movie("c", "Old and big", now - timedelta(days=900), 40 * 1024**3),
        Movie("d", "Favorite", now - timedelta(days=900), 40 * 1024**3, protected=True),
    ]
    for m in MediaAnalyzer(min_age_days=90).analyze_and_sort(items):
        print(f"{m.title}: idle {m.idle_days:.0f} d, score {m.score:.0f}")
