"""사내 Award 심사 시스템 — 운영 담당자용 로컬 앱

실행: 실행.bat 더블클릭  (또는  python -m streamlit run app.py)

  1단계 서류 필터링   공적서 접수(input 폴더 자동 감시) → AI 3회 독립 채점(Claude Code /score) → 종합·심사표
  2단계 서류심사      서류심사 대상자(1단계 명단·지류 전달) → 심사위원 심사결과(접수번호순 순위 입력 → 합산 순위) → 최종 후보자 선정(카드 배치·확정)
  3단계 현장실사      사실 확인 · 평판 인터뷰 · 환경 조사 · 종합 의견 (점수 없음)
  4단계 최종 결정     최종 후보 비교 대시보드 → 심사위원회 결정 기록 → 결과 보고서

회차(연도·제N회)는 설정 화면 또는 config/settings.yaml에서 바꾼다. 코드 수정 불필요.
화면 코드는 appkit/ 폴더에 단계별로 나뉘어 있다.
"""
import base64
from pathlib import Path

import streamlit as st

from appkit.core import DEMO, E, demo_ensure, demo_restore, inject_css, settings, watcher

demo_ensure()  # 데모: 데이터가 비어 있으면 가상 지원자 데이터로 채운다

LOGO = Path(__file__).parent / "assets" / "logo.png"

st.set_page_config(page_title="사내 Award 심사 시스템", page_icon="📋", layout="wide",
                   initial_sidebar_state="expanded")
inject_css()

from appkit import about, home, stage1, stage2, stage3, stage4  # noqa: E402

pages = {}
if DEMO:
    pages["about"] = st.Page(lambda: about.page_about(pages), title="프로젝트 소개", icon=":material/info:",
                             url_path="about", default=True)
pages["dash"] = st.Page(lambda: home.page_dashboard(pages), title="심사 진행 현황", icon=":material/space_dashboard:",
                        url_path="dashboard", default=not DEMO)
pages["intake"] = st.Page(stage1.page_intake, title="공적서 업로드", icon=":material/inbox:", url_path="intake")
pages["score"] = st.Page(stage1.page_scoring, title="AI 채점", icon=":material/smart_toy:", url_path="scoring")
pages["result"] = st.Page(stage1.page_results, title="AI 결과·출력", icon=":material/leaderboard:", url_path="results")
pages["select"] = st.Page(stage1.page_selection, title="서류심사 대상자 선정", icon=":material/how_to_reg:",
                          url_path="selection")
pages["targets"] = st.Page(stage2.page_shortlist, title="서류심사 대상자", icon=":material/assignment_ind:",
                           url_path="review-targets")
pages["judge"] = st.Page(stage2.page_judging, title="심사위원 심사결과", icon=":material/groups:", url_path="judging")
pages["board"] = st.Page(stage2.page_board, title="최종 후보자 선정", icon=":material/view_kanban:",
                         url_path="finalist-board")
pages["site"] = st.Page(stage3.page_site, title="후보별 현장실사 기록", icon=":material/location_on:",
                        url_path="site-visit")
pages["site_cmp"] = st.Page(stage3.page_compare, title="후보별 환경·성과 비교", icon=":material/compare_arrows:",
                            url_path="site-compare")
pages["final"] = st.Page(stage4.page_final, title="최종심사 결과", icon=":material/emoji_events:", url_path="final")
pages["conf"] = st.Page(home.page_settings, title="환경설정", icon=":material/settings:", url_path="settings")
pg = st.navigation(list(pages.values()), position="hidden")
stage2.NAV.update(pages)  # 화면 간 이동 링크용

# 사이드바 단계 묶음: (제목, 포함 메뉴)
NAV_GROUPS = [("1단계: 서류필터링", ("intake", "score", "result", "select")),
              ("2단계: 서류심사", ("targets", "judge", "board")),
              ("3단계: 현장실사", ("site", "site_cmp")),
              ("4단계: 최종심사", ("final",))]


@st.cache_data
def logo_b64(mtime):
    return base64.b64encode(LOGO.read_bytes()).decode()


s = settings()
with st.sidebar:
    sub = " · ".join(x for x in ("심사 시스템", str(s.get("year") or ""),
                                 f"제{s['round_no']}회" if s.get("round_no") else "") if x)
    if LOGO.exists():
        st.markdown(f'<div class="brand-hero"><img src="data:image/png;base64,{logo_b64(LOGO.stat().st_mtime)}" alt="사내 Award">'
                    f'<div class="brand-sub">{E(sub)}</div></div>', unsafe_allow_html=True)
    else:
        st.markdown('<div class="brand-hero"><div class="brand-name" style="font-size:1.75rem;font-weight:800;'
                    'letter-spacing:-.02em;color:#1B2A4A;line-height:1.25;margin:.3rem 0 .35rem">사내 Award</div>'
                    f'<div class="brand-sub" style="font-size:.92rem">{E(sub)}</div></div>',
                    unsafe_allow_html=True)
    def nav_link(k):
        # 현재 화면은 st-key-nav-on-* 으로, 나머지 단계 밖 메뉴는 st-key-nav-top-* 으로 감싸 CSS로 구분한다
        on, top = pg.url_path == pages[k].url_path, k in ("about", "dash", "conf")
        key = (f"nav-on-top-{k}" if top else f"nav-on-{k}") if on else (f"nav-top-{k}" if top else None)
        with st.container(key=key):
            st.page_link(pages[k])

    if DEMO:
        nav_link("about")
    nav_link("dash")
    for i, (label, keys) in enumerate(NAV_GROUPS, 1):
        here = pg.url_path in {pages[k].url_path for k in keys}  # 현재 화면이 속한 단계는 펼쳐 둔다
        # 진한 색은 '현재 화면이 속한 단계'에만 (그냥 펼친 단계는 연한 색 유지)
        with st.container(key=f"navgrp-on-{i}" if here else f"navgrp-{i}"):
            with st.expander(label, expanded=here):
                for k in keys:
                    nav_link(k)
    nav_link("conf")
    st.write("")
    if DEMO:
        st.markdown('<div class="watch" style="background:#FFF8E6;border-color:#F2D9A0"><div class="watch-row">'
                    '<b>🧪 데모 버전</b></div><div class="watch-sub" style="margin-left:0">'
                    '지원자·심사위원·실사 기록은 모두 <b>가상 데이터</b>입니다. AI 채점·AI 요약·외부 API는 실행하지 않고 '
                    '미리 만든 결과를 보여 줍니다. 입력한 내용은 다른 방문자와 공유되며 초기화될 수 있습니다.</div></div>',
                    unsafe_allow_html=True)
        if st.button("데모 데이터 초기화", icon=":material/restart_alt:", width="stretch"):
            demo_restore()
            st.cache_data.clear()
            st.session_state.clear()
            st.session_state["toast"] = "데모 데이터를 처음 상태로 되돌렸습니다"
            st.rerun()
    watcher()  # 자동 접수 상태 카드

if "toast" in st.session_state:
    st.toast(st.session_state.pop("toast"), icon="✅")

pg.run()
