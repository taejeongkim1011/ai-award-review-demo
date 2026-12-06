"""2단계 · 서류심사 (심사위원 심사)

세부메뉴
  · 서류심사 대상자   1단계에서 확정한 명단(읽기 전용) + 심사위원 지류 전달 패키지
  · 심사위원 심사결과 접수번호순 명단에 심사위원별 순위(1~N위) 입력 → 오른쪽 끝에 합산 순위 → 최종 후보 확정(카드 명단 저장)
  · 최종 후보자 선정   저장한 후보를 카드로 '최종후보자(안)' ↔ '최종후보자 확정' 구역에 끌어 배치 → 확정하기 → 3단계
저장: work/stages/shortlist.json · judges.json · judge_ranks.json
      · finalist_pool.json(카드 명단) · finalist_board.json(카드 배치) · finalists.json(확정 = 3단계 대상)
"""
import io
import re
from datetime import date

import docx
import pandas as pd
import streamlit as st
import streamlit.components.v2  # noqa: F401  (st.components.v2.component)
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

from .core import (OUTPUT, E, ai_by_id, award_name, jload, jsave, judge_aggregate, kpi, rank_pairs,
                   mapping, now_str, page_head, pill, section, settings, zip_paths)

STAGE = "2단계 서류심사"
FONT = "맑은 고딕"
DEFAULT_JUDGES = 4  # 명단이 비어 있을 때 기본으로 만들어 두는 심사위원 수
MODE_LABEL = {"rank": "순위", "select": "선택만"}  # 심사위원 입력 방식 (선택만 → 고른 k명 모두 (k+1)/2위로 집계)
SELECT_MARKS = {"○", "o", "O", "◯", "v", "V", "✓", "✔", "1", "y", "Y", "선택"}  # 엑셀에서 '선택'으로 인정하는 표시


def is_select(j):
    return j.get("mode") == "select"


# ----------------------------------------------------------------------
# 지류 순위 기입표 (워드)
# ----------------------------------------------------------------------
def _run(p, text, bold=False, size=10, color=None):
    r = p.add_run(text)
    r.bold = bold
    r.font.name = FONT
    r._element.rPr.rFonts.set(qn("w:eastAsia"), FONT)
    r.font.size = Pt(size)
    if color:
        r.font.color.rgb = RGBColor.from_string(color)
    return r


def _cell(c, text, bold=False, size=10, align=WD_ALIGN_PARAGRAPH.CENTER):
    c.text = ""
    p = c.paragraphs[0]
    p.alignment = align
    _run(p, text, bold=bold, size=size)


