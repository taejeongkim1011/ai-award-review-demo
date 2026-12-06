"""[4단계] 3회 채점 종합

work/scores/run*/  →  work/results.json      (심사표 생성용 종합 데이터)
                   →  output/종합결과.xlsx    (운영자용: 순위, 하위요소별 점수, 검토 필요 목록, 진단)

사용: python scripts/aggregate.py
"""
import csv
import statistics

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from common import (EXTRACTED, OUTPUT, PRIVATE, SCORES, WORK, load_json,
                    load_yaml, save_json)


def spearman(xs, ys):
    if len(xs) < 3:
        return None

    def ranks(v):
        order = sorted(range(len(v)), key=lambda i: v[i])
        r = [0.0] * len(v)
        i = 0
        while i < len(order):
            j = i
            while j + 1 < len(order) and v[order[j + 1]] == v[order[i]]:
                j += 1
            for k in range(i, j + 1):
                r[order[k]] = (i + j) / 2 + 1
            i = j + 1
        return r
    rx, ry = ranks(xs), ranks(ys)
    mx, my = statistics.mean(rx), statistics.mean(ry)
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    den = (sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry)) ** 0.5
    return round(num / den, 2) if den else None


def load_mapping():
    path = PRIVATE / "mapping.csv"
    with open(path, encoding="utf-8-sig") as f:
        return {r["접수번호"]: r for r in csv.DictReader(f)}


def main():
    rubric = load_yaml("rubric.yaml")
    st = load_yaml("settings.yaml")
    items = rubric["items"]
    n_runs = st["runs"]
    pick = statistics.median if st["aggregate"] == "median" else statistics.mean
    mapping = load_mapping()

    results = []
    for ex_path in sorted(EXTRACTED.glob("*.json")):
        ex = load_json(ex_path)
        app_id = ex["id"]
        runs = {}
        for r in range(1, n_runs + 1):
            p = SCORES / f"run{r}" / f"{app_id}.json"
            if p.exists():
                runs[r] = load_json(p)

        flags, review = [], []
        if len(runs) < n_runs:
            flags.append(f"채점 미완료({len(runs)}/{n_runs}회)")
            review.append("채점 미완료")
        if not runs:
            results.append({"id": app_id, "total": None, "items": [], "flags": flags,
                            "review": review, "extract": ex, "runs": {}})
            continue

        out_items, total = [], 0.0
        for it in items:
            per_run = {r: next(x for x in d["items"] if x["code"] == it["code"]) for r, d in runs.items()}
            scores = [per_run[r]["score"] for r in sorted(per_run)]
            final = pick(scores)
            spread = max(scores) - min(scores)
            converted = round(final / 5 * it["weight"], 2)
            total += converted
            # 대표 회차: 최종 점수에 가장 가깝고, 근거가 원문에서 확인된 회차
            rep_run = min(per_run, key=lambda r: (
                abs(per_run[r]["score"] - final),
                sum(ev.get("verified") == "not_found" for ev in per_run[r]["evidence"]), r))
            not_found = sum(ev.get("verified") == "not_found"
                            for x in per_run.values() for ev in x["evidence"])
            if spread >= st["deviation_flag"]:
                flags.append(f"{it['code']} 회차 간 편차 {spread}점")
                review.append("편차")
            if not_found:
                flags.append(f"{it['code']} 근거 미발견 {not_found}건")
                review.append("근거 미발견")
            out_items.append({
                "code": it["code"], "name": it["name"], "weight": it["weight"],
                "scores": {str(r): per_run[r]["score"] for r in sorted(per_run)},
                "final": final, "spread": spread, "converted": converted,
                "rep_run": rep_run, "rep": per_run[rep_run],
                "others": {str(r): {"score": per_run[r]["score"], "rationale": per_run[r]["rationale"]}
                           for r in per_run if r != rep_run},
            })

        versions = {d.get("rubric_version") for d in runs.values()}
        if versions != {rubric["version"]}:
            flags.append(f"루브릭 버전 혼재({', '.join(map(str, versions))}) — 재채점 필요")
            review.append("루브릭 버전 혼재")

        scorer_flags = sorted({f for d in runs.values() for f in d.get("flags", [])})
        if scorer_flags:
            flags += [f"[채점자] {f}" for f in scorer_flags]
            if any(k in f for f in scorer_flags for k in ("지시", "요청", "최고점")):
                review.append("지시문 의심")
        for w in ex["warnings"]:
            if "양식 변형" in w or "미작성" in w:
                flags.append(f"[전처리] {w}")
                if "양식 변형" in w:
                    review.append("양식 변형")

        rep_overall = runs[min(runs)].get("overall", "")
        results.append({
            "id": app_id, "total": round(total, 1), "items": out_items,
            "flags": flags, "review": sorted(set(review)), "overall": rep_overall,
            "chars": sum(q["chars"] for q in ex["questions"].values()),
            "extract": ex, "runs_done": len(runs),
        })

    scored = sorted([r for r in results if r["total"] is not None], key=lambda r: -r["total"])
    for i, r in enumerate(scored, 1):
        r["rank"] = i

    # 진출/경계/미진출
    cutoff = None
    if st.get("shortlist_size") and scored:
        n = min(st["shortlist_size"], len(scored))
        cutoff = scored[n - 1]["total"]
    elif st.get("cutoff_score") is not None:
        cutoff = st["cutoff_score"]
    m = st["borderline_margin"]
    for r in scored:
        if cutoff is None:
            r["tier"] = "-"
        elif abs(r["total"] - cutoff) <= m:
            r["tier"] = "경계"
            r["review"] = sorted(set(r["review"] + ["경계 구간"]))
        elif r["total"] > cutoff:
            r["tier"] = "진출"
        else:
            r["tier"] = "미진출"

    # 진단 지표
    diag = {}
    if scored:
        diag["분량-점수 순위상관"] = spearman([r["chars"] for r in scored], [r["total"] for r in scored])
        spreads = [it["spread"] for r in scored for it in r["items"]]
        diag["하위요소 평균 회차 편차"] = round(statistics.mean(spreads), 2)
        diag["편차 기준 이상 비율"] = f"{sum(s >= st['deviation_flag'] for s in spreads) / len(spreads):.0%}"
        diag["커트라인"] = cutoff if cutoff is not None else "미설정"

    save_json(WORK / "results.json", {"cutoff": cutoff, "diagnostics": diag,
                                      "rubric_version": rubric["version"],
                                      "results": scored + [r for r in results if r["total"] is None]})
    write_xlsx(scored, results, items, mapping, diag, n_runs)

    print(f"종합 완료 — {len(scored)}명 산출, 커트라인 {cutoff if cutoff is not None else '미설정'}")
    need = [r for r in scored if r["review"]]
    print(f"사람 검토 필요 {len(need)}명")
    for k, v in diag.items():
        print(f"  {k}: {v}")
    if diag.get("분량-점수 순위상관") and diag["분량-점수 순위상관"] >= 0.6:
        print("  ⚠ 분량이 길수록 점수가 높은 경향이 강합니다. 루브릭·앵커 점검을 권장합니다.")
    print("결과: output/종합결과.xlsx")


