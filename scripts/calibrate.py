"""[파일럿] AI 채점과 사람 채점 비교 — 본 심사 전에 루브릭을 보정할 때 사용

준비: config/pilot_human_scores.csv
      접수번호,총점[,1-A,1-B,2-A,2-B,3-A,3-B]   ← 하위요소 점수(1~5)는 있으면 더 정밀하게 비교
      (예: 제1회 지원서 일부를 input/에 넣고 /prep → /score → /finalize 후, 당시 심사 점수를 입력)

사용: python scripts/calibrate.py
"""
import csv
import statistics

from aggregate import spearman
from common import CONFIG, WORK, load_json, load_yaml


def main():
    path = CONFIG / "pilot_human_scores.csv"
    if not path.exists():
        raise SystemExit("config/pilot_human_scores.csv 가 없습니다. 파일 상단 설명을 참고해 만들어 주세요.")
    with open(path, encoding="utf-8-sig") as f:
        human = {r["접수번호"]: r for r in csv.DictReader(f)}
    ai = {r["id"]: r for r in load_json(WORK / "results.json")["results"] if r["total"] is not None}
    ids = [i for i in human if i in ai]
    if len(ids) < 3:
        raise SystemExit("비교 가능한 건이 3건 미만입니다.")

    h = [float(human[i]["총점"]) for i in ids]
    a = [ai[i]["total"] for i in ids]
    print(f"비교 {len(ids)}건")
    print(f"  총점 순위상관(1에 가까울수록 사람과 같은 순서): {spearman(h, a)}")
    k = max(1, len(ids) // 3)
    top_h = set(sorted(ids, key=lambda i: -float(human[i]['총점']))[:k])
    top_a = set(sorted(ids, key=lambda i: -ai[i]['total'])[:k])
    print(f"  상위 {k}명 일치: {len(top_h & top_a)}/{k}명")

    codes = [it["code"] for it in load_yaml("rubric.yaml")["items"]]
    if all(c in next(iter(human.values())) for c in codes):
        print("  하위요소별 평균 차이(AI − 사람, +면 AI가 후함) / 순위상관")
        for c in codes:
            hs = [float(human[i][c]) for i in ids]
            as_ = [next(x["final"] for x in ai[i]["items"] if x["code"] == c) for i in ids]
            diff = statistics.mean(x - y for x, y in zip(as_, hs))
            flag = "  ← 앵커 점검" if abs(diff) >= 0.7 or (spearman(hs, as_) or 0) < 0.4 else ""
            print(f"    {c}: {diff:+.2f} / {spearman(hs, as_)}{flag}")


if __name__ == "__main__":
    main()
