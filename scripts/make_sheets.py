"""[5단계] 심사위원 전달용 출력물 생성 (인쇄용 워드)

output/
├── 원문/A001_공적서.docx          원본 공적서 사본에 접수번호 기입 (블라인드 설정 시 성명·소속 가림)
├── 심사표/A001_심사표.docx        AI 채점 근거가 담긴 심사표 (지원자별)
├── 심사표_전체.docx               종합 결과 1쪽 + 전원 심사표 (한 번에 인쇄용)
├── 선채점용/A001_선채점표.docx     AI 점수를 가린 빈 심사표 (settings: blind_judge_version)
└── 채점가이드.docx                심사위원용 루브릭 요약

사용: python scripts/make_sheets.py
"""
import csv
import shutil

import docx
from docx.enum.section import WD_ORIENT
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from docx.table import _Cell

from common import INPUT, OUTPUT, PRIVATE, WORK, load_json, load_yaml

FONT = "맑은 고딕"
NAVY = RGBColor(0x1F, 0x4E, 0x79)
RED = RGBColor(0xC0, 0x00, 0x00)
GRAY = RGBColor(0x59, 0x59, 0x59)


# ---------- 서식 도우미 ----------
def new_doc():
    d = docx.Document()
    sec = d.sections[0]
    sec.page_width, sec.page_height = Cm(21), Cm(29.7)
    sec.orientation = WD_ORIENT.PORTRAIT
    for side in ("left_margin", "right_margin"):
        setattr(sec, side, Cm(1.8))
    sec.top_margin, sec.bottom_margin = Cm(1.5), Cm(1.5)
    st = d.styles["Normal"]
    st.font.name = FONT
    st.font.size = Pt(9.5)
    st.element.rPr.rFonts.set(qn("w:eastAsia"), FONT)
    st.paragraph_format.space_after = Pt(2)
    st.paragraph_format.line_spacing = 1.15
    return d


def run(p, text, bold=False, size=None, color=None, italic=False):
    r = p.add_run(text)
    r.bold, r.italic = bold, italic
    r.font.name = FONT
    r._element.rPr.rFonts.set(qn("w:eastAsia"), FONT)
    if size:
        r.font.size = Pt(size)
    if color:
        r.font.color.rgb = color
    return r


def para(container, text="", bold=False, size=None, color=None, align=None, before=0, after=2):
    p = container.add_paragraph()
    if text:
        run(p, text, bold, size, color)
    p.paragraph_format.space_before = Pt(before)
    p.paragraph_format.space_after = Pt(after)
    if align:
        p.alignment = align
    return p


def shade(cell, hex_color):
    tcPr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_color)
    tcPr.append(shd)


def set_cell(cell, text, bold=False, size=None, color=None, align=None, fill=None):
    cell.text = ""
    p = cell.paragraphs[0]
    run(p, str(text), bold, size, color)
    p.paragraph_format.space_after = Pt(0)
    if align:
        p.alignment = align
    if fill:
        shade(cell, fill)


def table(container, n_cols, widths):
    t = container.add_table(rows=0, cols=n_cols)
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.autofit = False
    t._widths = widths
    for col, w in zip(t.columns, widths):   # LibreOffice·Word 모두 열 너비를 따르도록
        col.width = w
    return t


def add_row(t, values, header=False, fill=None, aligns=None, sizes=None):
    cells = t.add_row().cells
    for i, (c, v) in enumerate(zip(cells, values)):
        c.width = t._widths[i]
        set_cell(c, v, bold=header, color=RGBColor(0xFF, 0xFF, 0xFF) if header else None,
                 fill="1F4E79" if header else fill,
                 align=(aligns[i] if aligns else (WD_ALIGN_PARAGRAPH.CENTER if header else None)),
                 size=(sizes[i] if sizes else None))
    return cells


def page_break(d):
    d.add_paragraph().add_run().add_break(WD_BREAK.PAGE)


C = WD_ALIGN_PARAGRAPH.CENTER
VALUE_ORDER = ["인간 중심 교육", "인내와 도전", "변화와 혁신", "지속적 성장", "동행과 협력"]


