"""Build separate historical and recent research cohorts from pinned local archives."""

import csv
import gzip
import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path

from regions import REGION, geography
from fingerprints import roster_hash

ROOT = Path(__file__).parent
MEN = {"SS", "S1", "S2", "A1", "A2", "A3"}
MARKETS = ("2車単", "3連単", "2車複")


def name(value):
    return "".join(value.split()[:2])


def grouped_aux(folder):
    records = {}
    for path in sorted(folder.glob("history_202[45]*.csv")):
        groups = defaultdict(list)
        for r in csv.DictReader(path.open(encoding="utf-8-sig")):
            groups[r["date"], r["venueCode"], r["raceNumber"]].append(r)
        for key, rows in groups.items():
            try:
                podium = sorted(rows, key=lambda r: int(r["rank"]))
                roster = tuple(
                    sorted((int(r["carNumber"]), name(r["playerName"])) for r in rows)
                )
                labels = tuple(int(r["carNumber"]) for r in podium[:3])
                pay = tuple(
                    int(podium[0][s])
                    for s in ("payout2tan", "payout3tan", "payout2fuku")
                )
                if not all(x >= 100 and x % 10 == 0 for x in pay):
                    continue
                grade = podium[0]["grade"]
                value = roster, labels, pay, grade
                records[key] = value if records.get(key, value) == value else None
            except (ValueError, KeyError):
                continue
    return records


def canonical(day, rid, riders, session, meta, payouts):
    ordered = sorted(riders, key=lambda r: (-r["score"], r["car"]))
    tier = (
        "S級"
        if all(r["tier"].startswith("S") for r in ordered)
        else ("チャレンジ" if all(r["tier"] == "A3" for r in ordered) else "A級")
    )
    return dict(
        day=day,
        id=rid,
        riders=ordered,
        size=len(ordered),
        tier=tier,
        session=session,
        meta=meta,
        payouts=payouts,
    )


