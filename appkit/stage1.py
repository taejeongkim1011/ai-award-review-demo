"""1단계 · 서류 필터링 (공적서 접수 → AI 3회 채점 → 종합·심사표)"""
import io
import time
from datetime import datetime
from pathlib import Path

import pandas as pd
import streamlit as st

from .core import (DEMO, INPUT, OUTPUT, PRIVATE, WATCH_SECONDS, WORK, E, ai_by_id, claude_path, jload, jsave, kpi,
                   load_results, log_tail, mapping, rank_pairs, now_str, open_folder, other_input_files, page_head, pill, read_csv,
                   report_by_file, run_progress, run_script, save_settings, score_job, section, settings, show_run,
                   snapshot, start_scoring, stop_scoring, zip_folder)

STAGE = "1단계 서류 필터링"


# ----------------------------------------------------------------------
def page_intake():
    d = snapshot()
    page_head("공적서 업로드", "Tally에서 받은 양식 워드 파일을 input 폴더에 저장하면 자동으로 전처리됩니다.", STAGE)

    last = st.session_state.get("last_extract")
    if last:
        msg = f"{last['at']} {'자동 ' if last.get('auto') else ''}전처리 {'완료' if last['ok'] else '실패'}"
        with st.expander(msg, expanded=not last["ok"]):
            st.code(last["out"] or "(출력 없음)", language=None)

    top_l, top_r = st.columns([3, 2], gap="medium")
    with top_l:
        with st.container(border=True):
            section("접수 폴더", "이 폴더에 .docx 파일을 저장하세요. 같은 이름 파일은 같은 지원자로 봅니다.")
            st.code(str(INPUT), language=None)
            b1, b2, b3 = st.columns(3)
            if b1.button("폴더 열기", icon=":material/folder_open:", width="stretch"):
                open_folder(INPUT)
            if b2.button("지금 전처리", icon=":material/play_arrow:", type="primary", width="stretch",
                         disabled=not d["files"]):
                ok, out = run_script("extract")
                st.session_state["last_extract"] = {"ok": ok, "out": out, "at": datetime.now().strftime("%H:%M:%S"), "auto": False}
                st.session_state["toast"] = "전처리 완료" if ok else "전처리 실패"
                st.rerun()
            auto = bool(d["settings"].get("auto_prep", True))
            new_auto = b3.toggle("자동 전처리", value=auto, help=f"{WATCH_SECONDS}초마다 폴더를 확인해 새 파일을 자동으로 처리합니다")
            if new_auto != auto:
                save_settings({"auto_prep": new_auto})
                st.rerun()
    with top_r:
        with st.container(border=True):
            section("직접 올리기", "폴더 대신 여기로 끌어다 놓아도 됩니다")
            ups = st.file_uploader("공적서 파일", type=["docx", "doc"], accept_multiple_files=True,
                                   label_visibility="collapsed")
            if ups and st.button("input 폴더에 저장", type="primary", width="stretch"):
                INPUT.mkdir(parents=True, exist_ok=True)
                saved, skipped = 0, []
                for u in ups:
                    dest = INPUT / Path(u.name).name
                    if dest.exists():
                        skipped.append(u.name)
                        continue
                    dest.write_bytes(u.getbuffer())
                    saved += 1
                st.session_state["toast"] = f"{saved}건 저장" + (f" · 이미 있어 건너뜀 {len(skipped)}건" if skipped else "")
                st.rerun()

    rep = report_by_file()
    rows = []
    for p in d["files"]:
        r = rep.get(p.name)
        rows.append({"상태": r["상태"] if r else "대기", "접수번호": (r or {}).get("접수번호", ""), "파일명": p.name,
                     "경고": (r or {}).get("경고", ""),
                     "받은 시각": datetime.fromtimestamp(p.stat().st_mtime).strftime("%m-%d %H:%M"),
                     "크기(KB)": round(p.stat().st_size / 1024, 1)})
    c = st.columns(4)
    kpi(c[0], "접수 파일", len(rows), "건")
    kpi(c[1], "전처리 완료", sum(r["상태"] == "완료" for r in rows), "건", accent="accent-green")
    kpi(c[2], "대기", sum(r["상태"] == "대기" for r in rows), "건",
        accent="accent-amber" if any(r["상태"] == "대기" for r in rows) else "")
    kpi(c[3], "경고·실패", sum(bool(r["경고"]) or r["상태"] == "실패" for r in rows), "건",
        accent="accent-red" if any(r["상태"] == "실패" for r in rows) else "")
    st.write("")

    with st.container(border=True):
        section("접수 목록")
        if not rows:
            st.markdown('<div class="muted">아직 접수된 파일이 없습니다. 위 폴더에 워드 파일을 넣어 주세요.</div>', unsafe_allow_html=True)
        else:
            df = pd.DataFrame(rows)
            stat_col = {"완료": "background-color:#E6F4EA;color:#1E7B3A;font-weight:600",
                        "대기": "background-color:#FFF4E0;color:#B26A00;font-weight:600",
                        "실패": "background-color:#FDECEA;color:#B3261E;font-weight:600"}
            sty = df.style.map(lambda v: stat_col.get(v, ""), subset=["상태"]) \
                          .map(lambda v: "color:#B26A00" if v else "", subset=["경고"]) \
                          .format({"크기(KB)": "{:.1f}"})
            st.dataframe(sty, hide_index=True, width="stretch", height=min(600, 38 + 35 * len(df)))
        others = other_input_files()
        if others:
            st.warning("워드가 아닌 파일은 처리하지 않습니다: " + ", ".join(others))
        st.caption("처음이라면 블라인드 원고 1~2건을 Claude Code에서 열어 이름 가림·문항 분리가 제대로 됐는지 확인하세요. "
                   "자동 가림: 성명(변형 포함)·본부·교육국명, '김민수 학생'·'지은 어머님' 같은 실명 의심 표현(○○). "
                   "가린 표현 목록은 work/private/name_check.csv, 성명을 못 읽은 건은 채점에서 빠집니다.")


