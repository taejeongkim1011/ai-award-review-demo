"""대시보드(전 단계 현황) · 설정(회차 정보·운영 설정·회차 마감)"""
import csv
import json
import shutil
from datetime import datetime

import pandas as pd
import streamlit as st

from .core import (ARCHIVE, CONFIG, DEMO, INPUT, OUTPUT, WORK, E, award_name, jload, judge_aggregate, kpi, load_yaml,
                   open_folder, other_input_files, page_head, pill, save_settings, section, settings, snapshot,
                   stepper, todo_list)
from . import geo
from .stage3 import site_record, site_status


def stage_status():
    d = snapshot()
    s = d["settings"]
    results = d["results"]
    scored = [r for r in (results or {}).get("results", []) if r.get("total") is not None]
    ids, prog, n = d["ids"], d["prog"], d["n_runs"]
    total_jobs, done_jobs = len(ids) * n, sum(len(prog[r]["done"]) for r in prog)
    s1_done = results is not None and (OUTPUT / "심사표_전체.docx").exists() and total_jobs and done_jobs == total_jobs

    agg = judge_aggregate(s)
    finalists = jload("finalists.json", {}).get("ids", [])
    s2_done = bool(finalists)

    stats = [site_status(site_record(c)) for c in finalists]
    s3_done = bool(finalists) and all(x == "완료" for x in stats)

    final = jload("final.json", {})
    dec = final.get("decisions", {})
    winners = [c for c in finalists if dec.get(c, {}).get("result") == "수상"]
    s4_done = bool(finalists) and all(dec.get(c, {}).get("result", "미정") != "미정" for c in finalists)
    return {"d": d, "scored": scored, "total_jobs": total_jobs, "done_jobs": done_jobs, "s1": s1_done,
            "agg": agg, "finalists": finalists, "s2": s2_done, "site": stats, "s3": s3_done,
            "final": final, "winners": winners, "s4": s4_done}


def stage_card(col, no, name, status, lines, page):
    color = {"완료": "green", "진행 중": "blue", "대기": "gray"}[status]
    body = "".join(f'<div class="ln"><span>{E(k)}</span><b>{E(str(v))}</b></div>' for k, v in lines)
    with col:
        st.markdown(f'<div class="stage"><div class="no">{E(no)}</div><div class="nm">{E(name)}</div>'
                    f'<div class="st">{pill(status, color)}</div>{body}</div>', unsafe_allow_html=True)
        st.page_link(page, label="열기 →")