def historical(folder, aux, audit, extension=False):
    manifest = json.loads((ROOT / "sources.json").read_text())
    extra = {} if extension else grouped_aux(aux)
    refund_file = ROOT / "refund9.json.gz"
    official = (
        json.loads(gzip.decompress(refund_file.read_bytes()))
        if refund_file.exists()
        else {}
    )
    card_path = ROOT / "linecards.json.gz"
    supplement = (
        json.loads(gzip.decompress(card_path.read_bytes()))
        if card_path.exists() and not extension
        else {}
    )
    out = []
    seen = set()
    for filename, digest in sorted(manifest["files"].items()):
        if not filename.startswith(("2026",) if extension else ("2024", "2025")):
            continue
        path = folder / filename
        raw = path.read_bytes()
        assert hashlib.sha1(f"blob {len(raw)}\0".encode() + raw).hexdigest() == digest
        groups = defaultdict(list)
        for row in csv.DictReader(path.open(encoding="utf-8-sig")):
            groups[row["race_id"]].append(row)
        for rid, rows in groups.items():
            if rid in seen:
                raise ValueError(f"duplicate {rid}")
            seen.add(rid)
            if not re.fullmatch(r"\d{12}00\d{2}", rid):
                continue
            start = date.fromisoformat(rid[2:10])
            session = int(rid[10:12])
            day = start + timedelta(days=session - 1)
            if extension and (day.year != 2026 or day.isoformat() >= "2026-09-12"):
                continue
            if not extension and day.year not in (2024, 2025):
                continue
            rows = list({tuple(r.items()): r for r in rows}.values())
            if len(rows) not in (7, 9) or any(
                r["player_class"] not in MEN for r in rows
            ):
                continue
            month = day.isoformat()[:7]
            audit[month]["男子7・9車候補"] += 1
            try:
                if not 1 <= session <= 7 or any(
                    date.fromisoformat(r["date"]) not in (day, start)
                    or int(r["race_no"]) != int(rid[-2:])
                    for r in rows
                ):
                    continue
                riders = [
                    dict(
                        car=int(r["banum"]),
                        score=float(r["race_score"]),
                        age=int(r["age"]),
                        style=r["running_style"],
                        tier=r["player_class"],
                    )
                    for r in rows
                ]
                for rider, row in zip(riders, rows):
                    pref = row["pref"].strip()
                    pieces = row["player_name"].split()
                    if pref not in REGION and len(pieces) == 3:
                        pref = pieces[2] + pref
                    geography(rider, rid[:2], pref)
                if {r["car"] for r in riders} != set(range(1, len(rows) + 1)) or any(
                    not 50 < r["score"] < 145 or not 18 <= r["age"] <= 75
                    for r in riders
                ):
                    continue
                if {int(r["rank"]) for r in rows} != set(range(1, len(rows) + 1)):
                    continue
                ordered = sorted(rows, key=lambda r: int(r["rank"]))
                podium = tuple(int(r["banum"]) for r in ordered[:3])
            except (TypeError, ValueError):
                continue
            payouts = {}
            for market, field, k in zip(MARKETS, ("ni_sha_tan", "san_ren_tan"), (2, 3)):
                values = {r[field].strip() for r in rows}
                pattern = (
                    r"([1-9](?:-[1-9]){" + str(k - 1) + r"})\s+([0-9,]+)円(?:\(\d+\))?"
                )
                m = re.fullmatch(pattern, values.pop()) if len(values) == 1 else None
                if m and tuple(map(int, m[1].split("-"))) == podium[:k]:
                    yen = int(m[2].replace(",", ""))
                    if yen >= 100 and yen % 10 == 0:
                        payouts[market] = (podium[:k], yen)
            rec = extra.get((day.strftime("%Y%m%d"), rid[:2], str(int(rid[-2:]))))
            roster = tuple(
                sorted((int(r["banum"]), name(r["player_name"])) for r in rows)
            )
            meta = {}
            if (
                rec
                and rec[0] == roster
                and rec[1] == podium
                and all(
                    payouts.get(m, (None, 0))[1] == p
                    for m, p in zip(MARKETS[:2], rec[2][:2])
                )
            ):
                if (
                    len(rows) == 7
                ):  # auxiliary parser can confuse frame and car refunds in nine-rider races
                    payouts["2車複"] = (podium[:2], rec[2][2])
            if len(rows) == 9 and rid in official:
                pick, yen = official[rid]
                if sorted(pick) == sorted(podium[:2]) and yen >= 100 and yen % 10 == 0:
                    payouts["2車複"] = (podium[:2], yen)
            card = supplement.get(rid)
            if card and card[4] == roster_hash(roster):
                meta["格"] = card[0]
                stage = re.sub(r"^(S級|A級|チャレンジ|ガールズ)", "", card[1])
                if stage:
                    meta["区分"] = stage
                if re.fullmatch(r"\d{2}:\d{2}", card[2]):
                    meta["時間帯"] = int(card[2][:2]) // 4 * 4
                positions = {
                    car: (i, j)
                    for i, line in enumerate(card[3], 1)
                    for j, car in enumerate(line, 1)
                }
                for rider in riders:
                    rider["line"], rider["pos"] = positions[rider["car"]]
                audit[month]["並び照合"] += 1
            for m in payouts:
                audit[month][m] += 1
            if payouts:
                out.append(
                    canonical(day.isoformat(), rid, riders, session, meta, payouts)
                )
    return out


