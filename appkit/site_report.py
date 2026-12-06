"""3단계 현장실사 기록 보고서 (워드)

실사 개요 · ① 공적 사실 확인 · ② 현장 면담 및 실사 의견 · ③ 평판 인터뷰를 한 문서로 만든다.
저장 위치: output/현장실사/실사기록_{접수번호}_{성명}.docx
"""
import io
import re

import docx
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

from .core import OUTPUT, award_name, now_str
from .interview import nominal_style

FONT = "Noto Sans KR"
NAVY = "1F2F5C"
REPORT_DIR = OUTPUT / "현장실사"


def _run(p, text, bold=False, size=10, color=None):
    r = p.add_run(text)
    r.bold = bold
    r.font.name = FONT
    r._element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), FONT)
    r.font.size = Pt(size)
    if color:
        r.font.color.rgb = RGBColor.from_string(color)
    return r


def _para(d_or_cell, text="", bold=False, size=10, color=None, align=None, space_after=2):
    p = d_or_cell.add_paragraph()
    p.paragraph_format.space_after = Pt(space_after)
    p.paragraph_format.space_before = Pt(0)
    if align is not None:
        p.alignment = align
    if text:
        _run(p, text, bold=bold, size=size, color=color)
    return p


def _shade(cell, fill):
    tcPr = cell._element.get_or_add_tcPr()
    sh = OxmlElement("w:shd")
    sh.set(qn("w:val"), "clear")
    sh.set(qn("w:color"), "auto")
    sh.set(qn("w:fill"), fill)
    tcPr.append(sh)


def _cell(c, text, bold=False, size=9.5, align=WD_ALIGN_PARAGRAPH.LEFT, fill=None):
    c.text = ""
    lines = str(text or "").split("\n")
    p = c.paragraphs[0]
    p.alignment = align
    p.paragraph_format.space_after = Pt(0)
    _run(p, lines[0], bold=bold, size=size)
    for ln in lines[1:]:
        q = c.add_paragraph()
        q.alignment = align
        q.paragraph_format.space_after = Pt(0)
        _run(q, ln, bold=bold, size=size)
    if fill:
        _shade(c, fill)


def _repeat_header(row):
    trPr = row._tr.get_or_add_trPr()
    h = OxmlElement("w:tblHeader")
    h.set(qn("w:val"), "true")
    trPr.append(h)


def _table(d, headers, rows, widths):
    t = d.add_table(rows=1, cols=len(headers))
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    for c, h in zip(t.rows[0].cells, headers):
        _cell(c, h, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER, fill="E8EDF6")
    _repeat_header(t.rows[0])
    for r in rows:
        cells = t.add_row().cells
        for i, v in enumerate(r):
            _cell(cells[i], v, align=WD_ALIGN_PARAGRAPH.CENTER if widths[i] <= 2.6 else WD_ALIGN_PARAGRAPH.LEFT)
    for row in t.rows:
        for c, w in zip(row.cells, widths):
            c.width = Cm(w)
    return t


def _heading(d, text):
    p = _para(d, space_after=4)
    p.paragraph_format.space_before = Pt(12)
    _run(p, text, bold=True, size=12, color=NAVY)
    # 제목 아래 가는 선
    pPr = p._p.get_or_add_pPr()
    bdr = OxmlElement("w:pBdr")
    b = OxmlElement("w:bottom")
    for k, v in (("w:val", "single"), ("w:sz", "6"), ("w:space", "1"), ("w:color", NAVY)):
        b.set(qn(k), v)
    bdr.append(b)
    pPr.append(bdr)
    return p


def _empty(d):
    _para(d, "(기록 없음)", size=9.5, color="8A94A6")


