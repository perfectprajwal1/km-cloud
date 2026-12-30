#!/usr/bin/env python3
"""Direct YouTube upload for one Khabar Minute reel, using the YouTube Data API.

Free alternative to Buffer's paid YouTube publishing. One upload per reel, one reel
per 24 hours, decided by the channel's own newest upload rather than by Buffer.

Env: YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN (OAuth, scope youtube.upload),
     optional YT_PRIVACY (default public), YT_CATEGORY (default 25, News & Politics).

Usage: python3 scripts/km_youtube.py <story_id> [--check-only]

Writes the durable receipt out/buffer_receipts/<story_id>_youtube.json through
km_publish.save_receipt, so the rest of the pipeline sees an ordinary accepted
YouTube receipt with the video id.
"""
import json, os, sys, urllib.error, urllib.parse, urllib.request

TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/youtube/v3"
UPLOAD = "https://www.googleapis.com/upload/youtube/v3/videos"
GAP_HOURS = 24


def _post(url, data=None, headers=None, raw=None):
    body = raw if raw is not None else (urllib.parse.urlencode(data).encode() if data else None)
    req = urllib.request.Request(url, data=body, method="POST")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        detail = e.read().decode()[:400]
        raise SystemExit("YouTube API HTTP %s: %s" % (e.code, detail))


def _get(url, token):
    req = urllib.request.Request(url)
    req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        raise SystemExit("YouTube API HTTP %s: %s" % (e.code, e.read().decode()[:300]))


def access_token():
    cid = os.environ.get("YT_CLIENT_ID", "").strip()
    secret = os.environ.get("YT_CLIENT_SECRET", "").strip()
    refresh = os.environ.get("YT_REFRESH_TOKEN", "").strip()
    if not (cid and secret and refresh):
        raise SystemExit("YouTube OAuth credentials missing")
    r = _post(TOKEN_URL, data={"client_id": cid, "client_secret": secret,
                               "refresh_token": refresh, "grant_type": "refresh_token"})
    tok = r.get("access_token", "")
    if not tok:
        raise SystemExit("token refresh returned no access_token")
    return tok


def newest_upload(token):
    """(video_id, published datetime or None) of the channel's newest upload."""
    ch = _get(API + "/channels?" + urllib.parse.urlencode({"part": "contentDetails", "mine": "true"}), token)
    items = ch.get("items") or []
    if not items:
        raise SystemExit("no channel for this token")
    playlist = items[0]["contentDetails"]["relatedPlaylists"]["uploads"]
    pl = _get(API + "/playlistItems?" + urllib.parse.urlencode(
        {"part": "contentDetails", "playlistId": playlist, "maxResults": "1"}), token)
    pli = pl.get("items") or []
    if not pli:
        return "", None
    cd = pli[0]["contentDetails"]
    import datetime
    at = datetime.datetime.fromisoformat(cd["videoPublishedAt"].replace("Z", "+00:00"))
    return cd.get("videoId", ""), at


def slot_open(token):
    import datetime
    vid, at = newest_upload(token)
    if at is None:
        return True, ""
    now = datetime.datetime.now(datetime.timezone.utc)
    if (now - at) < datetime.timedelta(hours=GAP_HOURS):
        return False, ("channel already has an upload at %s UTC (video %s); one per %d hours"
                       % (at.strftime("%Y-%m-%dT%H:%M:%SZ"), vid, GAP_HOURS))
    return True, ""


def _init_session(token, size, meta):
    """Start a resumable upload; the session URL comes back in the Location header."""
    req = urllib.request.Request(UPLOAD + "?uploadType=resumable&part=snippet,status",
                                 data=json.dumps(meta, ensure_ascii=False).encode(), method="POST")
    req.add_header("Authorization", "Bearer " + token)
    req.add_header("Content-Type", "application/json; charset=UTF-8")
    req.add_header("X-Upload-Content-Length", str(size))
    req.add_header("X-Upload-Content-Type", "video/mp4")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.headers.get("Location", "")
    except urllib.error.HTTPError as e:
        raise SystemExit("resumable init HTTP %s: %s" % (e.code, e.read().decode()[:300]))


def upload(token, path, title, description, tags):
    meta = {
        "snippet": {"title": title[:100], "description": description[:4900],
                    "tags": tags[:15], "categoryId": os.environ.get("YT_CATEGORY", "25")},
        "status": {"privacyStatus": os.environ.get("YT_PRIVACY", "public"),
                   "selfDeclaredMadeForKids": False},
    }
    size = os.path.getsize(path)
    session = _init_session(token, size, meta)
    if not session:
        raise SystemExit("no resumable session URL returned")
    req = urllib.request.Request(session, data=open(path, "rb").read(), method="PUT")
    req.add_header("Content-Type", "video/mp4")
    req.add_header("Content-Length", str(size))
    try:
        with urllib.request.urlopen(req, timeout=900) as r:
            return json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        raise SystemExit("upload HTTP %s: %s" % (e.code, e.read().decode()[:300]))


def main():
    if len(sys.argv) < 2:
        raise SystemExit("usage: km_youtube.py <story_id> [--check-only]")
    sid = sys.argv[1]
    check_only = "--check-only" in sys.argv
    token = access_token()
    ok, why = slot_open(token)
    if not ok:
        print("SLOT TAKEN:", why)
        return 0 if check_only else 2
    print("slot open")
    if check_only:
        return 0
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import km_publish as pub
    pack = pub.read_pack(sid)
    caption = pub.platform_caption(pack, "youtube")
    title = pub.youtube_title(pack, caption)
    path = "out/" + sid + ".mp4"
    if not os.path.isfile(path):
        raise SystemExit("no local mp4 at " + path)
    res = upload(token, path, title, caption, pack.get("youtube_tags") or [])
    vid = res.get("id", "")
    if not vid:
        raise SystemExit("upload returned no video id")
    pub.save_receipt(sid, "youtube", state="accepted", post_id=vid, status="uploaded",
                     provider="youtube_api", url="https://youtu.be/" + vid)
    print("RESULT: accepted", sid, "youtube video id=" + vid)
    return 0


if __name__ == "__main__":
    sys.exit(main())
