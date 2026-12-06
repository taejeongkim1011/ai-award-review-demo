"""3단계 · 현장실사 (점수 없음: 사실 확인 · 평판 인터뷰 · 환경 분석 · 종합 의견)

후보별 탭: [실사 기록] [환경 분석] [첨부 자료]
환경 분석 = 학원·공부방 주소 → 자동 지표(주소 기준 같은 반경(기본 1km) 안 학교·학원·교습소·경쟁 학습지; appkit/geo.py)
           + 사내 성과(회원 수·과목 수) 입력 + 담당자 판단(지역 유형·환경 난이도·환경 대비 성과 의견)
저장: work/stages/site/{접수번호}.json (env_auto · perf · env_judge 포함), 첨부는 work/stages/site/{접수번호}_files/
"""
import urllib.error
from datetime import date, datetime
from pathlib import Path

import pandas as pd
import streamlit as st

from . import geo
from .core import (DEMO, STAGES, E, clean_records, extracted, jload, jsave, kpi, mapping, mini_tiles, now_str, open_folder,
                   page_head, pill, qmark, section, settings, compact_uploader)

STAGE = "3단계 현장실사"
FACT_STATUS = ["미확인", "확인됨", "일부 확인", "확인 불가"]
TONES = ["긍정", "중립", "우려"]
# 현장실사단이 선생님께 물어볼 질문 — 공적서 문항(인간 중심·인내와 도전·지속적 성장)에서 이미 쓴 내용은 빼고,
# 서류로 알 수 없는 부분만 모았다 (환경설정에서 '키워드 | 질문'으로 바꿀 수 있다).
# 실사단은 사실만 기록하고, 추천·보류 판단은 심사위원회가 한다.
SITE_QUESTIONS = [
    ("교육 철학·계기", "선생님 일을 시작한 계기와, 가르칠 때 가장 중요하게 여기는 것은?"),
    ("일상 운영 방식", "수업 준비와 학습자 관리는 평소 어떻게 하는지 (하루·주간 흐름)"),
    ("학부모 소통", "학부모와 얼마나 자주, 어떤 방법으로 소통하는지 · 갈등이 있었던 사례와 대응"),
    ("회원 유지·이탈 관리", "그만두려는 학습자가 있을 때 어떻게 대응하는지"),
    ("근무 여건·지원", "(관찰 포함) 지원 인력·시설, 지점·회사 지원 중 도움이 된 것과 부족한 것"),
    ("향후 계획", "앞으로 이루고 싶은 목표와 계획"),
]


def site_questions(s):
    """설정의 'site_questions' (['키워드 | 질문', ...]) → [(키워드, 질문)]. 없으면 기본값."""
    out = []
    for line in s.get("site_questions") or []:
        k, _, q = str(line).partition("|")
        if k.strip():
            out.append((k.strip(), q.strip()))
    return out or SITE_QUESTIONS
SITE = STAGES / "site"
# 수요(반경 내 초등학교 수) × 경쟁(반경 내 학원 밀집도 백분위) 4유형
AREA_TYPES = ["성장 지역 (수요↑·경쟁↓)", "학군지·학원가 (수요↑·경쟁↑)", "읍면·소규모 (수요↓·경쟁↓)", "과밀·쇠퇴 (수요↓·경쟁↑)"]
DIFFICULTY = ["", "상 (어려운 환경)", "중", "하 (유리한 환경)"]


def site_record(cid):
    return jload(f"site/{cid}.json", {})


def save_part(cid, part):
    """기록의 일부만 갱신 (다른 탭에서 입력한 내용은 그대로 둔다)."""
    rec = site_record(cid)
    rec.update(part)
    rec["id"] = cid
    rec["updated"] = now_str()
    jsave(f"site/{cid}.json", rec)


def area_choice(jd, mt):
    """④ 지역 유형의 현재 값 → (값, 구분).
    구분: "none" 저장 전(자동 제안을 먼저 보여 줌) · "follow" 자동 제안을 그대로 받아 저장(지표가 바뀌면 새 제안을 따름)
          · "manual" 담당자가 제안과 다르게 직접 고름(그대로 유지).
    예전 기록(제안값 기록 없음)도 자동 제안을 먼저 보여 준다 (저장 전까지 데이터는 그대로)."""
    saved, sug = jd.get("area_type") or "", mt.get("suggest") or ""
    if not saved:
        return sug, "none"
    if "area_suggest" not in jd or saved == jd["area_suggest"]:
        return sug or saved, "follow"
    return saved, "manual"


def area_label(jd, mt):
    """비교표·보고서용 지역 유형 글. 저장 전이면 '(제안) …', 예전 기록은 저장값 그대로,
    제안을 받아 저장한 기록은 지금 지표의 제안을 따른다."""
    saved, sug = jd.get("area_type") or "", mt.get("suggest") or ""
    if not saved:
        return f"(제안) {sug}" if sug else ""
    if jd.get("area_suggest") and saved == jd["area_suggest"] and sug:
        return sug
    return saved


def _num(v):
    try:
        return None if v is None or v == "" else float(v)
    except (TypeError, ValueError):
        return None


def env_metrics(rec, s=None):
    """환경 자동 지표 + 사내 성과로 계산한 비교 지표 (3·4단계 공용)."""
    s = s or settings()
    ea, pf = rec.get("env_auto") or {}, rec.get("perf") or {}
    out = {}
    if ea:
        elem = len(ea.get("schools", {}).get("초등학교", []))
        pct = (ea.get("academies") or {}).get("density_pct")
        demand_hi = elem >= int(s.get("site_demand_elem_min") or 3)
        comp_hi = pct is not None and pct >= int(s.get("site_comp_pct_min") or 70)
        out["suggest"] = AREA_TYPES[{(True, False): 0, (True, True): 1, (False, False): 2, (False, True): 3}[(demand_hi, comp_hi)]]
        out["hakgun"] = pct is not None and pct >= 90
        out["elem"] = elem
    m, sub = _num(pf.get("members")), _num(pf.get("subjects"))
    am, asub = (_num(pf.get(k)) for k in ("office_avg_members", "office_avg_subjects"))
    ten, hq_ten = _num(pf.get("tenure")), _num(pf.get("hq_avg_tenure"))
    stu = _num(ea.get("elem_students"))  # 반경 내 초등학생 수 = 환경 지표(학교알리미) 자동값
    if m and sub is not None:
        out["sub_per_member"] = sub / m
    if m and am:
        out["vs_office_members"] = m / am * 100
    if sub and asub:
        out["vs_office_subjects"] = sub / asub * 100
    if ten is not None and hq_ten is not None:
        out["tenure"], out["tenure_diff"] = ten, ten - hq_ten
    if m and stu:
        out["share"] = m / stu * 100
    if m and out.get("elem"):
        out["per_school"] = m / out["elem"]

    # 사내 상권분석 보고서(compass): 사내 기대값 대비 달성률 + 환경 요인 집계
    cp = rec.get("compass") or {}
    exp_m, exp_spm, target = _num(cp.get("expected_members")), _num(cp.get("expected_spm")), _num(cp.get("target_pop"))
    if m and exp_m:
        out["vs_expected_members"] = m / exp_m * 100
    if out.get("sub_per_member") and exp_spm:
        out["vs_expected_spm"] = out["sub_per_member"] / exp_spm * 100
    if m and target:
        out["share_target"] = m / target * 100
    if cp:
        factors = env_factors(cp, ea)
        out["factors"] = factors
        bad = sum(f["tone"] == "불리" for f in factors)
        good = sum(f["tone"] == "유리" for f in factors)
        out["n_bad"], out["n_good"] = bad, good
        out["difficulty_suggest"] = DIFFICULTY[1] if bad - good >= 2 else (DIFFICULTY[3] if good - bad >= 2 else DIFFICULTY[2])
    return out


# 환경 요인: 보고서 요약 문장 + 공공 데이터(학원 밀집) → 유리/불리/보통
_TONE = {"수요": {"높음": "유리", "낮음": "불리"}, "수요 추세": {"증가": "유리", "감소": "불리"},
         "인구 추세": {"증가": "유리", "감소": "불리"}, "교육 지출": {"높음": "유리", "낮음": "불리"},
         "교육 소비 성향": {"높음": "유리", "낮음": "불리"}, "주거": {"높음": "유리", "낮음": "불리"}}


def env_factors(cp, ea=None):
    from .compass import summary_lines
    out = [{"area": a, "text": t, "tone": _TONE.get(a, {}).get(w, "보통")} for a, t, w in summary_lines(cp)]
    aca = (ea or {}).get("academies") or {}
    pct = aca.get("density_pct")
    if pct is not None:
        basis = (f"반경 {aca.get('radius', 1000) / 1000:g}km 학원 밀집도 (시군구 초등학교 주변 대비) 백분위"
                 if aca.get("basis") == "radius" else "같은 읍면동 학원 밀집도 교육청 내 백분위")
        out.append({"area": "학원 경쟁", "text": f"{basis} {pct}",
                    "tone": "불리" if pct >= 70 else ("유리" if pct < 30 else "보통")})
    return out


def site_status(rec):
    if not rec:
        return "미착수"
    if rec.get("visit_date") and (str(rec.get("qa_result") or "").strip() or str(rec.get("summary") or "").strip()):
        return "완료"
    return "작성 중"


def files_dir(cid):
    return SITE / f"{cid}_files"


SECTIONS = ("실사 기록", "환경 분석", "첨부 자료")


