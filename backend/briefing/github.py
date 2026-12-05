"""Unread GitHub notifications, with a classic token that has ONLY the "notifications" scope.

The token is kept in Windows Credential Manager (set it up with backend/briefing/github_login.py),
never in .env or a file, and is never printed. It is sent to api.github.com and nowhere else.
"""

from datetime import date

import keyring
import keyring.errors
import requests

URL = "https://api.github.com/notifications"
KEYRING_SERVICE = "DAS"
KEYRING_NAME = "github_token"
EXPIRY_HEADER = "github-authentication-token-expiration"
TIMEOUT_SECONDS = 5


class GitHubError(Exception):
    """A short sentence about what is wrong. Never holds the token."""


def read_token():
    try:
        return keyring.get_password(KEYRING_SERVICE, KEYRING_NAME) or None
    except keyring.errors.KeyringError:
        return None


def save_token(token):
    keyring.set_password(KEYRING_SERVICE, KEYRING_NAME, token)


def forget_token():
    try:
        keyring.delete_password(KEYRING_SERVICE, KEYRING_NAME)
    except keyring.errors.PasswordDeleteError:
        pass


def request(token):
    """One GET of the unread notifications. Returns the response."""
    try:
        response = requests.get(URL, timeout=TIMEOUT_SECONDS, allow_redirects=False, headers={
            "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "DAS"})
    except requests.RequestException:
        raise GitHubError("GitHub could not be reached.") from None
    if response.status_code == 401:
        raise GitHubError("The GitHub token has expired or was removed.")
    if response.status_code != 200:
        raise GitHubError(f"GitHub returned an error (HTTP {response.status_code}).")
    return response


def expiry_date(response):
    """The day the token ends ("2026-03-01 12:00:00 UTC"), or None if it does not."""
    try:
        return date.fromisoformat(response.headers.get(EXPIRY_HEADER, "")[:10])
    except ValueError:
        return None


def notifications(token):
    """([{"repo", "reason", "title"}], the day the token ends or None)."""
    response = request(token)
    try:
        items = [{"repo": str(item["repository"]["name"])[:60],
                  "reason": str(item["reason"]).replace("_", " ")[:40],
                  "title": " ".join(str(item["subject"]["title"]).split())[:80]}
                 for item in response.json()]
    except (ValueError, KeyError, TypeError):
        raise GitHubError("GitHub's answer could not be read.") from None
    return items, expiry_date(response)