# ----------------------------------------------------------------------
def page_scoring():
    d = snapshot()
    ids, n = d["ids"], d["n_runs"]
    page_head("AI 채점", "버튼을 누르면 Claude Code가 백그라운드에서 채점하고, 진행 상황이 이 화면에 자동으로 반영됩니다.", STAGE,
              help_items=["지원자 1명 × 1회차마다 새 채점자(award-scorer)를 띄워 **서로의 결과를 모른 채** 채점합니다.",
                          "중간에 끊겨도 같은 명령을 다시 실행하면 **남은 건부터** 이어집니다.",
                          "루브릭(config/rubric.yaml)을 고치면 version을 올리고 **모든 회차를 다시 채점**해야 합니다."])
    if not ids:
        st.info("먼저 공적서를 접수하고 전처리하세요.")
        return
    if d["pending"]:
        st.warning(f"전처리되지 않은 새 파일 {len(d['pending'])}건이 있습니다. 전처리 후 채점하면 함께 채점됩니다.")

    scoring_panel(ids, n)

    if d["invalid"]:
        st.error(f"형식 오류 {len(d['invalid'])}건이 work/scores/invalid/로 옮겨졌습니다. 해당 회차 /score 를 다시 실행하면 재채점됩니다: "
                 + ", ".join(d["invalid"]))

    st.write("")
    rubric_panel(d["rubric"])

    # 보조 기능은 맨 아래에 둔다 (근거 검증은 결과·출력 화면에서 종합할 때 자동 실행됨)
    vr = read_csv(WORK / "verify_report.csv")
    nf = sum(r["결과"] == "not_found" for r in vr) if vr else 0
    lm = sum(r["결과"] == "loc_mismatch" for r in vr) if vr else 0
    summary = f" · 근거 미발견 {nf}건 · 위치 불일치 {lm}건" if vr else ""
    with st.expander(f"근거 검증{summary}"):
        a, b = st.columns([3, 1], vertical_alignment="center")
        a.caption("AI가 인용한 문장이 원고에 실제로 있는지 기계적으로 대조합니다. "
                  "결과·출력 화면에서 종합할 때 자동으로 실행되며, 채점 중에는 누르지 마세요.")
        if b.button("근거 검증 실행", icon=":material/fact_check:", width="stretch"):
            show_run("verify", "근거 검증")
        if vr:
            st.dataframe(vr, width="stretch", hide_index=True, height=min(300, 38 + 35 * len(vr)))

    with st.expander("직접 실행하려면 (Claude Code 대화창)"):
        st.markdown("버튼 대신 Claude Code 대화창에 `/score 1`, `/score 2`, `/score 3` 또는 `/score`(남은 회차 전체)를 입력해도 같습니다. "
                    "**버튼 실행과 동시에 돌리지 마세요** — 같은 건을 두 번 채점하게 됩니다.")


_POLITE = [("않는다", "않습니다"), ("아니다", "아닙니다"), ("뿐이다", "뿐입니다"), ("이다", "입니다"),
           ("한다", "합니다"), ("본다", "봅니다"), ("'다", "'입니다"), ("\"다", "\"입니다")]


def polite(text):
    """화면 표시용: 문장 끝 '~다.'를 '~합니다.'체로 바꾼다.
    rubric.yaml 원문은 채점자가 그대로 읽으므로 고치지 않는다 (고치면 전 회차 재채점 필요)."""
    import re
    for a, b in _POLITE:
        text = re.sub(re.escape(a) + r"(?=\.|$)", b, text)
    return text


def rubric_table_html(items, total):
    """문항/핵심가치/코드/하위요소/배점/배점비중 표. 문항·배점비중은 문항 단위로,
    핵심가치는 같은 문항 안에서 연속으로 같은 값일 때 셀을 병합한다."""
    import html as _h
    esc = lambda v: _h.escape(str(v))
    # 문항별 묶음 (rubric.yaml 순서 유지)
    groups = []
    for it in items:
        q = it.get("question", "")
        if groups and groups[-1][0] == q:
            groups[-1][1].append(it)
        else:
            groups.append((q, [it]))

    td = "padding:8px 12px;border:1px solid rgba(128,128,128,.3);vertical-align:middle"
    th = td + ";background:rgba(128,128,128,.08);font-weight:600;text-align:center;white-space:nowrap"
    c = td + ";text-align:center"
    out = [f"<table style='width:100%;border-collapse:collapse;font-size:14px;margin:4px 0 8px'>",
           "<thead><tr>" + "".join(f"<th style='{th}'>{h}</th>" for h in
                                   ("문항", "핵심가치", "코드", "하위요소", "배점", "배점비중")) + "</tr></thead><tbody>"]
    for q, its in groups:
        q_w = sum(int(i.get("weight") or 0) for i in its)
        pct = f"{q_w / total * 100:.0f}%" if total else "-"
        # 같은 문항 안에서 핵심가치 연속 구간 길이
        spans, i = {}, 0
        while i < len(its):
            j = i
            while j + 1 < len(its) and its[j + 1].get("value") == its[i].get("value"):
                j += 1
            spans[i] = j - i + 1
            i = j + 1
        for k, it in enumerate(its):
            row = []
            if k == 0:
                row.append(f"<td rowspan='{len(its)}' style='{c};font-weight:600'>{esc(q)}번</td>")
            if k in spans:
                row.append(f"<td rowspan='{spans[k]}' style='{c}'>{esc(it.get('value', ''))}</td>")
            row.append(f"<td style='{c};white-space:nowrap'>{esc(it.get('code', ''))}</td>")
            row.append(f"<td style='{td}'>{esc(it.get('name', ''))}</td>")
            row.append(f"<td style='{c};white-space:nowrap'>{esc(it.get('weight', 0))}점</td>")
            if k == 0:
                row.append(f"<td rowspan='{len(its)}' style='{c};font-weight:600'>{pct}"
                           f"<div style='font-size:12px;font-weight:400;opacity:.7'>{q_w}점</div></td>")
            out.append("<tr>" + "".join(row) + "</tr>")
    out.append(f"<tr><td colspan='4' style='{th}'>합계</td><td style='{th}'>{total}점</td>"
               f"<td style='{th}'>100%</td></tr></tbody></table>")
    return "".join(out)


