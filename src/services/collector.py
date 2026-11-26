import json
import os
import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from ..api.jellyfin import JellyfinClient
from ..api.jellystat import JellystatClient
from ..api.jellyseerr import JellyseerrClient
from ..api.radarr import RadarrClient
from ..api.sonarr import SonarrClient
from ..models.media import Media, Movie, TVShow
from ..models.playback import Playback
from ..config import STATE_FILE, RADARR_INSTANCES, SONARR_INSTANCES
from ..utils.logger import setup_logger

logger = setup_logger()


class _ArrIndex:
    """
    Finds the Radarr/Sonarr entry that owns a Jellyfin item, across instances.
    The folder decides. Without a folder match, the IMDb id then the title are used,
    only when a single entry answers: two instances holding the same title stay apart.
    An entry is given once, so two items can never delete the same files.
    """

    def __init__(self, entries: list[tuple[str, dict]]):
        self.by_path = {e['path'].rstrip('/'): (name, e) for name, e in entries if e.get('path')}
        self.by_imdb: dict[str, list] = defaultdict(list)
        self.by_title: dict[str, list] = defaultdict(list)
        for name, e in entries:
            if e.get('imdbId'):
                self.by_imdb[e['imdbId']].append((name, e))
            self.by_title[e.get('title')].append((name, e))
        self.taken: set[tuple[str, int]] = set()

    def find(self, folder: str | None, imdb_id: str | None, title: str | None) -> tuple[str, dict] | None:
        match = self.by_path.get(folder.rstrip('/')) if folder else None
        if not match:
            candidates = self.by_imdb.get(imdb_id, []) if imdb_id else []
            how = "IMDb id"
            if not candidates:
                candidates, how = self.by_title.get(title, []), "title"
            if len(candidates) != 1:
                if candidates:
                    logger.warning(f"'{title}' ({folder}): {len(candidates)} entries share its {how}, left unmatched.")
                return None
            match = candidates[0]
            logger.info(f"'{title}' matched to {match[0]} by {how} only.")
        key = (match[0], match[1].get('id'))
        if key in self.taken:
            logger.warning(f"'{title}' ({folder}): its {match[0]} entry already belongs to another item, left unmatched.")
            return None
        self.taken.add(key)
        return match


