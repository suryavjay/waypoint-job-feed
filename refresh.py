"""Publish one versioned snapshot of public internship listings."""

import json
import os
import tempfile
from datetime import datetime
from pathlib import Path

from internship_pipeline.ingestion import collect
from internship_pipeline.jobs import is_relevant, now_iso, validate_public_url
from internship_pipeline.storage import Store

# Keep the version 1 export explicit, including the fields in nested source records.
JOB_FIELDS = frozenset(
    [
        "id",
        "company",
        "title",
        "location",
        "url",
        "category",
        "description",
        "term",
        "season_evidence",
        "open_status",
        "active",
        "verified_at",
        "activity_evidence",
        "link_working",
        "ats",
        "board",
        "ats_id",
        "posted_at",
        "deadline",
        "work_mode",
        "sponsorship",
        "sponsorship_status",
        "compensation",
        "sources",
        "source_url",
        "discovery_source",
        "closed_at",
        "title_inferred_from_source_category",
    ]
)
RECORD_FIELDS = frozenset(
    ["key", "name", "id", "url", "status", "last_seen", "authoritative"]
)
MAX_ROWS = 20_000
MAX_BYTES = 30_000_000


def public_job(job):
    clean = {k: v for k, v in job.items() if k in JOB_FIELDS}
    clean["source_records"] = [
        {k: v for k, v in record.items() if k in RECORD_FIELDS}
        for record in job.get("source_records", [])
    ]
    # A consumer merging snapshots needs an explicit reset, not a missing field.
    if clean.get("open_status") == "open":
        clean["closed_at"] = None
    return clean


def publish(path, payload):
    """Replace a snapshot only after the full file is ready for readers."""
    if not 0 < len(payload["jobs"]) <= MAX_ROWS:
        raise RuntimeError("Refusing to publish an empty or oversized listing set")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".pending-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2, allow_nan=False)
            handle.write("\n")
        if os.path.getsize(name) > MAX_BYTES:
            raise RuntimeError("Snapshot exceeds the feed size limit")
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def validate_listing(row):
    """Keep invalid upstream data out of the version 1 feed."""
    job = row["job"]
    if not all(
        isinstance(job.get(k), str) and job[k].strip()
        for k in ("id", "company", "title")
    ):
        raise ValueError("Missing job identity")
    if job.get("open_status") not in ("open", "closed") or not isinstance(
        job.get("description", ""), str
    ):
        raise ValueError("Invalid job data")
    datetime.fromisoformat(row["first_seen"])
    datetime.fromisoformat(row["last_seen"])
    validate_public_url(job["url"], resolve=False)


def reconcile(store, previous, results):
    store.restore({**row, "job": public_job(row["job"])} for row in previous)
    for result in results:
        if result.success:
            store.upsert_jobs(result.jobs)
            store.record_source_result(result)
    rows = []
    for row in store.list_jobs():
        job = public_job(row["job"])
        if not is_relevant(job.get("title", "")):
            continue
        validate_listing(row)
        rows.append({**row, "job": job})
    return rows


def refresh(output, collector=collect):
    output = Path(output)
    previous = (
        json.loads(output.read_text(encoding="utf-8"))
        if output.exists()
        else {"jobs": []}
    )
    if previous.get("schema_version", 1) != 1:
        raise ValueError("Unsupported snapshot version")
    with tempfile.TemporaryDirectory(prefix="public-jobs-") as scratch:
        results = list(collector(Path(scratch)))
        if not any(result.success for result in results):
            raise RuntimeError("All sources failed. Keeping the previous snapshot.")
        rows = reconcile(Store(scratch), previous["jobs"], results)
    payload = {
        "schema_version": 1,
        "generated_at": now_iso(),
        "jobs": rows,
        "sources": [result.summary() for result in results],
        "observations": [
            {"key": result.key, "observed_ids": result.observed_ids}
            for result in results
            if result.can_confirm_absence
        ],
    }
    publish(output, payload)
    print(
        json.dumps(
            {
                "roles": len(rows),
                "open": sum(r["job"]["open_status"] == "open" for r in rows),
                "sources": len(results),
                "unavailable": sum(not r.success for r in results),
                "generated_at": payload["generated_at"],
            }
        )
    )
    return payload


if __name__ == "__main__":
    refresh(Path(__file__).parent / "feed/jobs.json")
