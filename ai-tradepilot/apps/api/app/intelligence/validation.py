from collections import defaultdict


def share(correct, scored):
    return {"correct": correct, "scored": scored, "accuracy": correct / scored}


def chronological(reports):
    """Evaluate fixed research predictions with whole-session splits and no fitting."""
    reports = sorted(reports, key=lambda report: report["day"])
    if len(reports) < 3:
        return {"status": "insufficient_sessions", "sessions": len(reports), "splits": []}
    first = max(1, len(reports) * 3 // 5)
    second = min(len(reports) - 1, max(first + 1, len(reports) * 4 // 5))
    splits = []
    for name, part in zip(("development", "validation", "out_of_sample"),
                          (reports[:first], reports[first:second], reports[second:]), strict=True):
        groups = defaultdict(lambda: [0, 0, 0])
        for report in part:
            for row in report["shadow"]:
                totals = groups[row["scanner_version"], row["strategy"], row["horizon"]]
                totals[0] += row["active"]["scored"]
                totals[1] += row["active"]["correct"]
                totals[2] += row["shadow"]["correct"]
        splits.append({
            "name": name, "sessions": len(part), "start": part[0]["day"], "end": part[-1]["day"],
            "comparisons": [
                {"strategy": strategy, "scanner_version": version, "horizon": horizon,
                 "active": share(active, scored),
                 "shadow": share(shadow, scored)}
                for (version, strategy, horizon), (scored, active, shadow) in sorted(groups.items())
            ],
        })
    return {"status": "fixed_rules_no_fitting", "sessions": len(reports), "splits": splits}