class DataCollector:
    """
    Collects and merges data from all configured APIs.
    """

    def __init__(self):
        """Initializes the DataCollector and all API clients."""
        logger.info("Initializing API clients...")
        self.jellyfin = JellyfinClient()
        self.jellystat = JellystatClient()
        self.jellyseerr = JellyseerrClient()
        self.radarrs = {name: RadarrClient(url, key) for name, (url, key) in RADARR_INSTANCES.items()}
        self.sonarrs = {name: SonarrClient(url, key) for name, (url, key) in SONARR_INSTANCES.items()}
        logger.info(f"All API clients initialized ({', '.join([*self.radarrs, *self.sonarrs])}).")

    def collect_all_media(self) -> list[Media]:
        """
        Orchestrates the collection and merging of all media data.

        Returns:
            list[Media]: One Movie per movie file and one TVShow per series folder.
        """
        logger.info("Starting data collection process...")

        # 1. Fetch raw data from all APIs
        jellyfin_movies = self.jellyfin.get_all_movies()
        jellyfin_shows = self.jellyfin.get_all_shows()
        jellyfin_episodes = self.jellyfin.get_all_episodes()
        if jellyfin_episodes is None:
            raise RuntimeError("Cannot list Jellyfin episodes, playbacks could not be attached to their series.")
        episodes_by_show: dict[str, list[dict]] = defaultdict(list)
        for episode in jellyfin_episodes:
            if episode.get('SeriesId'):
                episodes_by_show[episode['SeriesId']].append(episode)

        radarr_entries = [(name, m) for name, client in self.radarrs.items() for m in client.get_all_movies()]
        sonarr_entries = [(name, s) for name, client in self.sonarrs.items() for s in client.get_all_series()]
        jellyseerr_requests = self.jellyseerr.get_all_requests()
        playback_history = self.jellystat.get_playback_history()

        request_map = {}
        for req in jellyseerr_requests:
            for key in ('jellyfinMediaId', 'jellyfinMediaId4k'):
                if (req.get('media') or {}).get(key):
                    request_map[req['media'][key]] = req

        # 2. Process and merge media items
        movies = self._merge_movie_data(jellyfin_movies, _ArrIndex(radarr_entries), request_map)
        tv_shows, episode_to_show_map = self._merge_tv_show_data(jellyfin_shows, episodes_by_show, _ArrIndex(sonarr_entries), request_map)
        all_media = movies + tv_shows

        # 3. Versions of one title (1080p and 4K) form a group
        groups: dict[str, list[Media]] = defaultdict(list)
        for media in all_media:
            groups[media.group_key].append(media)
        group_of_item = {media.jellyfin_id: media.group_key for media in all_media}
        for members in groups.values():
            for media in members:
                media.versions = len(members)

        # 4. Playbacks and favorites go to the whole group
        group_playbacks = self._group_playbacks(playback_history, group_of_item, episode_to_show_map)
        protected_ids = self.jellyfin.get_protected_ids()
        protected_groups = {group_of_item[i] for i in protected_ids if i in group_of_item}
        for media in all_media:
            media.playbacks = list(group_playbacks.get(media.group_key, []))
            media.protected = media.group_key in protected_groups
        self._check_playback_history(all_media, playback_history)

        # 5. Final calculations
        for media in all_media:
            media.calculate_watch_ratio()
            media.calculate_last_watch_date()

        logger.info(f"Data collection complete. Total media items processed: {len(all_media)}")
        return all_media

    def _attach_request(self, media: Media, request_map: dict):
        """Adds the Jellyseerr request data of a media."""
        request_data = request_map.get(media.jellyfin_id)
        if request_data:
            media.request_id = request_data.get('id')
            media.requester_id = (request_data.get('requestedBy') or {}).get('id')
            media.requester_name = (request_data.get('requestedBy') or {}).get('jellyfinUsername')
            media.jellyseerr_media_id = request_data['media'].get('id')
            media.tmdb_id = media.tmdb_id or request_data['media'].get('tmdbId')

    def _merge_movie_data(self, jf_movies: list[dict], radarr: "_ArrIndex", request_map: dict) -> list[Movie]:
        """One Movie per file: a Jellyfin movie with grouped versions has several."""
        merged_movies = []
        for jf_movie in jf_movies:
            title = jf_movie.get('Name')
            provider_ids = jf_movie.get('ProviderIds') or {}
            imdb_id = provider_ids.get('Imdb')
            sources = [src for src in (jf_movie.get('MediaSources') or []) if src.get('Path')]
            if not sources:
                sources = [{'Path': jf_movie.get('Path'), 'Size': 0}]

            seen_folders = set()
            for source in sources:
                # Two files in one folder are one Radarr movie
                folder = os.path.dirname(source['Path']) if source.get('Path') else None
                if folder in seen_folders:
                    continue
                seen_folders.add(folder)
                movie = Movie(
                    jellyfin_id=jf_movie['Id'],
                    title=title,
                    added_date=None,  # Will be populated from Radarr
                    file_size=source.get('Size') or 0,
                    duration=(jf_movie.get('RunTimeTicks') or 0) / 600000000,  # Ticks to minutes
                    path=source.get('Path'),
                    group_key=f"movie:{imdb_id or provider_ids.get('Tmdb') or jf_movie['Id']}",
                )
                match = radarr.find(folder, imdb_id, title)
                if match:
                    movie.arr_instance, radarr_data = match
                    movie.arr_id = radarr_data.get('id')
                    movie.tmdb_id = radarr_data.get('tmdbId') or None
                    movie_file = radarr_data.get('movieFile') or {}
                    movie.file_size = movie_file.get('size') or movie.file_size
                    movie.added_date = self._parse_date(movie_file.get('dateAdded'))
                self._attach_request(movie, request_map)
                merged_movies.append(movie)
        logger.info(f"Merged {len(merged_movies)} movies.")
        return merged_movies

    def _merge_tv_show_data(self, jf_shows: list[dict], episodes_by_show: dict[str, list[dict]], sonarr: "_ArrIndex", request_map: dict) -> tuple[list[TVShow], dict[str, str]]:
        """Merges Jellyfin, Sonarr, and Jellyseerr data for TV shows."""
        merged_shows = []
        episode_to_show_map = {}
        for jf_show in jf_shows:
            title = jf_show.get('Name')
            provider_ids = jf_show.get('ProviderIds') or {}
            imdb_id = provider_ids.get('Imdb')
            episodes = episodes_by_show.get(jf_show['Id'], [])

            show = TVShow(
                jellyfin_id=jf_show['Id'],
                title=title,
                added_date=None,  # Will be populated from Sonarr
                file_size=0,  # Comes from Sonarr
                total_duration=sum((ep.get('RunTimeTicks') or 0) / 600000000 for ep in episodes),
                total_episodes=len(episodes),
                path=jf_show.get('Path'),
                group_key=f"tv:{imdb_id or provider_ids.get('Tvdb') or jf_show['Id']}",
            )
            match = sonarr.find(jf_show.get('Path'), imdb_id, title)
            if match:
                show.arr_instance, sonarr_data = match
                show.arr_id = sonarr_data.get('id')
                show.tmdb_id = sonarr_data.get('tmdbId') or None
                show.file_size = (sonarr_data.get('statistics') or {}).get('sizeOnDisk') or 0
                show.added_date = self._parse_date(sonarr_data.get('added'))
            self._attach_request(show, request_map)

            # A series is as old as its most recent episode, not as the day it entered Sonarr
            episode_dates = [d for d in (self._parse_date(ep.get('DateCreated')) for ep in episodes) if d]
            if episode_dates and show.added_date:
                show.added_date = max(show.added_date, max(episode_dates))

            for episode in episodes:
                episode_to_show_map[episode['Id']] = show.jellyfin_id

            merged_shows.append(show)
        logger.info(f"Merged {len(merged_shows)} TV shows.")
        return merged_shows, episode_to_show_map

    def _group_playbacks(self, playback_history: list[dict], group_of_item: dict[str, str], episode_to_show_map: dict[str, str]) -> dict[str, list[Playback]]:
        """Playbacks per group of versions, an episode counting for its series."""
        group_playbacks: dict[str, list[Playback]] = defaultdict(list)
        for record in playback_history:
            item_id = record.get('ItemId') or record.get('NowPlayingItemId')
            if not item_id:
                continue
            group = group_of_item.get(item_id) or group_of_item.get(episode_to_show_map.get(item_id))
            playback_date = self._parse_date(record.get('ActivityDateInserted'))
            if not group or not playback_date:
                continue
            group_playbacks[group].append(Playback(
                playback_date=playback_date,
                duration=(record.get('PlaybackDuration') or 0) / 60,  # Seconds to minutes
                user_id=record.get('UserId'),
                user_name=record.get('UserName'),
                item_id=item_id,
            ))
        logger.info("Attached playback data to media items.")
        return group_playbacks

    def _check_playback_history(self, media_list: list[Media], playback_history: list[dict]):
        """
        Refuses to go on when the playback history looks broken (Jellystat wiped or out of sync,
        Jellyfin ids changed): everything would look never watched and be deleted first.
        """
        count = len(playback_history)
        if count == 0:
            raise RuntimeError("Jellystat returned no playback record, nothing will be deleted.")

        dates = [d for d in (self._parse_date(r.get('ActivityDateInserted')) for r in playback_history) if d]
        if not dates or max(dates) < datetime.now(timezone.utc) - timedelta(days=30):
            raise RuntimeError("No playback recorded by Jellystat for 30 days, it looks out of sync. Nothing will be deleted.")

        watched = sum(1 for m in media_list if m.playbacks)
        if watched == 0:
            raise RuntimeError("No playback record matches the library (Jellyfin ids changed?). Nothing will be deleted.")
        logger.info(f"Playback history: {count} records, {watched} of {len(media_list)} media watched at least once.")

        if not STATE_FILE:
            return
        try:
            with open(STATE_FILE, encoding="utf-8") as f:
                previous = json.load(f).get("playback_records", 0)
        except (OSError, ValueError):
            previous = 0
        if count < previous * 0.5:
            raise RuntimeError(
                f"Jellystat has {count} playback records, {previous} at the last run. Nothing will be deleted. "
                f"If this is expected, remove {STATE_FILE}."
            )
        try:
            os.makedirs(os.path.dirname(STATE_FILE) or ".", exist_ok=True)
            with open(STATE_FILE, "w", encoding="utf-8") as f:
                json.dump({"playback_records": count, "updated": datetime.now(timezone.utc).isoformat()}, f)
        except OSError as e:
            logger.warning(f"Cannot write {STATE_FILE} ({e}): the drop in playback records is not checked between runs.")

    def _parse_date(self, date_str: str) -> datetime | None:
        """Safely parses an ISO 8601 date string."""
        if not date_str:
            return None
        try:
            # Jellyfin gives 7 decimals, keep 6. A date without a zone is taken as UTC.
            date_str = re.sub(r'(\.\d{6})\d+', r'\1', date_str.replace('Z', '+00:00'))
            parsed = datetime.fromisoformat(date_str)
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except (ValueError, TypeError):
            logger.warning(f"Could not parse date: {date_str}. Returning None as fallback.")
            return None


if __name__ == '__main__':
    logger.info("--- Testing DataCollector ---")
    try:
        collector = DataCollector()
        all_media = collector.collect_all_media()

        if all_media:
            logger.info(f"Successfully collected {len(all_media)} media items.")

            movies = [m for m in all_media if isinstance(m, Movie)]
            shows = [m for m in all_media if isinstance(m, TVShow)]

            logger.info(f"Movies found: {len(movies)}")
            logger.info(f"TV Shows found: {len(shows)}")

            # Log details of the first movie with playback
            first_movie_with_playback = next((m for m in movies if m.playbacks), None)
            if first_movie_with_playback:
                logger.info("--- Example Movie ---")
                logger.info(f"Title: {first_movie_with_playback.title}")
                logger.info(f"Watch Ratio: {first_movie_with_playback.watch_ratio:.2%}")
                logger.info(f"Last Watched: {first_movie_with_playback.last_watch_date}")
                logger.info(f"Playbacks: {len(first_movie_with_playback.playbacks)}")

    except Exception as e:
        logger.error(f"An error occurred during DataCollector test: {e}", exc_info=True)
