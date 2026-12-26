---
title: Fail packages that JDownloader accepts but never lists
author: Quasarr
date: 2026-12-26
touches:
  - quasarr/downloads/packages/unseen.py
  - quasarr/downloads/backends/jdownloader.py
  - quasarr/downloads/backends/__init__.py
---

## Decided
A package that JDownloader accepted but did not list within ten observed minutes fails, so Radarr and Sonarr grab another release.

Why: JDownloader can answer a submission with success and then drop links it cannot use. The package is then in no list, so it was neither in the queue nor in the history and the grab was lost without a trace.

## Watch out
- Submissions are kept in the database. A restart must not end the tracking, because nothing else knows about the package.
- One sighting ends the tracking for good. A package that a user removes in JDownloader later is not a failure.
- Only the package ID counts as a sighting. A matching title can belong to another package.
- Only complete, fresh lists count, and the wait starts again while JDownloader collects links or after a gap in polling.
