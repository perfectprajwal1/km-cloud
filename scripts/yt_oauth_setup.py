#!/usr/bin/env python3
"""One-time YouTube OAuth setup for the direct upload path.

Two ways to get the refresh token, both needing only one approval from the Google
account that owns the Khabar Minute channel:

  python3 scripts/yt_oauth_setup.py --device
      Device flow. Needs an OAuth client of type "TVs and Limited Input devices"
      (YT_CLIENT_ID / YT_CLIENT_SECRET in the environment). Prints a URL and a code;
      the person approves on any device and this script prints the refresh token.

  python3 scripts/yt_oauth_setup.py --token-file /path/to/token.txt
      Use a refresh token minted elsewhere, for example Google's OAuth 2.0 Playground
      with the https://www.googleapis.com/auth/youtube.upload scope. Prints nothing
      secret; it only confirms the token works and reports the channel it reaches.

Nothing here prints the refresh token in the --device flow except once, at the end,
to the terminal of whoever ran it.
"""
import json, os, sys, time, urllib.error, urllib.parse, urllib.request

DEVICE = "https://oauth2.googleapis.com/device/code"
TOKEN = "https://oauth2.googleapis.com/token"
SCOPE = "https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.readonly"


def post(url, data):
    req = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode(), method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        raise SystemExit("HTTP %s: %s" % (e.code, e.read().decode()[:300]))


def channel_of(token):
    req = urllib.request.Request(
        "https://www.googleapis.com/youtube/v3/channels?part=snippet&mine=true")
    req.add_header("Authorization", "Bearer " + token)
    with urllib.request.urlopen(req, timeout=60) as r:
        d = json.loads(r.read().decode())
    items = d.get("items") or []
    if not items:
        return "(no channel for this account)"
    return items[0]["snippet"]["title"] + " / " + items[0]["id"]


def device_flow():
    cid = os.environ.get("YT_CLIENT_ID", "").strip()
    secret = os.environ.get("YT_CLIENT_SECRET", "").strip()
    if not (cid and secret):
        raise SystemExit("set YT_CLIENT_ID and YT_CLIENT_SECRET first")
    d = post(DEVICE, {"client_id": cid, "scope": SCOPE})
    print("1. Open:", d.get("verification_url") or d.get("verification_uri"))
    print("2. Enter code:", d.get("user_code"))
    print("Waiting for approval...")
    interval = int(d.get("interval", 5))
    deadline = time.time() + int(d.get("expires_in", 1800))
    while time.time() < deadline:
        time.sleep(interval)
        try:
            t = post(TOKEN, {"client_id": cid, "client_secret": secret,
                             "device_code": d["device_code"],
                             "grant_type": "urn:ietf:params:oauth:grant-type:device_code"})
        except SystemExit:
            continue
        if t.get("refresh_token"):
            print("REFRESH TOKEN:", t["refresh_token"])
            print("Channel:", channel_of(t["access_token"]))
            return
        if t.get("error") not in ("authorization_pending", "slow_down"):
            raise SystemExit("device flow error: " + str(t.get("error")))
    raise SystemExit("device code expired; run again")


def token_file(path):
    refresh = open(path).read().strip()
    cid = os.environ.get("YT_CLIENT_ID", "").strip()
    secret = os.environ.get("YT_CLIENT_SECRET", "").strip()
    if not (cid and secret and refresh):
        raise SystemExit("set YT_CLIENT_ID, YT_CLIENT_SECRET and pass a token file")
    t = post(TOKEN, {"client_id": cid, "client_secret": secret,
                     "refresh_token": refresh, "grant_type": "refresh_token"})
    if not t.get("access_token"):
        raise SystemExit("token rejected: " + str(t))
    print("token works; channel:", channel_of(t["access_token"]))


if __name__ == "__main__":
    if "--token-file" in sys.argv:
        token_file(sys.argv[sys.argv.index("--token-file") + 1])
    else:
        device_flow()