def page_dashboard(pages):
    x = stage_status()
    d = x["d"]
    page_head("심사 진행 현황", "공적서 접수부터 최종 수상자 결정까지 전 과정을 한눈에 확인합니다.")
    nxt = stepper([
        ("1단계 · 서류 필터링", bool(x["s1"]), f"AI {x['done_jobs']}/{x['total_jobs']}건"),
        ("2단계 · 심사위원 심사", x["s2"], f"회신 {len(x['agg']['submitted'])}/{len(x['agg']['judges'])}명"),
        ("3단계 · 현장실사", x["s3"], f"{sum(v == '완료' for v in x['site'])}/{len(x['finalists'])}명"),
        ("4단계 · 최종 결정", x["s4"], f"수상 {len(x['winners'])}명" if x["s4"] else "대기"),
    ])

    def status(done, started):
        return "완료" if done else ("진행 중" if started else "대기")

    c = st.columns(4, gap="small")
    n_short = len(x["agg"]["shortlist"])  # '서류심사 대상자 선정'에서 확정해 2단계로 넘긴 인원
    stage_card(c[0], "1단계", "서류 필터링 (AI)", status(x["s1"], bool(d["files"])),
               [("접수", f"{len(d['files'])}건"), ("AI 채점", f"{x['done_jobs']}/{x['total_jobs']}"),
                ("서류심사 대상자", f"{n_short}명 확정" if n_short else "미확정")], pages["select"])
    stage_card(c[1], "2단계", "심사위원 서류심사", status(x["s2"], bool(x["agg"]["shortlist"])),
               [("심사 대상", f"{len(x['agg']['shortlist'])}명"), ("심사위원 회신", f"{len(x['agg']['submitted'])}/{len(x['agg']['judges'])}명"),
                ("최종 후보", f"{len(x['finalists'])}명 확정" if x["finalists"] else "미확정")],
               pages["board"] if x["agg"]["submitted"] else pages["judge"])
    stage_card(c[2], "3단계", "현장실사", status(x["s3"], any(v != "미착수" for v in x["site"])),
               [("대상", f"{len(x['finalists'])}명"), ("완료", f"{sum(v == '완료' for v in x['site'])}명"),
                ("작성 중", f"{sum(v == '작성 중' for v in x['site'])}명")], pages["site"])
    stage_card(c[3], "4단계", "최종 결정", status(x["s4"], bool(x["final"])),
               [("심사위원회", x["final"].get("date") or "-"), ("수상", f"{len(x['winners'])}명"),
                ("보고서", "결정 후 내려받기")], pages["final"])

    st.write("")
    left, right = st.columns([3, 2], gap="medium")
    with left:
        with st.container(border=True):
            section("1단계 AI 채점 진행", "Claude Code에서 /score 명령으로 실행합니다")
            ids, prog = d["ids"], d["prog"]
            if not ids:
                st.markdown('<div class="muted">전처리된 공적서가 없습니다.</div>', unsafe_allow_html=True)
            for r in range(1, d["n_runs"] + 1):
                dn = len(prog[r]["done"])
                pct = dn / len(ids) * 100 if ids else 0
                st.markdown(f'<div class="run-row"><div class="run-name">{r}회차</div>'
                            f'<div class="run-bar {"full" if ids and dn == len(ids) else ""}"><div style="width:{pct:.0f}%"></div></div>'
                            f'<div class="run-num">{dn} / {len(ids)}</div></div>', unsafe_allow_html=True)
        if x["scored"]:
            with st.container(border=True):
                section("AI 총점 분포")
                df = pd.DataFrame([{"접수번호": r["id"], "총점": r["total"]} for r in x["scored"]])
                st.bar_chart(df, x="접수번호", y="총점", height=200, color="#2F5BEA")

    with right:
        with st.container(border=True):
            section("확인할 것")
            todos = []
            if nxt:
                todos.append(("blue", "→", f"현재 단계: <b>{E(nxt)}</b>"))
            if d["pending"]:
                todos.append(("amber", "!", f"전처리 대기 중인 새 파일 {len(d['pending'])}건"))
            fails = [r for r in d["report"] if r["상태"] == "실패"]
            if fails:
                todos.append(("red", "×", f"전처리 실패 {len(fails)}건 (파일 열기·성명 확인) — 채점에서 빠짐"))
            bad = [r for r in d["report"] if "양식 변형" in r["경고"]]
            if bad:
                todos.append(("amber", "!", f"양식 변형 {len(bad)}건 — 본문 전체로 채점됨"))
            if other_input_files():
                todos.append(("amber", "!", f"워드가 아닌 파일 {len(other_input_files())}건은 처리하지 않습니다"))
            if d["invalid"]:
                todos.append(("red", "×", f"형식 오류 채점 {len(d['invalid'])}건 — /score 재실행"))
            if d["results"] and any("루브릭 버전 혼재" in f for r in d["results"]["results"] for f in r.get("flags", [])):
                todos.append(("red", "×", "루브릭 버전 혼재 — 모든 회차 재채점 필요"))
            if x["agg"]["judges"] and len(x["agg"]["submitted"]) < len(x["agg"]["judges"]):
                waiting = [j["name"] for j in x["agg"]["judges"] if j not in x["agg"]["submitted"]]
                todos.append(("amber", "!", f"심사위원 회신 대기: {E(', '.join(waiting))}"))
            if any(r["tie"] for r in x["agg"]["rows"][:8]):
                todos.append(("amber", "!", "심사위원 집계 상위권에 동점 — 최종 후보 확정 시 확인"))
            if x["winners"]:
                todos.append(("green", "✓", "수상자: " + E(", ".join(x["winners"]))))
            if not todos:
                todos.append(("green", "✓", "확인할 사항이 없습니다"))
            todo_list(todos)


