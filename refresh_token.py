"""Extends the 60-day Instagram token and stores it back in the repository secret with the gh CLI."""
import os
import subprocess

from reelbot.http import request_json

if __name__ == "__main__":
    if not os.environ.get("IG_ACCESS_TOKEN"):
        raise SystemExit(0)  # YouTube-only setup
    token = request_json(
        "GET", "https://graph.instagram.com/refresh_access_token", service="Instagram token",
        params={"grant_type": "ig_refresh_token", "access_token": os.environ["IG_ACCESS_TOKEN"]},
    )["access_token"]
    subprocess.run(["gh", "secret", "set", "IG_ACCESS_TOKEN"], input=token, text=True, check=True)
    print("Token refreshed")
