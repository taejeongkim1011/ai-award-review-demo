"""4단계 · 최종 후보 비교 대시보드 + 심사위원회 결정 기록 + 전 과정 보고서"""
import io
from datetime import date

import pandas as pd
import streamlit as st

from .core import (E, ai_by_id, award_name, jload, jsave, judge_aggregate, kpi, mapping, now_str, page_head,
                   pill, section, settings)
from .stage3 import area_label, env_metrics, qa_result_text, school_students, site_record, site_status

STAGE = "4단계 최종 결정"
RESULTS = ["미정", "수상", "미수상"]
RES_COLOR = {"수상": "green", "미수상": "gray", "미정": "blue"}


def _short(t, n=110):
    t = (t or "").strip().replace("\n", " ")
    return t if len(t) <= n else t[:n] + "…"


def candidate_summary(cid, ai, agg_rows, n_judges):
    rec = site_record(cid)
    facts = rec.get("facts", [])
    fc = {k: sum(f.get("확인 결과") == k for f in facts) for k in ("확인됨", "일부 확인", "확인 불가", "미확인")}
    # 평판 인터뷰는 모든 후보를 같은 방식으로 하므로 경향·건수로 비교하지 않는다 (내용은 '실사 상세 보기'에서 본다)
    j = next((r for r in agg_rows if r["id"] == cid), {})
    a = ai.get(cid, {})
    return {"id": cid, "rec": rec, "status": site_status(rec), "facts": fc, "n_facts": len(facts),
            "judge": j, "n_judges": n_judges, "ai": a, "env": env_metrics(rec)}


def env_brief(c):
    """환경 분석 요약 문자열들 (카드·비교표·보고서 공용)."""
    jd, em = c["rec"].get("env_judge") or {}, c["env"]
    ea = c["rec"].get("env_auto") or {}
    stu = school_students(ea) if ea else {}
    aca = ea.get("academies") or {}
    fee = (f"{aca['fee_median'] / 10000:.1f}만원 (백분위 {aca.get('fee_pct')})"
           if aca.get("fee_median") is not None else "")
    return {"지역 유형": area_label(jd, em),
            "반경 내 학생 (초/중/고)": " / ".join(f"{stu[t]:,}" if stu.get(t) is not None else "-" for t in ("초등학교", "중학교", "고등학교"))
            if stu.get("합계") is not None else "",
            "보습 교습비": fee,
            "환경 난이도": jd.get("difficulty") or (f"(제안) {em['difficulty_suggest']}" if em.get("difficulty_suggest") else ""),
            "기대 대비 회원": f"{em['vs_expected_members']:.0f}%" if "vs_expected_members" in em else "",
            "기대 대비 회원당 과목": f"{em['vs_expected_spm']:.0f}%" if "vs_expected_spm" in em else "",
            "지점 대비 회원": f"{em['vs_office_members']:.0f}%" if "vs_office_members" in em else "",
            "지점 대비 과목": f"{em['vs_office_subjects']:.0f}%" if "vs_office_subjects" in em else "",
            "근속년수 (본부 평균 대비)": f"{em['tenure']:g}년 ({em['tenure_diff']:+.1f}년)" if "tenure_diff" in em else "",
            "회원당 과목": f"{em['sub_per_member']:.2f}" if "sub_per_member" in em else "",
            "초등학생 대비 회원": f"{em['share']:.1f}%" if "share" in em else "",
            "환경 대비 성과 의견": jd.get("note", "")}


