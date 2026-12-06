"""[3단계] 채점 결과 검증

1) 형식 검사: 6개 하위요소, 1~5 정수 점수, 필수 항목
2) 근거 대조: 인용문이 블라인드 원고에 실제로 있는지 기계적으로 확인
   - ok            : 지정한 문단에 그대로 있음
   - loc_mismatch  : 문장은 원고에 있으나 문단 위치 표기가 틀림
   - not_found     : 원고에 없음 → 인용 조작 또는 의역 → 사람 검토 대상

각 JSON의 evidence 항목에 "verified" 값을 기록하고 work/verify_report.csv를 만든다.
형식 오류 파일은 work/scores/invalid/로 옮긴다 → /score를 다시 돌리면 그 건만 재채점된다.

사용: python scripts/verify.py
"""
import csv
import re
import shutil

from common import BLIND, SCORES, WORK, load_json, load_yaml, norm, save_json

LOC = re.compile(r"^\[((?:Q\d|T)-P\d+|S\d+)\]\s?(.*)$")


def load_blind(app_id):
    paras = {}
    for line in (BLIND / f"{app_id}.md").read_text(encoding="utf-8").splitlines():
        m = LOC.match(line.lstrip("- "))
        if m:
            paras[m.group(1)] = norm(m.group(2))
    return paras


def check_schema(data, codes, app_id, run):
    errs = []
    if data.get("id") != app_id:
        errs.append(f"id 불일치({data.get('id')})")
    if data.get("run") != run:
        errs.append(f"run 불일치({data.get('run')})")
    got = [i.get("code") for i in data.get("items", [])]
    if got != codes:
        errs.append(f"하위요소 목록 오류({got})")
    for i in data.get("items", []):
        s = i.get("score")
        if not isinstance(s, int) or not 1 <= s <= 5:
            errs.append(f"{i.get('code')} 점수 오류({s})")
        if not isinstance(i.get("evidence", None), list):
            errs.append(f"{i.get('code')} evidence 형식 오류")
    return errs


def main():
    rubric = load_yaml("rubric.yaml")
    settings = load_yaml("settings.yaml")
    codes = [i["code"] for i in rubric["items"]]
    rows, invalid = [], 0

    for run in range(1, settings["runs"] + 1):
        run_dir = SCORES / f"run{run}"
        if not run_dir.exists():
            continue
        for path in sorted(run_dir.glob("*.json")):
            app_id = path.stem
            try:
                data = load_json(path)
            except Exception as e:
                errs = [f"JSON 파싱 실패: {e}"]
                data = None
            else:
                errs = check_schema(data, codes, app_id, run)
            if errs:
                dest = SCORES / "invalid" / f"run{run}_{app_id}.json"
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(path), dest)
                invalid += 1
                rows.append({"회차": run, "접수번호": app_id, "하위요소": "-", "위치": "-",
                             "결과": "형식오류(재채점 필요)", "내용": " / ".join(errs)})
                continue

            paras = load_blind(app_id)
            whole = "".join(paras.values())
            for item in data["items"]:
                for ev in item["evidence"]:
                    q = norm(ev.get("quote", ""))
                    loc = ev.get("loc", "")
                    if q and loc in paras and q in paras[loc]:
                        ev["verified"] = "ok"
                    elif q and q in whole:
                        ev["verified"] = "loc_mismatch"
                    else:
                        ev["verified"] = "not_found"
                    if ev["verified"] != "ok":
                        rows.append({"회차": run, "접수번호": app_id, "하위요소": item["code"],
                                     "위치": loc, "결과": ev["verified"],
                                     "내용": ev.get("quote", "")[:80]})
            save_json(path, data)

    with open(WORK / "verify_report.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["회차", "접수번호", "하위요소", "위치", "결과", "내용"])
        w.writeheader()
        w.writerows(rows)

    nf = sum(r["결과"] == "not_found" for r in rows)
    lm = sum(r["결과"] == "loc_mismatch" for r in rows)
    print(f"검증 완료 — 근거 미발견 {nf}건, 위치 불일치 {lm}건, 형식오류 {invalid}건")
    if invalid:
        print("  형식오류 파일은 work/scores/invalid/로 옮겼습니다. /score 를 다시 실행하면 해당 건만 재채점됩니다.")
    print("상세: work/verify_report.csv")


if __name__ == "__main__":
    main()