# ---------- 내용 ----------
def info_block(d, r, mp, st, award, n_total, show_ai):
    para(d, f"{award} 1차 서류심사표", bold=True, size=15, color=NAVY, align=C, after=6)
    t = table(d, 4, [Cm(3.2), Cm(5.5), Cm(3.2), Cm(5.5)])
    who = "블라인드 심사" if not st["show_names_on_sheet"] else \
        f"{mp.get('성명', '')} / {mp.get('소속2', '')} {mp.get('소속3', '')}"
    add_row(t, ["접수번호", r["id"], "지원자", who], fill=None,
            aligns=[C, C, C, C])
    for i in (0, 2):
        shade(t.rows[-1].cells[i], "DEEAF6")
    if show_ai:
        tier = r.get("tier", "-")
        add_row(t, ["AI 종합점수", f"{r['total']} / 100", "AI 순위 · 구분",
                    f"{r.get('rank', '-')} / {n_total}위 · {tier}"], aligns=[C, C, C, C])
        for i in (0, 2):
            shade(t.rows[-1].cells[i], "DEEAF6")
        t.rows[-1].cells[1].paragraphs[0].runs[0].bold = True


def review_block(d, r):
    if not r["review"]:
        return
    t = table(d, 1, [Cm(17.4)])
    c = add_row(t, [""], fill="FDE9D9")[0]
    p = c.paragraphs[0]
    run(p, "■ 사람 검토 필요: ", bold=True, color=RED)
    run(p, ", ".join(r["review"]), bold=True)
    for f in r["flags"]:
        q = c.add_paragraph()
        q.paragraph_format.space_after = Pt(0)
        run(q, f"  · {f}", size=8.5)


def score_table(d, r, rubric_items, n_runs, show_ai):
    if show_ai:
        cols = ["핵심 가치", "하위요소", "배점"] + [f"{i}회" for i in range(1, n_runs + 1)] + \
               ["최종", "환산", "심사위원"]
        widths = [Cm(2.6), Cm(4.0), Cm(1.2)] + [Cm(1.1)] * n_runs + [Cm(1.3), Cm(1.4), Cm(2.4)]
    else:
        cols = ["핵심 가치", "하위요소", "배점", "점수 (해당 숫자에 ○)", "환산"]
        widths = [Cm(2.8), Cm(4.4), Cm(1.4), Cm(6.4), Cm(2.4)]
    t = table(d, len(cols), widths)
    add_row(t, cols, header=True)
    by_code = {it["code"]: it for it in r.get("items", [])}
    for it in rubric_items:
        if show_ai:
            x = by_code[it["code"]]
            vals = [it["value"], f"{it['code']} {it['name']}", it["weight"]] + \
                   [x["scores"].get(str(i), "-") for i in range(1, n_runs + 1)] + \
                   [_fmt(x["final"]), _fmt(x["converted"]), ""]
            fill = "FDE9D9" if x["spread"] >= 2 else None
            cells = add_row(t, vals, aligns=[C, None, C] + [C] * (n_runs + 3))
            if fill:
                for c in cells[3:3 + n_runs]:
                    shade(c, fill)
        else:
            add_row(t, [it["value"], f"{it['code']} {it['name']}", it["weight"],
                        "1    2    3    4    5", ""], aligns=[C, None, C, C, C])
    if show_ai:
        add_row(t, ["합계", "", 100] + [""] * n_runs + ["", _fmt(r["total"]), ""],
                aligns=[C] * len(cols), fill="F2F2F2")
    else:
        add_row(t, ["합계", "", 100, "", ""], aligns=[C] * 5, fill="F2F2F2")
    # 같은 핵심 가치 셀 병합 (1-A/1-B 등)
    for a in (1, 3, 5):
        top, bot = t.rows[a].cells[0], t.rows[a + 1].cells[0]
        txt = top.text if top.text == bot.text else f"{top.text} /\n{bot.text}"
        m = top.merge(bot)
        set_cell(m, txt.replace(" /\n", "\n& "), align=C, size=8.5)
    if show_ai:
        p = para(d, "", after=4)
        run(p, "· 점수는 하위요소별 1~5점, 최종은 3회 중앙값, 환산 = 최종 ÷ 5 × 배점. 붉은 칸은 회차 간 편차 2점 이상.",
            size=8, color=GRAY)


def _fmt(v):
    return int(v) if float(v).is_integer() else round(v, 1)