def card_html(c, m, show_names, decision):
    j, a, rec = c["judge"], c["ai"], c["rec"]
    name = m.get("성명", "") if show_names else ""
    org = " · ".join(x for x in (m.get("소속2", ""), m.get("소속3", "")) if x) if show_names else "블라인드"
    nf = max(c["n_facts"], 1)
    fbar = (f'<div class="meter"><div class="g" style="width:{c["facts"]["확인됨"] / nf * 100:.0f}%"></div>'
            f'<div class="a" style="width:{c["facts"]["일부 확인"] / nf * 100:.0f}%"></div>'
            f'<div class="r" style="width:{c["facts"]["확인 불가"] / nf * 100:.0f}%"></div>'
            f'<div class="n" style="width:{c["facts"]["미확인"] / nf * 100:.0f}%"></div></div>')
    res = decision.get("result", "미정")
    eb = env_brief(c)
    env_html = (f'<div class="cand-sec"><div class="h">환경 분석</div>'
                f'<div class="row"><span>지역 유형</span><b>{E(eb["지역 유형"] or "-")}</b></div>'
                f'<div class="row"><span>환경 난이도</span><b>{E(eb["환경 난이도"] or "-")}</b></div>'
                f'<div class="row"><span>보습 교습비</span><b>{E(eb["보습 교습비"] or "-")}</b></div>'
                f'<div class="row"><span>기대 대비 회원·과목</span><b>{E(eb["기대 대비 회원"] or "-")} · {E(eb["기대 대비 회원당 과목"] or "-")}</b></div>'
                f'<div class="row"><span>지점 대비 회원·과목</span><b>{E(eb["지점 대비 회원"] or "-")} · {E(eb["지점 대비 과목"] or "-")}</b></div>'
                f'<div class="row"><span>근속년수 (본부 대비)</span><b>{E(eb["근속년수 (본부 평균 대비)"] or "-")}</b></div>'
                f'<div class="row"><span>회원당 과목</span><b>{E(eb["회원당 과목"] or "-")}</b></div>'
                f'<div class="row"><span>초등학생 대비 회원</span><b>{E(eb["초등학생 대비 회원"] or "-")}</b></div></div>')
    return f"""
<div class="cand">
  <div class="cand-top">
    <div class="rk">심사위원 순위 {E(str(j.get('final_rank', '-')))}위 · {E(c['id'])}</div>
    <div class="nm">{E(name or c['id'])}</div>
    <div class="og">{E(org)}</div>
  </div>
  <div class="cand-sec"><div class="h">결정</div>{pill(res, RES_COLOR.get(res, 'gray'))}{pill(decision['award'], 'purple') if decision.get('award') else ''}</div>
  <div class="cand-sec"><div class="h">1단계 · AI 서류 필터링</div>
    <div class="row"><span>AI 총점</span><b>{E(str(a.get('total', '-')))} / 100</b></div>
    <div class="row"><span>AI 순위</span><b>{E(str(a.get('rank', '-')))}위</b></div></div>
  <div class="cand-sec"><div class="h">2단계 · 심사위원 순위</div>
    <div class="row"><span>순위 합</span><b>{E(str(j.get('rank_sum', '-')))}</b></div>
    <div class="row"><span>선정 위원</span><b>{j.get('n_sel', 0)} / {c['n_judges']}명</b></div>
    <div class="row"><span>1위 득표</span><b>{j.get('n_first', 0)}표</b></div>
    <div class="row"><span>평균 순위(선정 시)</span><b>{E(str(j.get('avg') if j.get('avg') is not None else '-'))}</b></div></div>
  <div class="cand-sec"><div class="h">3단계 · 공적 사실 확인 ({c['n_facts']}항목)</div>{fbar}
    <div class="muted" style="font-size:.78rem">확인 {c['facts']['확인됨']} · 일부 {c['facts']['일부 확인']} · 불가 {c['facts']['확인 불가']} · 미확인 {c['facts']['미확인']}</div></div>
  {env_html}
  <div class="cand-sec"><div class="h">현장 면담</div>{pill(c['status'], {'완료': 'green', '작성 중': 'amber'}.get(c['status'], 'gray'))}
    <div class="txt" style="margin-top:.35rem">{E(_short(qa_result_text(rec), 160) or '-')}</div></div>
</div>"""


