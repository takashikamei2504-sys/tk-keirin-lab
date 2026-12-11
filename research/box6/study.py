"""Fixed six-ticket box study. Selection uses card fields only."""

import argparse
import itertools
import json
import math
import subprocess
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
from cards import MARKETS, ROOT, historical, recent


def card_features(r):
    top, second, *other = r["riders"]
    gap = top["score"] - second["score"]
    tags = dict(r["meta"])
    tags.update(
        {
            "級班": r["tier"],
            "開催日": r["session"],
            "首位脚質": top["style"],
            "首位年齢": "35未満" if top["age"] < 35 else "35以上",
            "首位車番": top["car"],
            "得点差": "1未満" if gap < 1 else "3未満1以上" if gap < 3 else "3以上",
            "逃選手数": sum(e["style"] == "逃" for e in r["riders"]),
        }
    )
    if all("line" in e for e in r["riders"]) and all(
        sorted(e["pos"] for e in r["riders"] if e["line"] == g)
        == list(range(1, 1 + sum(e["line"] == g for e in r["riders"])))
        for g in {e["line"] for e in r["riders"]}
    ):
        sizes = Counter(e["line"] for e in r["riders"])
        tags.update(
            {
                "構成": "-".join(map(str, sorted(sizes.values(), reverse=True))),
                "首位位置": top["pos"],
                "首位ライン長": sizes[top["line"]],
            }
        )
    for key in ("地区", "地元"):
        if key in top:
            tags["首位" + key] = top[key]
    if top.get("府県"):
        tags["首位府県"] = top["府県"]
    for k in ("B", "H", "S", "逃げ", "捲り", "差し", "マーク"):
        if k in top:
            tags["首位" + k] = min(3, top[k])
    return {k: str(v) for k, v in tags.items() if v is not None and v != ""}


def payouts(rows, market):
    # A BOX covers all permutations (orders) or pairs among the selected cars.
    # In a single-winner market, containment is exactly equivalent to settling all six tickets.
    count = 4 if market == "2車複" else 3
    n = len(rows[0]["riders"])
    ranks = list(itertools.combinations(range(n), count))
    masks = np.array([sum(1 << i for i in rank) for rank in ranks])
    positions = []
    numbers = []
    yen = []
    for r in rows:
        pick, pay = r["payouts"][market]
        positions.append(
            sum(1 << i for i, e in enumerate(r["riders"]) if e["car"] in pick)
        )
        numbers.append(sum(1 << (car - 1) for car in pick))
        yen.append(pay)
    values = []
    for source in (positions, numbers):
        winners = np.array(source)[:, None]
        values.append(
            ((winners & masks) == winners) * np.array(yen, dtype=np.int32)[:, None]
        )
    specs = [(basis, rank) for basis in ("得点順位", "固定車番") for rank in ranks]
    return specs, np.concatenate(values, axis=1)


def filters(rows):
    tags = [card_features(r) for r in rows]
    atoms = defaultdict(list)
    for i, t in enumerate(tags):
        for k, v in t.items():
            atoms[(k, v)].append(i)
    idx = np.arange(len(rows))
    yield "全対象", idx
    singles = []
    for (k, v), arr in sorted(atoms.items()):
        if len(arr) < 500:
            continue
        rows_idx = np.array(arr)
        singles.append((k, k + "=" + v, rows_idx))
        yield k + "=" + v, rows_idx
    for (k, a, x), (l, b, y) in itertools.combinations(singles, 2):
        if k != l:
            z = np.intersect1d(x, y, assume_unique=True)
            if len(z) >= 500:
                yield a + "・" + b, z


def stat(x):
    # Drop the highest winning payout's proceeds while retaining every stake.
    return (x.sum(axis=0) - x.max(axis=0)) / (len(x) * 6)


