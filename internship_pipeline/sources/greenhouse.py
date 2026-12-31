import json
import re
from concurrent.futures import ThreadPoolExecutor

from ..jobs import fetch_url, is_relevant
from .base import SOURCE_ERRORS, SourceResult, normalize


def fetch(board, company):
    url = f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs"
    result = SourceResult("greenhouse:" + board, "Greenhouse", url, authoritative=True)
    try:
        if not re.fullmatch(r"[\w-]+", board):
            raise ValueError("Invalid Greenhouse board")
        # First fetch compact records; only potential internships need full descriptions.
        data = json.loads(fetch_url(url))
        if not isinstance(data.get("jobs"), list):
            raise TypeError("Missing Greenhouse jobs array")

        all_rows = data["jobs"]
        for raw in all_rows:
            result.observe(raw.get("id"))
        total = (data.get("meta") or {}).get("total")
        if total is not None and int(total) != len(all_rows):
            result.complete = False
            result.error = (
                f"Greenhouse reported {total} jobs but returned {len(all_rows)}"
            )
        candidates = [r for r in all_rows if is_relevant(r.get("title", ""))]

        def detail(raw):
            try:
                detail_url = url + "/" + str(raw["id"]) + "?content=true"
                full = json.loads(fetch_url(detail_url))
                if str(full.get("id")) != str(raw["id"]):
                    raise ValueError("Job identity differs")
                job = normalize(
                    {**raw, **full},
                    source_key=result.key,
                    source_name=result.name,
                    source_url=detail_url,
                    company=company,
                    authoritative=True,
                )
                if job:
                    job.update(ats="greenhouse", board=board, ats_id=str(raw["id"]))
                return job, None
            except SOURCE_ERRORS as exc:
                return None, str(exc)

        with ThreadPoolExecutor(max_workers=4) as pool:
            for job, error in pool.map(detail, candidates):
                if job:
                    result.jobs.append(job)
                if error:
                    result.complete = False
                    result.error = error
        return result
    except SOURCE_ERRORS as exc:
        result.success = False
        result.complete = False
        result.error = str(exc)
        return result