HEAD = PatternFill("solid", fgColor="1F4E79")
WARN = PatternFill("solid", fgColor="FDE9D9")
THIN = Side(style="thin", color="BFBFBF")


def _sheet(ws, header, rows, widths):
    ws.append(header)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = HEAD
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for row in rows:
        ws.append(row)
    for row in ws.iter_rows(min_row=1, max_row=ws.max_row):
        for c in row:
            c.border = Border(top=THIN, bottom=THIN, left=THIN, right=THIN)
            if c.row > 1:
                c.alignment = Alignment(vertical="top", wrap_text=True)
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A2"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToHeight = 0


def write_xlsx(scored, results, items, mapping, diag, n_runs):
    wb = Workbook()
    ws = wb.active
    ws.title = "종합순위"
    rows = []
    for r in scored:
        mp = mapping.get(r["id"], {})
        rows.append([r["rank"], r["id"], mp.get("성명", ""), mp.get("소속2", ""), mp.get("소속3", ""),
                     r["total"], r["tier"], ", ".join(r["review"]), r.get("overall", "")])
    for r in results:
        if r["total"] is None:
            rows.append(["-", r["id"], mapping.get(r["id"], {}).get("성명", ""), "", "", "", "채점 없음",
                         ", ".join(r["review"]), ""])
    _sheet(ws, ["순위", "접수번호", "성명", "본부", "교육국", "총점(100)", "구분", "사람 검토 사유", "AI 한 줄 요약"],
           rows, [6, 10, 10, 12, 14, 10, 8, 24, 60])
    for row in ws.iter_rows(min_row=2):
        if row[7].value:
            row[7].fill = WARN

    ws2 = wb.create_sheet("하위요소별")
    header = ["접수번호"]
    for it in items:
        header += [f"{it['code']} {i}회" for i in range(1, n_runs + 1)] + [f"{it['code']} 최종", f"{it['code']} 편차"]
    header.append("총점")
    rows = []
    for r in scored:
        row = [r["id"]]
        for it in r["items"]:
            row += [it["scores"].get(str(i), "") for i in range(1, n_runs + 1)] + [it["final"], it["spread"]]
        row.append(r["total"])
        rows.append(row)
    _sheet(ws2, header, rows, [10] + [7] * (len(header) - 1))

    ws3 = wb.create_sheet("검토필요")
    rows = [[r["id"], r["total"], r["tier"], ", ".join(r["review"]), "\n".join(r["flags"])]
            for r in scored if r["review"]]
    _sheet(ws3, ["접수번호", "총점", "구분", "검토 사유", "상세"], rows, [10, 8, 8, 24, 80])

    ws4 = wb.create_sheet("진단")
    _sheet(ws4, ["지표", "값", "해석"], [
        ["분량-점수 순위상관", diag.get("분량-점수 순위상관"), "0.6 이상이면 '길게 쓴 공적서가 유리'한 편향 의심"],
        ["하위요소 평균 회차 편차", diag.get("하위요소 평균 회차 편차"), "작을수록 채점이 안정적 (0.5 이하 권장)"],
        ["편차 기준 이상 비율", diag.get("편차 기준 이상 비율"), "높으면 해당 앵커 문구가 모호하다는 신호"],
        ["커트라인", diag.get("커트라인"), "settings.yaml에서 설정"],
    ], [26, 12, 60])

    OUTPUT.mkdir(parents=True, exist_ok=True)
    wb.save(OUTPUT / "종합결과.xlsx")


if __name__ == "__main__":
    main()
