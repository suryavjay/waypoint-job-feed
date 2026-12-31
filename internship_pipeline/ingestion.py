"""Collect community listings, then check employer boards within a fixed budget."""

from concurrent.futures import ThreadPoolExecutor

from .companies import company_key, targets
from .jobs import COMPANIES, DEFAULT_BOARDS
from .sources import applyguy, ashby, greenhouse, lever, quant, simplify, vansh

FEEDS = (simplify, applyguy, vansh, quant)
ATS = {"greenhouse": greenhouse, "lever": lever, "ashby": ashby}


def select_boards(results, watched, max_boards):
    """Check configured employers first, then fill remaining slots from open jobs."""
    lookup = {company_key(company["name"]): company["name"] for company in watched}
    boards = {("greenhouse", board): COMPANIES[board] for board in DEFAULT_BOARDS}
    for company in watched:
        for board in company.get("boards", []):
            boards[(board["ats"], board["board"])] = company["name"]

    discovered = {}
    for result in results:
        if not result.success:
            continue
        for job in result.jobs:
            if not job.get("board") or job.get("ats") not in ATS:
                continue
            key = job["ats"], job["board"]
            name = lookup.get(company_key(job["company"]))
            if name:
                boards[key] = name
            elif job["open_status"] == "open":
                discovered.setdefault(key, job["company"])

    for key, company in discovered.items():
        if len(boards) >= max_boards:
            break
        boards.setdefault(key, company)
    return list(boards.items())[:max_boards]


def _fetch_board(item):
    (ats, board), company = item
    return ATS[ats].fetch(board, company)


def collect(root, *, max_boards=80):
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda adapter: adapter.fetch(), FEEDS))
    boards = select_boards(results, targets(root), max_boards)
    with ThreadPoolExecutor(max_workers=6) as pool:
        results.extend(pool.map(_fetch_board, boards))
    return results
