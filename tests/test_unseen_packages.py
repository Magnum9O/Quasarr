import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from quasarr.downloads.backends import forget_receipts
from quasarr.downloads.backends.contract import DownloadRequest
from quasarr.downloads.backends.jdownloader import JDownloaderBackend
from quasarr.downloads.packages import unseen

PACKAGE_ID = "Quasarr_movies_deadbeefdeadbeefdeadbeefdeadbeef"
TITLE = "Sample.Release.2026"


class FakeDatabase:
    def __init__(self):
        self.rows = {}

    def retrieve(self, key):
        return self.rows.get(key)

    def retrieve_all_titles(self):
        return [[key, value] for key, value in self.rows.items()] or None

    def update_store(self, key, value):
        self.rows[key] = value

    store = update_store

    def delete(self, key):
        self.rows.pop(key, None)


class JdUnseenPackageTests(unittest.TestCase):
    def setUp(self):
        category = patch(
            "quasarr.downloads.packages.get_download_category_from_package_id",
            return_value="movies",
        )
        category.start()
        self.addCleanup(category.stop)
        statistics = patch("quasarr.downloads.StatsHelper")
        statistics.start()
        self.addCleanup(statistics.stop)
        clock = patch.object(unseen, "time")
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        self.clock.time.return_value = 1000

        self.device = Mock()
        self.device.linkgrabber.query_packages.return_value = []
        self.device.linkgrabber.query_links.return_value = []
        self.device.linkgrabber.is_collecting.return_value = False
        self.device.linkgrabber.add_links.return_value = {"id": 1}
        self.device.downloads.query_packages.return_value = []
        self.device.downloads.query_links.return_value = []
        self.databases = {}
        self.state = SimpleNamespace(
            values={"device": self.device},
            get_device=lambda: self.device,
            get_db=lambda name: self.databases.setdefault(name, FakeDatabase()),
            run_device_request=lambda _, send, **__: send(self.device),
        )
        self.backend = JDownloaderBackend(self.state)

    def submit(self):
        request = DownloadRequest(
            PACKAGE_ID, TITLE, ("https://mirror-a.invalid/file",), "", ""
        )
        return self.backend.submit(request)

    def poll(self, *times, **kwargs):
        for now in times:
            self.clock.time.return_value = now
            self.backend.snapshot(**kwargs)

    @property
    def failed(self):
        return self.state.get_db("failed").rows

    @property
    def tracked(self):
        return self.state.get_db(unseen.TABLE).rows

    def test_accepted_package_that_never_appears_fails(self):
        self.assertTrue(self.submit())
        self.poll(1000, 1300, 1599)
        self.assertEqual(self.failed, {})

        self.poll(1600)
        self.assertEqual(
            json.loads(json.loads(self.failed[PACKAGE_ID])),
            {
                "title": TITLE,
                "error": "JDownloader accepted the links but never listed the package.",
            },
        )
        self.assertEqual(self.tracked, {})

    def test_rejected_links_are_not_tracked(self):
        self.device.linkgrabber.add_links.return_value = None
        self.assertFalse(self.submit())
        self.assertEqual(self.tracked, {})

    def test_one_sighting_ends_the_tracking_for_good(self):
        # A user may delete the package in JDownloader afterwards: not a failure.
        sightings = {
            "package comment": ("linkgrabber", {"comment": PACKAGE_ID}, {}),
            "link comment": ("linkgrabber", {}, {"comment": PACKAGE_ID}),
            "downloader": ("downloads", {"comment": PACKAGE_ID}, {}),
        }
        for name, (location, package, link) in sightings.items():
            with self.subTest(name):
                self.submit()
                api = getattr(self.device, location)
                api.query_packages.return_value = [{"uuid": 1, "name": "x9", **package}]
                api.query_links.return_value = [
                    {"uuid": 2, "packageUUID": 1, "name": "x9.mkv", **link}
                ]
                self.poll(1000)
                self.assertEqual(self.tracked, {})
                api.query_packages.return_value = []
                api.query_links.return_value = []
                self.poll(1300, 1600, 1900)
                self.assertEqual(self.failed, {})

    def test_similar_packages_do_not_hide_a_lost_one(self):
        other = PACKAGE_ID.replace("dead", "cafe")
        cases = {
            "same title, other ID": ({"name": TITLE, "comment": other}, {}),
            "other ID on the link": ({"name": TITLE}, {"comment": other}),
            "same title without an ID": ({"name": TITLE}, {}),
        }
        for name, (package, link) in cases.items():
            with self.subTest(name):
                self.failed.clear()
                self.submit()
                grabber = self.device.linkgrabber
                grabber.query_packages.return_value = [{"uuid": 1, **package}]
                grabber.query_links.return_value = [
                    {"uuid": 2, "packageUUID": 1, "name": "x9.mkv", **link}
                ]
                self.poll(1000, 1300, 1600)
                self.assertIn(PACKAGE_ID, self.failed)

    def test_only_observed_time_counts(self):
        self.submit()
        self.poll(1000, 1500)
        # Nobody asked for a while, then JDownloader was busy collecting.
        self.poll(9000, 9500)
        self.device.linkgrabber.is_collecting.return_value = True
        self.poll(9599, 9700)
        self.device.linkgrabber.is_collecting.return_value = False
        self.poll(9800, 10399)
        self.assertEqual(self.failed, {})
        self.poll(10400)
        self.assertIn(PACKAGE_ID, self.failed)

    def test_unreadable_jdownloader_never_fails_a_package(self):
        self.submit()
        self.poll(1000, 1500)
        before = dict(self.tracked)
        self.device.downloads.query_packages.return_value = None
        with self.assertRaises(TypeError):
            self.poll(1700)
        self.device.downloads.query_packages.return_value = []
        self.poll(1700, advance=False)
        self.assertEqual((self.failed, self.tracked), ({}, before))

    def test_cancel_and_handover_end_the_tracking(self):
        self.submit()
        self.backend.remove(PACKAGE_ID, missing_ok=True)
        self.assertEqual(self.tracked, {})

        self.submit()
        forget_receipts(self.state, PACKAGE_ID, skip="jdownloader")
        self.assertIn(PACKAGE_ID, self.tracked)
        with patch("quasarr.downloads.backends._job_modules", return_value={}):
            forget_receipts(self.state, PACKAGE_ID, skip="haul")
        self.assertEqual(self.tracked, {})

    def test_unreadable_record_is_dropped(self):
        for raw in ("no json", "[]", "{}", '{"title": "x", "since": 1}'):
            with self.subTest(raw):
                self.tracked[PACKAGE_ID] = raw
                self.poll(1000)
                self.assertEqual((self.failed, self.tracked), ({}, {}))


if __name__ == "__main__":
    unittest.main()
