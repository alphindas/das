"""play_youtube and media: start a video, and pause / play / next / previous.

YOUTUBE: the YouTube Data API is asked for a search (key YOUTUBE_API_KEY in .env), and the
first result that is not an upcoming premiere is opened as an ordinary watch page. The address
is built HERE from the video id; neither the model nor the answer from YouTube supplies one.
A search costs 100 of the 10,000 free units a day, so about 100 searches. Without a key, or
when the day is used up, the search results page is opened instead. DAS only says that it
OPENED something: whether it starts by itself is the browser's rule, and ads are YouTube's.

MEDIA: Windows' own media controls (the same ones the volume pop-up uses) know which program
is playing, so "pause" can never resume by mistake. If they cannot be used, the keyboard's
media keys are pressed instead.
"""

import asyncio
import html
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from urllib.parse import quote_plus
from zoneinfo import ZoneInfo

import requests

from backend import config
from backend.tools import pc
from backend.tools.base import Tool, ToolError

# ---------- YouTube ----------
SEARCH_URL = "https://www.googleapis.com/youtube/v3/search"
WATCH_URL = "https://www.youtube.com/watch?v="
RESULTS_URL = "https://www.youtube.com/results?search_query="
TIMEOUT_SECONDS = 5
MAX_QUERY_CHARS = 100
_VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
_QUOTA_ZONE = "America/Los_Angeles"      # the free quota starts again at midnight there
CANNOT_REACH = "I can't reach YouTube right now."
NO_KEY = "No YouTube key is set up, so I opened the search results page. No video was chosen."
USED_UP = "YouTube's daily search limit is used up, so I opened the search results page."

_used_up_until = None                    # a datetime, after YouTube said the quota is gone


def _now():
    return datetime.now(ZoneInfo(_QUOTA_ZONE))


def next_quota_day(now):
    tomorrow = now.astimezone(ZoneInfo(_QUOTA_ZONE)) + timedelta(days=1)
    return tomorrow.replace(hour=0, minute=0, second=0, microsecond=0)


def _search(query, key):
    return requests.get(SEARCH_URL, timeout=TIMEOUT_SECONDS, params={
        "part": "snippet", "type": "video", "maxResults": 5, "regionCode": "IN", "q": query,
        "key": key})


def _quota_is_gone(response):
    if response.status_code != 403:
        return False
    try:
        reasons = [e.get("reason") for e in response.json()["error"]["errors"]]
    except (ValueError, KeyError, TypeError, AttributeError):
        return False
    return "quotaExceeded" in reasons or "dailyLimitExceeded" in reasons


def first_video(items):
    """(id, title, channel) of the first result that can be watched now, or None."""
    for item in items:
        video_id = item.get("id", {}).get("videoId", "")
        snippet = item.get("snippet", {})
        if _VIDEO_ID.fullmatch(video_id) and snippet.get("liveBroadcastContent") != "upcoming":
            return (video_id, html.unescape(snippet.get("title", "")),
                    html.unescape(snippet.get("channelTitle", "")))
    return None


def _open_results_page(query, why):
    pc.launch_in_browser(RESULTS_URL + quote_plus(query))
    return why


def play_youtube(query, ctx=None):
    global _used_up_until
    query = " ".join(query.split())[:MAX_QUERY_CHARS]
    if not query:
        raise ToolError("Say what to play.")
    key = config.get_key("YOUTUBE_API_KEY")
    if not key:
        return _open_results_page(query, NO_KEY)
    if _used_up_until is not None and _now() < _used_up_until:
        return _open_results_page(query, USED_UP)
    # An error from requests can contain the whole address, key included: it is never passed on.
    try:
        response = _search(query, key)
        if _quota_is_gone(response):
            _used_up_until = next_quota_day(_now())
            return _open_results_page(query, USED_UP)
        if response.status_code != 200:
            raise ToolError(f"YouTube refused the search (error {response.status_code}). "
                            "Nothing was opened.")
        items = response.json().get("items", [])
    except (requests.RequestException, ValueError, AttributeError):
        raise ToolError(f"{CANNOT_REACH} Nothing was opened.") from None
    video = first_video(items)
    if video is None:
        raise ToolError("YouTube found no video for that. Nothing was opened.")
    video_id, title, channel = video
    pc.launch_in_browser(WATCH_URL + video_id)
    if ctx is not None:
        ctx.end_conversation = True          # it is playing: listening on would only hear it
    return f"Opened '{title}' by {channel} on YouTube."


# ---------- play, pause, next, previous ----------
_METHODS = {"play": "try_play_async", "pause": "try_pause_async",
            "next": "try_skip_next_async", "previous": "try_skip_previous_async"}
VK_MEDIA_NEXT, VK_MEDIA_PREVIOUS, VK_MEDIA_PLAY_PAUSE = 0xB0, 0xB1, 0xB3
_KEYS = {"play": VK_MEDIA_PLAY_PAUSE, "pause": VK_MEDIA_PLAY_PAUSE, "next": VK_MEDIA_NEXT,
         "previous": VK_MEDIA_PREVIOUS}
_DONE = {"play": "Playing.", "pause": "Paused.", "next": "Skipped to the next one.",
         "previous": "Went back to the previous one."}


def control_session(action):
    """Ask Windows' media controls. True: done. False: the player refused. None: nothing that
    Windows knows about is playing or paused."""
    from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as Manager

    async def job():
        manager = await Manager.request_async()
        session = manager.get_current_session()
        if session is None:
            return None
        return bool(await getattr(session, _METHODS[action])())

    # WinRT on a thread of its own, away from the COM settings of other libraries.
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(lambda: asyncio.run(job())).result(timeout=10)


def media(action, ctx=None):
    try:
        done = control_session(action)
    except Exception as e:
        print(f"[DAS] Media controls failed ({type(e).__name__}); pressing the media key.")
        done = None
    if done is False:
        raise ToolError(f"The player did not accept '{action}'.")
    if done is None:
        pc._press(_KEYS[action], 1)
        result = (f"Pressed the media key for {action}, but Windows shows nothing playing, so it "
                  "may have done nothing.")
    else:
        result = _DONE[action]
    if action == "play" and ctx is not None:
        ctx.end_conversation = True
    return result


TOOLS = [
    Tool(
        name="play_youtube", group="media", risk="local", icon="browser", func=play_youtube,
        wants_ctx=True,
        description="Play a song or video on YouTube: searches and opens the first result.",
        parameters={"type": "object", "properties": {
            "query": {"type": "string", "maxLength": 200, "description": "what to play"}},
            "required": ["query"]},
        describe=lambda a: f"Play {a['query']} on YouTube",
        # The search words go to Google; titles are written by whoever uploaded the video.
        sends_out=True, untrusted_output=True, source=lambda a: "YouTube titles",
    ),
    Tool(
        name="media", group="media", risk="local", icon="pc", func=media, wants_ctx=True,
        description="Control what is playing (YouTube, Spotify). For loudness use volume.",
        parameters={"type": "object", "properties": {
            "action": {"type": "string", "enum": ["play", "pause", "next", "previous"]}},
            "required": ["action"]},
        describe=lambda a: f"{a['action'].title()} the media",
    ),
]