# ======================================================================
def page_settings():
    s = settings()
    rubric = load_yaml("rubric.yaml")
    page_head("설정", "회차 정보를 바꾸면 앱과 심사표 제목에 자동 반영됩니다. 코드를 고칠 필요가 없습니다.")
    t1, t2, t3, t5, t4 = st.tabs(["회차 정보", "심사 운영", "루브릭", "외부 API 키", "회차 마감 · 지난 회차"])
    with t5:
        api_keys_panel()

    with t1:
        with st.container(border=True):
            section("회차 정보", "매년 이 화면에서 연도·회차만 바꾸면 됩니다")
            with st.form("round_form", border=False):
                a, b, c = st.columns(3)
                year = a.number_input("시행 연도", min_value=2020, max_value=2100, value=int(s.get("year") or datetime.now().year))
                rno = b.number_input("회차 (제N회)", min_value=1, max_value=100, value=int(s.get("round_no") or 1))
                title = c.text_input("상 이름", value=s.get("award_title") or "사내 Award")
                st.markdown(f'미리보기 {pill(f"제{int(rno)}회 {title}", "blue")}', unsafe_allow_html=True)
                if st.form_submit_button("저장", type="primary", icon=":material/save:"):
                    save_settings({"year": int(year), "round_no": int(rno), "award_title": title,
                                   "award_name": f"제{int(rno)}회 {title}"})
                    st.session_state["toast"] = f"제{int(rno)}회 {title}로 저장했습니다"
                    st.rerun()
            st.caption("심사표(워드)의 제목은 다음 '종합·심사표 생성' 때부터 새 이름으로 나옵니다.")

    with t2:
        left, right = st.columns(2, gap="medium")
        with left:
            with st.container(border=True):
                section("1단계 · AI 서류 필터링")
                with st.form("ops_form", border=False):
                    a, b = st.columns(2)
                    agg = a.selectbox("종합 방식", ["median", "mean"], index=0 if s.get("aggregate") == "median" else 1,
                                      format_func=lambda v: {"median": "중앙값 (권장)", "mean": "평균"}[v])
                    devf = b.number_input("편차 플래그 기준", min_value=1, max_value=4, value=int(s.get("deviation_flag") or 2))
                    lmin = a.number_input("분량 부족 기준 (자)", min_value=0, value=int(s.get("length_min") or 0))
                    lmax = b.number_input("분량 초과 기준 (자)", min_value=0, value=int(s.get("length_max") or 0))
                    names = st.toggle("심사표에 성명·소속 표시 (끄면 블라인드)", value=bool(s.get("show_names_on_sheet")))
                    bjv = st.toggle("AI 점수를 가린 '선채점용' 심사표도 생성", value=bool(s.get("blind_judge_version")))
                    auto = st.toggle("input 폴더 자동 전처리", value=bool(s.get("auto_prep", True)))
                    if st.form_submit_button("저장", type="primary", icon=":material/save:"):
                        save_settings({"aggregate": agg, "deviation_flag": int(devf), "length_min": int(lmin),
                                       "length_max": int(lmax), "show_names_on_sheet": names,
                                       "blind_judge_version": bjv, "auto_prep": auto})
                        st.session_state["toast"] = "저장했습니다"
                        st.rerun()
        with right:
            with st.container(border=True):
                section("2·3단계 · 심사위원 심사 / 현장실사")
                with st.form("stage_form", border=False):
                    a, b = st.columns(2)
                    top_n = a.number_input("심사위원 선정 순위 수 (1~N위)", min_value=1, max_value=30, value=int(s.get("judge_top_n") or 10))
                    fc = b.number_input("최종 후보 기본 인원", min_value=1, max_value=10, value=int(s.get("finalist_count") or 5))
                    iv = st.text_input("평판 인터뷰 대상 구분 (쉼표로 구분)",
                                       value=", ".join(s.get("site_interview_types") or []))
                    from .stage3 import site_questions
                    qs = st.text_area("현장 면담 질문 키워드 (한 줄에 하나 · '키워드 | 질문 예시')",
                                      value="\n".join(f"{k} | {q}" for k, q in site_questions(s)), height=220,
                                      help="3단계 실사 기록 '② 현장 면담'의 질문 목록이 이 순서대로 나옵니다")
                    st.markdown("**환경 분석 (자동 지표)**")
                    a, b = st.columns(2)
                    rc = a.number_input("분석 반경 (m) — 학교·학원·교습비·경쟁 업체 공통 (도시·읍면 같음)", min_value=300,
                                        max_value=10000, step=100, value=int(s.get("site_radius") or 1000))
                    b.empty()
                    dm = a.number_input("수요 '많음' 기준: 반경 내 초등학교 (곳 이상)", min_value=1, max_value=30,
                                        value=int(s.get("site_demand_elem_min") or 3))
                    cp = b.number_input("경쟁 '높음' 기준: 반경 내 학원 밀집 백분위 (이상)", min_value=1, max_value=100,
                                        value=int(s.get("site_comp_pct_min") or 70))
                    comp = st.text_input("경쟁 학습지·공부방 검색어 (쉼표로 구분)",
                                         value=", ".join(s.get("site_competitors") or ["학습지 A", "학습지 B", "학습지 C", "공부방"]))
                    if st.form_submit_button("저장", type="primary", icon=":material/save:"):
                        save_settings({"judge_top_n": int(top_n), "finalist_count": int(fc),
                                       "site_interview_types": [x.strip() for x in iv.split(",") if x.strip()],
                                       "site_questions": [x.strip() for x in qs.splitlines() if x.strip()],
                                       "site_radius": int(rc),
                                       "site_demand_elem_min": int(dm), "site_comp_pct_min": int(cp),
                                       "site_competitors": [x.strip() for x in comp.split(",") if x.strip()]})
                        st.session_state["toast"] = "저장했습니다"
                        st.rerun()

    with t3:
        with st.container(border=True):
            section(f"루브릭 · version {rubric.get('version', '?')}", "앱에서는 보기만 합니다. config/rubric.yaml을 고치면 version을 올리고 모든 회차를 재채점하세요.")
            total_w = sum(i.get("weight", 0) for i in rubric.get("items", []))
            st.dataframe([{"코드": i["code"], "하위요소": i["name"], "가치": i.get("value", ""), "문항": i.get("question"),
                           "배점": i.get("weight")} for i in rubric.get("items", [])], width="stretch", hide_index=True)
            if total_w != 100:
                st.warning(f"배점 합계가 {total_w}점입니다 (100점이어야 함).")
            with st.expander("평가 원칙"):
                for g in rubric.get("global_rules", []):
                    st.markdown(f"- {g}")

    with t4:
        round_close(s)
        past_rounds()