def rubric_panel(rb):
    """AI 채점자(award-scorer)가 쓰는 루브릭을 읽기 전용으로 보여준다 (config/rubric.yaml)."""
    items = rb.get("items") or []
    with st.container(border=True):
        section(f"채점 기준 (루브릭 {rb.get('version', '')})",
                "AI 채점자가 실제로 사용하는 기준입니다 · 출처: config/rubric.yaml")
        if not items:
            st.warning("config/rubric.yaml에서 평가 항목을 읽지 못했습니다.")
            return
        total = sum(int(it.get("weight") or 0) for it in items)
        st.markdown(rubric_table_html(items, total), unsafe_allow_html=True)
        st.caption(f"하위요소 {len(items)}개 × 5점 척도 · 환산점수 = (최종점수 ÷ 5) × 배점 · 합계 {total}점. "
                   "4점·2점은 각각 5·3점, 3·1점 앵커 사이 수준입니다.")

        detail_box = st.container(key="rubric-detail")  # 펼친 상세 내용은 작은 글씨 (core.py CSS)
        # 문항별 한 줄, 하위요소(A·B)를 두 열로 나란히 배치 (스크롤 줄이기)
        groups = {}
        for it in items:
            groups.setdefault(it.get("question", ""), []).append(it)
        col_of = {}
        for q, its in groups.items():
            w = sum(int(i.get("weight") or 0) for i in its)
            detail_box.markdown(f'<div class="rubric-q">{E(str(q))}번 문항 <span>{w}점</span></div>', unsafe_allow_html=True)
            cols = detail_box.columns(2, gap="small")
            for n, i in enumerate(its):
                col_of[id(i)] = cols[n % 2]
        for it in items:
            with col_of[id(it)].expander(f"{it.get('code', '')} {it.get('name', '')} · {it.get('weight', 0)}점"):
                st.markdown(f"**평가 기준** — {it.get('criterion', '')}")
                if it.get("look_for"):
                    st.markdown(f"**살펴볼 점** — {it['look_for']}")
                anchors = it.get("anchors") or {}
                rows_html = []
                for sc in (5, 4, 3, 2, 1):
                    txt = anchors.get(sc) or anchors.get(str(sc))
                    mid = not txt and sc in (4, 2)
                    txt = f"{sc + 1}점과 {sc - 1}점 사이 수준" if mid else (txt or "")
                    rows_html.append(f'<div class="anc{" mid" if mid else ""}"><b>{sc}점</b><span>{E(txt)}</span></div>')
                st.markdown(f'<div class="anc-list">{"".join(rows_html)}</div>', unsafe_allow_html=True)

        rules = rb.get("global_rules") or []
        if rules:
            with detail_box.expander("공통 채점 원칙"):
                st.markdown("\n".join(f"{i}. {polite(r)}" for i, r in enumerate(rules, 1)))