def report_docx(cid, rec, person, qa_text):
    """실사 기록 → 워드 바이트. person = mapping 행(성명·소속1~3), qa_text = 면담 결과 글."""
    d = docx.Document()
    sec = d.sections[0]
    sec.page_width, sec.page_height = Cm(21), Cm(29.7)
    sec.left_margin = sec.right_margin = Cm(2)
    sec.top_margin = sec.bottom_margin = Cm(1.8)
    st = d.styles["Normal"]
    st.font.name = FONT
    st.element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), FONT)
    st.font.size = Pt(10)

    # 바닥글: 생성 시각 · 쪽 번호
    fp = sec.footer.paragraphs[0]
    fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _run(fp, f"{award_name()} 현장실사 기록 · {cid} · 작성 {now_str()} · ", size=8, color="8A94A6")
    r = _run(fp, "", size=8, color="8A94A6")
    for tag, txt in (("begin", None), (None, "PAGE"), ("end", None)):
        if tag:
            e = OxmlElement("w:fldChar")
            e.set(qn("w:fldCharType"), tag)
        else:
            e = OxmlElement("w:instrText")
            e.set(qn("xml:space"), "preserve")
            e.text = txt
        r._r.append(e)

    _para(d, f"{award_name()} 현장실사 기록 보고", bold=True, size=17, color=NAVY,
          align=WD_ALIGN_PARAGRAPH.CENTER, space_after=10)

    # 실사 개요
    _heading(d, "실사 개요")
    org = " · ".join(x for x in (person.get("소속1", ""), person.get("소속2", ""), person.get("소속3", "")) if x)
    t = d.add_table(rows=3, cols=4)
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    pairs = [("접수번호", cid), ("성명", person.get("성명", "")),
             ("소속", org), ("실사일", rec.get("visit_date", "")),
             ("실사자", rec.get("visitors", "")), ("방문 장소", rec.get("place", ""))]
    for i, (k, v) in enumerate(pairs):
        row, col = divmod(i, 2)
        _cell(t.rows[row].cells[col * 2], k, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER, fill="E8EDF6")
        _cell(t.rows[row].cells[col * 2 + 1], v or "-")
    for row in t.rows:
        for c, w in zip(row.cells, (2.6, 5.9, 2.6, 5.9)):
            c.width = Cm(w)

    # ① 공적 사실 확인
    _heading(d, "① 공적 사실 확인")
    facts = [f for f in rec.get("facts") or [] if str(f.get("확인 항목", "")).strip()]
    if facts:
        _table(d, ["번호", "확인 항목", "확인 결과", "확인 방법·메모"],
               [[str(i), f.get("확인 항목", ""), f.get("확인 결과", ""), f.get("확인 방법·메모", "")]
                for i, f in enumerate(facts, 1)],
               [1.2, 7.3, 2.2, 6.3])
        cnt = {}
        for f in facts:
            cnt[f.get("확인 결과", "미확인")] = cnt.get(f.get("확인 결과", "미확인"), 0) + 1
        _para(d, "확인 결과: " + " · ".join(f"{k} {v}건" for k, v in cnt.items()), size=9, color="5F6B7E")
    else:
        _empty(d)

    # ② 현장 면담 및 실사 의견
    _heading(d, "② 현장 면담 및 실사 의견")
    text = (qa_text or "").strip()
    if text:
        for ln in text.split("\n"):
            m = re.match(r"^\s*\[(.+?)\]\s*$", ln)
            if m:
                p = _para(d, m.group(1), bold=True, size=10.5, space_after=1)
                p.paragraph_format.space_before = Pt(6)
            elif ln.strip():
                p = _para(d, ln.strip(), size=10, space_after=1)
                p.paragraph_format.left_indent = Cm(0.4)
    else:
        _empty(d)

    # ③ 평판 인터뷰
    _heading(d, "③ 평판 인터뷰")
    ivs = [i for i in rec.get("interviews") or []
           if str(i.get("주요 내용", "")).strip() or str(i.get("응답자", "")).strip()]
    if ivs:
        _table(d, ["구분", "응답자", "주요 내용", "핵심 발언 (원문 발췌)"],
               [[i.get("구분", ""), i.get("응답자", ""), nominal_style(i.get("주요 내용", "")), i.get("근거", "")]
                for i in ivs],
               [2.2, 2.2, 7.6, 5.0])
    else:
        _empty(d)

    _para(d, space_after=6)
    _para(d, "※ 현장실사는 점수를 매기지 않으며, 추천·보류 등 최종 판단은 심사위원회가 합니다.",
          size=8.5, color="5F6B7E")

    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _safe(s):
    return re.sub(r'[\\/:*?"<>|]+', "_", str(s or "")).strip()


def report_path(cid, person):
    stem = "_".join(x for x in ("실사기록", _safe(cid), _safe(person.get("성명", ""))) if x)
    return REPORT_DIR / f"{stem}.docx"


def make_report(cid, rec, person, qa_text):
    """보고서(워드) 저장 → (docx 경로, 오류 메시지 또는 None)."""
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    path = report_path(cid, person)
    try:
        path.write_bytes(report_docx(cid, rec, person, qa_text))
    except PermissionError:
        return None, f"{path.name}이(가) 워드에서 열려 있어 덮어쓸 수 없습니다. 워드 창을 닫고 다시 저장하세요."
    return path, None