def page_final():
    s = settings()
    page_head("최종 후보 비교 · 결정", "최종 후보의 1~3단계 결과를 한 화면에서 비교하고, 심사위원회 결정을 기록합니다.", STAGE)
    finalists = jload("finalists.json", {}).get("ids", [])
    if not finalists:
        st.info("2단계에서 최종 후보를 먼저 확정하세요.")
        return
    ai = ai_by_id()
    agg = judge_aggregate(s)
    final = jload("final.json", {})
    decisions = final.get("decisions", {})
    mp = mapping()
    cands = [candidate_summary(cid, ai, agg["rows"], len(agg["submitted"])) for cid in finalists]
    cands.sort(key=lambda c: c["judge"].get("final_rank", 999))

    k = st.columns(3)
    kpi(k[0], "최종 후보", len(cands), "명")
    kpi(k[1], "현장실사 완료", sum(c["status"] == "완료" for c in cands), f"/ {len(cands)}명",
        bar=sum(c["status"] == "완료" for c in cands) / len(cands) * 100, accent="accent-green")
    kpi(k[2], "수상 결정", sum(decisions.get(c["id"], {}).get("result") == "수상" for c in cands), "명",
        sub=f"결정일 {final.get('date')}" if final.get("date") else "미결정")
    st.write("")

    show_names = st.toggle("성명·소속 표시", value=True, key="fin_names")
    cols = st.columns(len(cands), gap="small")
    for col, c in zip(cols, cands):
        col.markdown(card_html(c, mp.get(c["id"], {}), show_names, decisions.get(c["id"], {})), unsafe_allow_html=True)

    st.write("")
    tab_cmp, tab_detail, tab_decide = st.tabs(["비교표", "실사 상세 보기", "심사위원회 결정"])
    with tab_cmp:
        rows = []
        for c in cands:
            m = mp.get(c["id"], {})
            rows.append({"심사위원 순위": c["judge"].get("final_rank"), "접수번호": c["id"],
                         "성명": m.get("성명", "") if show_names else "", "AI 총점": c["ai"].get("total"),
                         "AI 순위": c["ai"].get("rank"), "순위 합": c["judge"].get("rank_sum"),
                         "선정 위원": f"{c['judge'].get('n_sel', 0)}/{c['n_judges']}", "1위 득표": c["judge"].get("n_first", 0),
                         "사실 확인": f"{c['facts']['확인됨']}/{c['n_facts']}", "확인 불가": c["facts"]["확인 불가"],
                         **{k: v for k, v in env_brief(c).items() if k != "환경 대비 성과 의견"},
                         "현장 면담": _short(qa_result_text(c["rec"]), 60), "결정": decisions.get(c["id"], {}).get("result", "미정")})
        df = pd.DataFrame(rows)
        if not show_names:
            df = df.drop(columns=["성명"])
        st.dataframe(df, hide_index=True, width="stretch",
                     column_config={"AI 총점": st.column_config.ProgressColumn("AI 총점", min_value=0, max_value=100, format="%.1f")})

    with tab_detail:
        pick = st.selectbox("후보", [c["id"] for c in cands],
                            format_func=lambda x: f"{x} {mp.get(x, {}).get('성명', '')}" if show_names else x)
        rec = next(c for c in cands if c["id"] == pick)["rec"]
        if not rec:
            st.info("현장실사 기록이 없습니다.")
        else:
            st.markdown(f"**실사일** {E(rec.get('visit_date', '-'))} · **실사자** {E(rec.get('visitors', '-'))} · **장소** {E(rec.get('place', '-'))}")
            if rec.get("facts"):
                st.markdown("**공적 사실 확인**")
                st.dataframe(pd.DataFrame(rec["facts"]), hide_index=True, width="stretch")
            if rec.get("interviews"):
                st.markdown("**평판 인터뷰**")
                st.dataframe(pd.DataFrame(rec["interviews"]).drop(columns=["경향"], errors="ignore"),
                             hide_index=True, width="stretch")
            cc = next(c for c in cands if c["id"] == pick)
            ea, eb = rec.get("env_auto") or {}, env_brief(cc)
            if ea or any(eb.values()):
                st.markdown("**환경 분석**")
                if ea:
                    sch, aca = ea.get("schools", {}), ea.get("academies") or {}
                    st.markdown(f"- {E(ea.get('loc', {}).get('address', ''))} ({E(ea.get('region_type', ''))}, 반경 {ea.get('radius', 0) / 1000:g}km) — "
                                f"초 {len(sch.get('초등학교', []))} · 중 {len(sch.get('중학교', []))} · 고 {len(sch.get('고등학교', []))}곳"
                                + (f" (학생 초/중/고 {eb['반경 내 학생 (초/중/고)']}명), " if eb.get("반경 내 학생 (초/중/고)") else ", ") +
                                f"{'반경 내' if aca.get('basis') == 'radius' else '같은 읍면동'} 학원·교습소 {aca.get('total', '-')}곳 (밀집도 백분위 {aca.get('density_pct', '-')}), "
                                f"경쟁 학습지·공부방 {sum(v['count'] for v in ea.get('competitors', {}).values())}곳")
                st.markdown(" · ".join(f"**{E(k)}** {E(v)}" for k, v in eb.items() if v and k != "환경 대비 성과 의견") or "-")
                if eb["환경 대비 성과 의견"]:
                    st.markdown(f"- {E(eb['환경 대비 성과 의견'])}")
            if qa_result_text(rec):
                st.markdown("**현장 면담 결과**")
                st.text(qa_result_text(rec))
            for label, key in (("확인된 강점", "strengths"), ("우려·추가 확인", "concerns"), ("담당자 의견", "summary")):
                if rec.get(key):  # 강점·우려는 예전 형식 기록에만 있다
                    st.markdown(f"**{label}**  \n{E(rec[key])}")

    with tab_decide:
        decide(cands, decisions, final, mp)

    st.write("")
    with st.container(border=True):
        section("전 과정 결과 보고서", "1~4단계 결과를 하나의 엑셀로 내려받습니다 (보고·보관용)")
        st.download_button("최종 결과 보고서 (.xlsx)", report_xlsx(s, ai, agg, cands, decisions, final, mp),
                           file_name=f"{award_name(s)}_심사결과보고.xlsx", icon=":material/summarize:", type="primary")


