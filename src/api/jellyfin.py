from pprint import pp
import requests
from typing import Any
from ..config import JELLYFIN_URL, JELLYFIN_API_KEY, JELLYFIN_PROTECT_USERS
from ..utils.logger import setup_logger

# Initialize logger
logger = setup_logger()


class JellyfinClient:
    """
    A client for interacting with the Jellyfin API.
    """

    def __init__(self, base_url: str = JELLYFIN_URL, api_key: str = JELLYFIN_API_KEY):
        """
        Initializes the JellyfinClient.

        Args:
            base_url (str): The base URL of the Jellyfin server.
            api_key (str): The API key for authentication.
        """
        if not base_url or not api_key:
            raise ValueError("Jellyfin URL and API key must be provided.")

        self.base_url = base_url.rstrip('/')
        self.api_key = api_key
        self.headers = {
            # Jellyfin 12 turns the legacy X-Emby-Token header off by default
            "Authorization": f'MediaBrowser Token="{self.api_key}"',
            "Content-Type": "application/json",
        }

    def _get(self, endpoint: str, params: dict[str, Any] | None = None, timeout: int = 30) -> Any | None:
        """
        Performs a GET request to a Jellyfin API endpoint.

        Args:
            endpoint (str): The API endpoint to call.
            params (dict[str, Any] | None): Query parameters for the request.

        Returns:
            Any | None: The JSON response from the API, or None if an error occurs.
        """
        url = f"{self.base_url}{endpoint}"
        try:
            response = requests.get(url, headers=self.headers, params=params, timeout=timeout)
            response.raise_for_status()
            return response.json()
        except requests.exceptions.RequestException as e:
            logger.error(f"Error calling Jellyfin API endpoint {endpoint}: {e}")
            return None

    def get_all_movies(self) -> list[dict[str, Any]]:
        """
        Fetches all movies from the Jellyfin server.

        Returns:
            list[dict[str, Any]]: A list of movie items.
        """
        logger.info("Fetching all movies from Jellyfin...")
        params = {"IncludeItemTypes": "Movie", "Recursive": "true", "CollapseBoxSetItems": "false", "Fields": "ProviderIds,Path,MediaSources"}
        data = self._get("/Items", params, timeout=120)
        movies = data.get("Items", []) if data else []
        logger.info(f"Found {len(movies)} movies in Jellyfin.")
        return movies

    def get_all_shows(self) -> list[dict[str, Any]]:
        """
        Fetches all TV shows (series) from the Jellyfin server.

        Returns:
            list[dict[str, Any]]: A list of TV show items.
        """
        logger.info("Fetching all TV shows from Jellyfin...")
        params = {"IncludeItemTypes": "Series", "Recursive": "true", "CollapseBoxSetItems": "false", "Fields": "ProviderIds,Path"}
        data = self._get("/Items", params)
        shows = data.get("Items", []) if data else []
        logger.info(f"Found {len(shows)} TV shows in Jellyfin.")
        return shows

    def get_protected_ids(self, usernames: list[str] = JELLYFIN_PROTECT_USERS) -> set[str]:
        """
        Ids of the movies and series to never delete: everything the given users flagged as favorite.
        A favorite season or episode protects its whole series. "*" means every user.
        Raises on an unknown user or an API error, so that nothing gets deleted with a broken protection list.
        """
        if not usernames:
            return set()
        users = self._get("/Users")
        if users is None:
            raise RuntimeError("Cannot list Jellyfin users, favorites protection unavailable.")
        by_name = {u["Name"].lower(): u for u in users}
        if "*" in usernames:
            selected = users
        else:
            missing = [n for n in usernames if n.lower() not in by_name]
            if missing:
                raise RuntimeError(f"Unknown Jellyfin user(s) in JELLYFIN_PROTECT_USERS: {', '.join(missing)}")
            selected = [by_name[n.lower()] for n in usernames]

        protected: set[str] = set()
        for user in selected:
            params = {
                "Filters": "IsFavorite", "Recursive": "true", "CollapseBoxSetItems": "false",
                "IncludeItemTypes": "Movie,Series,Season,Episode", "Fields": "SeriesId",
            }
            data = self._get(f"/Users/{user['Id']}/Items", params)
            if data is None:
                raise RuntimeError(f"Cannot read favorites of Jellyfin user '{user['Name']}'.")
            for item in data.get("Items", []):
                protected.add(item["Id"])
                if item.get("SeriesId"):
                    protected.add(item["SeriesId"])
            logger.info(f"Favorites of '{user['Name']}': {len(data.get('Items', []))} items.")
        return protected

    def get_item_details(self, item_id: str) -> dict[str, Any] | None:
        """
        Gets detailed information for a specific media item.

        Args:
            item_id (str): The ID of the Jellyfin item.

        Returns:
            dict[str, Any] | None: Detailed information about the item.
        """
        logger.debug(f"Fetching details for item ID: {item_id}")
        return self._get(f"/Items/{item_id}")

    def get_all_episodes(self) -> list[dict[str, Any]] | None:
        """
        Every episode of the library in one request (SeriesId, RunTimeTicks, DateCreated).
        None when the request fails.
        """
        logger.info("Fetching all episodes from Jellyfin...")
        params = {"IncludeItemTypes": "Episode", "Recursive": "true", "CollapseBoxSetItems": "false", "Fields": "DateCreated", "EnableImages": "false"}
        data = self._get("/Items", params, timeout=300)
        if data is None:
            return None
        episodes = data.get("Items", [])
        logger.info(f"Found {len(episodes)} episodes in Jellyfin.")
        return episodes


if __name__ == '__main__':
    logger = setup_logger(verbose=True)
    client = JellyfinClient()
    pp(client.get_all_movies()[:1])
    pp(client.get_all_shows()[:1])
    pp((client.get_all_episodes() or [])[:1])