def _site_common(title, sub):
    """3단계 두 화면 공통: 제목 + 진행 KPI. 후보가 없으면 None."""
    page_head(title, sub, STAGE)
    finalists = jload("finalists.json", {}).get("ids", [])
    if not finalists:
        st.info("2단계에서 최종 후보를 먼저 확정하세요.")
        return None
    recs = {cid: site_record(cid) for cid in finalists}
    stat = {cid: site_status(recs[cid]) for cid in finalists}
    c = st.columns(4)
    kpi(c[0], "최종 후보", len(finalists), "명")
    kpi(c[1], "실사 완료", sum(v == "완료" for v in stat.values()), "명", accent="accent-green",
        bar=sum(v == "완료" for v in stat.values()) / len(finalists) * 100)
    kpi(c[2], "작성 중", sum(v == "작성 중" for v in stat.values()), "명", accent="accent-amber" if "작성 중" in stat.values() else "")
    kpi(c[3], "미착수", sum(v == "미착수" for v in stat.values()), "명")
    st.write("")
    return finalists, recs, stat


def page_compare():
    """3단계 후보별 환경·성과 비교"""
    got = _site_common("후보별 환경·성과 비교", "최종 후보들의 환경 지표와 성과 지표를 나란히 놓고 비교합니다.")
    if got:
        finalists, recs, _ = got
        env_compare(finalists, recs, mapping(), settings())


def page_site():
    """3단계 후보별 현장실사 기록"""
    s = settings()
    got = _site_common("후보별 현장실사 기록",
                       "최종 후보의 공적 사실 확인, 평판 인터뷰, 주변 환경을 기록합니다. 점수 없이 의견과 확인 결과만 남깁니다.")
    if not got:
        return
    finalists, recs, stat = got
    mp = mapping()

    section_pick = st.segmented_control("기록 구분", SECTIONS, default=SECTIONS[0],
                                        key="site_section", label_visibility="collapsed") or SECTIONS[0]

    icon = {"완료": "✅", "작성 중": "📝", "미착수": "⬜"}
    cid = st.radio("후보", finalists, horizontal=True, key="site_pick",
                   format_func=lambda x: f"{icon[stat[x]]} {x} {mp.get(x, {}).get('성명', '')}".strip())
    rec = recs[cid]
    m = mp.get(cid, {})
    ex = extracted(cid)

    st.markdown(f'<div style="display:flex;gap:.6rem;align-items:center;margin:.4rem 0 .8rem">'
                f'<div style="font-size:1.25rem;font-weight:800">{E(cid)} {E(m.get("성명", ""))}</div>'
                f'<div class="muted">{E(" · ".join(x for x in (m.get("소속1", ""), m.get("소속2", ""), m.get("소속3", "")) if x))}</div>'
                f'{pill(stat[cid], {"완료": "green", "작성 중": "amber", "미착수": "gray"}[stat[cid]])}</div>',
                unsafe_allow_html=True)

    if ex.get("summary"):
        with st.expander("지원자 공적요약 (참고)"):
            for i, t in enumerate(ex["summary"], 1):
                st.markdown(f"{'①②③④⑤⑥⑦⑧⑨'[i - 1] if i <= 9 else i} {E(t)}", unsafe_allow_html=True)
    overview_row(cid, rec)

    if section_pick == "실사 기록":
        record_form(cid, rec, ex, s)
    elif section_pick == "환경 분석":
        env_tab(cid, rec, s)
    else:
        attachments(cid)
    if rec.get("updated"):
        st.caption(f"마지막 저장: {rec['updated']}")


def overview_row(cid, rec):
    """실사 개요: 제목과 입력칸을 한 줄에. 입력하면 바로 저장한다."""
    def _save():
        vd = st.session_state.get(f"vd_{cid}")
        save_part(cid, {"visit_date": vd.isoformat() if vd else "",
                        "visitors": (st.session_state.get(f"vs_{cid}") or "").strip(),
                        "place": (st.session_state.get(f"pl_{cid}") or "").strip()})

    with st.container(border=True):
        t, a, b, c = st.columns([1.1, 1.3, 2.4, 2.4], vertical_alignment="center")
        # Streamlit 글 블록의 기본 아래 여백(-16px)을 상쇄해 입력칸과 세로 가운데를 맞춘다
        t.markdown('<div style="font-weight:800;font-size:.92rem;color:#1B2A4A;line-height:1.2;margin-bottom:16px">실사 개요</div>',
                   unsafe_allow_html=True)
        a.date_input("실사일", value=date.fromisoformat(rec["visit_date"]) if rec.get("visit_date") else None,
                     key=f"vd_{cid}", on_change=_save, label_visibility="collapsed", help="실사일")
        b.text_input("실사자", value=rec.get("visitors", ""), key=f"vs_{cid}", on_change=_save, label_visibility="collapsed",
                     placeholder="실사자 (예: 홍길동(인사팀), 김철수(교육본부))")
        c.text_input("방문 장소", value=rec.get("place", ""), key=f"pl_{cid}", on_change=_save, label_visibility="collapsed",
                     placeholder="방문 장소 (예: ○○교육국, 학습자 가정)")


def record_form(cid, rec, ex, s):
    interview_types = s.get("site_interview_types") or ["학부모", "학습자", "동료 교사", "지국장·관리자", "기타"]

    with st.container():
        with st.container(border=True):
            section("① 공적 사실 확인", "공적서의 주요 주장을 현장에서 확인한 결과. 행을 추가해 확인 항목을 늘릴 수 있습니다")
            facts = rec.get("facts") or [{"확인 항목": t, "확인 결과": "미확인", "확인 방법·메모": ""} for t in ex.get("summary", [])] \
                or [{"확인 항목": "", "확인 결과": "미확인", "확인 방법·메모": ""}]
            fed = st.data_editor(pd.DataFrame(facts, columns=["확인 항목", "확인 결과", "확인 방법·메모"]).fillna("").astype(str),
                                 num_rows="dynamic", hide_index=True, width="stretch", key=f"facts_{cid}",
                                 column_config={
                                     "확인 항목": st.column_config.TextColumn("확인 항목", width="large"),
                                     "확인 결과": st.column_config.SelectboxColumn("확인 결과", options=FACT_STATUS, required=True, width="small"),
                                     "확인 방법·메모": st.column_config.TextColumn("확인 방법·메모", width="large")})

        with st.container(border=True):
            qa_result = qa_section(cid, rec, s)
            compact_uploader("qaup_", "qago_")

        with st.container(border=True):
            section("③ 평판 인터뷰", "응답자 1명당 녹음 정리본 1개(txt · docx · pdf)를 올리고 '요약하기'를 누르면 아래에 요약이 나옵니다. "
                                   "직접 입력도 가능합니다 (응답자는 익명 표기 권장: '학부모 A')",
                    tip="요약은 이 PC의 Claude Code로 합니다. 보내기 전에 이 PC에서 후보 성명은 [후보], "
                        "'김민수 학생'·'홍길동:'(화자)·'학부모(홍길동)' 같은 실명은 ○○로 먼저 가립니다. "
                        "문장 속 이름만 있는 경우('민수가')는 남을 수 있으니 정리본 작성 시 이름 대신 ○○를 써 주세요. "
                        "담당자가 확인한 뒤 표에 반영합니다")
            reputation_questions(s)
            interview_auto(cid, rec, interview_types)
            st.markdown("**인터뷰 기록**", unsafe_allow_html=True)
            ivs = rec.get("interviews") or [{"구분": "", "응답자": "", "주요 내용": ""}]
            # 예전 기록에는 근거·출처 칸이 없어 빈 열이 숫자(float)로 잡히므로 모두 글자로 맞춘다
            # 평판 인터뷰는 긍정·중립·우려로 판정하지 않는다 (예전 기록의 '경향' 값은 보여 주지 않고, 저장하면 빠진다)
            iv_df = pd.DataFrame(ivs, columns=["구분", "응답자", "주요 내용", "근거", "출처"]).fillna("").astype(str)
            ied = st.data_editor(iv_df,
                                 num_rows="dynamic", hide_index=True, width="stretch", key=f"iv_{cid}_{rec.get('iv_ver', 0)}",
                                 column_config={
                                     "구분": st.column_config.SelectboxColumn("구분", options=interview_types, width="small"),
                                     "응답자": st.column_config.TextColumn("응답자", width="small"),
                                     "주요 내용": st.column_config.TextColumn("주요 내용", width="large"),
                                     "근거": st.column_config.TextColumn("핵심 발언 (원문 발췌)", width="medium"),
                                     "출처": st.column_config.TextColumn("출처 파일", width="small")})
            compact_uploader("ivup_", "ivgo_")  # 업로드 칸과 '요약하기' 버튼 높이를 환경 분석과 같게

        from . import site_report
        person = mapping().get(cid, {})
        docx_path = site_report.report_path(cid, person)
        a, b, c, _ = st.columns(4)  # 세 버튼 같은 너비 (첫 칸은 환경 분석 하단 버튼과 같은 1/4)
        saved = a.button("실사 기록 저장", key=f"site_save_{cid}", type="primary", icon=":material/save:", width="stretch",
                         help="저장하면 실사기록 보고서(워드)도 새로 만듭니다 (output/현장실사)")
        if docx_path.exists():
            b.download_button("실사기록 다운로드(Word)", docx_path.read_bytes(), file_name=docx_path.name,
                              mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                              icon=":material/description:", key=f"site_docx_{cid}", width="stretch")
            if c.button("폴더 열기", icon=":material/folder_open:", key=f"site_repdir_{cid}", width="stretch"):
                open_folder(site_report.REPORT_DIR)
            st.caption(f"실사기록 보고서: {docx_path.name} (만든 시각 "
                       f"{datetime.fromtimestamp(docx_path.stat().st_mtime).strftime('%Y-%m-%d %H:%M')}) — "
                       "실사 개요를 바꾼 뒤에는 '실사 기록 저장'을 다시 눌러야 보고서에 반영됩니다")

    if saved:
        save_part(cid, {
            "facts": [f for f in clean_records(fed) if str(f.get("확인 항목", "")).strip()],
            "interviews": [i for i in clean_records(ied) if str(i.get("주요 내용", "")).strip() or str(i.get("응답자", "")).strip()],
            "qa_result": qa_result})
        st.session_state.pop(f"qa_fill_{cid}", None)
        latest = site_record(cid)
        done = site_status(latest) == "완료"
        rep, err = site_report.make_report(cid, latest, person, qa_result_text(latest))
        st.session_state["toast"] = (f"{cid} 실사 기록 저장" + ("" if done else " (실사일·면담 결과를 넣으면 '완료'로 표시)")
                                     + (" · 보고서(워드) 생성 완료" if rep else f" · 보고서 생성 실패: {err}"))
        st.rerun()