@st.fragment(run_every=10)
def scoring_panel(ids, n):
    """회차별 진행 카드 + 시작/중지 버튼. 10초마다 진행 상황을 다시 읽는다."""
    prog = run_progress(n, ids)
    job = score_job()
    running = job.get("running", False)
    exe = claude_path()

    if running:
        elapsed = int((time.time() - job.get("started_ts", time.time())) // 60)
        what = f"{job['run']}회차" if job.get("run") else "남은 회차 전체"
        with st.container(border=True):
            a, b = st.columns([4, 1])
            a.markdown(f'<span class="live"></span><b>{E(what)} 채점 진행 중</b> · {E(job.get("started", ""))} 시작 · {elapsed}분 경과'
                       f'<div class="muted">5건씩 병렬로 채점합니다. 이 화면을 닫아도 계속 진행되며, 앱(검은 창)을 꺼도 채점은 계속됩니다.</div>',
                       unsafe_allow_html=True)
            if b.button("채점 중지", icon=":material/stop_circle:", width="stretch"):
                stop_scoring()
                st.session_state["toast"] = "채점을 중지했습니다. 다시 시작하면 남은 건부터 이어집니다"
                st.rerun()
    elif job.get("log") and not job.get("seen"):
        tail = log_tail(job["log"], 12)
        with st.expander(f"마지막 채점 작업 기록 ({job.get('started', '')}{' · 중지됨' if job.get('stopped') else ''})"):
            st.code(tail or "(출력 없음)", language=None)

    cols = st.columns(n, gap="medium")
    for r in range(1, n + 1):
        dn = len(prog[r]["done"])
        full = dn == len(ids)
        this_running = running and job.get("run") in (r, None)
        with cols[r - 1]:
            with st.container(border=True):
                status = "완료" if full else ("채점 중" if this_running else ("일부 완료" if dn else "대기"))
                color = {"완료": "green", "채점 중": "blue", "일부 완료": "amber", "대기": "gray"}[status]
                st.markdown(f'<div style="display:flex;justify-content:space-between;align-items:center">'
                            f'<div class="section-title" style="margin:0">{r}회차</div>{pill(status, color)}</div>'
                            f'<div class="kpi-value">{dn}<span class="kpi-unit">/ {len(ids)}건</span></div>'
                            f'<div class="run-bar {"full" if full else ""}" style="margin:.5rem 0 .8rem"><div style="width:{dn / len(ids) * 100:.0f}%"></div></div>',
                            unsafe_allow_html=True)
                label = "다시 이어서 채점" if dn and not full else f"{r}회차 채점 시작"
                if st.button(label, key=f"start_{r}", icon=":material/play_arrow:", type="primary" if not full else "secondary",
                             width="stretch", disabled=full or running or not exe):
                    ok, msg = start_scoring(r)
                    st.session_state["toast"] = msg
                    st.rerun()
                if prog[r]["missing"] and dn:
                    with st.expander(f"미완료 {len(prog[r]['missing'])}건"):
                        st.write(", ".join(prog[r]["missing"]))

    remaining = sum(len(prog[r]["missing"]) for r in prog)
    a, b = st.columns([3, 1])
    a.markdown(f'<div class="muted" style="padding-top:.5rem">남은 채점 {remaining}건 (지원자 × 회차). '
               f'중간에 멈춰도 다시 시작하면 남은 건부터 이어집니다.</div>', unsafe_allow_html=True)
    if b.button("남은 회차 모두 채점", icon=":material/fast_forward:", width="stretch",
                disabled=running or not remaining or not exe):
        ok, msg = start_scoring(None)
        st.session_state["toast"] = msg
        st.rerun()
    if DEMO:
        st.info("데모 버전: 가상 공적서 12건 × 3회 채점 결과가 미리 들어 있습니다. 실제 운영판에서는 이 버튼이 "
                "Claude Code(`claude -p \"/score N\"`)를 백그라운드로 실행해 지원자 1명 × 1회차마다 독립 채점합니다.")
    elif not exe:
        st.warning("이 PC에서 Claude Code CLI(claude)를 찾지 못했습니다. Claude Code 대화창에서 `/score 1` 처럼 직접 입력해 실행하세요.")


# ----------------------------------------------------------------------
# 서류심사 대상자 선정: AI 공적서 필터링 + 영업성적(정량) P/F → 자동 선정 → 담당자 조정(사유 필수) → 2단계로 전달
# 저장: work/stages/quant.json(영업성적 P/F) · shortlist.json(확정 명단·조정·이력, 2단계가 읽음)
# ----------------------------------------------------------------------
QUANT_OPTS = ["미확인", "P", "F"]
_PF_ALIAS = {"P": "P", "PASS": "P", "통과": "P", "적합": "P", "O": "P", "○": "P",
             "F": "F", "FAIL": "F", "미통과": "F", "부적합": "F", "X": "F", "×": "F"}


def ai_rule(s):
    """settings.yaml의 1차 통과 기준 → ('top', N) / ('score', 점수). 미설정이면 상위 20명."""
    if s.get("shortlist_size"):
        return "top", int(s["shortlist_size"])
    if s.get("cutoff_score") is not None and s.get("cutoff_score") != "":
        return "score", float(s["cutoff_score"])
    return "top", 20


def ai_pass_ids(ai, rule):
    scored = sorted([r for r in ai.values() if r.get("total") is not None], key=lambda r: -r["total"])
    mode, v = rule
    if mode == "top":
        if not scored:
            return set()
        line = scored[min(int(v), len(scored)) - 1]["total"]  # N위와 동점자는 함께 통과
        return {r["id"] for r in scored if r["total"] >= line}
    return {r["id"] for r in scored if r["total"] >= v}


def page_selection():
    s = settings()
    ai = ai_by_id()
    page_head("서류심사 대상자 선정",
              "AI 공적서 필터링과 영업성적 기준을 모두 통과한 지원자를 자동 선정하고, 담당자 의견으로 조정해 확정합니다.", STAGE,
              help_items=["**자동 선정** = AI 기준 통과 **그리고** 영업성적 P",
                          "담당자가 추가·제외한 건은 **사유를 반드시** 적어야 저장되며, 이력이 남습니다.",
                          "여기서 **확정한 명단**이 2단계 심사위원 심사 대상으로 넘어갑니다.",
                          "AI 3회 채점이 끝나기 전 결과로 선정하면, 3회차 후 순위가 바뀔 수 있습니다."])
    if not ai:
        st.info("AI 결과(종합)가 아직 없습니다. 'AI 결과·출력'에서 종합·심사표 생성을 먼저 실행하세요.")
        return

    sl = jload("shortlist.json", {})
    quant = jload("quant.json", {}).get("results", {})
    rule = ai_rule(s)
    ai_ok = ai_pass_ids(ai, rule)
    auto = {cid for cid in ai_ok if quant.get(cid) == "P"}
    saved = set(sl.get("ids", []))
    if any("채점 미완료" in r.get("review", []) for r in ai.values()):
        st.warning("일부 지원자의 AI 채점이 끝나지 않았습니다 (3회 중 일부만 반영). 3회차 채점·종합 후 선정하는 것을 권장합니다.")

    c = st.columns(4)
    kpi(c[0], "AI 기준 통과", len(ai_ok), "명", f"{'상위 %d명' % rule[1] if rule[0] == 'top' else '%g점 이상' % rule[1]}")
    n_unk = sum(1 for cid in ai if quant.get(cid) not in ("P", "F"))
    kpi(c[1], "영업성적 P", sum(1 for v in quant.values() if v == "P"), "명",
        f"미확인 {n_unk}명" if n_unk else "전원 입력됨", accent="accent-amber" if n_unk else "")
    kpi(c[2], "자동 선정", len(auto), "명", "AI 통과 + 영업성적 P")
    n_adj = len(sl.get("adjust", {}))
    kpi(c[3], "확정 명단", len(saved), "명", f"담당자 조정 {n_adj}명" if saved else "아직 확정 전",
        accent="accent-green" if saved else "")
    st.write("")

    t1, t2, t3 = st.tabs(["① 선정 기준 · 영업성적", "② 대상자 선정 · 조정", "③ 조정 이력"])
    with t1:
        sel_criteria(s, ai, quant, rule)
    with t2:
        sel_adjust(ai, quant, ai_ok, auto, sl)
    with t3:
        hist = sl.get("history", [])
        if not hist:
            st.markdown('<div class="muted">아직 조정 이력이 없습니다.</div>', unsafe_allow_html=True)
        else:
            st.dataframe(pd.DataFrame(list(reversed(hist))), hide_index=True, width="stretch")


def sel_criteria(s, ai, quant, rule):
    with st.container(border=True):
        section("AI 공적서 필터링 기준", "AI 총점 기준입니다. 저장하면 심사표의 진출·경계 구분 기준(설정)도 함께 바뀝니다.")
        a, b, c = st.columns([2, 2, 1], vertical_alignment="bottom")
        mode = a.radio("기준 방식", ["상위 N명", "기준 점수 이상"], horizontal=True,
                       index=0 if rule[0] == "top" else 1, key="sel_mode")
        if mode == "상위 N명":
            v = b.number_input("인원 (N위 동점자 포함)", min_value=1, max_value=max(1, len(ai)),
                               value=int(rule[1]) if rule[0] == "top" else 20, step=1, key="sel_n")
        else:
            v = b.number_input("기준 점수 (100점 만점)", min_value=0.0, max_value=100.0,
                               value=float(rule[1]) if rule[0] == "score" else 60.0, step=1.0, key="sel_score")
        if c.button("기준 저장", icon=":material/save:", width="stretch"):
            save_settings({"shortlist_size": int(v), "cutoff_score": None} if mode == "상위 N명"
                          else {"shortlist_size": None, "cutoff_score": float(v)})
            st.session_state["toast"] = "AI 기준을 저장했습니다 (심사표 구분은 '종합·심사표 생성'을 다시 하면 반영)"
            st.rerun()

    with st.container(border=True):
        section("영업성적 (정량) P/F", "기준점 이상이면 P, 미만이면 F. 표에서 직접 고르거나 엑셀로 한 번에 입력합니다.")
        show_names = st.toggle("성명·소속 표시", key="q_names")
        mp = mapping() if show_names else {}
        ordered = sorted(ai.values(), key=lambda r: (r.get("rank") is None, r.get("rank") or 0))
        rows = []
        for r in ordered:
            row = {"AI 순위": r.get("rank"), "접수번호": r["id"]}
            if show_names:
                m = mp.get(r["id"], {})
                row.update({"성명": m.get("성명", ""), "소속": " ".join(x for x in (m.get("소속2", ""), m.get("소속3", "")) if x)})
            row.update({"AI 총점": r.get("total"), "영업성적": quant.get(r["id"]) or "미확인"})
            rows.append(row)
        df = pd.DataFrame(rows)
        ed = st.data_editor(df, hide_index=True, width="stretch", height=min(460, 38 + 35 * len(df)),
                            disabled=[c for c in df.columns if c != "영업성적"], key="q_editor",
                            column_config={"영업성적": st.column_config.SelectboxColumn("영업성적", options=QUANT_OPTS, required=True),
                                           "AI 총점": st.column_config.NumberColumn(format="%.1f")})
        new = {r["접수번호"]: r["영업성적"] for _, r in ed.iterrows() if r["영업성적"] in ("P", "F")}
        changed = new != {k: v for k, v in quant.items() if v in ("P", "F")}
        a, b = st.columns([3, 1])
        if changed:
            a.markdown(pill("저장하지 않은 변경 있음", "amber"), unsafe_allow_html=True)
        if b.button("영업성적 저장", type="primary", icon=":material/save:", width="stretch", disabled=not changed):
            jsave("quant.json", {"results": new, "updated": now_str()})
            st.session_state.pop("q_editor", None)
            st.session_state["toast"] = f"영업성적 저장 · P {sum(v == 'P' for v in new.values())}명 / F {sum(v == 'F' for v in new.values())}명"
            st.rerun()

        with st.expander("엑셀로 한 번에 입력"):
            st.caption("'접수번호'와 '영업성적'(P 또는 F) 두 열이 있는 엑셀을 올리면 표에 덮어씁니다. 통과/미통과, Pass/Fail, O/X도 인식합니다.")
            tmpl = io.BytesIO()
            pd.DataFrame([{"접수번호": r["id"], "영업성적": quant.get(r["id"], "")} for r in ordered]).to_excel(tmpl, index=False)
            st.download_button("입력 양식 내려받기 (.xlsx)", tmpl.getvalue(), "영업성적_입력양식.xlsx", icon=":material/download:")
            up = st.file_uploader("영업성적 엑셀", type=["xlsx", "xls", "csv"], label_visibility="collapsed", key="q_upload")
            if up is not None:
                try:
                    xdf = pd.read_csv(up, dtype=str) if up.name.lower().endswith(".csv") else pd.read_excel(up, dtype=str)
                    col_id = next(c for c in xdf.columns if "접수" in str(c))
                    col_v = next(c for c in xdf.columns if any(k in str(c) for k in ("영업", "정량", "P/F", "결과")))
                except Exception:
                    st.error("'접수번호'와 '영업성적' 열을 찾지 못했습니다. 입력 양식을 내려받아 사용하세요.")
                else:
                    got, bad = {}, []
                    for _, r in xdf.iterrows():
                        cid = str(r[col_id]).strip()
                        val = _PF_ALIAS.get(str(r[col_v]).strip().upper()) if pd.notna(r[col_v]) else None
                        if cid in ai and val:
                            got[cid] = val
                        elif cid and cid != "nan" and cid not in ai:
                            bad.append(cid)
                    st.markdown(f"인식 {pill(f'{len(got)}명', 'blue')}" + (f" {pill(f'없는 접수번호 {len(bad)}건', 'amber')}" if bad else ""),
                                unsafe_allow_html=True)
                    if st.button("엑셀 내용으로 저장", type="primary", disabled=not got):
                        merged = {**{k: v for k, v in quant.items() if v in ("P", "F")}, **got}
                        jsave("quant.json", {"results": merged, "updated": now_str()})
                        st.session_state.pop("q_editor", None)
                        st.session_state["toast"] = f"엑셀에서 영업성적 {len(got)}명 반영"
                        st.rerun()


def sel_adjust(ai, quant, ai_ok, auto, sl):
    saved = set(sl.get("ids", []))
    prev_adj = sl.get("adjust", {})
    base = saved if sl.get("ids") else auto
    show_names = st.toggle("성명·소속 표시", key="sel_names")
    only = st.toggle("선정·조정 대상만 보기", key="sel_only")
    mp = mapping() if show_names else {}
    ordered = sorted(ai.values(), key=lambda r: (r.get("rank") is None, r.get("rank") or 0))
    rows = []
    for r in ordered:
        cid = r["id"]
        is_auto = cid in auto
        if only and not (cid in base or is_auto):
            continue
        row = {"선정": cid in base, "AI 순위": r.get("rank"), "접수번호": cid}
        if show_names:
            m = mp.get(cid, {})
            row.update({"성명": m.get("성명", ""), "소속": " ".join(x for x in (m.get("소속2", ""), m.get("소속3", "")) if x)})
        row.update({"AI 총점": r.get("total"),
                    "AI 기준": "통과" if cid in ai_ok else ("채점 없음" if r.get("total") is None else "미달"),
                    "영업성적": quant.get(cid) or "미확인",
                    "자동 판정": "선정" if is_auto else "-",
                    "조정": {"추가": "담당자 추가", "제외": "담당자 제외"}.get(prev_adj.get(cid, {}).get("action"), "")})
        rows.append(row)
    df = pd.DataFrame(rows)
    st.caption("체크를 바꾸면 자동 판정과 다른 건이 '담당자 조정'이 되고, 표 아래에 사유 입력칸이 나타납니다.")
    ed = st.data_editor(df, hide_index=True, width="stretch", height=min(560, 38 + 35 * len(df)), key="sel_editor",
                        disabled=[c for c in df.columns if c != "선정"],
                        column_config={"선정": st.column_config.CheckboxColumn("선정", width="small"),
                                       "AI 총점": st.column_config.ProgressColumn("AI 총점", min_value=0, max_value=100, format="%.1f")})

    # 표에 안 보이는 행(필터)은 기존 선택 유지
    picked = (base - set(ed["접수번호"])) | set(ed.loc[ed["선정"], "접수번호"])
    adds = sorted(picked - auto, key=lambda x: ai[x].get("rank") or 999)
    drops = sorted(auto - picked, key=lambda x: ai[x].get("rank") or 999)

    reason = {}
    if adds or drops:
        with st.container(border=True):
            section("담당자 조정 사유", "조정한 지원자마다 의견을 적어 주세요. 비어 있으면 확정할 수 없습니다.")
            for cid in adds + drops:
                act = "추가" if cid in adds else "제외"
                r = ai.get(cid, {})
                why = ("AI 기준 " + ("통과" if cid in ai_ok else "미달") + f" · 영업성적 {quant.get(cid) or '미확인'}")
                old = prev_adj.get(cid, {})
                key = f"rs_{cid}"
                if key not in st.session_state:
                    st.session_state[key] = old.get("reason", "") if old.get("action") == act else ""
                a, b = st.columns([1.3, 3], vertical_alignment="center")
                a.markdown(f'{pill("추가" if act == "추가" else "제외", "green" if act == "추가" else "red")} <b>{E(cid)}</b>'
                           f'<div class="muted" style="font-size:.8rem">AI {r.get("rank") or "-"}위 · {why}</div>',
                           unsafe_allow_html=True)
                reason[cid] = b.text_input(f"{cid} 사유", key=key, label_visibility="collapsed",
                                           placeholder=f"{act} 사유 (담당자 의견)").strip()
    missing = [cid for cid in adds + drops if not reason.get(cid)]

    with st.container(border=True):
        a, b = st.columns([3, 1], vertical_alignment="center")
        a.markdown(f'확정 예정 {pill(f"{len(picked)}명", "blue")} '
                   f'자동 {pill(f"{len(auto & picked)}명", "gray")} '
                   f'담당자 추가 {pill(f"{len(adds)}명", "green" if adds else "gray")} '
                   f'담당자 제외 {pill(f"{len(drops)}명", "red" if drops else "gray")}'
                   + (f' {pill("저장된 명단과 다름", "amber")}' if sl.get("ids") and picked != saved else ""),
                   unsafe_allow_html=True)
        if adds or drops:
            a.caption("추가: " + (", ".join(adds) or "-") + "  ·  제외: " + (", ".join(drops) or "-"))
        if missing:
            st.warning("사유가 비어 있는 조정 건이 있습니다: " + ", ".join(missing))
        if "sel_who" not in st.session_state:
            st.session_state["sel_who"] = sl.get("by", "")
        who = b.text_input("담당자", placeholder="이름", key="sel_who")
        if st.button("서류심사 대상자 확정 → 2단계로 전달", type="primary", icon=":material/how_to_reg:", width="stretch",
                     disabled=not picked or bool(missing) or not who.strip()):
            at = now_str()
            adjust, hist = {}, list(sl.get("history", []))
            for cid in adds + drops:
                act = "추가" if cid in adds else "제외"
                rs = reason.get(cid, "")
                old = prev_adj.get(cid)
                adjust[cid] = {"action": act, "reason": rs, "by": old["by"] if old and old["action"] == act and old["reason"] == rs else who.strip(),
                               "at": old["at"] if old and old["action"] == act and old["reason"] == rs else at}
                if not old or old["action"] != act or old["reason"] != rs:
                    hist.append({"일시": at, "담당자": who.strip(), "접수번호": cid, "조정": act, "사유": rs})
            for cid in set(prev_adj) - set(adjust):
                hist.append({"일시": at, "담당자": who.strip(), "접수번호": cid, "조정": f"{prev_adj[cid]['action']} 취소", "사유": ""})
            ranks = jload("judge_ranks.json", {})
            ranked = {cid for j in ranks.values() for _, cid in rank_pairs(j)} | \
                     {v for j in ranks.values() for v in j.get("selected", [])}
            dropped = sorted(ranked - picked)
            order = sorted(picked, key=lambda x: (ai[x].get("rank") is None, ai[x].get("rank") or 0))
            jsave("shortlist.json", {"ids": order, "updated": at, "by": who.strip(), "auto": sorted(auto),
                                     "rule": {"ai": list(ai_rule(settings())), "quant": "영업성적 P"},
                                     "adjust": adjust, "history": hist})
            st.session_state.pop("sel_editor", None)
            for k in [k for k in st.session_state if str(k).startswith("rs_")]:
                st.session_state.pop(k, None)
            st.session_state["toast"] = (f"서류심사 대상자 {len(order)}명 확정 (담당자 조정 {len(adjust)}명)"
                                         + (f" · 이미 순위가 입력된 {', '.join(dropped)} 제외됨" if dropped else ""))
            st.rerun()


# ----------------------------------------------------------------------
def page_results():
    d = snapshot()
    s, ids, prog = d["settings"], d["ids"], d["prog"]
    page_head("AI 결과·출력", "검증·종합 후 순위와 근거를 확인하고, 심사위원용 인쇄물을 내려받습니다.", STAGE)

    left, right = st.columns([3, 2], gap="medium")
    with left:
        with st.container(border=True):
            section("1차 커트라인", "바꾼 뒤 '종합·심사표 생성'을 다시 실행하면 반영됩니다 (재채점 불필요)")
            mode_opts = ["상위 N명", "기준 점수", "미설정"]
            cur_mode = 0 if s.get("shortlist_size") else (1 if s.get("cutoff_score") is not None else 2)
            mode = st.segmented_control("방식", mode_opts, default=mode_opts[cur_mode], label_visibility="collapsed") or mode_opts[cur_mode]
            c1, c2, c3 = st.columns(3)
            n_val = c1.number_input("진출 인원 N", min_value=1, value=int(s.get("shortlist_size") or 20), disabled=mode != "상위 N명")
            s_val = c2.number_input("기준 점수", min_value=0.0, max_value=100.0, step=1.0,
                                    value=float(s.get("cutoff_score") or 70), disabled=mode != "기준 점수")
            margin = c3.number_input("경계 구간 ±", min_value=0.0, step=1.0, value=float(s.get("borderline_margin") or 0))
            if st.button("커트라인 저장", icon=":material/save:"):
                save_settings({
                    "shortlist_size": int(n_val) if mode == "상위 N명" else None,
                    "cutoff_score": (int(s_val) if s_val == int(s_val) else s_val) if mode == "기준 점수" else None,
                    "borderline_margin": int(margin) if margin == int(margin) else margin,
                })
                st.session_state["toast"] = "커트라인을 저장했습니다"
                st.rerun()
    with right:
        with st.container(border=True):
            section("종합·심사표 생성", "근거 검증 → 3회 종합 → 심사표·원문 사본 출력")
            all_done = bool(ids) and all(not prog[r]["missing"] for r in prog)
            if ids and not all_done:
                st.markdown(pill("채점 미완료 회차 있음", "amber") + '<div class="muted">지금 실행하면 일부가 "채점 미완료"로 표시됩니다.</div>',
                            unsafe_allow_html=True)
            if st.button("종합·심사표 생성", icon=":material/rocket_launch:", type="primary", width="stretch", disabled=not ids):
                if show_run("verify", "근거 검증") and show_run("aggregate", "종합"):
                    show_run("make_sheets", "심사표 출력")
                d["results"] = load_results()

    results = d["results"]
    if not results:
        st.info("아직 종합 결과가 없습니다.")
        downloads()
        return

    rows = results["results"]
    scored = [r for r in rows if r.get("total") is not None]
    need = [r for r in scored if r.get("review")]
    tiers = {t: sum(r.get("tier") == t for r in scored) for t in ("진출", "경계", "미진출")}
    st.write("")
    c = st.columns(5)
    kpi(c[0], "산출 인원", len(scored), "명")
    kpi(c[1], "커트라인", results.get("cutoff") if results.get("cutoff") is not None else "미설정", "점" if results.get("cutoff") is not None else "")
    kpi(c[2], "진출", tiers["진출"], "명", accent="accent-green")
    kpi(c[3], "경계 (사람 검토)", tiers["경계"], "명", accent="accent-amber" if tiers["경계"] else "")
    kpi(c[4], "검토 필요", len(need), "명", accent="accent-red" if need else "")

    reasons = {}
    for r in need:
        for k in r["review"]:
            reasons[k] = reasons.get(k, 0) + 1
    if reasons:
        st.markdown('<div style="margin:.8rem 0 .2rem" class="muted">검토 사유</div>' +
                    "".join(pill(f"{k} {v}건", "red" if k in ("근거 미발견", "지시문 의심", "루브릭 버전 혼재") else "amber")
                            for k, v in sorted(reasons.items(), key=lambda x: -x[1])), unsafe_allow_html=True)

    st.write("")
    tab_list, tab_detail, tab_diag = st.tabs(["순위표", "지원자 상세", "진단 지표"])

    with tab_list:
        f1, f2, f3 = st.columns([2, 1, 1])
        tier_f = f1.multiselect("구분 필터", ["진출", "경계", "미진출", "-"], default=[], placeholder="전체 구분")
        only_review = f2.toggle("검토 필요만")
        show_names = f3.toggle("성명·소속 표시")
        mp = {r["접수번호"]: r for r in read_csv(PRIVATE / "mapping.csv")} if show_names else {}
        table = []
        for r in rows:
            if tier_f and r.get("tier", "-") not in tier_f:
                continue
            if only_review and not r.get("review"):
                continue
            row = {"순위": r.get("rank", None), "접수번호": r["id"]}
            if show_names:
                m = mp.get(r["id"], {})
                row.update({"성명": m.get("성명", ""), "본부": m.get("소속2", ""), "교육국": m.get("소속3", "")})
            row.update({"총점": r.get("total"), "구분": r.get("tier", "채점 없음")})
            for it in r.get("items", []):
                row[it["code"]] = it["final"]
            row["검토 사유"] = ", ".join(r.get("review", []))
            table.append(row)
        if table:
            df = pd.DataFrame(table)
            tier_css = {"진출": "background-color:#E6F4EA;color:#1E7B3A;font-weight:600",
                        "경계": "background-color:#FFF4E0;color:#B26A00;font-weight:600",
                        "미진출": "color:#5B6474"}
            sty = df.style.map(lambda v: tier_css.get(v, ""), subset=["구분"]) \
                          .map(lambda v: "color:#B3261E" if v else "", subset=["검토 사유"]) \
                          .format(precision=1, na_rep="-")
            st.dataframe(sty, hide_index=True, width="stretch", height=min(640, 38 + 35 * len(df)),
                         column_config={"총점": st.column_config.ProgressColumn("총점", min_value=0, max_value=100, format="%.1f"),
                                        "순위": st.column_config.NumberColumn("순위", width="small")})
        else:
            st.markdown('<div class="muted">조건에 맞는 지원자가 없습니다.</div>', unsafe_allow_html=True)

    with tab_detail:
        detail(rows, s)

    with tab_diag:
        diag = results.get("diagnostics", {})
        notes = {"분량-점수 순위상관": "0.6 이상이면 '길게 쓴 공적서가 유리'한 편향 의심",
                 "하위요소 평균 회차 편차": "작을수록 안정적 (0.5 이하 권장)",
                 "편차 기준 이상 비율": "20%를 넘으면 앵커 문구가 모호하다는 신호",
                 "커트라인": "settings.yaml / 이 화면에서 설정"}
        dc = st.columns(len(diag) or 1)
        for i, (k, v) in enumerate(diag.items()):
            kpi(dc[i], k, v, sub=notes.get(k, ""))

    st.write("")
    downloads()


def detail(rows, s):
    ids = [r["id"] for r in rows]
    pick_id = st.selectbox("접수번호", ids, index=0 if ids else None, placeholder="선택하세요")
    if not pick_id:
        return
    r = next(x for x in rows if x["id"] == pick_id)
    left, right = st.columns([1, 3], gap="medium")
    with left:
        tier = r.get("tier", "채점 없음")
        st.markdown(f'<div class="score-hero"><div class="lbl">접수번호 {E(pick_id)}</div>'
                    f'<div class="big">{E(str(r.get("total") if r.get("total") is not None else "-"))}<span style="font-size:1rem;opacity:.8"> / 100</span></div>'
                    f'<div class="lbl">순위 {E(str(r.get("rank", "-")))} · {E(tier if tier != "-" else "커트라인 미설정")}</div></div>',
                    unsafe_allow_html=True)
        if r.get("review"):
            st.markdown('<div style="margin-top:.8rem" class="muted">검토 사유</div>' +
                        "".join(pill(x, "red") for x in r["review"]), unsafe_allow_html=True)
    with right:
        with st.container(border=True):
            if r.get("overall"):
                st.markdown(f'<div class="muted">AI 한 줄 요약</div><div style="font-size:.95rem;margin:.2rem 0 .4rem">{E(r["overall"])}</div>',
                            unsafe_allow_html=True)
            if r.get("flags"):
                st.markdown('<div class="muted" style="margin-top:.4rem">플래그</div>' +
                            "".join(f'<div style="font-size:.85rem;color:#B26A00">• {E(f)}</div>' for f in r["flags"]),
                            unsafe_allow_html=True)

    items = r.get("items", [])
    if not items:
        return
    dev = s.get("deviation_flag", 2)
    head = '<div class="item-row head"><div>코드</div><div>하위요소</div><div>회차별 점수</div><div>최종</div><div>환산 / 배점</div></div>'
    body = ""
    for it in items:
        runs = "".join(f'<span class="sc sc{int(v)}">{int(v)}</span>' for v in it["scores"].values())
        warn = f' {pill("편차 " + str(it["spread"]), "amber")}' if it["spread"] >= dev else ""
        pct = it["converted"] / it["weight"] * 100 if it["weight"] else 0
        body += (f'<div class="item-row"><div class="code">{E(it["code"])}</div><div>{E(it["name"])}{warn}</div>'
                 f'<div>{runs}</div><div class="final">{E(str(it["final"]))}</div>'
                 f'<div><div style="font-size:.8rem">{it["converted"]} / {it["weight"]}</div><div class="wbar"><div style="width:{pct:.0f}%"></div></div></div></div>')
    st.write("")
    with st.container(border=True):
        st.markdown(head + body, unsafe_allow_html=True)

    st.write("")
    section("하위요소별 근거")
    mark = {"ok": pill("원문 확인", "green"), "loc_mismatch": pill("위치 불일치", "amber"), "not_found": pill("원문 미발견", "red")}
    for it in items:
        rep = it["rep"]
        with st.expander(f"{it['code']} {it['name']} — 최종 {it['final']}점 (대표: {it['rep_run']}회차)"):
            if rep.get("level"):
                st.markdown(f'<div class="muted">{E(rep["level"])}</div>', unsafe_allow_html=True)
            for ev in rep.get("evidence", []):
                st.markdown(f'<div class="quote"><span class="loc">{E(ev.get("loc", ""))}</span>“{E(ev.get("quote", ""))}” '
                            f'{mark.get(ev.get("verified"), "")}</div>', unsafe_allow_html=True)
            if not rep.get("evidence"):
                st.markdown('<div class="muted">근거 문장 없음 (1점)</div>', unsafe_allow_html=True)
            st.markdown(f'<div style="margin-top:.5rem;font-size:.9rem"><b>판단 이유</b> {E(rep.get("rationale", ""))}</div>'
                        + (f'<div style="font-size:.9rem;margin-top:.25rem"><b>보완점</b> {E(rep["gap"])}</div>' if rep.get("gap") else ""),
                        unsafe_allow_html=True)
            for k, o in it.get("others", {}).items():
                st.markdown(f'<div class="muted" style="margin-top:.3rem"><span class="sc sc{int(o["score"])}">{int(o["score"])}</span>'
                            f'{k}회차 — {E(o["rationale"])}</div>', unsafe_allow_html=True)


def downloads():
    with st.container(border=True):
        section("출력물 내려받기", f"폴더: {OUTPUT}")
        items = [("종합결과.xlsx", OUTPUT / "종합결과.xlsx", "운영자용 순위·검토 목록", ":material/table_chart:"),
                 ("심사표_전체.docx", OUTPUT / "심사표_전체.docx", "종합 1쪽 + 전원 심사표", ":material/print:"),
                 ("채점가이드.docx", OUTPUT / "채점가이드.docx", "심사위원용 루브릭 요약", ":material/menu_book:")]
        folders = [("심사표", "지원자별 심사표"), ("원문", "접수번호 기입 원문 사본"), ("선채점용", "AI 점수 가린 선채점표")]
        any_out = False
        c = st.columns(3)
        for i, (label, p, sub, icon) in enumerate(items):
            with c[i]:
                if p.exists():
                    any_out = True
                    st.download_button(label, p.read_bytes(), file_name=p.name, icon=icon, width="stretch")
                    st.caption(sub)
        c = st.columns(3)
        for i, (sub, desc) in enumerate(folders):
            dd = OUTPUT / sub
            with c[i]:
                if dd.exists() and any(dd.iterdir()):
                    any_out = True
                    n = sum(1 for _ in dd.glob("*.docx"))
                    st.download_button(f"{sub} ({n}건) zip", zip_folder(dd), file_name=f"{sub}.zip",
                                       icon=":material/folder_zip:", width="stretch")
                    st.caption(desc)
        if not any_out:
            st.markdown('<div class="muted">아직 출력물이 없습니다.</div>', unsafe_allow_html=True)
        elif st.button("output 폴더 열기", icon=":material/folder_open:"):
            open_folder(OUTPUT)
