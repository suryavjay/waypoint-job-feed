# Waypoint | Internship listing pipeline

Waypoint combines Summer 2027 internships from four community feeds and up to 80 employer job boards into [one JSON feed](https://raw.githubusercontent.com/suryavjay/waypoint-job-feed/main/feed/jobs.json). It keeps a history of listings so a failed request doesn’t make jobs disappear.

The [December 31 snapshot](https://github.com/suryavjay/waypoint-job-feed/blob/ae03d8c3b5c5f7f3fbe9adc6692bc3c7fcd37549/feed/jobs.json) contained **6,171 listings**, including closed roles. For **1,541** of them, Waypoint held evidence from more than one source. A source can report a posting or help establish that it closed.

## Seven jobs with the same title

Simplify and ApplyGuy each listed seven Bandwidth openings for “Software Engineer Intern” in Raleigh. Matching by company, title and location would have collapsed 14 records into one job. The Greenhouse posting IDs showed that there were seven distinct openings.

[Waypoint’s SQLite index](internship_pipeline/storage.py) checks stable listing IDs, normalized URLs and employer posting IDs before trying a match on the text. The [matching rules](internship_pipeline/sources/base.py) preserve query parameters such as `jr_id` that can identify a posting. A text match cannot override conflicting posting IDs. A [regression test](tests/test_deduplication.py) reproduces the seven-opening case with local fixtures.

## How a refresh works

[Collection](internship_pipeline/ingestion.py) starts with Simplify, ApplyGuy, Vansh and Northwestern FinTech. Waypoint checks the [employer watchlist](internship_pipeline/config/target_companies.json) first when choosing Greenhouse, Lever and Ashby boards. It fills the remaining slots with boards found in open listings.

[The publisher](refresh.py) loads the previous snapshot into a temporary SQLite database while preserving listing IDs and first-seen dates. It merges new records and publishes a versioned snapshot. The public workflow only reads postings and writes the feed. Personal ranking runs separately. This code never submits applications.

### When a posting goes missing

Only a successful, complete response from the relevant employer board can establish closure by absence. A timeout or a partial board supplies no such evidence. A missing community entry also leaves the previous status intact. If every source fails, the publisher keeps the previous file.

An open status can be stale. Check the employer’s posting before relying on it.

| Field | Meaning |
| --- | --- |
| `generated_at` | When Waypoint built this snapshot |
| `sources` | Each source’s result, including partial responses and errors |
| `observations` | Posting IDs from complete employer boards, including jobs outside the internship filter |
| `first_seen` and `last_seen` | When Waypoint first and most recently saw the listing |
| `job.posted_at` | Publication time reported by the source, when available |
| `job.verified_at` | Time of the employer check associated with the listing, when available |
| `job.closed_at` | Recorded closure time when available. Reopening clears it to `null` |
| `job.source_records` | Source-level status and observation times used to reconcile the listing |

## Run locally

Use Python 3.12 in a virtual environment. The tests use local fixtures and make no live requests.

```sh
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

Run `python refresh.py` to fetch live listings and replace your local copy of `feed/jobs.json`.

[GitHub Actions](.github/workflows/refresh.yml) requests two runs per hour and runs the tests before each refresh. Scheduled runs can be delayed. Check [recent runs](https://github.com/suryavjay/waypoint-job-feed/actions/workflows/refresh.yml) or the feed’s `generated_at` for actual update times.