def recent(folder, audit, typed):
    rows = []
    for path in sorted(folder.glob("2026-*.json")):
        day = path.stem
        if day > "2026-12-10":
            continue
        data = json.loads(path.read_text())
        other_file = typed / ("results_" + day.replace("-", "") + ".json")
        other = (
            {
                r["race_id"]: r
                for r in json.loads(other_file.read_text()).get("results", [])
            }
            if other_file.exists()
            else {}
        )
        for race in data["races"]:
            es = race["entries"]
            if (
                len(es) not in (7, 9)
                or race.get("is_girls")
                or any(e.get("class_rank") not in MEN for e in es)
            ):
                continue
            audit[day[:7]]["男子7・9車候補"] += 1
            if race.get("n_cars") != len(es) or any(e.get("is_absent") for e in es):
                continue
            if any(
                not 50 < (e.get("competition_score") or 0) < 145 or not e.get("age")
                for e in es
            ):
                continue
            if {e["car_number"] for e in es} != set(range(1, len(es) + 1)):
                continue
            riders = []
            for e in es:
                r = dict(
                    car=e["car_number"],
                    score=e["competition_score"],
                    age=e["age"],
                    tier=e["class_rank"],
                    style=e["running_style"],
                )
                for key, src in [
                    ("B", "b_count"),
                    ("H", "h_count"),
                    ("S", "s_count"),
                    ("逃げ", "trick_escape"),
                    ("捲り", "trick_overtake"),
                    ("差し", "trick_insert"),
                    ("マーク", "trick_mark"),
                    ("府県", "prefecture"),
                ]:
                    if e.get(src) is not None:
                        r[key] = e[src]
                if re.fullmatch(
                    r"\d+-\d+", str(e.get("line_position", ""))
                ) and not e.get("seri_with"):
                    r["line"], r["pos"] = map(int, e["line_position"].split("-"))
                geography(r, str(race["race_id"])[8:10], e.get("prefecture"))
                riders.append(r)
            meta = {
                "格": race.get("grade"),
                "区分": race.get("round_name"),
                "周長": race.get("track_length"),
            }
            info = (data.get("venue_info") or {}).get(race["venue"], {})
            if info.get("straight"):
                meta["直線"] = "50m未満" if info["straight"] < 50 else "50m以上"
            if race.get("start_time"):
                meta["時間帯"] = int(race["start_time"][:2]) // 4 * 4
            starts = {
                e.get("cur_meeting", {}).get("start_date")
                for e in es
                if isinstance(e.get("cur_meeting"), dict)
            }
            starts.discard(None)
            session = None
            if len(starts) == 1:
                session = (
                    date.fromisoformat(day) - date.fromisoformat(starts.pop())
                ).days + 1
                if not 1 <= session <= 7:
                    session = None
            if not session and info.get("meeting_day") == "初日":
                session = 1
            places = race.get("result_places") or []
            if not places and str(race["race_id"]) in other:
                result = other[str(race["race_id"])]
                finish = result.get("finishers") or []
                roster = {
                    e["car_number"]: "".join(
                        str(e.get("rider_full_name") or "").split()
                    )
                    for e in es
                }
                labels = race.get("result_top3") or []
                if (
                    len(labels) == 3
                    and [e["umaban"] for e in finish[:3]] == labels
                    and [e["rank"] for e in finish[:3]] == [1, 2, 3]
                    and all(
                        roster.get(e["umaban"]) == "".join(e["name"].split())
                        for e in finish
                    )
                ):
                    places = [[v] for v in labels]
                    converted = {}
                    for item in result.get("paybacks") or []:
                        m = {
                            "2車単": "exacta",
                            "3連単": "trifecta",
                            "2車複": "quinella",
                        }.get(item["type"])
                        if m and re.fullmatch(
                            r"[1-9](?:-[1-9]){1,2}", item["combination"]
                        ):
                            converted.setdefault(m, []).append(
                                dict(
                                    combo=list(
                                        map(int, item["combination"].split("-"))
                                    ),
                                    payout=item["payout"],
                                )
                            )
                    race = dict(race, payouts=converted)
            if len(places) < 3 or any(len(p) != 1 for p in places[:3]):
                continue
            podium = tuple(p[0] for p in places[:3])
            if len(set(podium)) != 3 or not set(podium) <= set(range(1, len(es) + 1)):
                continue
            payouts = {}
            for market, field, k in zip(
                MARKETS, ("exacta", "trifecta", "quinella"), (2, 3, 2)
            ):
                items = (race.get("payouts") or {}).get(field) or []
                if len(items) != 1:
                    continue
                pick = tuple(items[0]["combo"])
                ok = (
                    set(pick) == set(podium[:2]) and len(pick) == 2
                    if k == 2 and field == "quinella"
                    else pick == podium[:k]
                )
                yen = items[0]["payout"]
                if ok and isinstance(yen, int) and yen >= 100 and yen % 10 == 0:
                    payouts[market] = (pick, yen)
                    audit[day[:7]][market] += 1
            if payouts:
                rows.append(
                    canonical(day, race["race_id"], riders, session, meta, payouts)
                )
    return rows