def detail_block(d, r):
    para(d, "하위요소별 채점 근거", bold=True, size=11, color=NAVY, before=6, after=2)
    for it in r["items"]:
        rep = it["rep"]
        t = table(d, 1, [Cm(17.4)])
        c = add_row(t, [""], fill="DEEAF6")[0]
        p = c.paragraphs[0]
        run(p, f"{it['code']} {it['name']}", bold=True)
        run(p, f"   최종 {_fmt(it['final'])}점 (회차별 {', '.join(str(s) for s in it['scores'].values())})"
               f"  ·  환산 {_fmt(it['converted'])} / {it['weight']}", size=8.5)
        body = add_row(t, [""])[0]
        bp = body.paragraphs[0]
        run(bp, "적용 기준  ", bold=True, size=8.5, color=NAVY)
        run(bp, rep.get("level", ""), size=8.5)
        q = body.add_paragraph()
        run(q, "원문 근거", bold=True, size=8.5, color=NAVY)
        if not rep["evidence"]:
            q2 = body.add_paragraph()
            run(q2, "  (해당 내용 없음)", size=8.5, color=GRAY)
        for ev in rep["evidence"]:
            q2 = body.add_paragraph()
            q2.paragraph_format.left_indent = Cm(0.3)
            run(q2, f"“{ev['quote']}”", size=8.5, italic=True)
            run(q2, f"  ({ev['loc']})", size=7.5, color=GRAY)
            if ev.get("verified") == "not_found":
                run(q2, "  ⚠ 원문에서 확인되지 않음", bold=True, size=7.5, color=RED)
            elif ev.get("verified") == "loc_mismatch":
                run(q2, "  ※ 위치 표기 다름", size=7.5, color=GRAY)
        q3 = body.add_paragraph()
        run(q3, "판단 이유  ", bold=True, size=8.5, color=NAVY)
        run(q3, rep.get("rationale", ""), size=8.5)
        if rep.get("gap"):
            q4 = body.add_paragraph()
            run(q4, "보완 필요  ", bold=True, size=8.5, color=NAVY)
            run(q4, rep["gap"], size=8.5)
        if it["spread"] >= 2:
            for rn, o in it["others"].items():
                q5 = body.add_paragraph()
                run(q5, f"다른 회차({rn}회, {o['score']}점) 판단  ", bold=True, size=8, color=RED)
                run(q5, o["rationale"], size=8)
        for prg in body.paragraphs:
            prg.paragraph_format.space_after = Pt(1)
        para(d, "", after=2)


def judge_block(d):
    para(d, "심사위원 의견", bold=True, size=11, color=NAVY, before=4, after=2)
    t = table(d, 1, [Cm(17.4)])
    c = add_row(t, [""])[0]
    for _ in range(4):
        c.add_paragraph()
    p = para(d, "", align=WD_ALIGN_PARAGRAPH.RIGHT, before=8)
    run(p, "심사위원                         (서명)", size=10)


def one_sheet(d, r, mp, st, rubric, n_total, show_ai, award):
    info_block(d, r, mp, st, award, n_total, show_ai)
    para(d, "", after=2)
    if show_ai:
        review_block(d, r)
        if r.get("overall"):
            p = para(d, "", before=4, after=4)
            run(p, "AI 요약  ", bold=True, color=NAVY)
            run(p, r["overall"])
    summ = r["extract"]["summary"]
    if summ:
        p = para(d, "공적요약 (지원자 작성)", bold=True, size=10, color=NAVY, before=4, after=1)
        for i, s in enumerate(summ, 1):
            q = para(d, "", after=0)
            q.paragraph_format.left_indent = Cm(0.3)
            run(q, f"{'①②③④⑤'[i - 1]} {s}", size=8.5)
    para(d, "", after=2)
    score_table(d, r, rubric["items"], st["runs"], show_ai)
    if show_ai:
        detail_block(d, r)
    judge_block(d)


def summary_page(d, data, mapping, st, award):
    para(d, f"{award} 1차 서류심사 종합 결과", bold=True, size=15, color=NAVY, align=C, after=4)
    diag = data["diagnostics"]
    p = para(d, "", align=C, after=8)
    run(p, f"루브릭 {data['rubric_version']} · 독립 채점 {st['runs']}회 · 커트라인 {diag.get('커트라인')} · "
           f"분량-점수 순위상관 {diag.get('분량-점수 순위상관')}", size=8.5, color=GRAY)
    show = st["show_names_on_sheet"]
    cols = ["순위", "접수번호"] + (["성명", "소속"] if show else []) + ["총점", "구분", "검토 사유"]
    widths = [Cm(1.3), Cm(2.0)] + ([Cm(2.2), Cm(3.8)] if show else []) + [Cm(1.6), Cm(1.6),
                                                                          Cm(4.9 if show else 10.9)]
    t = table(d, len(cols), widths)
    add_row(t, cols, header=True)
    for r in data["results"]:
        if r["total"] is None:
            continue
        mp = mapping.get(r["id"], {})
        vals = [r["rank"], r["id"]] + ([mp.get("성명", ""), f"{mp.get('소속2', '')} {mp.get('소속3', '')}"]
                                       if show else []) + [r["total"], r["tier"], ", ".join(r["review"])]
        add_row(t, vals, fill="FDE9D9" if r["review"] else None,
                aligns=[C, C] + ([C, None] if show else []) + [C, C, None], sizes=[8.5] * len(cols))