# 평판 인터뷰 예시 질문 (응답자 유형별). 공적서 내용을 제3자 시각으로 확인하는 데 초점을 둔다.
REPUTATION_QUESTIONS = {
    "학부모": ["자녀가 배우면서 달라진 점은? (태도·성적·자신감)",
              "자녀의 특성·어려움을 어떻게 파악하고 대응했나요?",
              "선생님과의 소통은 어떤가요? (빈도·방법·아쉬운 점)",
              "주변에 선생님을 소개한 적이 있나요? 이유는?"],
    "동료": ["함께 일하며 본 선생님의 가장 큰 강점은?",
            "동료에게 노하우를 나누거나 도움을 준 사례는?",
            "어려운 상황(회원 감소·민원)에서 어떻게 대처했나요?",
            "공적서 활동 중 직접 보거나 함께한 것이 있나요?"],
    "상사": ["다른 선생님과 비교해 성과와 업무 태도는 어떤가요?",
            "회사 정책·교육·행사에 대한 참여와 협조는 어떤가요?",
            "민원이나 개선이 필요했던 점이 있었나요?",
            "다른 선생님에게 본보기가 될 만한 점은 무엇인가요?"],
}


def reputation_questions(s):
    """평판 인터뷰 예시 질문: 학부모 · 동료 · 상사 세 칸 (같은 높이)."""
    qs = s.get("site_reputation_questions") or REPUTATION_QUESTIONS
    cells = ""
    for who, items in qs.items():
        # 질문마다 한 줄: 넘치면 말줄임(…)하고 커서를 올리면 전체 문장
        # 번호는 글 안쪽에 둔다 (overflow:hidden이면 바깥 번호가 잘려 안 보임)
        lis = "".join(f'<li title="{E(q)}" style="margin:0 0 .2rem;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;'
                      f'list-style-position:inside">{E(q)}</li>' for q in items)
        cells += (f'<div style="border:1px solid #DCE3EF;border-radius:.5rem;background:#fff;padding:.55rem .7rem .35rem;min-width:0">'
                  f'<div style="font-weight:800;font-size:.86rem;color:#1B2A4A;margin-bottom:.3rem">{E(who)} 예시 질문</div>'
                  f'<ol style="margin:0;padding-left:.1rem;font-size:.8rem;line-height:1.55;color:#3D4757">{lis}</ol></div>')
    # 칸 최소 너비 315px: 화면이 좁으면 칸을 다음 줄로 내려서라도 질문을 한 줄로 유지한다
    # 아래 업로드 칸과 간격을 둬 답답해 보이지 않게 한다
    st.markdown(f'<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(315px,1fr));gap:.6rem;'
                f'margin-bottom:1.5rem">{cells}</div>',
                unsafe_allow_html=True)


def qa_result_text(rec):
    """저장된 면담 결과 글. 예전 형식(키워드별 칸 qa · 주변 환경 env)은 한 글로 합쳐 보여 준다."""
    if rec.get("qa_result"):
        return rec["qa_result"]
    old = [(k, v) for k, v in (rec.get("qa") or {}).items() if str(v).strip()]
    old += [(k, v) for k, v in (rec.get("env") or {}).items() if str(v).strip()]
    return "\n".join(f"[{k}]\n{v}" for k, v in old)


def qa_section(cid, rec, s):
    """② 현장 면담: 왼쪽 질문 목록(공적서에 없는 내용) + 오른쪽 면담 결과 정리, 아래 담당자 의견.
    정리본을 올리면 질문별로 나눠 결과 칸에 채운다. (결과 글, 담당자 의견)을 돌려준다."""
    topics = site_questions(s)
    section("② 현장 면담 및 실사 의견",
            tip="공적서에 쓴 내용은 ① 공적 사실 확인·③ 평판 인터뷰에서 확인하고, 여기서는 서류로 알 수 없는 부분만 묻습니다.\n"
                "면담 녹음 정리본·메모(txt · docx · pdf)를 올리고 '질문별 정리'를 누르면 질문별로 나눠 결과 칸에 채웁니다.\n"
                "보내기 전에 이 PC에서 후보 성명·실명 의심 표현을 먼저 가립니다.\n"
                "추천·보류 같은 결정은 하지 않습니다 (심사위원회가 결정)")
    vkey, fkey = f"qa_ver_{cid}", f"qa_fill_{cid}"
    ver = st.session_state.get(vkey, 0)
    rkey = f"qa_res_{cid}_{ver}"
    cur = st.session_state.get(rkey, st.session_state.get(fkey, qa_result_text(rec)))

    a, b = st.columns([4, 1], vertical_alignment="top")
    ups = a.file_uploader("면담 정리본", type=["txt", "docx", "pdf", "hwp", "hwpx"], accept_multiple_files=True,
                          key=f"qaup_{cid}_{ver}", label_visibility="collapsed")
    if b.button("질문별 정리", key=f"qago_{cid}", type="primary", icon=":material/category:", width="stretch",
                disabled=not ups):
        from . import interview
        try:
            with st.spinner(f"면담 내용 {len(ups)}건을 질문별로 정리하는 중… (30초~2분)"):
                texts, fd = [], files_dir(cid)
                fd.mkdir(parents=True, exist_ok=True)
                for u in ups:
                    data = u.getvalue()
                    texts.append(interview.extract_text(u.name, data))
                    (fd / f"면담_{Path(u.name).name}").write_bytes(data)  # 원본은 첨부 자료로 보관
                cname, corgs = candidate_name(cid)
                got, hidden = interview.organize("\n\n".join(texts), topics, cname, corgs)
            new = "\n".join(f"[{k}]\n{v}" for k, v in got.items() if v)
            st.session_state[fkey] = "\n\n".join(x for x in (cur.strip(), new) if x)
            st.session_state[vkey] = ver + 1
            st.session_state["toast"] = ("면담 결과 칸에 정리했습니다. 확인·수정 후 '실사 기록 저장'을 누르세요"
                                         + (f" (실명 의심 {len(hidden)}건은 보내기 전에 ○○로 가림)" if hidden else ""))
            st.rerun()
        except Exception as e:  # noqa: BLE001
            st.error(f"정리하지 못했습니다: {e}")
    if fkey in st.session_state:
        st.info("자동 정리한 내용을 결과 칸에 채웠습니다 (기존 내용 뒤에 덧붙임). 확인·수정한 뒤 '실사 기록 저장'을 눌러야 저장됩니다.")

    left, right = st.columns([2, 3], gap="medium")
    with left:
        items = "".join(f'<li style="margin-bottom:.45rem"><b>{E(k)}</b><br><span style="color:#5F6B7E;font-size:.84rem">{E(q)}</span></li>'
                        for k, q in topics)
        st.markdown('<div style="font-size:.875rem;margin-bottom:.35rem">면담 질문</div>'
                    '<div style="border:1px solid #DCE3EF;border-radius:.5rem;background:#fff;padding:.7rem .8rem .2rem 0;'
                    'height:446px;overflow:auto">'
                    f'<ol style="margin:0;padding-left:1.8rem;font-size:.88rem">{items}</ol></div>', unsafe_allow_html=True)
    with right:
        qa_result = st.text_area("면담 결과 정리", value=cur, height=476, key=rkey,
                                 placeholder="질문별 답변을 정리합니다. 예)\n[교육 철학·계기]\n· …\n[학부모 소통]\n· …")
    return qa_result.strip()


def candidate_name(cid):
    """실명 가림용 후보 성명·소속(본부·교육국). work/private/mapping.csv 기준, 이 PC 안에서만 쓴다."""
    m = mapping().get(cid, {})
    return m.get("성명", ""), [m.get("소속2", ""), m.get("소속3", "")]