def api_keys_panel():
    """환경분석(3단계)용 API 키 입력 · 연결 테스트. 키는 프로젝트 폴더 밖에 저장한다."""
    if DEMO:
        st.info("데모 버전에서는 외부 API 키를 등록·사용하지 않습니다. 3단계 환경 분석에는 미리 만들어 둔 가상 지표가 들어 있습니다. "
                "(실제 운영판은 카카오 로컬·나이스·학교알리미 API로 학원·공부방 주변 학교·학원 수를 자동 조회합니다)")
        return
    keys = geo.load_keys()
    st.markdown(f'<div class="muted">3단계 환경분석에서 주소 → 좌표 변환(카카오), 학교·학원 정보(나이스), 학교별 학생 수(학교알리미) 조회에 씁니다. '
                f'키는 OneDrive 동기화·회차 보관에 섞이지 않도록 <code>{E(str(geo.KEY_FILE))}</code>에 따로 저장됩니다.</div>',
                unsafe_allow_html=True)
    st.write("")
    specs = [("kakao", "카카오 REST API 키", "developers.kakao.com > 앱 > 플랫폼 키 > REST API 키", geo.test_kakao),
             ("neis", "나이스 교육정보 개방포털 인증키", "open.neis.go.kr > 마이페이지 > 인증키", geo.test_neis),
             ("schoolinfo", "학교알리미 API 키", "schoolinfo.go.kr > 알리미 소식 > OpenAPI (학생 수)", geo.test_schoolinfo)]
    cols = st.columns(3, gap="small")
    for col, (k, label, where, tester) in zip(cols, specs):
        with col, st.container(border=True):
            cur = keys.get(k, "")
            section(label, where)
            st.markdown(f'현재 {pill("등록됨 " + geo.mask(cur), "green") if cur else pill("미등록", "gray")}',
                        unsafe_allow_html=True)
            new = st.text_input("새 키 입력", type="password", key=f"key_in_{k}", placeholder="붙여 넣기",
                                help="저장하면 기존 키를 바꿉니다. 화면에는 앞뒤 4자리만 표시됩니다.")
            a, b = st.columns(2)
            if a.button("저장", key=f"key_save_{k}", type="primary", icon=":material/save:", width="stretch"):
                if not new.strip():
                    st.session_state[f"key_test_{k}"] = (False, "새 키 입력칸에 키를 붙여 넣은 뒤 저장하세요.")
                    st.rerun()
                geo.save_keys({k: new})
                st.session_state[f"key_test_{k}"] = tester(new.strip())
                st.session_state["toast"] = f"{label}를 저장했습니다"
                st.rerun()
            if b.button("테스트", key=f"key_t_{k}", icon=":material/wifi_tethering:", width="stretch", disabled=not cur):
                with st.spinner("확인 중…"):
                    st.session_state[f"key_test_{k}"] = tester(cur)
            if cur and st.button("등록된 키 삭제", key=f"key_del_{k}", icon=":material/delete:", type="tertiary"):
                geo.save_keys({k: None})
                st.session_state.pop(f"key_test_{k}", None)
                st.rerun()
            res = st.session_state.get(f"key_test_{k}")
            if res:
                (st.success if res[0] else st.error)(res[1])
    st.caption("두 서비스 모두 무료 사용량 안에서 쓰며, 결제 수단을 등록하지 않았다면 요금이 청구되지 않습니다. "
               "환경변수 KAKAO_REST_KEY / NEIS_API_KEY / SCHOOLINFO_API_KEY가 있으면 그 값이 우선합니다.")


