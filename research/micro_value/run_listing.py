"""Bound filtered Actions queries to UTC days to avoid GitHub's 1,000-run cap."""
from datetime import datetime, timedelta, timezone

JST = timezone(timedelta(hours=9))

def complete_run_pages(path, request, holdout, at):
    if "created=" in path or at.tzinfo is None:
        raise ValueError("invalid_history_query")
    day = datetime.strptime(holdout, "%Y%m%d").replace(tzinfo=JST).astimezone(timezone.utc).date()
    end = at.astimezone(timezone.utc).date()
    pages = []
    while day <= end:
        daily = request(path + "&created=" + day.isoformat(), paginate=True)
        if not isinstance(daily, list) or not daily:
            raise ValueError("history_listing_invalid:" + str(day))
        ids = {r["id"] for page in daily for r in page["workflow_runs"]}
        count = max(page["total_count"] for page in daily)
        if count >= 1000 or count != len(ids):
            raise ValueError("history_listing_incomplete:" + str(day))
        pages.extend(daily)
        print("verified_history_day", day.isoformat(), len(ids), flush=True)
        day += timedelta(days=1)
    return pages