def detail(idx, col, days, values, family):
    x = values[idx, col]
    if not len(x):
        return {"件数": 0}
    n = len(x)
    total = int(x.sum())
    hits = x[x > 0]
    cost = n * 600
    monthly = {}
    for m in sorted(set(days[idx] // 100)):
        sub = x[days[idx] // 100 == m]
        monthly[str(m)] = {"件数": len(sub), "収支": int(sub.sum() - len(sub) * 600)}
    cumulative = np.r_[0, np.cumsum(x - 600)]
    longest = max(
        (sum(1 for _ in g) for hit, g in itertools.groupby(x == 0) if hit), default=0
    )
    # Resample whole calendar weeks, retaining cross-venue same-day dependence.
    from datetime import date

    week = np.array([date.fromisoformat(str(d)).toordinal() // 7 for d in days[idx]])
    _, daily_group = np.unique(days[idx], return_inverse=True)
    daily_curve = np.r_[0, np.cumsum(np.bincount(daily_group, weights=x - 600))]
    daily_dd = int((np.maximum.accumulate(daily_curve) - daily_curve).max())
    _, group = np.unique(week, return_inverse=True)
    counts = np.bincount(group)
    returns = np.bincount(group, weights=x)
    rng = np.random.default_rng(260611)
    draw = rng.integers(0, len(counts), size=(12000, len(counts)))
    boot = returns[draw].sum(1) / (6 * counts[draw].sum(1))
    cut = max(1, math.ceil(len(hits) * 0.01))
    return {
        "件数": n,
        "的中": len(hits),
        "的中率": round(100 * len(hits) / n, 2),
        "回収率": round(total * 100 / cost, 2),
        "平均的中払戻": round(total / len(hits)) if len(hits) else None,
        "収支": total - cost,
        "最高払戻除外": round((total - int(x.max())) * 100 / cost, 2),
        "上位1%除外": round((total - int(np.sort(hits)[-cut:].sum())) * 100 / cost, 2),
        "日末最大DD": daily_dd,
        "最大連敗": longest,
        "最大DD": int((np.maximum.accumulate(cumulative) - cumulative).max()),
        "95%区間": np.quantile(boot, [0.025, 0.975]).round(2).tolist(),
        "多重比較補正下限": round(float(np.quantile(boot, 0.05 / family)), 2),
        "月別": monthly,
    }


def evaluate(raw, market, size, short=False, extension=()):
    rows = sorted(
        [r for r in raw if r["size"] == size and market in r["payouts"]],
        key=lambda r: (r["day"], r["id"]),
    )
    if not rows:
        return {}
    days = np.array([int(r["day"].replace("-", "")) for r in rows])
    bounds = [20261101, 20261121] if short else [20250101, 20250701]
    # Three growing training windows, each followed by a disjoint forward interval.
    wf = (
        [20261011, 20261101, 20261121, 20261211]
        if short
        else [20240701, 20250101, 20250701, 20260101]
    )
    ranks, values = payouts(rows, market)
    candidates = []
    folds = [None] * 3
    searched = 0
    for label, idx in filters(rows):
        train = idx[days[idx] < bounds[0]]
        if len(train) >= 500:
            scores = stat(values[train])
            searched += len(ranks)
            candidates.extend(
                (float(score), label, j, idx) for j, score in enumerate(scores)
            )
        for f, cut in enumerate(wf[:-1]):
            hist = idx[days[idx] < cut]
            if len(hist) < 500:
                continue
            scores = stat(values[hist])
            j = int(np.argmax(scores))
            s = float(scores[j])
            if folds[f] is None or s > folds[f][0]:
                folds[f] = (s, label, j, idx)
    candidates.sort(key=lambda c: (-c[0], c[1], c[2]))
    shortlist = []
    seen = set()
    for score, label, col, idx in candidates:
        train = idx[days[idx] < bounds[0]]
        if np.count_nonzero((days[idx] >= bounds[0]) & (days[idx] < bounds[1])) < 500:
            continue
        signature = (train.tobytes(), col)
        if signature in seen:
            continue
        seen.add(signature)
        shortlist.append((score, label, col, idx))
        if len(shortlist) == 10:
            break
    ranked = []
    for score, label, col, idx in shortlist:
        valid = idx[(days[idx] >= bounds[0]) & (days[idx] < bounds[1])]
        if len(valid) >= 500:
            ranked.append((float(stat(values[valid, col])), score, label, col, idx))
    ranked.sort(key=lambda c: (-c[0], -c[1], c[2], c[3]))
    result = {
        "対象": len(rows),
        "探索数": searched,
        "探索通過数": len(shortlist),
        "調整500件以上": len(ranked),
        "期間境界": bounds,
        "WF": [],
    }

    def title(label, col):
        basis, indices = ranks[col]
        return label + " ／ " + basis + " " + ",".join(str(i + 1) for i in indices)

    result["調整順位"] = []
    for tuned, training, label, col, idx in ranked:
        fit = idx[days[idx] < bounds[0]]
        tune = idx[(days[idx] >= bounds[0]) & (days[idx] < bounds[1])]
        result["調整順位"].append(
            {
                "条件": title(label, col),
                "探索件数": len(fit),
                "調整件数": len(tune),
                "探索最高除外": round(training, 2),
                "調整最高除外": round(tuned, 2),
            }
        )
    for entry, lo, hi in zip(folds, wf, wf[1:]):
        if entry:
            _, label, col, idx = entry
            ix = idx[(days[idx] >= lo) & (days[idx] < hi)]
            result["WF"].append(
                {
                    "開始": lo,
                    "終了前": hi,
                    "条件": title(label, col),
                    "件数": len(ix),
                    "回収率": (
                        round(float(values[ix, col].mean() / 6), 2) if len(ix) else None
                    ),
                }
            )
    allidx = np.arange(len(days))
    result["基準"] = detail(allidx[days >= bounds[1]], 0, days, values, 6)
    if ranked:
        valid, train, label, col, idx = ranked[0]
        final = detail(idx[days[idx] >= bounds[1]], col, days, values, 6)
        result.update(
            {
                "固定条件": title(label, col),
                "探索最高除外": round(train, 2),
                "調整最高除外": round(valid, 2),
                "最終": final,
            }
        )
        if extension:
            needed = (
                []
                if label == "全対象"
                else [item.split("=", 1) for item in label.split("・")]
            )
            eligible = sorted(
                (
                    r
                    for r in extension
                    if r["size"] == size
                    and market in r["payouts"]
                    and all(card_features(r).get(k) == v for k, v in needed)
                ),
                key=lambda r: (r["day"], r["id"]),
            )
            if eligible:
                _, extra_values = payouts(eligible, market)
                extra_days = np.array(
                    [int(r["day"].replace("-", "")) for r in eligible]
                )
                result["2026追試"] = detail(
                    np.arange(len(eligible)), col, extra_days, extra_values, 6
                )
        result["安定黒字"] = bool(
            not short
            and final["件数"] >= 500
            and final.get("多重比較補正下限", 0) > 100
            and final["上位1%除外"] > 100
            and valid > 100
            and train > 100
            and len(result["WF"]) == 3
            and all((f["回収率"] or 0) > 100 for f in result["WF"])
        )
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for a in ("monthly", "aux", "feed", "typed"):
        p.add_argument(a, type=Path)
    args = p.parse_args()
    for path, sha in [
        (args.aux, "1d86f9d4ea107f8344c5f15a0ca799c7e5e5bcdf"),
        (args.feed, "f786f62322803edef02d1106de970d8f75df7147"),
        (args.typed, "3038590bca320e1fabafff60a34807d0e99dfa85"),
    ]:
        head = subprocess.check_output(
            ["git", "-C", str(path), "rev-parse", "HEAD"], text=True
        ).strip()
        if (
            head != sha
            or subprocess.check_output(
                ["git", "-C", str(path), "status", "--porcelain", "--", "."], text=True
            ).strip()
        ):
            raise ValueError(f"archive is not at the pinned clean revision: {path}")
    for cache in ("refund9.json.gz", "linecards.json.gz"):
        if not (ROOT / cache).exists():
            raise FileNotFoundError(cache)
    extension_audit = defaultdict(Counter)
    extension = historical(args.monthly, args.aux, extension_audit, True) + recent(
        args.feed, extension_audit, args.typed
    )
    report = {}
    for label, loader in [
        ("長期", lambda a: historical(args.monthly, args.aux, a)),
        ("直近参考", lambda a: recent(args.feed, a, args.typed)),
    ]:
        audit = defaultdict(Counter)
        rows = loader(audit)
        assert len({r["id"] for r in rows}) == len(rows)
        print(label, len(rows), flush=True)
        availability = Counter(k for r in rows for k in card_features(r))
        report[label] = {
            "月別収録": audit,
            "特徴量収録レース": availability,
            "ユニークレース": len(rows),
            "順位表": {},
        }
        for m, n in itertools.product(MARKETS, (7, 9)):
            report[label]["順位表"][m + str(n) + "車"] = evaluate(
                rows, m, n, label == "直近参考", extension if label == "長期" else ()
            )
    report["追試月別収録"] = extension_audit
    (ROOT / "results.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))
