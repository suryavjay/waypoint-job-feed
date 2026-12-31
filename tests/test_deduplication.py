import tempfile
import unittest

from internship_pipeline.sources.base import identity_fields, normalized_location
from internship_pipeline.storage import Store


def listing(id, url, **extra):
    return dict(
        id=id,
        url=url,
        company="Palantir",
        title="Software Engineer Intern",
        location="NYC; San Francisco, CA",
        open_status="open",
        **extra,
    )


class DeduplicationTests(unittest.TestCase):
    def test_google_www_link_variants(self):
        self.assertEqual(
            identity_fields(
                listing(
                    "a",
                    "https://www.google.com/about/careers/applications/jobs/results/123",
                )
            )[0],
            identity_fields(
                listing(
                    "b",
                    "https://google.com/about/careers/applications/jobs/results/123",
                )
            )[0],
        )

    def test_san_francisco_not_corrupted(self):
        self.assertEqual(normalized_location("San Francisco, CA"), "sanfranciscoca")
        self.assertEqual(
            normalized_location("San Fran, California, USA"), "sanfranciscoca"
        )

    def test_location_order_and_spelling(self):
        self.assertEqual(
            normalized_location("NYC; SF"),
            normalized_location("San Francisco, CA; New York, NY, United States"),
        )
        self.assertNotEqual(
            normalized_location("Cambridge, MA"), normalized_location("Cambridge, UK")
        )

    def test_cross_board_aliases_share_a_stable_id_and_first_sighting(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            first = listing("first", "https://company.example/123")
            second = {
                **first,
                "id": "second",
                "url": "https://board.example/123",
                "company": "Palantir Technologies",
                "title": "Software Engineering Internship — Summer 2027",
                "location": "San Francisco, CA; New York, NY, United States",
            }
            self.assertEqual(identity_fields(first)[2], identity_fields(second)[2])
            store.upsert_jobs([first])
            before = store.list_jobs()[0]
            store.upsert_jobs([second])
            rows = store.list_jobs()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["id"], first["id"])
            self.assertEqual(rows[0]["job"]["id"], first["id"])
            self.assertEqual(rows[0]["first_seen"], before["first_seen"])

    def test_restoring_published_rows_never_rematches_distinct_ids(self):
        # After a feed changes a link, two old rows can have the same weak
        # employer/title/location key. Neither is a new observation.
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            seen = "2026-09-17T12:00:00Z"
            rows = [
                {
                    "id": key,
                    "job": listing(key, url),
                    "first_seen": seen,
                    "last_seen": seen,
                }
                for key, url in (
                    ("a", "https://careers.example/12"),
                    ("b", "https://other.example/34"),
                )
            ]
            store.restore(rows)
            self.assertEqual([row["id"] for row in store.list_jobs()], ["a", "b"])
            self.assertTrue(all(row["last_seen"] == seen for row in store.list_jobs()))

    def test_two_feeds_with_seven_identically_titled_openings(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            for source, host in (
                ("one", "boards.greenhouse.io"),
                ("two", "job-boards.greenhouse.io"),
            ):
                store.upsert_jobs(
                    [
                        listing(
                            f"{source}-{number}",
                            f"https://{host}/example/jobs/{number}?utm_source={source}",
                            sources=[source],
                            source_records=[{"key": source, "status": "open"}],
                        )
                        for number in range(1, 8)
                    ]
                )
            rows = store.list_jobs()
            self.assertEqual(len(rows), 7)
            self.assertEqual(
                {row["ats_key"] for row in rows},
                {f"greenhouse:{n}" for n in range(1, 8)},
            )
            for row in rows:
                self.assertEqual(row["job"]["sources"], ["one", "two"])
                self.assertEqual(len(row["job"]["source_records"]), 2)

    def test_distinct_same_site_requisitions_are_not_collapsed(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            store.upsert_jobs(
                [
                    listing("a", "https://company.example/jobs/123"),
                    listing("b", "https://company.example/jobs/124"),
                ]
            )
            self.assertEqual(len(store.list_jobs()), 2)

    def test_distinct_ats_and_phd_roles_remain_separate(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            store.upsert_jobs(
                [
                    listing("a", "https://jobs.lever.co/company/123"),
                    listing("b", "https://jobs.lever.co/company/124"),
                ]
            )
            self.assertEqual(len(store.list_jobs()), 2)
        self.assertNotEqual(
            identity_fields(listing("a", "https://company.example/123"))[2],
            identity_fields(
                {
                    **listing("b", "https://board.example/123"),
                    "title": "Software Engineer Intern — PhD",
                }
            )[2],
        )

    def test_drop_redundant_ats_parameter_only_when_path_matches(self):
        for url, key in (
            ("https://jobs.ashbyhq.com/example/123", "ashby_jid"),
            ("https://job-boards.greenhouse.io/example/jobs/123", "gh_jid"),
        ):
            with self.subTest(key=key):
                query = url + "?" + key + "="
                self.assertEqual(identity_fields(listing("one", query + "123"))[0], url)
                self.assertEqual(
                    identity_fields(listing("two", query + "456"))[0], query + "456"
                )