def rubric_guide(rubric, award):
    d = new_doc()
    para(d, f"{award} 1차 서류심사 채점 가이드", bold=True, size=15, color=NAVY, align=C, after=6)
    para(d, "공통 원칙", bold=True, size=11, color=NAVY, after=2)
    for g in rubric["global_rules"]:
        para(d, f"· {g}", size=9, after=1)
    para(d, "하위요소별 기준 (5·3·1점 앵커, 사이 수준은 4·2점)", bold=True, size=11, color=NAVY, before=8, after=2)
    t = table(d, 3, [Cm(3.4), Cm(1.2), Cm(12.8)])
    add_row(t, ["하위요소 (배점)", "점수", "수준 설명"], header=True)
    for it in rubric["items"]:
        first = None
        for lv in (5, 3, 1):
            cells = add_row(t, [f"{it['code']} {it['name']}\n({it['weight']}점)", lv, it["anchors"][lv]],
                            aligns=[C, C, None], sizes=[8.5, 9, 8.5])
            if first is None:
                first = cells[0]
            else:
                cells[0].text = ""
        top = first
        merged = top.merge(t.rows[-1].cells[0])
        set_cell(merged, f"{it['code']} {it['name']}\n({it['weight']}점)\n\n· {it['look_for']}",
                 size=8.5, fill="DEEAF6")
    return d


def stamp_original(src, app_id, blind):
    """원본 공적서 사본에 접수번호를 적고, 블라인드면 성명·소속을 가린다.
    앞쪽의 '작성 안내' 페이지는 인쇄할 필요가 없으므로 사본에서 지운다."""
    d = docx.Document(src)
    for t in d.tables:
        if any("성명" in c.text for row in t.rows for c in row.cells):
            body = d.element.body
            for el in list(body.iterchildren()):
                if el is t._tbl:
                    break
                if not el.tag.endswith("sectPr"):
                    body.remove(el)
            break
    for t in d.tables:
        rows = list(t.rows)
        for i, row in enumerate(rows):
            cells = [_Cell(tc, t) for tc in row._tr.tc_lst]
            labels = [c.text.strip() for c in cells]
            if "성명" in labels and i + 1 < len(rows):
                vals = [_Cell(tc, t) for tc in rows[i + 1]._tr.tc_lst]
                for lab, cell in zip(labels, vals):
                    if lab.startswith("접수번호"):
                        set_cell(cell, app_id, bold=True, align=C)
                    elif blind and (lab == "성명" or lab.startswith("소속")):
                        set_cell(cell, "(블라인드)", align=C, color=GRAY)
                return d
    return d


def main():
    st = load_yaml("settings.yaml")
    rubric = load_yaml("rubric.yaml")
    award = st.get("award_name", "사내 어워드")
    data = load_json(WORK / "results.json")
    with open(PRIVATE / "mapping.csv", encoding="utf-8-sig") as f:
        mapping = {r["접수번호"]: r for r in csv.DictReader(f)}

    results = [r for r in data["results"] if r["total"] is not None]
    results_by_id = sorted(results, key=lambda r: r["id"])
    n_total = len(results)

    for sub in ("원문", "심사표", "선채점용"):
        if (OUTPUT / sub).exists():
            shutil.rmtree(OUTPUT / sub)
        (OUTPUT / sub).mkdir(parents=True)

    combined = new_doc()
    summary_page(combined, data, mapping, st, award)
    for r in results_by_id:
        mp = mapping.get(r["id"], {})
        single = new_doc()
        one_sheet(single, r, mp, st, rubric, n_total, True, award)
        single.save(OUTPUT / "심사표" / f"{r['id']}_심사표.docx")

        page_break(combined)
        one_sheet(combined, r, mp, st, rubric, n_total, True, award)

        if st.get("blind_judge_version"):
            b = new_doc()
            one_sheet(b, r, mp, st, rubric, n_total, False, award)
            b.save(OUTPUT / "선채점용" / f"{r['id']}_선채점표.docx")

        src = INPUT / mp.get("파일명", "")
        if src.suffix.lower() == ".doc":
            src = WORK / "converted" / (src.stem + ".docx")
        if src.exists():
            stamp_original(src, r["id"], not st["show_names_on_sheet"]).save(
                OUTPUT / "원문" / f"{r['id']}_공적서.docx")

    combined.save(OUTPUT / "심사표_전체.docx")
    rubric_guide(rubric, award).save(OUTPUT / "채점가이드.docx")
    print(f"출력 완료 — 심사표 {n_total}건, 원문 사본 {len(list((OUTPUT / '원문').glob('*.docx')))}건")
    print("인쇄: output/심사표_전체.docx (종합 1쪽 + 전원), 원문은 output/원문/ 폴더")


if __name__ == "__main__":
    main()