# ----------------------------------------------------------------------
# 평판 인터뷰 자동 요약 (녹음 정리본 → 미리보기 → 표에 반영)
# ----------------------------------------------------------------------
def interview_auto(cid, rec, types):
    from collections import Counter

    from . import interview
    skey, vkey = f"ivsum_{cid}", f"ivsum_ver_{cid}"
    with st.container():
        a, b = st.columns([4, 1], vertical_alignment="top")
        ups = a.file_uploader("녹음 정리본", type=["txt", "docx", "pdf", "hwp", "hwpx"], accept_multiple_files=True,
                              key=f"ivup_{cid}_{st.session_state.get(vkey, 0)}", label_visibility="collapsed")
        go = b.button("요약하기", key=f"ivgo_{cid}", type="primary", icon=":material/summarize:", width="stretch",
                      disabled=not ups)
        if go and ups:
            results = []
            fd = files_dir(cid)
            cname, corgs = candidate_name(cid)
            with st.status(f"정리본 {len(ups)}건 요약 중… (1건에 10초~1분)", expanded=True) as box:
                for i, u in enumerate(ups, 1):
                    box.write(f"{i}/{len(ups)} · {u.name}")
                    try:
                        data = u.getvalue()
                        r = interview.summarize(interview.extract_text(u.name, data), types, cname, corgs)
                        hidden = sorted(set(r.pop("가림", [])))
                        box.write(f"　실명 가림 후 전송 — 후보 성명 [후보]"
                                  + (f", 실명 의심 {len(hidden)}종 ○○: {', '.join(hidden)}" if hidden else ""))
                        fd.mkdir(parents=True, exist_ok=True)
                        (fd / f"인터뷰_{Path(u.name).name}").write_bytes(data)  # 원본은 첨부 자료로 보관
                        r["파일"] = u.name
                    except Exception as e:  # noqa: BLE001
                        r = {"파일": u.name, "오류": str(e)}
                    results.append(r)
                n_ok = sum("오류" not in r for r in results)
                box.update(label=f"요약 완료 {n_ok}/{len(results)}건", state="complete" if n_ok else "error")
            st.session_state[skey] = results
            st.session_state[vkey] = st.session_state.get(vkey, 0) + 1

        res = st.session_state.get(skey)
        if not res:
            return
        for r in res:
            if "오류" in r:
                st.error(f"{r['파일']}: {r['오류']}")
        ok = [r for r in res if "오류" not in r]
        if not ok:
            return
        cur = [x for x in (site_record(cid).get("interviews") or []) if any(str(v or "").strip() for v in x.values())]
        cnt = Counter(x.get("구분") for x in cur)
        rows = []
        for r in ok:
            cnt[r["구분"]] += 1
            n = cnt[r["구분"]]
            rows.append({"반영": True, "구분": r["구분"], "응답자": f"{r['구분']} {chr(64 + n) if n <= 26 else n}",
                         "주요 내용": r["주요 내용"], "근거": " / ".join(r["근거"]), "출처": r["파일"]})
        st.markdown("**요약 결과** <span class='muted'>— 내용을 확인·수정하고 반영할 행만 체크한 뒤 '인터뷰 기록에 반영'을 누르세요</span>",
                    unsafe_allow_html=True)
        ed = st.data_editor(pd.DataFrame(rows), hide_index=True, width="stretch",
                            key=f"ivprev_{cid}_{st.session_state.get(vkey, 0)}", disabled=["출처"],
                            column_config={
                                "반영": st.column_config.CheckboxColumn("반영", width="small"),
                                "구분": st.column_config.SelectboxColumn("구분", options=types, width="small"),
                                "응답자": st.column_config.TextColumn("응답자", width="small"),
                                "주요 내용": st.column_config.TextColumn("주요 내용", width="large"),
                                "근거": st.column_config.TextColumn("핵심 발언 (원문 발췌)", width="medium"),
                                "출처": st.column_config.TextColumn("출처 파일", width="small")})
        strengths = [(r["파일"], x) for r in ok for x in r["강점"]]
        concerns = [(r["파일"], x) for r in ok for x in r["우려"]]
        if strengths or concerns:
            c1, c2 = st.columns(2)
            c1.markdown("**인터뷰에서 나온 강점**<br>" + "<br>".join(f"· {E(x)}" for _, x in strengths) if strengths
                        else "**인터뷰에서 나온 강점** <span class='muted'>없음</span>", unsafe_allow_html=True)
            c2.markdown("**인터뷰에서 나온 개선 의견**<br>" + "<br>".join(f"· {E(x)}" for _, x in concerns) if concerns
                        else "**인터뷰에서 나온 개선 의견** <span class='muted'>없음</span>", unsafe_allow_html=True)
        x1, x2, _ = st.columns([1.3, 0.7, 3])
        if x1.button("인터뷰 기록에 반영", key=f"ivapply_{cid}", type="primary", icon=":material/playlist_add:", width="stretch"):
            picked = [r for r in ed.to_dict("records") if r.get("반영")]
            if not picked:
                st.warning("반영할 행을 체크하세요.")
            else:
                latest = site_record(cid)
                base = [x for x in (latest.get("interviews") or []) if any(str(v or "").strip() for v in x.values())]
                part = {"interviews": base + [{k: r.get(k, "") for k in ("구분", "응답자", "주요 내용", "근거", "출처")}
                                              for r in picked],
                        "iv_ver": latest.get("iv_ver", 0) + 1}
                save_part(cid, part)
                st.session_state.pop(skey, None)
                st.session_state[vkey] = st.session_state.get(vkey, 0) + 1
                st.session_state["toast"] = f"평판 인터뷰 {len(picked)}건을 반영했습니다"
                st.rerun()
        if x2.button("취소", key=f"ivcancel_{cid}", width="stretch"):
            st.session_state.pop(skey, None)
            st.session_state[vkey] = st.session_state.get(vkey, 0) + 1
            st.rerun()


# ----------------------------------------------------------------------
# 환경 분석 탭
# ----------------------------------------------------------------------
def env_tab(cid, rec, s):
    keys = geo.load_keys()
    ea = rec.get("env_auto") or {}
    rc = int(s.get("site_radius") or 1000)
    comps = s.get("site_competitors") or geo.DEFAULT_COMPETITORS

    with st.container(border=True):
        section("① 환경 지표",
                tip=f"학원·공부방 주소를 넣고 불러오면 주소에서 반경 {rc / 1000:g}km 안(동·읍면 구분 없음)의 학교, "
                f"학원·교습소와 보습 교습비, 경쟁 학습지·공부방을 자동으로 셉니다.\n"
                f"학원 밀집도·교습비 백분위는 같은 시군구 초등학교 주변 {rc / 1000:g}km와 비교한 값입니다.\n"
                f"학원 주소는 처음 한 번 좌표로 바꾸므로 첫 조회는 몇 분 걸릴 수 있습니다")
        a, b = st.columns([4, 1], vertical_alignment="bottom")
        addr = a.text_input("학원·공부방 주소", value=ea.get("input_address", ""), key=f"addr_{cid}",
                            placeholder="도로명 주소 (예: 경기도 안성시 공도읍 송원길 23)")
        missing = [n for n, k in (("카카오", "kakao"), ("나이스", "neis")) if not keys.get(k)]
        go = b.button("불러오기" if not ea else "다시 불러오기", key=f"envgo_{cid}", type="primary", width="stretch",
                      icon=":material/travel_explore:", disabled=bool(missing))
        if DEMO:
            st.info("데모 버전에서는 외부 API로 다시 불러오지 않습니다. 아래는 미리 만들어 둔 가상 지표입니다.")
        elif missing:
            st.warning(f"{', '.join(missing)} API 키가 없습니다. 환경설정 > 외부 API 키에서 등록하세요.")
        if go:
            if not addr.strip():
                st.error("주소를 입력하세요.")
            else:
                r = None
                with st.status("환경 지표를 계산하는 중…", expanded=True) as box:
                    try:
                        r = geo.analyze(addr.strip(), keys["kakao"], keys["neis"], radius=rc,
                                        competitors=comps, log=box.write, schoolinfo_key=keys.get("schoolinfo"))
                        box.update(label="완료", state="complete")
                    except urllib.error.HTTPError as e:
                        box.update(label="실패", state="error")
                        st.error(f"외부 API 오류 {e.code} — 환경설정 > 외부 API 키에서 연결 테스트를 해 보세요.")
                    except Exception as e:  # noqa: BLE001
                        box.update(label="실패", state="error")
                        st.error(geo._net_error(e) if isinstance(e, urllib.error.URLError) else str(e))
                if r:
                    save_part(cid, {"env_auto": r})
                    st.session_state["toast"] = f"{cid} 환경 지표를 불러왔습니다"
                    st.rerun()
        if ea:
            env_auto_view(ea, env_metrics(rec, s))

    compass_section(cid, rec, s)
    perf_form(cid, rec, s)


def school_students(ea):
    """반경 내 학교급별 학생 수 합계. 학생 수 정보가 하나도 없으면 None (예: 카카오로 받은 예전 기록)."""
    out, grand = {}, None
    for t in geo.SCHOOL_TYPES:
        lst = (ea.get("schools") or {}).get(t, [])
        vals = [x["students"] for x in lst if x.get("students") is not None]
        has_info = any("students" in x for x in lst) or (lst == [] and "학교알리미" in (ea.get("school_source") or ""))
        out[t] = sum(vals) if has_info else None
        out[f"{t}_missing"] = len(lst) - len(vals) if has_info else 0
        if out[t] is not None:
            grand = (grand or 0) + out[t]
    out["합계"] = grand
    return out