def decide(cands, decisions, final, mp):
    with st.form("decision_form", border=False):
        a, b = st.columns([1, 3])
        d = a.date_input("심사위원회 일자", value=date.fromisoformat(final["date"]) if final.get("date") else None)
        members = b.text_input("참석 위원", value=final.get("members", ""), placeholder="예: 위원장 ○○○, 위원 ○○○ …")
        new = {}
        for c in cands:
            cur = decisions.get(c["id"], {})
            with st.container(border=True):
                x, y, z = st.columns([2, 1, 2])
                x.markdown(f"**{E(c['id'])} {E(mp.get(c['id'], {}).get('성명', ''))}**  \n"
                           f"<span class='muted'>심사위원 {c['judge'].get('final_rank', '-')}위 · 현장실사 {E(c['status'])}</span>",
                           unsafe_allow_html=True)
                # 예전에 '보류'로 저장된 결정은 '미정'으로 보여 준다
                res = y.selectbox("결정", RESULTS, index=RESULTS.index(cur["result"]) if cur.get("result") in RESULTS else 0,
                                  key=f"res_{c['id']}")
                award = z.text_input("수상 구분", value=cur.get("award", ""), placeholder="예: 대상, 본상", key=f"aw_{c['id']}")
                reason = st.text_area("결정 사유", value=cur.get("reason", ""), height=70, key=f"rs_{c['id']}")
                new[c["id"]] = {"result": res, "award": award, "reason": reason}
        note = st.text_area("심사위원회 총평", value=final.get("note", ""), height=90)
        if st.form_submit_button("결정 저장", type="primary", icon=":material/gavel:"):
            jsave("final.json", {"date": d.isoformat() if d else "", "members": members, "decisions": new,
                                 "note": note, "updated": now_str()})
            st.session_state["toast"] = "심사위원회 결정을 저장했습니다"
            st.rerun()


