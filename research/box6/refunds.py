"""Read explicitly labeled two-car quinella cells from nine-rider meeting result pages."""

import csv
import json
import gzip
import re
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import urlopen
from lxml import html


def extract(raw):
    page = html.fromstring(raw.decode("utf8"))
    result = {}
    for a in page.xpath('//p[@class="race"]/a'):
        rid = re.search(r"/racedetail/(\d{16})/", a.get("href", ""))
        tables = a.xpath('following::table[@class="refund_table"][1]')
        if not rid or not tables:
            continue
        for cell in tables[0].xpath(".//th"):
            if "".join(cell.itertext()).strip() != "2車連":
                continue
            typ = cell.getnext()
            entries = (
                typ.getnext().xpath(".//dl")
                if typ.text_content().strip() == "複"
                else []
            )
            if len(entries) != 1:
                continue
            combo = entries[0].findtext("dt", "").strip()
            amount = entries[0].findtext("dd", "").strip()
            if re.fullmatch(r"[1-9]=[1-9]", combo) and re.fullmatch(
                r"[\d,]+円", amount
            ):
                result[rid[1]] = [
                    list(map(int, combo.split("="))),
                    int(amount[:-1].replace(",", "")),
                ]
    return result


def main(folder, cache):
    cache.mkdir(exist_ok=True, parents=True)
    meetings = set()
    for path in sorted(folder.glob("202[45]*csv")):
        groups = defaultdict(list)
        for r in csv.DictReader(path.open(encoding="utf-8-sig")):
            groups[r["race_id"]].append(r)
        meetings.update(
            (rows[0]["venue_slug"], rid[:-2])
            for rid, rows in groups.items()
            if len(rows) == 9
        )

    def get(item):
        slug, rid = item
        file = cache / (rid + ".json")
        if file.exists():
            return
        url = f"https://keirin.kdreams.jp/{slug}/raceresult/{rid}/"
        for _ in range(2):
            try:
                with urlopen(url, timeout=20) as s:
                    data = extract(s.read())
                if data and all(k.startswith(rid) for k in data):
                    file.write_text(json.dumps(data))
                    return
            except (OSError, ValueError):
                pass

    with ThreadPoolExecutor(5) as pool:
        list(pool.map(get, sorted(meetings)))
    combined = {}
    for f in sorted(cache.glob("*.json")):
        combined.update(json.loads(f.read_text()))
    Path(__file__).with_name("refund9.json.gz").write_bytes(
        gzip.compress(json.dumps(combined, sort_keys=True).encode(), mtime=0)
    )
    print(len(meetings), len(list(cache.glob("*.json"))), len(combined))


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
