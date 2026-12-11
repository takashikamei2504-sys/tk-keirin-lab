"""Verify two independently selected seven-rider settlements per month by labeled refund cell."""

import json
import random
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import urlopen
import csv

from cards import ROOT, historical
from refunds import extract


def main(monthly, aux):
    rows = historical(monthly, aux, defaultdict(Counter))
    groups = defaultdict(list)
    slugs = {}
    for file in sorted(monthly.glob("202[45]*csv")):
        for row in csv.DictReader(file.open(encoding="utf-8-sig")):
            slugs[row["race_id"][:2]] = row["venue_slug"]
    for r in rows:
        if r["size"] == 7 and "2車複" in r["payouts"]:
            groups[r["day"][:7]].append(r)
    rng = random.Random(613)
    sample = [
        r
        for month in sorted(groups)
        for r in rng.sample(sorted(groups[month], key=lambda r: r["id"]), 2)
    ]

    def check(r):
        rid = r["id"]
        url = f"https://keirin.kdreams.jp/{slugs[rid[:2]]}/raceresult/{rid[:-2]}/"
        original, amount = r["payouts"]["2車複"]
        with urlopen(url, timeout=30) as res:
            lookup = extract(res.read()).get(rid)
        return {
            "id": rid,
            "url": url,
            "archive": [sorted(original), amount],
            "labeled_cell": lookup,
            "agrees": bool(
                lookup and sorted(lookup[0]) == sorted(original) and lookup[1] == amount
            ),
        }

    with ThreadPoolExecutor(4) as pool:
        checks = list(pool.map(check, sample))
    (ROOT / "quinella-audit.json").write_text(json.dumps(checks, indent=1))
    print(sum(r["agrees"] for r in checks), len(checks))


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
