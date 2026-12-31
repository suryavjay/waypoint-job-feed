import unittest

from internship_pipeline.ingestion import select_boards
from internship_pipeline.jobs import DEFAULT_BOARDS
from internship_pipeline.sources.base import SourceResult


def feed(*names, success=True):
    return SourceResult(
        "index",
        "Index",
        "https://index.example",
        jobs=[
            {"board": name, "company": name, "ats": "lever", "open_status": "open"}
            for name in names
        ],
        success=success,
    )


class BoardSelectionTests(unittest.TestCase):
    def test_configured_and_discovered_targets_precede_other_boards(self):
        watched = [
            {"name": "First", "boards": [{"ats": "ashby", "board": "first"}]},
            {"name": "Second"},
        ]
        results = [feed("other", "second", "third")]
        boards = select_boards(results, watched, len(DEFAULT_BOARDS) + 2)
        self.assertEqual(
            boards[-2:],
            [(("ashby", "first"), "First"), (("lever", "second"), "Second")],
        )

    def test_failed_feeds_and_duplicates_do_not_consume_the_budget(self):
        results = [
            feed("unavailable", success=False),
            feed("one", "one", "two", "three"),
        ]
        boards = select_boards(results, [], len(DEFAULT_BOARDS) + 2)
        self.assertEqual(
            [key for key, name in boards[-2:]], [("lever", "one"), ("lever", "two")]
        )

    def test_board_budget_applies_even_to_configured_boards(self):
        self.assertEqual(len(select_boards([], [], 1)), 1)
        self.assertEqual(len(select_boards([], [], 0)), 0)