def env_auto_view(ea, mt):
    loc, aca = ea.get("loc", {}), ea.get("academies") or {}
    sch = ea.get("schools", {})
    st.markdown(f'<div style="margin:.3rem 0 .6rem">{pill(ea.get("region_type", ""), "blue")} '
                f'<b>{E(loc.get("address", ""))}</b> '
                f'<span class="muted">· {E(" ".join(x for x in (loc.get("sido"), loc.get("sigungu"), loc.get("dong")) if x))}'
                f' · 반경 {ea.get("radius", 0) / 1000:g}km · {E(ea.get("office", ""))} · 조회 {E(ea.get("fetched", ""))}</span></div>',
                unsafe_allow_html=True)
    # 작은 타일 한 묶음: 학교급별 학생 수 4 + 학원·교습비·경쟁 4 (화면이 좁으면 자동 줄바꿈)
    GREEN, AMBER = "#1E7B34", "#F2A93B"
    stu = school_students(ea)
    tiles = []
    short = {"초등학교": "초등", "중학교": "중학", "고등학교": "고등"}
    for t in geo.SCHOOL_TYPES:
        n, total, missing = len(sch.get(t, [])), stu[t], stu[f"{t}_missing"]
        if total is None:
            tiles.append((f"반경 내 {short[t]}학교", n, "곳", "학생 수 없음 · 다시 불러오기", None))
        else:
            tiles.append((f"{short[t]}생 (반경 내)", f"{total:,}", "명",
                          f"학교 {n}곳" + (f" · 미공시 {missing}곳" if missing else ""), None))
    n_sch = sum(len(sch.get(t, [])) for t in geo.SCHOOL_TYPES)
    tiles.append(("초·중·고 학생 합계", f"{stu['합계']:,}" if stu["합계"] is not None else n_sch,
                  "명" if stu["합계"] is not None else "곳", f"학교 {n_sch}곳", GREEN))
    radial = aca.get("basis") == "radius"  # 예전 기록(같은 읍면동 기준)은 '다시 불러오기'로 반경 기준으로 바뀐다
    if aca:
        pct = aca.get("density_pct")
        tiles.append(("학원·교습소 (반경 내)" if radial else f"학원·교습소 ({loc.get('dong', '')}) · 예전 기준",
                      aca.get("total", 0), "곳", f"보습 {aca.get('tutoring', 0)} · 교습소 {aca.get('gyoseupso', 0)}", None))
        if radial:
            sub = (f"시군구 초등학교 주변 {aca.get('n_refs', 0)}곳 중 상위 {max(100 - (pct or 0), 1)}%" if pct is not None
                   else "비교 기준 없음 (학교알리미 키 필요)")
        else:
            sub = "다시 불러오면 반경 기준으로 바뀝니다"
        tiles.append(("학원 밀집도 백분위", pct if pct is not None else "-", "", sub, AMBER if (pct or 0) >= 90 else None))
    else:
        tiles += [("학원·교습소", "-", "", "교육청 확인 불가", None), ("학원 밀집도 백분위", "-", "", "", None)]
    if aca.get("fee_median") is not None:
        fp, om = aca.get("fee_pct"), aca.get("fee_area_median") or aca.get("fee_office_median")
        tiles.append(("보습 월 교습비 (반경 내 중간값)" if radial else "보습 월 교습비 (중간값)", f"{aca['fee_median'] / 10000:.1f}",
                      "만원", (f"백분위 {fp}" if fp is not None else "백분위 -")
                      + (f" · {'시군구' if radial else '교육청'} {om / 10000:.1f}만원" if om else ""),
                      AMBER if (fp or 0) >= 90 else None))
    else:
        tiles.append(("보습 월 교습비", "-", "", "다시 불러오기 필요" if aca and "fee_pct" not in aca else "등록 학원 부족", None))
    comp = ea.get("competitors", {})
    tiles.append(("경쟁 학습지·공부방", sum(v["count"] for v in comp.values()), "곳",
                  " · ".join(f"{k} {v['count']}{'+' if v.get('capped') else ''}" for k, v in comp.items()), None))
    mini_tiles(tiles, cols=4)
    if mt.get("suggest"):
        st.markdown(f'자동 제안 유형 {pill(mt["suggest"], "purple")}'
                    + (f' {pill("학원 밀집 상위 10% (학군지 가능성)", "amber")}' if mt.get("hakgun") else "")
                    + (f' {pill("교습비 상위 10% (교육 지출 높음)", "amber")}' if (aca.get("fee_pct") or 0) >= 90 else "")
                    + '<span class="muted" style="margin-left:.4rem">기준은 환경설정 > 심사 운영에서 바꿀 수 있습니다. '
                      '최종 유형은 아래 ④에서 담당자가 정합니다.</span>', unsafe_allow_html=True)
    with st.expander("학교·경쟁 업체 목록 보기"):
        a, b = st.columns(2)
        rows = [{"구분": t, "학교": x["name"], "거리(m)": x["dist"], "학생 수": x.get("students")}
                for t in geo.SCHOOL_TYPES for x in sch.get(t, [])]
        a.dataframe(pd.DataFrame(rows) if rows else pd.DataFrame(columns=["구분", "학교", "거리(m)", "학생 수"]),
                    hide_index=True, width="stretch", height=300)
        rows = [{"키워드": k, "업체": p} for k, v in comp.items() for p in v.get("places", [])]
        b.dataframe(pd.DataFrame(rows) if rows else pd.DataFrame(columns=["키워드", "업체"]),
                    hide_index=True, width="stretch", height=300)
        st.caption(f"학교: {ea.get('school_source') or '카카오 지도 (종류별 최대 45곳)'} · 학원·교습소: 나이스 등록 기준(개원 상태), "
                   + (f"등록 주소를 좌표로 바꿔 반경 안만 셈 (주변 시군구 {aca.get('pool', 0):,}곳 중 위치 확인 "
                      f"{aca.get('pool_located', 0):,}곳) · " if aca.get("basis") == "radius" else "같은 읍면동 기준(예전 조회) · ")
                   + "경쟁 업체: 카카오 지도 등록 기준. 공부방은 지도에 등록된 곳만 잡히므로 현장 확인으로 보완하세요.")


# ----------------------------------------------------------------------
# 후보 환경·성과 비교표 (모든 최종 후보를 열로)
# ----------------------------------------------------------------------
def _cmp_rows():
    """(구분, 항목, 함수(rec, mt) → (표시, 순위값 또는 None))  순위값이 큰 후보를 강조."""
    def jd(r):
        return r.get("env_judge") or {}

    def ea(r):
        return r.get("env_auto") or {}

    def cp(r):
        return r.get("compass") or {}

    def pct(v):
        return f"{v:.0f}%" if v is not None else "-"

    def hh(r):
        v = (cp(r).get("households") or {}).get("키즈맘_초등생")
        return (f"{v[3]:g}% (전국 {v[0]:g}%)", None) if v else ("-", None)

    def trend(r):
        t = cp(r).get("trend_kids_elem")
        return (f"{t[0]:g}→{t[-1]:g}% ({t[-1] - t[0]:+.1f}%p)", None) if t and len(t) > 1 else ("-", None)

    def spend(r):
        e = cp(r).get("edu_spend")
        return (f"{e['local']:g}만원 (전국 {e['national']:g})", None) if e else ("-", None)

    def card(r):
        v = (cp(r).get("card") or {}).get("학문/교육")
        n = (cp(r).get("region_names") or ["", "시군구"])[1]
        return (f"{v[3]:g}% ({n} {v[2]:g}%)", None) if v else ("-", None)

    def elem(r):
        st_ = school_students(ea(r)) if ea(r) else {}
        v = st_.get("초등학교")
        return (f"{v:,}명", None) if v is not None else ("-", None)

    def fee(r):
        a = ea(r).get("academies") or {}
        return (f"{a['fee_median'] / 10000:.1f}만원 (백분위 {a.get('fee_pct')})", None) if a.get("fee_median") else ("-", None)

    def dens(r):
        a = ea(r).get("academies") or {}
        return (f"{a['density_pct']}", None) if a.get("density_pct") is not None else ("-", None)

    def members(r, mt):
        pf, c = r.get("perf") or {}, cp(r)
        m, e = _num(pf.get("members")), c.get("expected_members")
        if m is None:
            return "-", None
        return (f"{m:,.0f} / 기대 {e}명 · <b>{pct(mt.get('vs_expected_members'))}</b>" if e else f"{m:,.0f}명",
                mt.get("vs_expected_members"))

    def spm(r, mt):
        c = cp(r)
        if "sub_per_member" not in mt:
            return "-", None
        e = c.get("expected_spm")
        return (f"{mt['sub_per_member']:.2f} / 기대 {e} · <b>{pct(mt.get('vs_expected_spm'))}</b>" if e
                else f"{mt['sub_per_member']:.2f}", mt.get("vs_expected_spm"))

    return [
        ("환경 판단", "지역 유형", lambda r, mt: (area_label(jd(r), mt) or "-", None)),
        ("환경 판단", "환경 난이도", lambda r, mt: (jd(r).get("difficulty") or (f"(제안) {mt['difficulty_suggest']}" if mt.get("difficulty_suggest") else "-"), None)),
        ("환경 판단", "불리 · 유리 요인", lambda r, mt: (f"불리 {mt['n_bad']} · 유리 {mt['n_good']}" if "n_bad" in mt else "-", None)),
        ("공공 데이터", "반경 내 초등학생", lambda r, mt: elem(r)),
        ("공공 데이터", "학원 밀집도 (백분위)", lambda r, mt: dens(r)),
        ("공공 데이터", "보습 교습비", lambda r, mt: fee(r)),
        ("지역분석 보고서", "구역 내 대상인구", lambda r, mt: (f"{cp(r)['target_pop']:,}명" if cp(r).get("target_pop") is not None else "-", None)),
        ("지역분석 보고서", "초등 자녀 가구 비율", lambda r, mt: hh(r)),
        ("지역분석 보고서", "초등 자녀 가구 추세", lambda r, mt: trend(r)),
        ("지역분석 보고서", "월평균 교육비", lambda r, mt: spend(r)),
        ("지역분석 보고서", "학문/교육 소비 비중", lambda r, mt: card(r)),
        ("성과", "회원 수 (기대 대비)", members),
        ("성과", "회원당 과목 (기대 대비)", spm),
        ("성과", "대상인구 점유율", lambda r, mt: (f"{mt['share_target']:.1f}%" if "share_target" in mt else "-", mt.get("share_target"))),
        ("성과", "지점 평균 대비 회원", lambda r, mt: (pct(mt.get("vs_office_members")), mt.get("vs_office_members"))),
        ("성과", "지점 평균 대비 과목", lambda r, mt: (pct(mt.get("vs_office_subjects")), mt.get("vs_office_subjects"))),
        ("성과", "근속년수 (본부 평균 대비)", lambda r, mt: (f"{mt['tenure']:g}년 ({mt['tenure_diff']:+.1f}년)", None)
         if "tenure_diff" in mt else ("-", None)),
    ]


