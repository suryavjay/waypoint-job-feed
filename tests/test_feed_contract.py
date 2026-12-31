"""Exercise publication across consecutive snapshots without a network call."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from internship_pipeline.sources import ashby, greenhouse, lever
from internship_pipeline.sources.base import SourceResult, normalize
from refresh import refresh

BOARD = "https://boards-api.greenhouse.io/v1/boards/example/jobs"
POSTING = {
    "id": 42,
    "title": "Software Engineer Intern Summer 2027",
    "absolute_url": "https://job-boards.greenhouse.io/example/jobs/42",
    "content": "Summer 2027 internship in Austin",
    "location": {"name": "Austin, TX"},
}


def board(**kwargs):
    return SourceResult(
        "greenhouse:example", "Greenhouse", BOARD, authoritative=True, **kwargs
    )


def community(*urls):
    result = SourceResult("index", "Index", "https://index.example/jobs")
    for url in urls:
        result.jobs.append(
            normalize(
                {**POSTING, "url": url, "company": "Example"},
                source_key=result.key,
                source_name=result.name,
                source_url=result.url,
            )
        )
    return result


def published():
    with patch.object(
        greenhouse,
        "fetch_url",
        side_effect=[
            json.dumps({"jobs": [POSTING], "meta": {"total": 1}}),
            json.dumps(POSTING),
        ],
    ):
        return greenhouse.fetch("example", "Example")


class FeedContractTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.output = Path(directory) / "jobs.json"
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def publish(self, *results):
        payload = refresh(self.output, lambda _: results)
        self.assertEqual(json.loads(self.output.read_text()), payload)
        return payload

    def test_reopening_explicitly_resets_closure_and_preserves_identity(self):
        first = self.publish(published())["jobs"][0]
        closed = self.publish(board())["jobs"][0]
        self.assertTrue(closed["job"]["closed_at"])
        self.assertEqual(closed["last_seen"], first["last_seen"])
        again = self.publish(board())["jobs"][0]
        self.assertEqual(again["job"]["closed_at"], closed["job"]["closed_at"])
        reopened = self.publish(published())["jobs"][0]
        self.assertEqual(reopened["id"], first["id"])
        self.assertEqual(reopened["first_seen"], first["first_seen"])
        self.assertEqual(reopened["job"]["open_status"], "open")
        self.assertIsNone(reopened["job"]["closed_at"])

    def test_repairs_open_rows_in_existing_snapshot_without_a_new_sighting(self):
        previous = self.publish(published())
        old = previous["jobs"][0]
        old["job"]["closed_at"] = "2026-09-01T12:00:00Z"
        self.output.write_text(json.dumps(previous))
        current = self.publish(community())["jobs"][0]
        self.assertIsNone(current["job"]["closed_at"])
        self.assertEqual(current["first_seen"], old["first_seen"])
        self.assertEqual(current["last_seen"], old["last_seen"])

    def test_only_complete_official_boards_publish_absence_evidence(self):
        first = self.publish(published())["jobs"][0]
        failed = board(success=False, complete=False, error="Unavailable")
        partial = board(complete=False, error="Truncated")
        for result in (failed, partial):
            with self.subTest(error=result.error):
                current = self.publish(community(), result)
                self.assertEqual(current["observations"], [])
                self.assertEqual(current["jobs"][0], first)
        other = SourceResult(
            "greenhouse:other", "Greenhouse", BOARD, authoritative=True
        )
        current = self.publish(other)
        self.assertEqual(current["jobs"][0], first)
        self.assertEqual(
            current["observations"], [{"key": other.key, "observed_ids": []}]
        )

    def test_greenhouse_board_shorter_than_reported_total_is_incomplete(self):
        self.publish(published())
        with patch.object(
            greenhouse, "fetch_url", return_value='{"jobs": [], "meta": {"total": 1}}'
        ):
            result = greenhouse.fetch("example", "Example")
        self.assertFalse(result.complete)
        current = self.publish(community(), result)
        self.assertEqual(current["observations"], [])
        self.assertEqual(current["jobs"][0]["job"]["open_status"], "open")

    def test_board_without_identifiable_posting_cannot_close_a_job(self):
        cases = [
            (ashby, {"jobs": [{"title": "Intern"}]}),
            (lever, [{"id": None, "text": "Intern"}]),
            (greenhouse, {"jobs": [{"id": None, "title": "Intern"}]}),
        ]
        for adapter, data in cases:
            with (
                self.subTest(adapter=adapter.__name__),
                patch.object(adapter, "fetch_url", return_value=json.dumps(data)),
            ):
                result = adapter.fetch("example", "Example")
                self.assertFalse(result.complete)
                self.assertTrue(result.error)

    def test_missing_detail_cannot_publish_a_closure(self):
        self.publish(published())
        another = {**POSTING, "id": 43}
        with patch.object(
            greenhouse,
            "fetch_url",
            side_effect=[json.dumps({"jobs": [another]}), TimeoutError("timeout")],
        ):
            result = greenhouse.fetch("example", "Example")
        self.assertTrue(result.success)
        self.assertFalse(result.complete)
        current = self.publish(result)
        self.assertEqual(current["observations"], [])
        self.assertEqual(current["jobs"][0]["job"]["open_status"], "open")

    def test_ineligible_board_titles_still_count_as_seen(self):
        self.publish(published())
        with patch.object(
            greenhouse,
            "fetch_url",
            return_value='{"jobs":[{"id":42,"title":"Engineering"}]}',
        ):
            result = greenhouse.fetch("example", "Example")
        current = self.publish(result)
        self.assertEqual(current["observations"][0]["observed_ids"], ["42"])
        self.assertEqual(current["jobs"][0]["job"]["open_status"], "open")

    def test_query_only_posting_ids_and_tracking_variants(self):
        for key in ("jr_id", "ashby_jid", "gh_jid"):
            with self.subTest(key=key):
                self.output.unlink(missing_ok=True)
                prefix = "https://careers.example/posting?" + key + "="
                current = self.publish(
                    community(
                        prefix + "123",
                        prefix + "456",
                        prefix + "456&utm_source=board&ref=test",
                    )
                )
                self.assertEqual(
                    {r["job"]["url"] for r in current["jobs"]},
                    {prefix + "123", prefix + "456"},
                )
                self.assertEqual(len(current["jobs"]), 2)
                restored = self.publish(community())
                self.assertEqual(current["jobs"], restored["jobs"])

    def test_empty_initial_run_does_not_publish_an_unusable_feed(self):
        with self.assertRaises(RuntimeError):
            self.publish(community())
        self.assertFalse(self.output.exists())

    def test_unknown_input_columns_cannot_cross_the_public_boundary(self):
        source = published()
        marker = "never-export-this"
        source.jobs[0]["notes"] = marker
        source.jobs[0]["source_records"][0]["metadata"] = marker
        current = self.publish(source)
        self.assertEqual(current["schema_version"], 1)
        self.assertEqual(
            set(current),
            {"schema_version", "generated_at", "jobs", "sources", "observations"},
        )
        self.assertEqual(
            set(current["jobs"][0]),
            {
                "id",
                "job",
                "first_seen",
                "last_seen",
                "canonical_url",
                "ats_key",
                "dedupe_key",
            },
        )
        self.assertNotIn(marker, self.output.read_text())

    def test_repeated_lever_page_is_not_a_complete_board(self):
        page = json.dumps([{"id": str(n), "text": "Engineering"} for n in range(100)])
        with patch.object(lever, "fetch_url", side_effect=[page, page]) as fetch:
            result = lever.fetch("example", "Example")
        self.assertEqual(fetch.call_count, 2)
        self.assertFalse(result.can_confirm_absence)
        self.assertIn("Repeated", result.error)

    def test_absence_without_a_posting_id_is_not_evidence(self):
        source = community("https://example.org/jobs/intern")
        source.jobs[0].update(ats="greenhouse", board="example", ats_id=None)
        current = self.publish(source, board())
        self.assertEqual(current["jobs"][0]["job"]["open_status"], "open")

    def test_failed_write_does_not_replace_the_last_good_snapshot(self):
        self.publish(published())
        before = self.output.read_bytes()
        with patch("refresh.MAX_BYTES", 10), self.assertRaises(RuntimeError):
            self.publish(board())
        self.assertEqual(self.output.read_bytes(), before)
        self.assertEqual(list(self.output.parent.iterdir()), [self.output])

    def test_rejects_conflicting_ids_or_unknown_schema_without_replacing_snapshot(self):
        good = self.publish(published())
        row = good["jobs"][0]
        for invalid in (
            {"jobs": [row, row]},
            {"jobs": [{**row, "id": "other"}]},
            {"schema_version": 2},
        ):
            self.output.write_text(json.dumps({**good, **invalid}))
            before = self.output.read_bytes()
            with self.assertRaises(ValueError):
                self.publish(community())
            self.assertEqual(self.output.read_bytes(), before)

    def test_invalid_job_cannot_replace_published_data(self):
        self.publish(published())
        before = self.output.read_bytes()
        source = community("https://example.org/jobs/99")
        source.jobs[0]["title"] = "Data Scientist Intern Summer 2027"
        source.jobs[0]["description"] = {"invalid": True}
        with self.assertRaises(ValueError):
            self.publish(source)
        self.assertEqual(self.output.read_bytes(), before)
