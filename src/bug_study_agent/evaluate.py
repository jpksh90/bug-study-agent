"""Step 5: the numbers reviewers ask for.

Usage: uv run bug-study-evaluate labels.jsonl [human.csv]
human.csv (optional): columns id,human_category (the calibration set, after the two humans agreed).
Reports agent-agent kappa, a confusion matrix, the disagreement rate, and agent-human agreement.
"""
import csv
import json
import sys
from collections import Counter

from sklearn.metrics import cohen_kappa_score, confusion_matrix

def main() -> None:
    rows = [json.loads(l) for l in open(sys.argv[1])]
    labelled = [r for r in rows if "label" in r]
    a = [r["label"]["category"] for r in labelled]
    b = [r["verification"]["proposed_category"] for r in labelled]

    print("Status counts:", dict(Counter(r["status"] for r in rows)))
    if labelled:
        cats = sorted(set(a) | set(b))
        print(f"\nClassifier vs verifier: n={len(a)}, kappa={cohen_kappa_score(a, b):.3f}, "
              f"disagreement={sum(x != y for x, y in zip(a, b)) / len(a):.1%}")
        print("Confusion matrix (rows = classifier, cols = verifier):")
        print("\t" + "\t".join(c[:10] for c in cats))
        for c, line in zip(cats, confusion_matrix(a, b, labels=cats)):
            print(c[:10] + "\t" + "\t".join(map(str, line)))
        audit = [r["id"] for r in labelled if r.get("audit")]
        print(f"\nAgreed items sampled for human audit: {len(audit)} (export these for manual checking)")

    if len(sys.argv) > 2:
        human = {r["id"]: r["human_category"] for r in csv.DictReader(open(sys.argv[2]))}
        pairs = [(human[r["id"]], r["label"]["category"], r["verification"]["proposed_category"])
                 for r in labelled if r["id"] in human]
        if pairs:
            h, c, v = zip(*pairs)
            print(f"\nCalibration set n={len(pairs)}")
            print(f"  human vs classifier kappa = {cohen_kappa_score(h, c):.3f}")
            print(f"  human vs verifier   kappa = {cohen_kappa_score(h, v):.3f}")
            agreed = [(hh, cc) for hh, cc, vv in pairs if cc == vv]
            if agreed:
                print(f"  precision on items where both agents agreed = "
                      f"{sum(hh == cc for hh, cc in agreed) / len(agreed):.1%} (n={len(agreed)})")


if __name__ == "__main__":
    main()