def env_compare(finalists, recs, mp, s):
    section("환경·성과 비교표", "'후보별 현장실사 기록 > 환경 분석'에서 입력·분석한 내용을 한 표로 모았습니다. "
                               "성과 항목은 가장 높은 후보를 초록색으로 표시합니다 (환경 차이를 감안한 기대 대비 값을 우선 보세요)")
    mts = {cid: env_metrics(recs[cid], s) for cid in finalists}
    head = "".join(f'<th style="padding:.5rem .6rem;text-align:center;min-width:150px;background:#F3F6FD;border-bottom:2px solid #DCE3EF">'
                   f'<div style="font-weight:800">{E(mp.get(cid, {}).get("성명", "") or cid)}</div>'
                   f'<div class="muted" style="font-size:.74rem;font-weight:500">{E(cid)}</div></th>' for cid in finalists)
    body, prev = "", None
    for grp, label, fn in _cmp_rows():
        vals = [fn(recs[cid], mts[cid]) for cid in finalists]
        ranks = [v[1] for v in vals if v[1] is not None]
        best = max(ranks) if len(ranks) >= 2 else None
        if grp != prev:
            body += (f'<tr><td colspan="{len(finalists) + 1}" style="padding:.45rem .6rem .25rem;font-size:.78rem;font-weight:800;'
                     f'color:#2F5BEA;border-top:1px solid #DCE3EF">{E(grp)}</td></tr>')
            prev = grp
        cells = ""
        for text, rv in vals:
            hi = best is not None and rv == best
            style = "background:#E8F5EC;color:#1E7B34;font-weight:700;" if hi else ""
            if label == "환경 난이도":
                style += "color:#B3261E;font-weight:700;" if "상" in text else ("color:#1E7B34;font-weight:700;" if "하" in text else "")
            cells += f'<td style="padding:.38rem .6rem;text-align:center;font-size:.86rem;{style}">{text if "<b>" in text else E(text)}</td>'
        body += (f'<tr style="border-top:1px solid #F0F2F6"><td style="padding:.38rem .6rem;font-size:.85rem;color:#4A5568;'
                 f'white-space:nowrap">{E(label)}</td>{cells}</tr>')
    st.markdown(f'<div style="overflow-x:auto"><table style="width:100%;border-collapse:collapse">'
                f'<tr><th style="text-align:left;padding:.5rem .6rem;background:#F3F6FD;border-bottom:2px solid #DCE3EF">항목</th>{head}</tr>'
                f'{body}</table></div>', unsafe_allow_html=True)
    missing = [mp.get(c, {}).get("성명", "") or c for c in finalists if not recs[c].get("compass")]
    if missing:
        st.caption(f"지역분석 보고서 미분석: {', '.join(missing)} — '후보별 현장실사 기록 > 환경 분석'에서 PDF를 올리고 '분석하기'를 누르세요.")


# ----------------------------------------------------------------------
# ② 사내 상권분석 보고서 (compass PDF)
# ----------------------------------------------------------------------
TONE_STYLE = {"유리": ("#E8F5EC", "#1E7B34"), "불리": ("#FDECEA", "#B3261E"), "보통": ("#EEF0F3", "#5B6474")}


def _badge(tone):
    bg, fg = TONE_STYLE.get(tone, TONE_STYLE["보통"])
    return (f'<span style="background:{bg};color:{fg};font-weight:700;font-size:.75rem;border-radius:6px;'
            f'padding:.1rem .45rem;white-space:nowrap">{E(tone)}</span>')


def _achv_bar(label, actual, expected, unit, fmt="{:,.0f}"):
    """기대값 대비 실제값 막대 (100% 선 표시)."""
    pct = actual / expected * 100 if expected else 0
    w = min(pct, 200) / 2  # 200% = 막대 끝
    color = "#1E7B34" if pct >= 100 else ("#B26A00" if pct >= 80 else "#B3261E")
    return (f'<div style="margin:.35rem 0 .7rem">'
            f'<div style="display:flex;justify-content:space-between;font-size:.86rem;margin-bottom:.2rem">'
            f'<span><b>{E(label)}</b> 실제 <b>{fmt.format(actual)}{unit}</b> / 기대 {fmt.format(expected)}{unit}</span>'
            f'<b style="color:{color};font-size:1.05rem">{pct:.0f}%</b></div>'
            f'<div style="position:relative;height:12px;background:#EEF1F6;border-radius:6px">'
            f'<div style="width:{w:.1f}%;height:100%;background:{color};border-radius:6px"></div>'
            f'<div style="position:absolute;left:50%;top:-3px;bottom:-3px;width:2px;background:#1B2333" title="기대값(100%)"></div>'
            f'</div><div class="muted" style="font-size:.72rem;display:flex;justify-content:space-between">'
            f'<span>0</span><span>기대값 100%</span><span>200%</span></div></div>')


def compass_section(cid, rec, s):
    cp = rec.get("compass") or {}
    with st.container(border=True):
        section("② 지역분석 보고서",
                tip="Compass기반\n선생님 담당 구역으로 보고서를 조회해 PDF로 저장한 뒤 올리고 '분석하기'를 누르세요\n"
                    "(지역분석 결과 화면에서 인쇄 > PDF로 저장)")
        a, b = st.columns([4, 1], vertical_alignment="top")
        up = a.file_uploader("지역분석 보고서 PDF", type=["pdf"], key=f"cp_up_{cid}", label_visibility="collapsed")
        go = b.button("분석하기", key=f"cp_go_{cid}", type="primary", icon=":material/analytics:", width="stretch",
                      disabled=up is None)
        if go and up is not None:
            from . import compass
            try:
                data = up.getvalue()
                c = compass.parse(compass.pdf_text(data))
            except Exception as e:  # noqa: BLE001
                st.error(f"PDF를 읽지 못했습니다: {e}")
                c = None
            if c is not None and not c.get("ok"):
                st.error("지역분석 보고서 형식이 아닌 것 같습니다. '지역분석 결과' 화면을 PDF로 저장한 파일인지 확인하세요.")
            elif c is not None:
                fd = files_dir(cid)
                fd.mkdir(parents=True, exist_ok=True)
                fname = f"지역분석_{c.get('report_id') or ''}_{Path(up.name).name}".replace("__", "_")
                (fd / fname).write_bytes(data)
                c.update({"file": fname, "analyzed": now_str()})
                save_part(cid, {"compass": c})
                st.session_state["toast"] = f"{cid} 지역분석 보고서를 분석했습니다"
                st.rerun()
        if cp:
            compass_view(cp, env_metrics(rec, s))
        else:
            st.markdown('<div class="muted">아직 분석한 보고서가 없습니다.</div>', unsafe_allow_html=True)
        compact_uploader("cp_up_", "cp_go_")  # 업로드 칸과 '분석하기' 버튼 높이 맞춤