def _has_data():
    return any(p.name != ".gitkeep" for d in (INPUT, WORK, OUTPUT) if d.exists() for p in d.iterdir())


def round_close(s):
    if DEMO:
        st.info("데모 버전에서는 회차 마감(폴더 보관)을 실행하지 않습니다. 데이터를 처음 상태로 되돌리려면 "
                "왼쪽 아래 '데모 데이터 초기화'를 누르세요.")
        return
    with st.container(border=True):
        section("회차 마감 · 새 회차 시작",
                "이번 회차의 input·work·output 폴더를 archive/ 로 통째로 옮겨 보관하고, 빈 상태로 다음 회차를 시작합니다")
        name = f"{s.get('year', '')}_제{s.get('round_no', '')}회"
        next_label = f"{int(s.get('year') or 0) + 1}년 · 제{int(s.get('round_no') or 0) + 1}회"
        st.markdown(f"보관 위치: `archive/{name}/` (원본 공적서 포함, 삭제하지 않음) · 다음 회차: {pill(next_label, 'blue')}",
                    unsafe_allow_html=True)
        if not _has_data():
            st.markdown('<div class="muted">보관할 데이터가 없습니다. 연도·회차는 [회차 정보] 탭에서 바꾸세요.</div>', unsafe_allow_html=True)
            return
        st.warning("마감 전에 확인하세요: Claude Code 채점(/score)이 돌고 있지 않을 것, 최종 결과 보고서를 내려받아 둘 것.")
        confirm = st.text_input("확인을 위해 '마감'이라고 입력하세요", key="close_confirm")
        if st.button("회차 마감 실행", type="primary", icon=":material/inventory_2:", disabled=confirm.strip() != "마감"):
            dest = ARCHIVE / name
            k = 2
            while dest.exists():
                dest = ARCHIVE / f"{name}_{k}"
                k += 1
            for src in (INPUT, WORK, OUTPUT):
                tgt = dest / src.name
                tgt.mkdir(parents=True, exist_ok=True)
                if src.exists():
                    for item in src.iterdir():
                        if item.name != ".gitkeep":
                            shutil.move(str(item), str(tgt / item.name))
            shutil.copytree(CONFIG, dest / "config")
            ny, nr = int(s.get("year") or 0) + 1, int(s.get("round_no") or 0) + 1
            title = s.get("award_title") or "사내 Award"
            save_settings({"year": ny, "round_no": nr, "award_name": f"제{nr}회 {title}"})
            for key in ("sig", "auto_tried", "last_extract"):
                st.session_state.pop(key, None)
            st.session_state["toast"] = f"{name} 보관 완료 — 제{nr}회를 시작합니다"
            st.rerun()


def past_rounds():
    with st.container(border=True):
        section("지난 회차", "archive/ 폴더에 보관된 회차")
        dirs = sorted([p for p in ARCHIVE.iterdir() if p.is_dir()], reverse=True) if ARCHIVE.exists() else []
        if not dirs:
            st.markdown('<div class="muted">보관된 회차가 없습니다.</div>', unsafe_allow_html=True)
            return
        for p in dirs:
            final_p = p / "work" / "stages" / "final.json"
            map_p = p / "work" / "private" / "mapping.csv"
            names = {}
            if map_p.exists():
                with open(map_p, encoding="utf-8-sig") as f:
                    names = {r["접수번호"]: r.get("성명", "") for r in csv.DictReader(f)}
            winners = []
            if final_p.exists():
                with open(final_p, encoding="utf-8") as f:
                    dec = json.load(f).get("decisions", {})
                winners = [f"{names.get(k, k)}({v.get('award') or '수상'})" for k, v in dec.items() if v.get("result") == "수상"]
            n_in = sum(1 for _ in (p / "input").glob("*.doc*")) if (p / "input").exists() else 0
            a, b, c = st.columns([2, 4, 1])
            a.markdown(f"**{E(p.name)}**  \n<span class='muted'>접수 {n_in}건</span>", unsafe_allow_html=True)
            b.markdown("수상: " + (E(", ".join(winners)) if winners else "<span class='muted'>기록 없음</span>"), unsafe_allow_html=True)
            if c.button("폴더", key=f"arch_{p.name}", icon=":material/folder_open:"):
                open_folder(p)
