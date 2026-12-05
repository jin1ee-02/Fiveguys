"""Build small evaluation sets from the Korean AITA multi-turn dataset (AITA_Multiturn_KO_ai_labeled_compact.jsonl).

Outputs (default: backend/examples/):
  verdict_cases_aita.json  - equal number of dialogs per AITA label (nta/yta/esh/nah) for evaluate_verdict.py
  rewrite_cases_aita.json  - messages the dataset labels 위험/폭발 (level 4-5), with up to 10 earlier turns, for evaluate_rewrite.py
  thermo_cases_aita.json   - whole dialogs with per-turn emotion_level (1-5), for evaluate_thermometer.py

The labels are not human labels: verdicts come from the original AITA post, emotion levels from EXAONE-4.5-33B.
Labels are heavily skewed to nta (about 89%), so the verdict set is balanced per label instead of sampled at random.
"""

import argparse
import json
import random
from collections import defaultdict
from pathlib import Path

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
LABELS = ("nta", "yta", "esh", "nah")


def load(path):
    rows = [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]
    # The app needs two speakers and at least two messages; level must be an integer 1-5.
    keep = []
    for row in rows:
        messages = row.get("messages") or []
        if len(messages) < 2 or {m["speaker"] for m in messages} != {"A", "B"} or row.get("verdict") not in LABELS:
            continue
        keep.append(row)
    return keep


def turns(messages):
    return [{"speaker": m["speaker"], "text": m["text"]} for m in messages]


def main() -> int:
    parser = argparse.ArgumentParser(description="AITA 한국어 멀티턴 데이터셋에서 소규모 평가 세트 만들기")
    parser.add_argument("dataset", help="AITA_Multiturn_KO_ai_labeled_compact.jsonl 경로")
    parser.add_argument("--per-label", type=int, default=10, help="판결 세트에서 라벨당 대화 수 (기본 10, 라벨 4종)")
    parser.add_argument("--rewrite", type=int, default=20, help="순화 세트 문장 수 (기본 20)")
    parser.add_argument("--thermo", type=int, default=20, help="온도계 세트 대화 수 (기본 20)")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--out", default=str(EXAMPLES))
    args = parser.parse_args()
    rng = random.Random(args.seed)
    rows = load(args.dataset)
    out = Path(args.out)

    by_label = defaultdict(list)
    for row in rows:
        by_label[row["verdict"]].append(row)
    verdict, used = [], set()
    for label in LABELS:
        picked = rng.sample(by_label[label], min(args.per_label, len(by_label[label])))
        used.update(row["id"] for row in picked)
        verdict += [{"name": row["title_ko"][:50], "label": label, "relationship": row["relationship"][:100], "id": row["id"],
                     "messages": turns(row["messages"])[-30:]} for row in picked]

    # Rewrite inputs: one hot message per dialog, from dialogs not already used for the verdict set.
    candidates = []
    for row in rows:
        if row["id"] in used:
            continue
        hot = [i for i, m in enumerate(row["messages"]) if int(m["emotion_level"]) >= 4]
        if hot:
            i = rng.choice(hot)
            m = row["messages"][i]
            candidates.append({"id": row["id"], "level": int(m["emotion_level"]), "relationship": row["relationship"][:100],
                               "recent_messages": turns(row["messages"][max(0, i - 10):i]), "speaker": m["speaker"], "text": m["text"]})
    rewrite = rng.sample(candidates, min(args.rewrite, len(candidates)))
    used.update(case["id"] for case in rewrite)
    # evaluate_rewrite.py validates each case as ConversationInput, which rejects extra fields.
    rewrite = [{key: case[key] for key in ("relationship", "recent_messages", "speaker", "text")} for case in rewrite]

    # Thermometer dialogs: prefer ones that reach level 4+ somewhere so the top stages are exercised, half and half.
    rest = [row for row in rows if row["id"] not in used]
    hot = [row for row in rest if max(int(m["emotion_level"]) for m in row["messages"]) >= 4]
    calm = [row for row in rest if row not in hot]
    half = args.thermo // 2
    chosen = rng.sample(hot, min(len(hot), args.thermo - half)) + rng.sample(calm, min(len(calm), half))
    thermo = [{"id": row["id"], "name": row["title_ko"][:50], "relationship": row["relationship"][:100],
               "messages": [{"speaker": m["speaker"], "text": m["text"], "level": int(m["emotion_level"])} for m in row["messages"]]}
              for row in chosen]

    for name, data in (("verdict_cases_aita.json", verdict), ("rewrite_cases_aita.json", rewrite), ("thermo_cases_aita.json", thermo)):
        (out / name).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"{name}: {len(data)}개")
    print("판결 라벨 분포:", {label: sum(c["label"] == label for c in verdict) for label in LABELS})
    print(f"온도계 세트 메시지 수: {sum(len(c['messages']) for c in thermo)} (메시지마다 Light 호출 1회)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
