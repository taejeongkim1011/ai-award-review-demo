"""[1단계] 공적서 워드 파일 → 문항별 구조화 + 블라인드 텍스트

input/*.docx  →  work/extracted/{ID}.json   (구조화 데이터)
              →  work/blind/{ID}.md         (채점자가 읽는 블라인드 원고, 문단 번호 포함)
              →  work/private/mapping.csv   (접수번호 ↔ 파일명·성명·소속)
              →  work/extract_report.csv    (전처리 점검표)

사용: python scripts/extract.py
"""
import csv
import subprocess
import sys

import docx
from docx.table import _Cell

from common import (BLIND, CONFIG, EXTRACTED, INPUT, PRIVATE, WORK, load_yaml,
                    norm, paragraphs_in, save_json)
from masking import build_masks, mask_many

QUESTION_KEYS = {1: "인간 중심 교육", 2: "인내와 도전", 3: "지속적 성장"}
HEADER_FIELDS = ["접수번호", "성명", "소속1", "소속 2", "소속3"]


def cell_text(tc):
    return "\n".join(t for t, _ in paragraphs_in(tc)).strip()


def unique_cells(row):
    """병합 셀을 한 번씩만 돌려준다 (행의 실제 w:tc 요소 기준)."""
    return [_Cell(tc, row._parent) for tc in row._tr.tc_lst]


def template_prompts():
    """양식 원본에서 문항 안내문(지원자가 지우지 않고 남겨두는 부분)을 가져온다."""
    d = docx.Document(CONFIG / "form_template.docx")
    prompts = {}
    for t in d.tables:
        for row in t.rows:
            for c in unique_cells(row):
                first = c.text.strip().split("\n")[0]
                for q, key in QUESTION_KEYS.items():
                    if first.startswith(f"{q}.") and key in first:
                        prompts[q] = norm(c.text)
    return prompts


def find_form_table(d):
    for t in d.tables:
        if any("성명" in c.text for row in t.rows for c in row.cells):
            return t
    return None


def parse_header(table):
    """'성명' 등 라벨이 있는 행 바로 아래 행에서 값을 읽는다."""
    rows = list(table.rows)
    for i, row in enumerate(rows):
        labels = [c.text.strip() for c in unique_cells(row)]
        if any(l == "성명" for l in labels) and i + 1 < len(rows):
            values = [c.text.strip() for c in unique_cells(rows[i + 1])]
            out = {}
            for label, value in zip(labels, values):
                key = label.replace("*", "").strip()
                out[key] = value
            return out
    return {}


def parse_summary(table):
    marks = "①②③④⑤"
    items = []
    for row in table.rows:
        cells = unique_cells(row)
        if len(cells) >= 2 and len(cells[0].text.strip()) == 1 and cells[0].text.strip() in marks:
            txt = cells[1].text.strip()
            if txt:
                items.append(txt)
    return items


def parse_questions(table, prompts):
    found = {}
    for row in table.rows:
        for c in unique_cells(row):
            first = c.text.strip().split("\n")[0]
            for q, key in QUESTION_KEYS.items():
                if q in found:
                    continue
                if first.startswith(f"{q}.") and key in first:
                    paras, n_img = [], 0
                    for text, imgs in paragraphs_in(c._tc):
                        n_img += imgs
                        t = text.strip()
                        if not t:
                            continue
                        n = norm(t)
                        # 안내문 문장은 제거 (지원자가 남겨둔 질문 문구)
                        if len(n) >= 4 and n in prompts.get(q, ""):
                            continue
                        paras.append(t)
                    found[q] = {"paragraphs": paras, "images": n_img}
    return found


def fallback_whole_text(d):
    """양식이 변형되어 문항 칸을 못 찾은 경우: 본문 전체를 하나의 덩어리로."""
    paras, n_img = [], 0
    for text, imgs in paragraphs_in(d.element.body):
        n_img += imgs
        if text.strip():
            paras.append(text.strip())
    return {"paragraphs": paras, "images": n_img}


def evidence_after_table(d, table):
    """양식 표 뒤에 붙은 증빙자료(이미지·설명)를 센다 — 채점 제외, 참고용."""
    after, n_img, captions = False, 0, []
    for el in d.element.body.iterchildren():
        if el is table._tbl:
            after = True
            continue
        if after:
            for text, imgs in paragraphs_in(el):
                n_img += imgs
                if text.strip() and "증빙자료" not in text:
                    captions.append(text.strip())
    return {"images": n_img, "captions": captions}


