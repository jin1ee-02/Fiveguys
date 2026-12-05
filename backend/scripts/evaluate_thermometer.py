"""Emotion thermometer evaluation against per-turn emotion levels (1-5: 평온 주의 경고 위험 폭발).

For each dialog, every message is analysed with up to 10 earlier turns as context (one Light call per message),
turned into the conflict score (app/scoring.py), and accumulated into the speaker's own thermometer exactly as
frontend/src/api/thermometer.ts does (rise 0.8, cool 0.4; stages at 20/40/60/80).

Two predictions are compared with the label of each message:
  message   - the stage of that message's own conflict score
  personal  - the stage of the speaker's thermometer right after that message (what the app shows)
The labels in the AITA set come from EXAONE-4.5-33B, not from people: this measures agreement between two models.
The label is about one message while the thermometer accumulates, so 'personal' is expected to lag after a peak.
"""

import argparse
import json
from pathlib import Path

from app.analysis import get_analyzer
from app.schemas import ConversationInput
from app.scoring import conflict_score

STAGES = ["평온", "주의", "경고", "위험", "폭발"]
RISE, COOL = 0.8, 0.4


def stage(value: float) -> int:
    return 1 if value < 20 else 2 if value < 40 else 3 if value < 60 else 4 if value < 80 else 5


def spearman(x, y):
    def ranks(values):
        order = sorted(range(len(values)), key=values.__getitem__)
        result = [0.0] * len(values)
        i = 0
        while i < len(order):
            j = i
            while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
                j += 1
            for k in range(i, j + 1):
                result[order[k]] = (i + j) / 2
            i = j + 1
        return result
    rx, ry = ranks(x), ranks(y)
    mx, my = sum(rx) / len(rx), sum(ry) / len(ry)
    cov = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    sx = sum((a - mx) ** 2 for a in rx) ** 0.5
    sy = sum((b - my) ** 2 for b in ry) ** 0.5
    return cov / (sx * sy) if sx and sy else float("nan")


def report(name, predicted, gold):
    n = len(gold)
    mae = sum(abs(p - g) for p, g in zip(predicted, gold)) / n
    exact = sum(p == g for p, g in zip(predicted, gold)) / n
    within = sum(abs(p - g) <= 1 for p, g in zip(predicted, gold)) / n
    bias = sum(p - g for p, g in zip(predicted, gold)) / n
    print(f"{name:8} | 단계 오차(MAE) {mae:.2f} | 정확히 일치 {exact:.0%} | ±1단계 {within:.0%} | 평균 치우침 {bias:+.2f} | 순위상관 {spearman(predicted, gold):.2f}")


def main() -> int:
    parser = argparse.ArgumentParser(description="감정 온도계 평가: 메시지별 감정 단계 라벨과 비교")
    parser.add_argument("--cases", default=str(Path(__file__).resolve().parents[1] / "examples" / "thermo_cases_aita.json"))
    parser.add_argument("--limit", type=int, default=0, help="앞에서 몇 개 대화만 쓸지 (0이면 전부)")
    args = parser.parse_args()
    cases = json.loads(Path(args.cases).read_text(encoding="utf-8"))
    if args.limit:
        cases = cases[:args.limit]
    analyzer = get_analyzer()
    analyzer.cache_enabled = False
    gold, by_message, by_person = [], [], []
    for case in cases:
        temperature = {"A": 0.0, "B": 0.0}
        line = []
        for index, message in enumerate(case["messages"]):
            history = [{"speaker": m["speaker"], "text": m["text"]} for m in case["messages"][max(0, index - 10):index]]
            request = ConversationInput(recent_messages=history, speaker=message["speaker"], text=message["text"], relationship=case.get("relationship"))
            score = conflict_score(analyzer.analyze(request))
            previous = temperature[message["speaker"]]
            rate = RISE if score > previous else COOL
            temperature[message["speaker"]] = round(previous + rate * (score - previous), 1)
            gold.append(message["level"])
            by_message.append(stage(score))
            by_person.append(stage(temperature[message["speaker"]]))
            line.append(f"{message['speaker']}{message['level']}/{by_message[-1]}/{by_person[-1]}")
        print(f"{case['name']} | 라벨/메시지/개인온도계: {' '.join(line)}")
    print(f"\n대화 {len(cases)}개, 메시지 {len(gold)}개 | provider={getattr(analyzer, 'model', '?')}")
    report("message", by_message, gold)
    report("personal", by_person, gold)
    print("라벨 분포:", {STAGES[i - 1]: gold.count(i) for i in range(1, 6)})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