def compass_view(c, mt):
    names = c.get("region_names") or ["시도", "시군구"]
    st.markdown(f'<div style="margin:.2rem 0 .6rem">{pill("보고서 " + str(c.get("report_id") or "-"), "blue")} '
                f'{pill("조회 " + str(c.get("month") or "-"), "gray")} {pill(c.get("hq") or "본부 미확인", "gray")}'
                f'<span class="muted" style="margin-left:.4rem">{E(c.get("file", ""))} · 분석 {E(c.get("analyzed", ""))}'
                + (f' · 읽지 못한 항목: {E(", ".join(c["missing"]))}' if c.get("missing") else "")
                + '</span></div>', unsafe_allow_html=True)

    # 1) 사내 기대 기준 + 기대 대비 성과
    left, right = st.columns([1, 1], gap="medium")
    with left:
        st.markdown("**사내 기대 기준** <span class='muted'>(손익 시뮬레이션 기본값 · 인근 회원 데이터 기반)</span>",
                    unsafe_allow_html=True)
        mini_tiles([("구역 내 대상인구", f"{c['target_pop']:,}" if c.get("target_pop") is not None else "-", "명", "", None),
                    ("기대 등록 회원", c.get("expected_members") if c.get("expected_members") is not None else "-", "명", "", "#2F5BEA"),
                    ("기대 회원당 과목", c.get("expected_spm") if c.get("expected_spm") is not None else "-", "과목", "", "#2F5BEA")],
                   cols=3)
    with right:
        st.markdown("**기대 대비 성과**", unsafe_allow_html=True)
        if "vs_expected_members" in mt:
            html = _achv_bar("회원 수", mt["vs_expected_members"] * c["expected_members"] / 100, c["expected_members"], "명")
            if "vs_expected_spm" in mt:
                html += _achv_bar("회원당 과목", mt["sub_per_member"], c["expected_spm"], "과목", "{:.2f}")
            if "share_target" in mt:
                html += f'<div class="muted" style="font-size:.82rem">대상인구 점유율 <b>{mt["share_target"]:.1f}%</b></div>'
            st.markdown(html, unsafe_allow_html=True)
        else:
            st.markdown('<div style="background:#EAF3FE;color:#1E4E8C;border-radius:.5rem;padding:.6rem .8rem;'
                        'font-size:.82rem;line-height:1.5">아래 ③ 성과 지표에 현재 회원 수·과목 수를 입력하고 저장하면 '
                        '기대 대비 달성률이 표시됩니다.</div>', unsafe_allow_html=True)

    # 2) 환경 요약 (유리/불리)
    st.markdown("**환경 요약** <span class='muted'>(보고서 수치로 자동 판정 · 최종 판단은 ④에서 담당자가)</span>",
                unsafe_allow_html=True)
    factors = mt.get("factors") or []
    if factors:
        rows = "".join(f'<tr><td style="padding:.32rem .5rem;white-space:nowrap;color:#5F6B7E;font-size:.84rem">{E(f["area"])}</td>'
                       f'<td style="padding:.32rem .5rem">{_badge(f["tone"])}</td>'
                       f'<td style="padding:.32rem .5rem;font-size:.88rem">{E(f["text"])}</td></tr>' for f in factors)
        summ = (f'<div style="margin:.2rem 0 .4rem;font-size:.88rem">불리 요인 <b style="color:#B3261E">{mt.get("n_bad", 0)}</b> · '
                f'유리 요인 <b style="color:#1E7B34">{mt.get("n_good", 0)}</b> → 환경 난이도 제안 <b>{E(mt.get("difficulty_suggest", "-"))}</b></div>')
        st.markdown(summ + f'<table style="width:100%;border-collapse:collapse;border-top:1px solid #E3E7EE">{rows}</table>',
                    unsafe_allow_html=True)

    # 3) 지역 비교표
    st.write("")
    st.markdown("**지역 비교** <span class='muted'>(전국 · 시도 · 시군구 · 분석구역)</span>", unsafe_allow_html=True)
    comp_rows = []
    for label, src, key in (("초등 자녀 가구 (키즈맘_초등생)", "households", "키즈맘_초등생"),
                            ("미취학 자녀 가구", "households", "키즈맘_미취학"),
                            ("중등 자녀 가구", "households", "키즈맘_중등생"),
                            ("아파트 비율", "housing_pct", "아파트"),
                            ("카드 소비 중 학문/교육", "card", "학문/교육")):
        v = (c.get(src) or {}).get(key)
        if v:
            comp_rows.append((label, [f"{x:g}%" for x in v], v[3] - v[0], "%p"))
    es = c.get("edu_spend")
    if es:
        comp_rows.append(("월평균 교육비", [f"{es['national']:g}만원", "-", "-", f"{es['local']:g}만원"],
                          es["local"] - es["national"], "만원"))
    if comp_rows:
        head = "".join(f'<th style="padding:.4rem .5rem;text-align:right;font-size:.8rem;color:#5F6B7E">{E(h)}</th>'
                       for h in ("전국", names[0], names[1], "분석구역", "전국 대비"))
        body = ""
        for label, vals, diff, unit in comp_rows:
            color = "#1E7B34" if diff > 0 else ("#B3261E" if diff < 0 else "#5F6B7E")
            arrow = "▲" if diff > 0 else ("▼" if diff < 0 else "－")
            cells = "".join(f'<td style="padding:.4rem .5rem;text-align:right">{E(x)}</td>' for x in vals[:3])
            body += (f'<tr style="border-top:1px solid #EEF1F6"><td style="padding:.4rem .5rem;font-size:.88rem">{E(label)}</td>{cells}'
                     f'<td style="padding:.4rem .5rem;text-align:right;font-weight:800;background:#F3F6FD">{E(vals[3])}</td>'
                     f'<td style="padding:.4rem .5rem;text-align:right;color:{color};font-weight:700">{arrow} {abs(diff):.1f}{unit}</td></tr>')
        st.markdown(f'<table style="width:100%;border-collapse:collapse;font-size:.88rem">'
                    f'<tr><th style="text-align:left;padding:.4rem .5rem;font-size:.8rem;color:#5F6B7E">항목</th>{head}</tr>{body}</table>',
                    unsafe_allow_html=True)

    # 4) 추세
    q = c.get("quarters") or []
    if q and (c.get("trend_resident") or c.get("trend_kids_elem")):
        st.write("")
        import altair as alt
        a, b = st.columns(2, gap="medium")

        def chart(df, title, fmt):
            long = df.reset_index(names="분기").melt("분기", var_name="구분", value_name="값")
            base = alt.Chart(long).encode(
                x=alt.X("분기:N", sort=q, title=None, axis=alt.Axis(labelAngle=0)),
                y=alt.Y("값:Q", scale=alt.Scale(zero=False, nice=True), title=None, axis=alt.Axis(format=fmt)),
                color=alt.Color("구분:N", legend=alt.Legend(orient="bottom", title=None),
                                scale=alt.Scale(domain=list(df.columns),
                                                range=["#2F5BEA", "#F2A93B", "#9AA3B2"][:len(df.columns)])),
                tooltip=["분기", "구분", alt.Tooltip("값:Q", format=fmt)])
            return (base.mark_line(strokeWidth=2.5) + base.mark_point(filled=True, size=45)).properties(height=210, title=title)

        if c.get("trend_resident"):
            a.altair_chart(chart(pd.DataFrame({"상주인구": c["trend_resident"]}, index=q), "상주인구 추이 (명)", ",.0f"),
                           use_container_width=True)
        kid = {lbl: c[k] for lbl, k in (("초등", "trend_kids_elem"), ("미취학", "trend_kids_pre"), ("중등", "trend_kids_mid"))
               if c.get(k) and len(c[k]) == len(q)}
        if kid:
            b.altair_chart(chart(pd.DataFrame(kid, index=q), "자녀 가구 비율 추이 (%)", ".1f"), use_container_width=True)
    # 학교·학생·학원 수는 ① 환경 지표(학교알리미·나이스 공식 데이터)를 기준으로 보므로,
    # 보고서의 같은 항목(기준·범위가 달라 수치가 다름)은 보여 주지 않는다.


def _level(v):
    return "매우 우수" if v >= 130 else ("우수" if v >= 110 else ("기대 수준" if v >= 90 else "기대 미만"))


def auto_opinion(rec, mt, area="", diff=""):
    """환경 대비 성과 의견 초안 (규칙 기반 · 같은 숫자면 같은 문장). 담당자가 검토·수정한다."""
    cp, ea, pf = rec.get("compass") or {}, rec.get("env_auto") or {}, rec.get("perf") or {}
    diff = diff or mt.get("difficulty_suggest") or ""
    out = []

    # [환경]
    env = []
    hh = (cp.get("households") or {}).get("키즈맘_초등생")
    if hh:
        env.append(f"초등 자녀 가구 비율 {hh[3]:g}%(전국 {hh[0]:g}%)")
    tr = cp.get("trend_kids_elem")
    if tr and len(tr) > 1:
        env.append(f"최근 {len(tr)}분기 {tr[-1] - tr[0]:+.1f}%p {'감소' if tr[-1] < tr[0] else '증가'}")
    pct = (ea.get("academies") or {}).get("density_pct")
    if pct is not None:
        env.append(f"반경 내 학원 밀집도 백분위 {pct}" if (ea.get("academies") or {}).get("basis") == "radius"
                   else f"학원 밀집도 교육청 내 백분위 {pct}")
    es = cp.get("edu_spend")
    if es:
        env.append(f"월평균 교육비 {es['local']:g}만원(전국 {es['national']:g}만원)")
    stu = school_students(ea).get("초등학교") if ea else None
    if stu is not None:
        env.append(f"반경 내 초등학생 {stu:,}명")
    factors = mt.get("factors") or (env_factors({}, ea) if ea else [])
    bad = [f["area"] for f in factors if f["tone"] == "불리"]
    good = [f["area"] for f in factors if f["tone"] == "유리"]
    s = "[환경] " + (f"{area.split(' (')[0]} 지역. " if area else "")
    s += (", ".join(env) + ". ") if env else ""
    if factors:
        s += f"불리 요인 {len(bad)}개({', '.join(bad) or '없음'}), 유리 요인 {len(good)}개({', '.join(good) or '없음'})"
        s += f"로 환경 난이도 '{diff.split(' (')[0]}'." if diff else "."
    elif diff:
        s += f"환경 난이도 '{diff.split(' (')[0]}'."
    out.append(s.strip() if s.strip() != "[환경]" else "[환경] 환경 지표·지역분석 보고서가 없어 판단 보류.")

    # [성과]
    m = _num(pf.get("members"))
    p = []
    if "vs_expected_members" in mt:
        p.append(f"회원 {m:,.0f}명으로 지역 기대치({cp.get('expected_members')}명)의 {mt['vs_expected_members']:.0f}%")
    elif m is not None:
        p.append(f"회원 {m:,.0f}명")
    if "vs_expected_spm" in mt:
        p.append(f"회원당 과목 {mt['sub_per_member']:.2f}로 기대치({cp.get('expected_spm')})의 {mt['vs_expected_spm']:.0f}%")
    elif "sub_per_member" in mt:
        p.append(f"회원당 과목 {mt['sub_per_member']:.2f}")
    if "vs_office_members" in mt:
        p.append(f"지점 평균 대비 회원 {mt['vs_office_members']:.0f}%")
    if "vs_office_subjects" in mt:
        p.append(f"과목 {mt['vs_office_subjects']:.0f}%")
    if "tenure_diff" in mt:
        p.append(f"근속 {mt['tenure']:g}년(본부 평균 대비 {mt['tenure_diff']:+.1f}년)")
    out.append("[성과] " + (", ".join(p) + "." if p else "성과 지표가 입력되지 않아 판단 보류."))

    # [종합]
    lead = mt.get("vs_expected_members", mt.get("vs_office_members"))
    basis = "지역 기대치" if "vs_expected_members" in mt else "지점 평균"
    hard, easy = diff.startswith("상"), diff.startswith("하")
    if lead is None:
        c = "성과 지표를 입력하면 환경 대비 성과를 판단할 수 있음."
    elif hard and lead >= 110:
        c = f"어려운 환경에서 {basis}를 크게 웃도는 성과({_level(lead)})로, 환경을 감안하면 성과의 의미가 매우 큼."
    elif hard and lead >= 90:
        c = f"어려운 환경에서도 {basis} 수준의 성과를 유지함."
    elif hard:
        c = f"{basis}에는 못 미치나({lead:.0f}%), 어려운 환경 요인을 감안해 해석할 필요가 있음."
    elif easy and lead >= 130:
        c = f"유리한 환경이지만 {basis}를 크게 웃도는 성과({_level(lead)})를 냄."
    elif easy and lead < 100:
        c = f"유리한 환경 대비 성과는 {basis}에 다소 못 미침({lead:.0f}%)."
    else:
        c = f"환경 대비 성과는 '{_level(lead)}' 수준({basis} 대비 {lead:.0f}%)."
    vm, vs = mt.get("vs_expected_members"), mt.get("vs_expected_spm")
    if vm is not None and vs is not None:
        if vm >= 110 and vs < 90:
            c += " 회원 확보는 우수하나 회원당 과목은 기대에 못 미쳐 관리 깊이 측면은 보완 여지가 있음."
        elif vs >= 110 and vm < 90:
            c += " 회원 수는 기대에 못 미치나 회원당 과목이 높아 관리 깊이는 우수함."
        elif vm >= 110 and vs >= 110:
            c += " 회원 확보와 관리 깊이 모두 기대를 웃돎."
    out.append("[종합] " + c)
    out.append("(자동 작성 · 담당자 검토 후 수정)")
    return "\n".join(out)