def convert_doc(path):
    """구형 .doc 파일은 LibreOffice로 .docx 변환 후 처리."""
    out_dir = WORK / "converted"
    out_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(["soffice", "--headless", "--convert-to", "docx", "--outdir",
                    str(out_dir), str(path)], check=False, capture_output=True)
    target = out_dir / (path.stem + ".docx")
    return target if target.exists() else None


def load_mapping():
    path = PRIVATE / "mapping.csv"
    if not path.exists():
        return {}
    with open(path, encoding="utf-8-sig") as f:
        return {r["파일명"]: r for r in csv.DictReader(f)}


def main():
    settings = load_yaml("settings.yaml")
    rubric = load_yaml("rubric.yaml")
    prompts = template_prompts()
    files = sorted([p for p in INPUT.iterdir()
                    if p.suffix.lower() in (".docx", ".doc") and not p.name.startswith("~$")])
    if not files:
        sys.exit("input/ 폴더에 워드 파일이 없습니다.")

    for d_ in (EXTRACTED, BLIND, PRIVATE):
        d_.mkdir(parents=True, exist_ok=True)
    mapping = load_mapping()
    used_ids = {r["접수번호"] for r in mapping.values()}
    next_no = 1
    report = []
    name_checks = []

    for path in files:
        warnings = []
        src = path
        if path.suffix.lower() == ".doc":
            src = convert_doc(path)
            if src is None:
                report.append({"파일명": path.name, "접수번호": "", "상태": "실패",
                               "경고": ".doc 변환 실패 — .docx로 다시 저장 필요"})
                continue
            warnings.append(".doc → .docx 자동 변환")
        try:
            d = docx.Document(src)
        except Exception as e:  # 손상 파일 등 (오류 문구에 파일 경로가 들어가므로 종류만 기록)
            report.append({"파일명": path.name, "접수번호": "", "상태": "실패",
                           "경고": f"파일 열기 실패({type(e).__name__}) — 워드에서 .docx로 다시 저장 필요"})
            continue

        table = find_form_table(d)
        header = parse_header(table) if table is not None else {}
        summary = parse_summary(table) if table is not None else []
        questions = parse_questions(table, prompts) if table is not None else {}
        evidence = evidence_after_table(d, table) if table is not None else {"images": 0, "captions": []}

        if len(questions) < 3:
            missing = [str(q) for q in (1, 2, 3) if q not in questions]
            warnings.append(f"양식 변형 — {','.join(missing)}번 문항 칸을 찾지 못해 본문 전체로 채점")
            questions = {0: fallback_whole_text(d)}

        # 접수번호: 기존 매핑 > 지원서 기재값 > 자동 부여
        if path.name in mapping:
            app_id = mapping[path.name]["접수번호"]
        elif header.get("접수번호"):
            app_id = header["접수번호"]
        else:
            while f"A{next_no:03d}" in used_ids:
                next_no += 1
            app_id = f"A{next_no:03d}"
        used_ids.add(app_id)

        # 성명·소속: 지원서 기재값 > 기존 매핑(담당자가 mapping.csv에 직접 채운 값)
        prev = mapping.get(path.name, {})
        name = header.get("성명", "").strip() or prev.get("성명", "").strip()
        orgs = [v for k, v in header.items() if k.startswith("소속")]
        if not any(orgs):
            orgs = [prev.get("소속1", ""), prev.get("소속2", ""), prev.get("소속3", "")]
        mapping[path.name] = {"접수번호": app_id, "파일명": path.name, "성명": name,
                              "소속1": orgs[0] if len(orgs) > 0 else "",
                              "소속2": orgs[1] if len(orgs) > 1 else "",
                              "소속3": orgs[2] if len(orgs) > 2 else ""}

        # 성명을 모르면 본문의 이름을 가릴 수 없으므로 채점 대상에서 뺀다
        if len(name.replace(" ", "")) < 2:
            for stale in (BLIND / f"{app_id}.md", EXTRACTED / f"{app_id}.json"):
                if stale.exists():
                    stale.unlink()
            report.append({"파일명": path.name, "접수번호": app_id, "상태": "실패",
                           "경고": "성명을 읽지 못해 이름 가림 불가 — 채점 제외. 원본 성명 칸을 확인하거나 "
                                   "work/private/mapping.csv의 성명 칸을 채운 뒤 다시 전처리"})
            continue

        # 블라인드 처리: 성명(변형 포함), 본부·교육국명, 실명 의심 표현 (회사명은 본문에 흔히 나오므로 제외)
        rules = build_masks(name, [o for o in orgs[1:] if o])
        suspects = []
        # 문서 전체를 한 번에 가린다 (한 문단에서 잡힌 이름을 다른 문단에서도 가림)
        qs = sorted(questions)
        flat = summary + [p for q in qs for p in questions[q]["paragraphs"]]
        masked = iter(mask_many(flat, rules, suspects))
        m_summary = [next(masked) for _ in summary]
        m_paras = {q: [next(masked) for _ in questions[q]["paragraphs"]] for q in qs}

        # 분량 점검 (감점 아님)
        lengths = {}
        for q, sec in questions.items():
            n = sum(len(p) for p in sec["paragraphs"])
            lengths[q] = n
            if q and n == 0:
                warnings.append(f"{q}번 문항 미작성")
            elif q and n < settings["length_min"]:
                warnings.append(f"{q}번 분량 부족({n}자)")
            elif q and n > settings["length_max"]:
                warnings.append(f"{q}번 분량 초과({n}자)")

        # 블라인드 원고 작성 — 문단마다 위치 표시 [Q1-P3]
        lines = [f"# 접수번호 {app_id}", ""]
        lines += ["## 공적요약 (지원자 작성, 참고용)"]
        lines += [f"- [S{i}] {s}" for i, s in enumerate(m_summary, 1)] or ["- (작성 없음)"]
        lines.append("")
        q_titles = {0: "본문 전체 (문항 분리 실패)"}
        q_titles.update({i["question"]: i["value"] for i in rubric["items"]})
        for q in sorted(questions):
            sec = questions[q]
            title = {1: "1번 문항 [인간 중심 교육]", 2: "2번 문항 [인내와 도전 & 변화와 혁신]",
                     3: "3번 문항 [지속적 성장 & 동행과 협력]"}.get(q, q_titles[0])
            lines.append(f"## {title}")
            if not sec["paragraphs"]:
                lines.append("(작성 없음)")
            tag = f"Q{q}" if q else "T"
            for i, p in enumerate(m_paras[q], 1):
                lines.append(f"[{tag}-P{i}] {p}")
            if sec["images"]:
                lines.append(f"(이 문항 안에 이미지 {sec['images']}개 — 채점 제외)")
            lines.append("")
        if evidence["images"] or evidence["captions"]:
            lines.append(f"## 증빙자료 (채점 제외) — 이미지 {evidence['images']}개 첨부")
        (BLIND / f"{app_id}.md").write_text("\n".join(lines), encoding="utf-8")
        if suspects:
            warnings.append(f"실명 의심 표현 {len(suspects)}건 ○○로 가림 (work/private/name_check.csv 확인)")
            for w_ in sorted(set(suspects)):
                name_checks.append({"접수번호": app_id, "가린 표현": w_, "횟수": suspects.count(w_)})

        save_json(EXTRACTED / f"{app_id}.json", {
            "id": app_id,
            "source_file": path.name,
            "summary": summary,
            "questions": {str(q): {"paragraphs": s["paragraphs"], "images": s["images"],
                                   "chars": lengths[q]} for q, s in questions.items()},
            "evidence": evidence,
            "warnings": warnings,
        })
        report.append({"파일명": path.name, "접수번호": app_id, "상태": "완료",
                       "경고": " / ".join(warnings)})

    with open(PRIVATE / "mapping.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["접수번호", "파일명", "성명", "소속1", "소속2", "소속3"])
        w.writeheader()
        w.writerows(sorted(mapping.values(), key=lambda r: r["접수번호"]))
    # 실명 의심 표현 목록 — 성명이 들어 있으므로 private에 둔다 (채점자·Claude 세션은 열지 않음)
    with open(PRIVATE / "name_check.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["접수번호", "가린 표현", "횟수"])
        w.writeheader()
        w.writerows(name_checks)
    with open(WORK / "extract_report.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["파일명", "접수번호", "상태", "경고"])
        w.writeheader()
        w.writerows(report)

    # 콘솔 출력은 Claude Code 대화창으로 전달될 수 있으므로 파일명(성명이 들어 있을 수 있음)을 찍지 않는다
    ok = sum(r["상태"] == "완료" for r in report)
    warned = [r for r in report if r["경고"]]
    print(f"전처리 완료 {ok}/{len(report)}건, 경고 {len(warned)}건")
    for r in warned:
        print(f"  - {r['접수번호'] or '(접수번호 없음)'} [{r['상태']}]: {r['경고']}")
    print("점검표: work/extract_report.csv (파일명은 앱 1단계 화면 또는 이 파일에서 확인)")


if __name__ == "__main__":
    main()
