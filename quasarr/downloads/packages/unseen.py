# -*- coding: utf-8 -*-
# Quasarr
# Project by https://github.com/rix1337

import json
import time

from quasarr.storage.lock import get_lock, with_lock

TABLE = "jd_unseen_packages"
UNSEEN_SECONDS = 10 * 60
MAX_OBSERVATION_GAP = 15 * 60

_lock = get_lock(TABLE)


@with_lock(_lock)
def remember_submission(shared_state, package_id, title):
    """Track an accepted package until JDownloader lists it for the first time."""
    shared_state.get_db(TABLE).update_store(package_id, json.dumps({"title": title}))


@with_lock(_lock)
def forget_submission(shared_state, package_id):
    shared_state.get_db(TABLE).delete(package_id)


@with_lock(_lock)
def expired_submissions(shared_state, packages, links, collecting, now=None):
    """Return (package_id, title) of packages that never showed up.

    Call this only with complete, fresh JDownloader lists. One sighting ends the
    tracking for good, so a package removed later never counts as lost. The timer
    covers observed time only: it restarts while JDownloader collects links and
    after a gap between observations.
    """
    db = shared_state.get_db(TABLE)
    now = time.time() if now is None else now
    # Only the ID counts. The *arrs cannot follow a package without it, even if
    # its name matches, so it would stay neither finished nor failed.
    seen_ids = {str(row.get("comment")) for row in [*packages, *links]}
    expired = []
    for package_id, raw in db.retrieve_all_titles() or []:
        try:
            entry = json.loads(raw)
            title = str(entry["title"])
            since, last = entry.get("since"), entry.get("seen")
            continuous = (
                since is not None
                and since <= last
                and 0 <= now - last <= MAX_OBSERVATION_GAP
            )
        except (TypeError, ValueError, KeyError, AttributeError):
            db.delete(package_id)
            continue
        if package_id in seen_ids:
            db.delete(package_id)
            continue
        if collecting:
            db.update_store(package_id, json.dumps({"title": title}))
            continue
        since = since if continuous else now
        if now - since >= UNSEEN_SECONDS:
            db.delete(package_id)
            expired.append((package_id, title))
            continue
        db.update_store(
            package_id, json.dumps({"title": title, "since": since, "seen": now})
        )
    return expired