def report_xlsx(s, ai, agg, cands, decisions, final, mp):
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        pd.DataFrame([{"항목": "상 이름", "값": award_name(s)}, {"항목": "연도", "값": s.get("year", "")},
                      {"항목": "접수 인원", "값": len(ai)}, {"항목": "심사위원 심사 대상", "값": len(agg["shortlist"])},
                      {"항목": "심사위원", "값": ", ".join(j["name"] for j in agg["judges"])},
                      {"항목": "최종 후보", "값": len(cands)},
                      {"항목": "심사위원회 일자", "값": final.get("date", "")}, {"항목": "참석 위원", "값": final.get("members", "")},
                      {"항목": "총평", "값": final.get("note", "")}]).to_excel(w, index=False, sheet_name="개요")
        pd.DataFrame([{"AI 순위": r.get("rank"), "접수번호": r["id"], "성명": mp.get(r["id"], {}).get("성명", ""),
                       "총점": r.get("total"), "구분": r.get("tier", ""), "검토 사유": ", ".join(r.get("review", [])),
                       "심사위원 심사 대상": "○" if r["id"] in agg["shortlist"] else ""}
                      for r in sorted(ai.values(), key=lambda x: (x.get("rank") is None, x.get("rank") or 0))]
                     ).to_excel(w, index=False, sheet_name="1단계 AI 필터링")
        rows = []
        for r in agg["rows"]:
            row = {"최종 순위": r["final_rank"], "접수번호": r["id"], "성명": mp.get(r["id"], {}).get("성명", ""),
                   "순위 합": r["rank_sum"], "선정 위원 수": r["n_sel"], "1위 득표": r["n_first"]}
            for j in agg["submitted"]:
                v = r["per"].get(j["id"])
                if v and j["id"] in agg.get("select_ids", ()):
                    v = f"선택({v:g})"
                elif v and j["id"] in r.get("joint", ()):
                    v = f"공동{r['written'][j['id']]}위({v:g})"
                row[j["name"]] = v
            rows.append(row)
        pd.DataFrame(rows).to_excel(w, index=False, sheet_name="2단계 심사위원")
        site_rows = []
        for c in cands:
            rec = c["rec"]
            site_rows.append({"접수번호": c["id"], "성명": mp.get(c["id"], {}).get("성명", ""), "실사일": rec.get("visit_date", ""),
                              "실사자": rec.get("visitors", ""), "사실 확인": f"{c['facts']['확인됨']}/{c['n_facts']}",
                              "확인 불가": c["facts"]["확인 불가"],
                              **env_brief(c),
                              "현장 면담 결과": qa_result_text(rec)})
        pd.DataFrame(site_rows).to_excel(w, index=False, sheet_name="3단계 현장실사")
        pd.DataFrame([{"접수번호": c["id"], "성명": mp.get(c["id"], {}).get("성명", ""),
                       "결정": decisions.get(c["id"], {}).get("result", "미정"), "수상 구분": decisions.get(c["id"], {}).get("award", ""),
                       "사유": decisions.get(c["id"], {}).get("reason", "")} for c in cands]
                     ).to_excel(w, index=False, sheet_name="4단계 최종 결정")
        for ws in w.book.worksheets:
            for col in ws.columns:
                ws.column_dimensions[col[0].column_letter].width = min(60, max(10, max(len(str(c.value or "")) for c in col) * 1.6))
    return buf.getvalue()