def judge_form_docx(judge_name, ids, top_n, award):
    d = docx.Document()
    sec = d.sections[0]
    sec.left_margin = sec.right_margin = Cm(2)
    sec.top_margin = sec.bottom_margin = Cm(1.8)
    p = d.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _run(p, f"{award} 서류심사 순위 기입표", bold=True, size=16, color="1F2F5C")
    p = d.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _run(p, f"심사위원: {judge_name or '                    '}      심사일: 20    .    .    .", size=10.5)

    p = d.add_paragraph()
    _run(p, "작성 방법", bold=True, size=10.5)
    for line in (f"동봉한 공적서 {len(ids)}건을 검토한 뒤, 수상 후보로 적합한 순서대로 1위부터 {top_n}위까지 접수번호를 기입해 주십시오.",
                 "같은 접수번호를 두 번 쓰지 마십시오. 순위를 매기지 않은 후보는 집계 시 최하위로 계산됩니다.",
                 "AI 1차 결과는 참고 자료이며, 최종 판단은 심사위원께서 하십니다."):
        q = d.add_paragraph(style="List Bullet")
        _run(q, line, size=9.5)

    p = d.add_paragraph()
    _run(p, "순위 기입", bold=True, size=11)
    t = d.add_table(rows=top_n + 1, cols=3)
    t.style = "Table Grid"
    for c, h in zip(t.rows[0].cells, ("순위", "접수번호", "선정 사유 (간단히)")):
        _cell(c, h, bold=True)
    for i in range(1, top_n + 1):
        _cell(t.rows[i].cells[0], f"{i}위", bold=True)
        t.rows[i].height = Cm(1.0)
    for row in t.rows:
        row.cells[0].width, row.cells[1].width, row.cells[2].width = Cm(2), Cm(3.5), Cm(11.5)

    d.add_paragraph()
    p = d.add_paragraph()
    _run(p, f"심사 대상 목록 ({len(ids)}건)", bold=True, size=11)
    cols = 6
    rows = (len(ids) + cols - 1) // cols
    t2 = d.add_table(rows=rows, cols=cols)
    t2.style = "Table Grid"
    for i, cid in enumerate(ids):
        _cell(t2.rows[i // cols].cells[i % cols], f"☐ {cid}", size=10)

    d.add_paragraph()
    p = d.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    _run(p, "심사위원 서명: ____________________", size=10.5)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


# ----------------------------------------------------------------------
# 공통
# ----------------------------------------------------------------------
def natkey(cid):
    """접수번호 자연 정렬 (2 < 10)."""
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", str(cid))]


def load_judges(seed=False):
    judges = jload("judges.json", {}).get("judges", [])
    if not judges and seed:
        judges = [{"id": f"J{i}", "name": f"심사위원 {i}", "org": "", "note": ""} for i in range(1, DEFAULT_JUDGES + 1)]
        jsave("judges.json", {"judges": judges, "updated": now_str()})
    return judges


def pack_ranks(pairs):
    """[(순위, 접수번호)] → 저장 형식 {"1": "접수번호", "3": ["접수번호", "접수번호"](공동순위)}."""
    grp = {}
    for n, cid in sorted(pairs, key=lambda p: (p[0], natkey(p[1]))):
        grp.setdefault(str(n), []).append(cid)
    return {k: (v[0] if len(v) == 1 else v) for k, v in grp.items()}


def written_rank(entry, cid):
    return next((w for w, c in rank_pairs(entry) if c == cid), None)


def put_judge_input(ranks, jid, field, val, method=None):
    """위원 입력 저장. field='ranks'({순위: 접수번호}) | 'selected'([접수번호]). 다른 방식의 기존 입력은 그대로 둔다."""
    prev = ranks.get(jid, {})
    e = {**prev, field: val, "updated": now_str()}
    if not e.get("ranks") and not e.get("selected"):
        ranks.pop(jid, None)
        return
    e["received"] = prev.get("received") or date.today().isoformat()
    e["method"] = method or prev.get("method", "지류")
    e.setdefault("memo", "")
    ranks[jid] = e


def _bump_grid():
    st.session_state["rank_grid_ver"] = st.session_state.get("rank_grid_ver", 0) + 1


# ======================================================================
# 세부메뉴 1 · 서류심사 대상자
# ======================================================================
def page_shortlist():
    s = settings()
    page_head("서류심사 대상자", "1단계에서 확정한 서류심사 대상자 명단과 심사위원 전달 자료입니다.", STAGE)
    ai = ai_by_id()
    sl = jload("shortlist.json", {})
    shortlist = sl.get("ids", [])
    section("서류심사 대상자", "1단계 > 서류심사 대상자 선정에서 확정한 명단입니다. 바꾸려면 그 메뉴에서 다시 확정하세요.")
    if not shortlist:
        st.info("아직 확정된 명단이 없습니다. 1단계: 서류필터링 > '서류심사 대상자 선정'에서 대상자를 확정하세요.")
        return
    adj = sl.get("adjust", {})
    quant = jload("quant.json", {}).get("results", {})
    st.markdown(f'확정 {pill(f"{len(shortlist)}명", "blue")} '
                f'담당자 추가 {pill(f"{sum(a["action"] == "추가" for a in adj.values())}명", "green")} '
                f'담당자 제외 {pill(f"{sum(a["action"] == "제외" for a in adj.values())}명", "red")}'
                f'<span class="muted" style="margin-left:.6rem">{E(sl.get("updated", ""))} · {E(sl.get("by", ""))}</span>',
                unsafe_allow_html=True)
    show_names = st.toggle("성명·소속 표시", key="sl_names")
    mp = mapping() if show_names else {}
    rows = []
    for cid in shortlist:
        r = ai.get(cid, {})
        row = {"AI 순위": r.get("rank"), "접수번호": cid}
        if show_names:
            m = mp.get(cid, {})
            row.update({"성명": m.get("성명", ""), "소속": " ".join(x for x in (m.get("소속2", ""), m.get("소속3", "")) if x)})
        a = adj.get(cid)
        row.update({"AI 총점": r.get("total"), "영업성적": quant.get(cid, "미확인"),
                    "선정 구분": "담당자 추가" if a else "자동 선정", "담당자 의견": a["reason"] if a else ""})
        rows.append(row)
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", height=min(560, 38 + 35 * len(rows)),
                 column_config={"AI 총점": st.column_config.ProgressColumn("AI 총점", min_value=0, max_value=100, format="%.1f")})
    drops = {k: v for k, v in adj.items() if v["action"] == "제외"}
    if drops:
        with st.expander(f"담당자 의견으로 제외된 지원자 {len(drops)}명"):
            st.dataframe(pd.DataFrame([{"접수번호": k, "AI 순위": ai.get(k, {}).get("rank"), "사유": v["reason"]}
                                       for k, v in drops.items()]), hide_index=True, width="stretch")
    st.write("")
    dispatch_package(s, load_judges(), shortlist)


def dispatch_package(s, judges, shortlist):
    with st.container(border=True):
        section("지류 전달 패키지", "심사위원별 순위 기입표 + 심사 대상 공적서·심사표를 묶어 내려받습니다 "
                                 "(심사위원 명단은 '심사위원 심사결과' 메뉴에서 관리)")
        top_n = int(s.get("judge_top_n") or 10)
        ids = sorted(shortlist, key=natkey)
        opts = ["원문만", "원문 + 선채점표 (AI 점수 가림)", "원문 + AI 심사표"]
        default = 1 if s.get("blind_judge_version") else 2
        what = st.radio("동봉 자료", opts, index=default, horizontal=True)
        award = award_name(s)
        files = []
        for j in (judges or [{"name": ""}]):
            nm = j["name"] or "심사위원"
            files.append((f"순위기입표/{nm}_순위기입표.docx", judge_form_docx(j["name"], ids, top_n, award)))
        sub = {"원문만": [], "원문 + 선채점표 (AI 점수 가림)": ["선채점용"], "원문 + AI 심사표": ["심사표"]}[what]
        missing = 0
        for cid in ids:
            for folder in ["원문"] + sub:
                hits = list((OUTPUT / folder).glob(f"{cid}_*.docx")) if (OUTPUT / folder).exists() else []
                if hits:
                    files.append((f"{folder}/{hits[0].name}", hits[0]))
                else:
                    missing += 1
        if missing:
            st.warning(f"출력물이 없는 파일 {missing}건 — 1단계 '종합·심사표 생성'을 먼저 실행하세요.")
        a, b = st.columns(2)
        a.download_button(f"전달 패키지 내려받기 ({len(files)}개 파일, zip)", zip_paths(files),
                          file_name=f"{award}_심사위원전달.zip", icon=":material/download:", type="primary", width="stretch")
        b.download_button("빈 순위 기입표만 (1부)", judge_form_docx("", ids, top_n, award),
                          file_name="순위기입표_빈양식.docx", icon=":material/description:", width="stretch")
        st.caption(f"기입표: 1~{top_n}위 칸 + 심사 대상 {len(ids)}건 목록(접수번호순). 순위 수는 환경설정에서 바꿀 수 있습니다.")


# ======================================================================
# 세부메뉴 2 · 심사위원 심사결과
# ======================================================================
def page_judging():
    s = settings()
    page_head("심사위원 심사결과", "심사위원이 회신한 순위를 접수번호별로 입력하면 오른쪽 끝에 합산 순위가 계산됩니다.", STAGE)
    shortlist = jload("shortlist.json", {}).get("ids", [])
    if not shortlist:
        st.info("아직 확정된 서류심사 대상자가 없습니다. 1단계: 서류필터링 > '서류심사 대상자 선정'에서 대상자를 확정하세요.")
        return
    judges = load_judges(seed=True)
    ranks = jload("judge_ranks.json", {})
    agg = judge_aggregate(s)
    finalists = jload("finalists.json", {}).get("ids", [])

    c = st.columns(4)
    kpi(c[0], "심사 대상", len(shortlist), "명", "1단계에서 확정")
    kpi(c[1], "심사위원", len(judges), "명", "명단에서 추가·삭제")
    kpi(c[2], "입력 완료", len(agg["submitted"]), f"/ {len(judges)}명" if judges else "명",
        bar=(len(agg["submitted"]) / len(judges) * 100) if judges else 0,
        accent="accent-green" if judges and len(agg["submitted"]) == len(judges) else "")
    kpi(c[3], "최종 후보", len(load_pool()), "명", f"3단계 확정 {len(finalists)}명" if finalists else "합산 후 선정")
    st.write("")

    judge_roster(judges, ranks)
    rank_grid(judges, shortlist, ranks, agg)
    st.write("")
    with st.expander("상세 집계표 (순위 합·선정 위원 수·1위 득표) / 엑셀 내려받기"):
        detail_table(agg)
    with st.expander("엑셀로 한꺼번에 입력"):
        excel_entry(judges, shortlist, ranks, agg["top_n"])
    st.write("")
    finalist_pick(s, agg, finalists)


# 심사위원 명단 (인원 조정) ---------------------------------------------
def judge_roster(judges, ranks):
    with st.expander(f"심사위원 명단 ({len(judges)}명) — 행을 추가·삭제하거나 이름을 고친 뒤 저장"):
        df = pd.DataFrame([{"id": j["id"], "이름": j["name"], "입력 방식": MODE_LABEL[j.get("mode", "rank")],
                            "소속·직위": j.get("org", ""), "비고": j.get("note", "")}
                           for j in judges], columns=["id", "이름", "입력 방식", "소속·직위", "비고"])
        ed = st.data_editor(df, num_rows="dynamic", hide_index=True, width="stretch", key="judge_editor",
                            column_config={"id": None,
                                           "입력 방식": st.column_config.SelectboxColumn(
                                               "입력 방식", options=list(MODE_LABEL.values()), default=MODE_LABEL["rank"],
                                               required=True, help="순위: 1~N위 숫자 입력 / 선택만: 순위 없이 고른 후보에 체크")})
        st.caption("위원을 삭제하면 그 위원이 입력한 순위는 합산에서 빠집니다. 이름을 바꿔도 입력한 순위는 유지됩니다. "
                   "'선택만' 위원이 고른 후보는 모두 같은 평균 순위로 계산합니다 (10명 선택 → 각 5.5위).")
        if st.button("명단 저장", icon=":material/save:", type="primary"):
            def txt(v):
                return "" if v is None or (isinstance(v, float) and v != v) else str(v).strip()
            used = {j["id"] for j in judges} | set(ranks)  # 삭제된 위원의 번호는 재사용하지 않음
            out, n = [], 1
            for r in ed.to_dict("records"):
                name = txt(r.get("이름"))
                if not name:
                    continue
                jid = txt(r.get("id"))
                if not jid:
                    while f"J{n}" in used:
                        n += 1
                    jid = f"J{n}"
                    used.add(jid)
                mode = "select" if txt(r.get("입력 방식")) == MODE_LABEL["select"] else "rank"
                out.append({"id": jid, "name": name, "mode": mode, "org": txt(r.get("소속·직위")), "note": txt(r.get("비고"))})
            names = [j["name"] for j in out]
            dup = sorted({x for x in names if names.count(x) > 1})
            if dup:
                st.error(f"같은 이름이 두 번 있습니다: {', '.join(dup)} — 구분되게 고쳐 주세요.")
            elif not out:
                st.error("심사위원이 1명 이상 있어야 합니다.")
            else:
                jsave("judges.json", {"judges": out, "updated": now_str()})
                _bump_grid()
                st.session_state["toast"] = f"심사위원 {len(out)}명 저장"
                st.rerun()


# 순위 입력 표 ----------------------------------------------------------
def rank_grid(judges, shortlist, ranks, agg):
    top_n = agg["top_n"]
    section("심사위원별 순위 입력",
            f"각 위원 칸에 그 위원이 매긴 순위(1~{top_n})를 숫자로 입력하세요. 순위를 매기지 않은 후보는 비워 둡니다. "
            f"공동순위는 같은 숫자를 여러 후보에 적으면 됩니다. 입력 즉시 저장됩니다.")
    show_names = st.toggle("성명 표시", key="grid_names")
    mp = mapping() if show_names else {}
    final = {r["id"]: r for r in agg["rows"]} if agg["submitted"] else {}

    data = []
    for cid in sorted(shortlist, key=natkey):
        row = {"접수번호": cid}
        if show_names:
            row["성명"] = mp.get(cid, {}).get("성명", "")
        for j in judges:
            e = ranks.get(j["id"], {})
            if is_select(j):
                row[j["id"]] = cid in e.get("selected", [])
            else:
                w = written_rank(e, cid)
                row[j["id"]] = float(w) if w is not None else None
        f = final.get(cid)
        row["합산 순위"] = (f"{f['final_rank']}위" + (" (동점)" if f["tie"] else "")) if f and f["final_rank"] <= top_n else ""
        data.append(row)
    base = pd.DataFrame(data)
    for j in judges:
        if is_select(j):
            base[j["id"]] = base[j["id"]].astype(bool)
        else:
            base[j["id"]] = pd.to_numeric(base[j["id"]], errors="coerce").astype("float64")

    fixed = [c for c in ("접수번호", "성명", "합산 순위") if c in base.columns]
    ccfg = {"접수번호": st.column_config.TextColumn("접수번호", width="small"),
            "합산 순위": st.column_config.TextColumn(f"합산 순위 (1~{top_n}위)", width="medium",
                                                 help="위원별 순위를 더한 값(미선정은 " f"{top_n + 1}위)이 작은 순. 1~{top_n}위만 표시")}
    for j in judges:
        org = j.get("org") or ""
        if is_select(j):
            n_sel = int(base[j["id"]].sum())
            ccfg[j["id"]] = st.column_config.CheckboxColumn(
                f"{j['name']} (선택)",
                help=(f"{org} · " if org else "") + f"순위 없이 선택만 — 체크한 후보 모두 평균 순위로 계산"
                     + (f" (현재 {n_sel}명 → 각 {(n_sel + 1) / 2:g}위)" if n_sel else ""))
        else:
            ccfg[j["id"]] = st.column_config.NumberColumn(j["name"], min_value=1, max_value=top_n, step=1, format="%d",
                                                          help=org or None)
    key = f"rank_grid_{st.session_state.get('rank_grid_ver', 0)}_{int(show_names)}"
    st.data_editor(base, key=key, hide_index=True, width="stretch", disabled=fixed, column_config=ccfg,
                   height=min(720, 38 + 35 * len(base)), on_change=_save_grid, args=(base, judges, key))

    notes = []
    for j in judges:
        e = ranks.get(j["id"], {})
        if is_select(j):
            k = len(e.get("selected", []))
            n = f"{E(j['name'])}(선택만): {k}명 선택" + (f" → 각 {(k + 1) / 2:g}위" if k else "")
            if k > top_n:
                n += f" <b style='color:#B26A00'>(선정 순위 수 {top_n}명보다 많음)</b>"
            notes.append(n)
        else:
            groups = {}
            for w, cid in rank_pairs(e):
                groups.setdefault(w, []).append(cid)
            for w, ids in groups.items():
                if len(ids) > 1:
                    notes.append(f"{E(j['name'])}: 공동 {w}위 {len(ids)}명 → 각 {w + (len(ids) - 1) / 2:g}위")
    if notes:
        st.markdown('<div style="background:#FFF7E6;border:1px solid #F5D9A8;border-radius:8px;padding:.5rem .8rem;'
                    'margin:.3rem 0;font-size:.88rem">' + " · ".join(notes) + "</div>", unsafe_allow_html=True)
    st.markdown(f'<div class="muted">합산 방식 — 위원별 순위를 더하고 미선정은 {top_n + 1}위로 계산, 합이 작을수록 상위. '
                f'공동순위는 차지하는 자리의 평균으로 계산합니다 (공동 3위 2명 → 3·4위 평균 3.5위). '
                f'순위 없이 선택만 한 위원은 고른 k명 모두 (k+1)/2위로 계산합니다. '
                f'동점이면 선정 위원 수 → 1위 득표 수(순위 입력 위원만) → 최고 순위 순으로 가립니다. '
                f'현재 입력 {len(agg["submitted"])}/{len(judges)}명 기준.</div>', unsafe_allow_html=True)


def _save_grid(base, judges, key):
    """표 편집 콜백: 위원별 입력을 저장. 같은 순위를 여러 후보에 쓰면 공동순위로 저장한다."""
    df = base.copy()
    for i, ch in st.session_state[key].get("edited_rows", {}).items():
        for col, v in ch.items():
            if col in df.columns:
                df.at[int(i), col] = v
    ranks = jload("judge_ranks.json", {})
    for j in judges:
        if is_select(j):
            put_judge_input(ranks, j["id"], "selected",
                            [cid for cid, v in zip(df["접수번호"], df[j["id"]]) if v is True or v == 1])
            continue
        pairs = [(int(round(float(v))), cid) for cid, v in zip(df["접수번호"], df[j["id"]])
                 if v is not None and not pd.isna(v)]
        put_judge_input(ranks, j["id"], "ranks", pack_ranks(pairs))
    jsave("judge_ranks.json", ranks)
    _bump_grid()


# 엑셀 일괄 입력 --------------------------------------------------------
def excel_entry(judges, shortlist, ranks, top_n):
    st.caption("양식을 내려받아 위원별 칸에 순위(1~N)를 적고 올리면 전원 결과가 한 번에 들어갑니다. "
               "'선택만' 위원 칸에는 고른 후보에 ○를 적으세요.")
    rows = []
    for cid in sorted(shortlist, key=natkey):
        row = {"접수번호": cid}
        for j in judges:
            e = ranks.get(j["id"], {})
            if is_select(j):
                row[j["name"]] = "○" if cid in e.get("selected", []) else None
            else:
                row[j["name"]] = written_rank(e, cid)
        rows.append(row)
    tmpl = pd.DataFrame(rows)
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        tmpl.to_excel(w, index=False, sheet_name="순위입력")
    st.download_button("입력 양식 내려받기 (.xlsx)", buf.getvalue(), file_name="심사위원_순위입력.xlsx",
                       icon=":material/download:")
    up = st.file_uploader("작성한 엑셀 올리기", type=["xlsx"], key="rank_xlsx")
    if not up:
        return
    try:
        df = pd.read_excel(up, dtype=object)
    except Exception as e:
        st.error(f"엑셀을 읽을 수 없습니다: {e}")
        return
    if "접수번호" not in df.columns:
        st.error("'접수번호' 열이 필요합니다.")
        return
    errors, new = [], {}
    by_name = {j["name"]: j for j in judges}
    for col in df.columns:
        if col == "접수번호":
            continue
        j = by_name.get(str(col).strip())
        if not j:
            errors.append(f"명단에 없는 심사위원 열: {col}")
            continue
        if is_select(j):
            chosen = []
            for _, r in df.iterrows():
                v = r[col]
                if v is None or (isinstance(v, float) and v != v) or str(v).strip() == "":
                    continue
                cid = str(r["접수번호"]).strip()
                mark = str(v).strip()
                if mark.endswith(".0"):
                    mark = mark[:-2]
                if mark not in SELECT_MARKS:
                    errors.append(f"{col} / {cid}: '선택만' 위원 칸은 ○로 표시하세요({v})")
                elif cid not in shortlist:
                    errors.append(f"{col}: 심사 대상이 아닌 접수번호 {cid}")
                else:
                    chosen.append(cid)
            if chosen:
                new[j["id"]] = ("selected", chosen)
            continue
        pairs = []  # 같은 순위를 여러 후보에 쓰면 공동순위로 저장
        for _, r in df.iterrows():
            v = r[col]
            if v is None or (isinstance(v, float) and v != v) or str(v).strip() == "":
                continue
            try:
                n = int(float(v))
            except ValueError:
                errors.append(f"{col} / {r['접수번호']}: 숫자가 아님({v})")
                continue
            if not 1 <= n <= top_n:
                errors.append(f"{col} / {r['접수번호']}: 1~{top_n} 범위 밖({n})")
            elif str(r["접수번호"]).strip() not in shortlist:
                errors.append(f"{col}: 심사 대상이 아닌 접수번호 {r['접수번호']}")
            else:
                pairs.append((n, str(r["접수번호"]).strip()))
        if pairs:
            new[j["id"]] = ("ranks", pack_ranks(pairs))
    if errors:
        st.error("확인이 필요합니다:\n\n" + "\n".join(f"- {e}" for e in errors))
    if new:
        st.success(f"{len(new)}명 위원의 결과를 읽었습니다: " + ", ".join(next(j['name'] for j in judges if j['id'] == k) for k in new))
        if st.button("이 내용으로 저장 (해당 위원 기존 입력 덮어씀)", type="primary", disabled=bool(errors)):
            for jid, (field, val) in new.items():
                put_judge_input(ranks, jid, field, val, method="파일")
            jsave("judge_ranks.json", ranks)
            _bump_grid()
            st.session_state["toast"] = "엑셀 순위를 저장했습니다"
            st.rerun()


# 상세 집계표 -----------------------------------------------------------
def detail_table(agg):
    rows, submitted, top_n = agg["rows"], agg["submitted"], agg["top_n"]
    if not rows or not submitted:
        st.info("순위가 입력된 심사위원이 없습니다.")
        return
    ai = ai_by_id()
    table = []
    for r in rows:
        row = {"합산 순위": r["final_rank"], "접수번호": r["id"], "순위 합": r["rank_sum"],
               "선정 위원": f"{r['n_sel']}/{len(submitted)}", "1위 득표": r["n_first"], "평균 순위(선정 시)": r["avg"]}
        for j in submitted:
            v = r["per"].get(j["id"])
            if j["id"] in agg.get("select_ids", ()):
                row[f"{j['name']} (선택)"] = f"선택 ({v:g}위)" if v else "–"
            elif j["id"] in r.get("joint", ()):
                row[j["name"]] = f"공동 {r['written'][j['id']]}위 ({v:g})"
            else:
                row[j["name"]] = f"{v}위" if v else "–"
        row["AI 순위"] = ai.get(r["id"], {}).get("rank")
        row["비고"] = "동점" if r["tie"] else ""
        table.append(row)
    df = pd.DataFrame(table)
    sty = df.style.map(lambda v: "color:#B26A00;font-weight:600" if v == "동점" else "", subset=["비고"]) \
                  .format({"평균 순위(선정 시)": "{:.2f}", "순위 합": "{:g}"}, na_rep="–")
    st.dataframe(sty, hide_index=True, width="stretch", height=min(600, 38 + 35 * len(df)))
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        df.to_excel(w, index=False, sheet_name="심사위원 집계")
    st.download_button("집계표 내려받기 (.xlsx)", buf.getvalue(), file_name="심사위원_순위집계.xlsx", icon=":material/table_chart:")


# 최종 후보 확정 → '최종 후보자 선정' 카드로 보낸다 ------------------------
def load_pool():
    """'최종 후보 확정'에서 고른 명단(최종 후보자 선정 화면의 카드). 예전 데이터는 finalists.json을 그대로 쓴다."""
    pool = jload("finalist_pool.json", {}).get("ids")
    return pool if pool is not None else jload("finalists.json", {}).get("ids", [])


def finalist_pick(s, agg, finalists):
    rows = agg["rows"]
    n_final = int(s.get("finalist_count") or 5)
    with st.container(border=True):
        section("최종 후보 확정 (현장실사 대상)", f"기본값: 합산 상위 {n_final}명. 동점·심사위원회 판단에 따라 조정하세요. "
                                         "저장하면 '최종 후보자 선정' 화면에 카드로 놓입니다.")
        if not rows or not agg["submitted"]:
            st.info("심사위원 순위를 입력하면 후보를 고를 수 있습니다.")
            return
        pool = load_pool()
        default = set(pool) if pool else {r["id"] for r in rows[:n_final]}
        mp_all = mapping()
        fdf = pd.DataFrame([{"선정": r["id"] in default, "합산 순위": r["final_rank"],
                             "후보": f"{r['id']} · {mp_all.get(r['id'], {}).get('성명', '')}".rstrip(" ·"),
                             "순위 합": r["rank_sum"]} for r in rows])
        fed = st.data_editor(fdf, hide_index=True, width="stretch", disabled=["합산 순위", "후보", "순위 합"],
                             column_config={"선정": st.column_config.CheckboxColumn("선정", width="small")}, key="fin_editor",
                             height=min(420, 38 + 35 * len(fdf)))
        picked = [rows[i]["id"] for i, v in enumerate(fed["선정"].tolist()) if v]
        a, b = st.columns([3, 1])
        msg = f'선택 {pill(f"{len(picked)}명", "blue")}'
        if not 3 <= len(picked) <= 5:
            msg += f' {pill("보통 3~5명", "amber")}'
        a.markdown(msg, unsafe_allow_html=True)
        if b.button("최종 후보 저장", type="primary", icon=":material/how_to_reg:", width="stretch", disabled=not picked):
            jsave("finalist_pool.json", {"ids": picked, "updated": now_str()})
            st.session_state["toast"] = f"최종 후보 {len(picked)}명 저장 — '최종 후보자 선정'에서 배치·확정하세요"
            st.rerun()
        if pool:
            a.markdown(f'<span class="muted">저장된 후보 {len(pool)}명 · 3단계로 넘기는 확정은 '
                       f'\'최종 후보자 선정\' 화면에서 합니다.</span>', unsafe_allow_html=True)
            if "board" in NAV:
                a.page_link(NAV["board"], label="최종 후보자 선정으로 이동 →", icon=":material/view_kanban:")


# ======================================================================
# 세부메뉴 3 · 최종 후보자 선정 (카드 배치 → 확정 → 3단계)
# ======================================================================
NAV = {}  # app.py가 페이지 객체를 넣어 둔다 (화면 간 이동 링크용)

BOARD_HTML = '<div class="board"></div>'

BOARD_CSS = """
/* 두 구역은 같은 크기로 고정: 카드 2열 × 6줄(12명) 높이. 더 많으면 구역 안에서 스크롤 */
:host { display:block; font-family:'Pretendard','Malgun Gothic',-apple-system,sans-serif;
        --rows:6; --ch:116px; --gap:10px; }
.board { display:grid; grid-template-columns:minmax(0,1fr) minmax(0,1fr); gap:1rem; }
.zone { border:1.5px dashed #C9D3E3; border-radius:12px; background:#F7F9FC; padding:.8rem; min-width:0;
        display:flex; flex-direction:column; transition:background .12s, border-color .12s; }
.zone.ok { border:1.5px solid #9CC9A6; background:#F3FAF4; }
.zone.over { border-color:#2F5BEA; background:#EEF3FF; }
.zh { display:flex; align-items:center; justify-content:space-between; margin:0 .1rem .6rem; }
.zt { font-weight:800; font-size:.98rem; color:#1B2A4A; }
.zn { font-size:.8rem; font-weight:700; color:#2F5BEA; background:#E6EDFF; border-radius:999px; padding:.1rem .55rem; }
.ok .zn { color:#1E7B34; background:#DDF1E1; }
.zs { font-size:.78rem; color:#7A8496; margin:-.35rem .1rem .6rem; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.cards { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); grid-auto-rows:var(--ch); gap:var(--gap);
         align-content:start; height:calc(var(--rows) * var(--ch) + (var(--rows) - 1) * var(--gap));
         overflow-y:auto; overflow-x:hidden; padding-right:2px; }
.empty { grid-column:1/-1; text-align:center; color:#9AA3B2; font-size:.85rem; padding:2.2rem .5rem;
         border:1px dashed #D5DCE8; border-radius:10px; }
.card { position:relative; box-sizing:border-box; height:var(--ch); min-width:0; overflow:hidden;
        background:#fff; border:1px solid #DCE3EF; border-radius:10px; padding:.6rem .7rem .55rem; cursor:grab; user-select:none; touch-action:none; box-shadow:0 1px 2px rgba(20,30,60,.06); transition:box-shadow .12s, transform .12s; }
.card:hover { box-shadow:0 3px 10px rgba(20,30,60,.12); }
.card.drag { opacity:.4; }
.card.ph { border:2px dashed #2F5BEA; background:#EEF3FF; box-shadow:none; }
.nm, .cid { white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.top { display:flex; align-items:center; gap:.4rem; }
.top { height:18px; padding-right:3.3rem; }
.ok .top { padding-right:2.5rem; }
.top .cid { flex:none; overflow:visible; }
.top .tag { flex:0 1 auto; min-width:0; overflow:hidden; text-overflow:ellipsis; font-size:.66rem; padding:0 .3rem; }
.seq { width:18px; height:18px; border-radius:50%; background:#1E7B34; color:#fff; font-size:.75rem; font-weight:800;
       display:flex; align-items:center; justify-content:center; flex:none; }
.cid { font-size:.78rem; font-weight:700; color:#5F6B7E; }
.nm { font-size:1.02rem; font-weight:800; color:#1B2333; margin:.15rem 0 .05rem; }
.org { font-size:.78rem; color:#7A8496; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.meta { display:flex; flex-wrap:nowrap; gap:.2rem; margin-top:.4rem; overflow:hidden; }
.tag { flex:none; white-space:nowrap; font-size:.7rem; font-weight:600; border-radius:6px; padding:.08rem .3rem; background:#F0F3F9; color:#4A5568; }
.tag.b { background:#E6EDFF; color:#2F5BEA; }
.tag.a { background:#FFF1DB; color:#B26A00; }
.mv { position:absolute; top:.45rem; right:.45rem; border:1px solid #DCE3EF; background:#fff; color:#2F5BEA; border-radius:6px;
      font-size:.72rem; font-weight:700; padding:.1rem .4rem; cursor:pointer; }
.mv:hover { background:#EEF3FF; }
"""

BOARD_JS = """
export default function (component) {
  const { data, parentElement, setTriggerValue } = component;
  const board = parentElement.querySelector('.board');
  const cards = data.cards || {};
  const lists = { draft: [...(data.draft || [])], confirmed: [...(data.confirmed || [])] };
  const ZONES = [
    ['draft', '최종후보자(안)', '검토 중인 후보 — 카드를 끌어 오른쪽으로 옮기세요'],
    ['confirmed', '최종후보자 확정', '이 칸에 놓인 순서대로 3단계에 넘어갑니다'],
  ];
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  let dragId = null;
  const ph = document.createElement('div');
  ph.className = 'card ph';

  function cardHtml(id, zone, i) {
    const c = cards[id] || { id };
    const tags = [];
    if (c.final_rank != null) tags.push(`<span class="tag b">합산 ${c.final_rank}위${c.tie ? ' (동점)' : ''}</span>`);
    if (c.rank_sum != null) tags.push(`<span class="tag" title="순위 합">합 ${esc(c.rank_sum)}</span>`);
    if (c.n_sel) tags.push(`<span class="tag" title="선정 위원 수">${esc(c.n_sel)}명</span>`);
    if (c.missing) tags.push('<span class="tag a">합산 결과 없음</span>');
    const ai = c.ai_rank != null ? `<span class="tag" title="AI 1차 순위">AI ${esc(c.ai_rank)}위</span>` : '';
    const seq = zone === 'confirmed' ? `<span class="seq">${i + 1}</span>` : '';
    const btn = zone === 'draft' ? '<button class="mv" data-to="confirmed" title="확정으로 옮기기">확정 →</button>'
                                 : '<button class="mv" data-to="draft" title="(안)으로 되돌리기">← 안</button>';
    const tip = [c.name, c.org, c.final_rank != null ? `합산 ${c.final_rank}위` : '', c.rank_sum != null ? `순위 합 ${c.rank_sum}` : '',
                 c.n_sel ? `선정 위원 ${c.n_sel}` : '', c.ai_rank != null ? `AI ${c.ai_rank}위` : ''].filter(Boolean).join(' · ');
    return `<div class="card" data-id="${esc(id)}" title="${esc(tip)}">${btn}
      <div class="top">${seq}<span class="cid">${esc(id)}</span>${ai}</div>
      <div class="nm">${esc(c.name || '(성명 없음)')}</div>
      <div class="org">${esc(c.org || '')}</div>
      <div class="meta">${tags.join('')}</div></div>`;
  }

  function render() {
    board.innerHTML = ZONES.map(([z, title, sub]) => `
      <div class="zone ${z === 'confirmed' ? 'ok' : ''}" data-zone="${z}">
        <div class="zh"><span class="zt">${title}</span><span class="zn">${lists[z].length}명</span></div>
        <div class="zs">${sub}</div>
        <div class="cards">${lists[z].length ? lists[z].map((id, i) => cardHtml(id, z, i)).join('')
                                             : '<div class="empty">여기로 카드를 끌어다 놓으세요</div>'}</div>
      </div>`).join('');
    bind();
  }

  function commit() {
    render();
    setTriggerValue('moved', { draft: lists.draft, confirmed: lists.confirmed });
  }

  function moveTo(id, zone, index) {
    for (const z of Object.keys(lists)) lists[z] = lists[z].filter((x) => x !== id);
    const L = lists[zone];
    L.splice(index == null || index > L.length ? L.length : index, 0, id);
    commit();
  }

  // 포인터 위치에서 끼워 넣을 자리(읽는 순서 기준)를 찾는다
  function dropIndex(container, x, y) {
    const els = [...container.querySelectorAll('.card:not(.ph):not(.drag)')];
    for (let i = 0; i < els.length; i++) {
      const r = els[i].getBoundingClientRect();
      if (y < r.top || (y < r.bottom && x < r.left + r.width / 2)) return i;
    }
    return els.length;
  }

  // 포인터(마우스·터치) 끌기: 카드를 누른 채 5px 이상 움직이면 떠 있는 사본이 따라오고,
  // 놓을 구역에 자리표시(ph)를 보여 준다. 놓으면 그 자리로 옮기고 저장한다.
  function zoneAt(x, y) {
    return [...board.querySelectorAll('.zone')].find((z) => {
      const r = z.getBoundingClientRect();
      return x >= r.left && x <= r.right && y >= r.top && y <= r.bottom;
    });
  }

  function showEmpty(on) {
    board.querySelectorAll('.empty').forEach((e) => { e.style.display = on ? '' : 'none'; });
  }

  function bind() {
    board.querySelectorAll('.mv').forEach((b) => {
      b.addEventListener('pointerdown', (e) => e.stopPropagation());
      b.addEventListener('click', (e) => {
        e.stopPropagation();
        moveTo(b.closest('.card').dataset.id, b.dataset.to, null);
      });
    });
    board.querySelectorAll('.card').forEach((el) => {
      el.addEventListener('dragstart', (e) => e.preventDefault());
      el.addEventListener('pointerdown', (e) => {
        if (e.button !== 0) return;
        const sx = e.clientX, sy = e.clientY;
        const rect = el.getBoundingClientRect();
        let ghost = null, target = null;
        el.setPointerCapture(e.pointerId);

        const move = (ev) => {
          if (!ghost) {
            if (Math.hypot(ev.clientX - sx, ev.clientY - sy) < 5) return;
            dragId = el.dataset.id;
            ghost = el.cloneNode(true);
            Object.assign(ghost.style, { position: 'fixed', left: rect.left + 'px', top: rect.top + 'px',
              width: rect.width + 'px', zIndex: 9999, pointerEvents: 'none', opacity: '.92',
              boxShadow: '0 10px 24px rgba(20,30,60,.22)', transform: 'rotate(1.5deg)', cursor: 'grabbing' });
            board.appendChild(ghost);
            ph.style.minHeight = rect.height + 'px';
            el.classList.add('drag');
            el.style.display = 'none';
            showEmpty(false);
          }
          ghost.style.left = rect.left + ev.clientX - sx + 'px';
          ghost.style.top = rect.top + ev.clientY - sy + 'px';
          target = zoneAt(ev.clientX, ev.clientY);
          board.querySelectorAll('.zone').forEach((z) => z.classList.toggle('over', z === target));
          if (!target) { ph.remove(); return; }
          const box = target.querySelector('.cards');
          const els = [...box.querySelectorAll('.card:not(.ph):not(.drag)')];
          const i = dropIndex(box, ev.clientX, ev.clientY);
          if (i < els.length) { if (els[i].previousElementSibling !== ph) box.insertBefore(ph, els[i]); }
          else if (box.lastElementChild !== ph) box.appendChild(ph);
        };

        const up = () => {
          el.removeEventListener('pointermove', move);
          el.removeEventListener('pointerup', up);
          el.removeEventListener('pointercancel', cancel);
          if (!ghost) return;  // 그냥 클릭
          ghost.remove();
          const box = ph.parentNode;
          let before = null;
          if (box) {
            const kids = [...box.children];
            before = kids.slice(0, kids.indexOf(ph))
                         .filter((c) => c.classList.contains('card') && !c.classList.contains('drag')).length;
          }
          ph.remove();
          const id = dragId;
          dragId = null;
          if (target && box) moveTo(id, target.dataset.zone, before);
          else render();  // 구역 밖에 놓으면 제자리
        };
        const cancel = () => { target = null; ph.remove(); up(); };

        el.addEventListener('pointermove', move);
        el.addEventListener('pointerup', up);
        el.addEventListener('pointercancel', cancel);
      });
    });
  }

  render();
}
"""

_board = st.components.v2.component("award_finalist_board", html=BOARD_HTML, css=BOARD_CSS, js=BOARD_JS)


def board_state(pool, finalists):
    """저장된 배치를 현재 후보 명단(pool)에 맞춘다: 빠진 사람은 지우고, 새로 들어온 사람은 (안)에 추가."""
    b = jload("finalist_board.json", None)
    if b is None:  # 처음 열 때: 이미 3단계로 넘긴 명단이 있으면 확정 칸에 둔다
        b = {"draft": [], "confirmed": [c for c in finalists if c in pool]}
    inpool = set(pool)
    confirmed = [c for c in b.get("confirmed", []) if c in inpool]
    draft = [c for c in b.get("draft", []) if c in inpool and c not in confirmed]
    placed = set(confirmed) | set(draft)
    draft += [c for c in pool if c not in placed]
    return {"draft": draft, "confirmed": confirmed, "updated": b.get("updated", "")}


def page_board():
    s = settings()
    page_head("최종 후보자 선정", "심사위원 심사결과에서 고른 후보를 카드로 옮겨 최종 후보자를 정하고, 확정하면 3단계 현장실사로 넘어갑니다.", STAGE)
    pool = load_pool()
    if not pool:
        st.info("아직 최종 후보 명단이 없습니다. '심사위원 심사결과' 하단의 '최종 후보 확정'에서 후보를 고르고 저장하세요.")
        if "judge" in NAV:
            st.page_link(NAV["judge"], label="심사위원 심사결과로 이동 →", icon=":material/groups:")
        return
    finalists = jload("finalists.json", {}).get("ids", [])
    board = board_state(pool, finalists)
    agg = judge_aggregate(s)
    by_rank = {r["id"]: r for r in agg["rows"]}
    ai = ai_by_id()
    mp = mapping()
    n_sub = len(agg["submitted"])
    cards = {}
    for cid in pool:
        r, m, a = by_rank.get(cid), mp.get(cid, {}), ai.get(cid, {})
        cards[cid] = {"name": m.get("성명", ""),
                      "org": " ".join(x for x in (m.get("소속2", ""), m.get("소속3", "")) if x),
                      "final_rank": r["final_rank"] if r else None, "tie": bool(r and r["tie"]),
                      "rank_sum": f"{r['rank_sum']:g}" if r else None,
                      "n_sel": f"{r['n_sel']}/{n_sub}" if r else None,
                      "ai_rank": a.get("rank"), "missing": r is None}

    conf = board["confirmed"]
    same = bool(finalists) and conf == finalists
    c = st.columns(4)
    kpi(c[0], "후보 카드", len(pool), "명", "심사위원 심사결과에서 저장")
    kpi(c[1], "최종후보자(안)", len(board["draft"]), "명", "검토 중")
    kpi(c[2], "최종후보자 확정", len(conf), "명", "보통 3~5명",
        accent="accent-green" if 3 <= len(conf) <= 5 else "")
    kpi(c[3], "3단계 전달", len(finalists), "명", "확정 명단과 같음" if same else ("배치 변경 — 다시 확정 필요" if finalists else "아직 확정 전"),
        accent="accent-green" if same else "")
    st.write("")
    section("카드 배치", "카드를 끌어 두 구역 사이로 옮기거나 순서를 바꿀 수 있습니다 (카드의 '확정 →' / '← 안' 버튼도 가능). 배치는 바로 저장됩니다.")

    res = _board(key="finalist_board", data={"cards": cards, "draft": board["draft"], "confirmed": conf},
                 on_moved_change=lambda: None)
    mv = getattr(res, "moved", None)
    if mv:
        draft = [x for x in mv.get("draft", []) if x in cards]
        confirmed = [x for x in mv.get("confirmed", []) if x in cards]
        if (draft, confirmed) != (board["draft"], conf):
            jsave("finalist_board.json", {"draft": draft, "confirmed": confirmed, "updated": now_str()})
            st.rerun()

    left, right = st.columns(2, gap="medium")
    with left:
        st.caption(f"배치 저장 {board['updated']}" if board["updated"] else "")
    with right:
        if finalists:
            st.markdown(f'<div class="muted" style="margin:.2rem 0 .4rem">3단계로 넘긴 명단 ({E(jload("finalists.json", {}).get("updated", ""))}): '
                        f'{E(", ".join(cards.get(x, {}).get("name") or x for x in finalists))}</div>', unsafe_allow_html=True)
        if conf and not 3 <= len(conf) <= 5:
            st.warning(f"확정 칸에 {len(conf)}명이 있습니다 (보통 3~5명).")
        if st.button("확정하기", type="primary", icon=":material/task_alt:", width="stretch", disabled=not conf or same,
                     help="확정 칸의 명단(순서 포함)을 3단계 현장실사 대상으로 넘깁니다"):
            jsave("finalists.json", {"ids": conf, "updated": now_str(), "from": "최종 후보자 선정"})
            st.session_state["toast"] = f"최종 후보자 {len(conf)}명 확정 — 3단계 현장실사로 넘겼습니다"
            st.rerun()
        if same and "site" in NAV:
            st.page_link(NAV["site"], label="3단계 현장실사로 이동 →", icon=":material/location_on:")
        dropped = [x for x in finalists if x not in conf]
        if dropped and not same:
            st.caption("확정 칸에서 빠진 후보의 현장실사 기록은 지워지지 않고 보관됩니다.")
