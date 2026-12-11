"""Stratified historical lineup supplement. Sample dates fixed before reading results."""

from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import date, timedelta
import gzip
import json
from pathlib import Path
import re
import sys
from unicodedata import normalize
from urllib.request import urlopen
from lxml import html
from fingerprints import roster_hash


def parse(raw):
    doc = html.fromstring(raw.decode("utf-8"))
    grades = doc.xpath('//*[contains(@class,"icon_grade")]/text()')
    grade = normalize("NFKC", grades[0]).strip() if grades else ""
    out = {}
    for li in doc.xpath('//ul[contains(@class,"racecard_list")]/li[p[@class="race"]]'):
        a = li.xpath('./p[@class="race"]/a')[0]
        rid = re.search(r"/racedetail/(\d{16})/", a.get("href", ""))
        if not rid:
            continue
        lines = []
        line = []
        for token in li.xpath('.//div[@class="line_position_inner"]/span'):
            if "space" in token.get("class", "").split():
                if line:
                    lines.append(line)
                    line = []
            else:
                numbers = [t for t in token.xpath("./span/text()") if t.isdigit()]
                if len(numbers) > 1:
                    line = []
                    lines = []
                    break
                if numbers:
                    line.append(int(numbers[0]))
        if line:
            lines.append(line)
        roster = {}
        for tr in li.xpath('.//tr[td[@class="rider"]]'):
            car = tr.xpath('./td[@class="num"]//text()')
            if car and car[0].isdigit():
                roster[int(car[0])] = "".join(
                    tr.xpath('./td[@class="rider"]/text()')[0].split()
                )
        flattened = [n for group in lines for n in group]
        time = li.xpath('.//dt[text()="発走"]/following-sibling::dd[1]/text()')
        if len(roster) in (7, 9) and sorted(flattened) == sorted(roster):
            out[rid[1]] = [
                grade,
                normalize("NFKC", a.xpath('./span[@class="name"]/text()')[0]),
                time[0] if time else "",
                lines,
                roster,
            ]
    return out


def main(folder, cache):
    cache.mkdir(exist_ok=True, parents=True)
    meetings = {}
    for path in sorted(folder.glob("202[45]*csv")):
        for r in csv.DictReader(path.open(encoding="utf-8-sig")):
            rid = r["race_id"]
            if rid[:-2] in meetings:
                continue
            day = date.fromisoformat(rid[2:10]) + timedelta(days=int(rid[10:12]) - 1)
            if day.day in (4, 11, 18, 25):
                meetings[rid[:-2]] = r["venue_slug"]

    def get(item):
        rid, slug = item
        file = cache / (rid + ".json")
        if file.exists():
            return
        for _ in range(2):
            try:
                with urlopen(
                    f"https://keirin.kdreams.jp/{slug}/racecard/{rid}/", timeout=20
                ) as res:
                    rows = parse(res.read())
                if all(k.startswith(rid) for k in rows):
                    file.write_text(json.dumps(rows, ensure_ascii=False))
                    return
            except (OSError, ValueError, IndexError):
                pass

    with ThreadPoolExecutor(5) as pool:
        list(pool.map(get, sorted(meetings.items())))
    merged = {}
    for p in sorted(cache.glob("*.json")):
        merged.update(json.loads(p.read_text()))
    for card in merged.values():
        card[4] = roster_hash(card[4].items())
    dest = Path(__file__).with_name("linecards.json.gz")
    dest.write_bytes(
        gzip.compress(
            json.dumps(merged, ensure_ascii=False, sort_keys=True).encode(), mtime=0
        )
    )
    print(len(meetings), len(list(cache.glob("*.json"))), len(merged))


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