def perf_form(cid, rec, s):
    pf, jd = rec.get("perf") or {}, rec.get("env_judge") or {}
    mt = env_metrics(rec, s)
    with st.form(f"perf_form_{cid}", border=False):
        with st.container(border=True):
            section("③ 성과 지표", tip="사내 시스템 기준으로 같은 시점의 값을 넣으세요. 비워 둔 항목은 계산에서 빠집니다")
            def num(col, label, key, years=False):
                v = _num(pf.get(key))
                if years:  # 근속년수는 소수 1자리 (예: 7.5년)
                    return col.number_input(label, min_value=0.0, step=0.5, format="%.1f", value=float(v) if v is not None else None,
                                            key=f"{key}_{cid}", placeholder="입력 (년)")
                return col.number_input(label, min_value=0, step=1, value=int(v) if v is not None else None,
                                        key=f"{key}_{cid}", placeholder="입력")

            def result(col, text, tone):
                color = {"up": "#1E7B34", "down": "#B3261E"}.get(tone, "#5F6B7E")
                # 글 블록 기본 아래 여백(-16px)을 상쇄해 입력칸과 같은 높이에 놓는다
                col.markdown(f'<div style="height:40px;display:flex;align-items:center;padding:0 .8rem;border-radius:.5rem;'
                             f'background:#fff;border:1px solid #DCE3EF;font-size:.88rem;color:{color};font-weight:700;'
                             f'margin-bottom:16px">{text}</div>',
                             unsafe_allow_html=True)

            def ratio(v):
                return (f"{v:.0f}%", "up" if v >= 100 else "down") if v is not None else ("-", "")

            a, b, c = st.columns([1, 1, 1], vertical_alignment="bottom")
            members = num(a, "현재 회원 수", "members")
            o_m = num(b, "지점 평균 회원 수", "office_avg_members")
            t, tone = ratio(mt.get("vs_office_members"))
            result(c, f"지점 대비 {t}", tone)
            a, b, c = st.columns([1, 1, 1], vertical_alignment="bottom")
            subjects = num(a, "현재 과목 수", "subjects")
            o_s = num(b, "지점 평균 과목 수", "office_avg_subjects")
            t, tone = ratio(mt.get("vs_office_subjects"))
            result(c, f"지점 대비 {t}", tone)
            a, b, c = st.columns([1, 1, 1], vertical_alignment="bottom")
            tenure = num(a, "선생님 근속년수", "tenure", years=True)
            hq_ten = num(b, "본부 평균 근속년수", "hq_avg_tenure", years=True)
            d = mt.get("tenure_diff")
            result(c, "본부 대비 " + (f"{d:+.1f}년" if d is not None else "-"),
                   "" if d is None else ("up" if d >= 0 else "down"))
            st.markdown('<div class="muted" style="font-size:.78rem">비교 결과는 저장된 값 기준입니다 (입력 후 \'환경 분석 저장\')</div>',
                        unsafe_allow_html=True)

        with st.container(border=True):
            section("④ 환경 판단", tip="환경 지표와 성과 지표를 보고 담당자가 정합니다 (점수가 아니라 4단계 심사위원회 참고 자료)")
            a, b = st.columns(2)
            cur_type, kind = area_choice(jd, mt)
            sug = mt.get("suggest") or ""
            area = a.selectbox("지역 유형", [""] + AREA_TYPES, index=([""] + AREA_TYPES).index(cur_type) if cur_type in AREA_TYPES else 0,
                               format_func=lambda x: x or "선택",
                               key=f"area_{cid}_{(rec.get('env_auto') or {}).get('fetched', '')}_{sug}_{jd.get('area_type', '')}",
                               help="① 환경 지표의 자동 제안 유형이 먼저 들어갑니다. 다르게 고르면 그 값이 유지되고, "
                                    "제안을 그대로 저장하면 환경 지표를 다시 불러올 때 새 제안을 따라갑니다")
            if sug and kind == "manual" and cur_type != sug:
                a.caption(f"① 자동 제안은 '{sug}'입니다 (저장된 값과 다름). 제안을 따르려면 바꾼 뒤 '환경 분석 저장'을 누르세요.")
            elif sug and kind in ("none", "follow") and jd.get("area_type") and jd.get("area_type") != sug:
                a.caption(f"환경 지표가 바뀌어 자동 제안 '{sug}'로 바꿔 보여 줍니다 (저장 전 '{jd['area_type']}'). '환경 분석 저장'을 누르면 반영됩니다.")
            elif sug and kind == "none":
                a.caption("① 환경 지표의 자동 제안 유형입니다. 확인 후 '환경 분석 저장'을 누르세요.")
            cur_diff = jd.get("difficulty") or mt.get("difficulty_suggest") or ""
            diff = b.selectbox("환경 난이도", DIFFICULTY, index=DIFFICULTY.index(cur_diff) if cur_diff in DIFFICULTY else 0,
                               format_func=lambda x: x or "선택",
                               key=f"diff_{cid}_{(rec.get('compass') or {}).get('analyzed', '')}",
                               help=(f"지역분석 보고서 기준 불리 요인 {mt['n_bad']} · 유리 요인 {mt['n_good']} → '{mt['difficulty_suggest']}' 제안"
                                     if mt.get("difficulty_suggest") else None))
            ver = jd.get("note_ver", 0)
            note = st.text_area("환경 대비 성과 의견", value=jd.get("note", ""), height=150, key=f"envnote_{cid}_{ver}",
                                placeholder="'의견 자동 작성'을 누르면 환경 지표·지역분석 보고서·성과 지표로 초안을 만들어 줍니다")
            if jd.get("note_auto"):
                st.caption(f"자동 작성 초안 ({jd.get('note_at', '')}) — 내용을 확인하고 필요하면 고친 뒤 '환경 분석 저장'을 누르세요.")
        a, b, _ = st.columns([1, 1, 2])
        saved = a.form_submit_button("환경 분석 저장", type="primary", icon=":material/save:", width="stretch")
        auto = b.form_submit_button("의견 자동 작성", icon=":material/auto_awesome:", width="stretch",
                                    help="지금 입력된 성과 지표·지역 유형·환경 난이도로 의견 초안을 만들어 의견 칸을 채웁니다 (기존 의견은 바뀝니다)")
        if saved or auto:
            perf = {**pf, "members": members, "subjects": subjects, "office_avg_members": o_m, "office_avg_subjects": o_s,
                    "tenure": tenure, "hq_avg_tenure": hq_ten}
            judge = {"area_type": area, "area_suggest": mt.get("suggest") or "", "difficulty": diff, "note": note, "note_ver": ver,
                     "note_auto": jd.get("note_auto", False) and note == jd.get("note", ""), "note_at": jd.get("note_at", "")}
            if auto:
                tmp = {**rec, "perf": perf}
                judge.update({"note": auto_opinion(tmp, env_metrics(tmp, s), area, diff), "note_ver": ver + 1,
                              "note_auto": True, "note_at": now_str()})
            save_part(cid, {"perf": perf, "env_judge": judge})
            st.session_state["toast"] = f"{cid} " + ("환경 대비 성과 의견 초안을 작성했습니다" if auto else "환경 분석 저장")
            st.rerun()


# ----------------------------------------------------------------------
def attachments(cid):
    with st.container(border=True):
        section("첨부 자료", "사진·확인서·녹취 메모 등 (내 PC의 work/stages/site/ 폴더에 저장)")
        fd = files_dir(cid)
        ups = st.file_uploader("파일 추가", accept_multiple_files=True, key=f"up_{cid}", label_visibility="collapsed")
        if ups and st.button("첨부 저장", key=f"ups_{cid}"):
            fd.mkdir(parents=True, exist_ok=True)
            for u in ups:
                (fd / Path(u.name).name).write_bytes(u.getbuffer())
            st.session_state["toast"] = f"첨부 {len(ups)}건 저장"
            st.rerun()
        files = sorted(fd.iterdir()) if fd.exists() else []
        if files:
            cols = st.columns(3)
            for i, f in enumerate(files):
                cols[i % 3].download_button(f"{f.name} ({f.stat().st_size // 1024}KB)", f.read_bytes(), file_name=f.name,
                                            key=f"dl_{cid}_{i}", icon=":material/attach_file:", width="stretch")
            if st.button("첨부 폴더 열기", icon=":material/folder_open:", key=f"of_{cid}"):
                open_folder(fd)
        else:
            st.markdown('<div class="muted">첨부 없음</div>', unsafe_allow_html=True)
