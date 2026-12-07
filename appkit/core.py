"""공통: 경로, 설정·데이터 저장, 스타일, 화면 조각, 폴더 감시."""
import csv
import html
import io
import json
import os
import re
import statistics
import subprocess
import sys
import time
import zipfile
from datetime import datetime
from pathlib import Path

import streamlit as st
import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config"
INPUT = ROOT / "input"
WORK = ROOT / "work"
OUTPUT = ROOT / "output"
SCRIPTS = ROOT / "scripts"
BLIND = WORK / "blind"
SCORES = WORK / "scores"
PRIVATE = WORK / "private"
EXTRACTED = WORK / "extracted"
STAGES = WORK / "stages"          # 2~4단계 입력 데이터 (심사위원·현장실사·최종결정)
ARCHIVE = ROOT / "archive"        # 지난 회차 보관

WATCH_SECONDS = 5
SETTLE_SECONDS = 3

E = html.escape

# ======================================================================
# 데모 모드: demo/seed 폴더가 있으면 켜진다 (환경변수 BONGAM_DEMO=0 으로 끌 수 있음)
#   - 가상 지원자 데이터(demo/seed)를 input·work·output으로 복원해 보여 준다
#   - AI 채점(claude CLI)·AI 요약·외부 API·폴더 열기·회차 마감은 실행하지 않는다
# ======================================================================
DEMO_SEED = ROOT / "demo" / "seed"
DEMO = DEMO_SEED.is_dir() and os.environ.get("BONGAM_DEMO", "1") != "0"
DEMO_MSG = "데모 버전에서는 실행하지 않는 기능입니다 (미리 만들어 둔 가상 결과를 보여 줍니다)."


def demo_restore():
    """demo/seed의 가상 데이터로 input·work·output·config/settings.yaml을 되돌린다."""
    import shutil
    for name in ("input", "work", "output"):
        dst = ROOT / name
        if dst.exists():
            shutil.rmtree(dst)
        src = DEMO_SEED / name
        if src.exists():
            shutil.copytree(src, dst)
        else:
            dst.mkdir(parents=True, exist_ok=True)
    if (DEMO_SEED / "settings.yaml").exists():
        shutil.copy2(DEMO_SEED / "settings.yaml", CONFIG / "settings.yaml")


def demo_ensure():
    """앱 시작 시 데이터가 비어 있으면 가상 데이터를 채운다 (Streamlit Cloud는 재시작마다 초기 상태)."""
    if DEMO and not (WORK / "results.json").exists():
        demo_restore()


# ======================================================================
# 설정
# ======================================================================
def load_yaml(name):
    with open(CONFIG / name, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def settings():
    return load_yaml("settings.yaml")


def award_name(s=None):
    s = s or settings()
    if s.get("round_no"):
        return f"제{s['round_no']}회 {s.get('award_title') or '사내 Award'}"
    return s.get("award_name") or "사내 Award"


def fmt_yaml_value(v):
    if v is None or v == "":
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, (list, tuple)):
        return json.dumps(list(v), ensure_ascii=False)
    return '"' + str(v).replace('"', '\\"') + '"'


def save_settings(updates):
    """settings.yaml의 주석을 보존하면서 값만 바꾼다."""
    path = CONFIG / "settings.yaml"
    text = path.read_text(encoding="utf-8")
    for key, val in updates.items():
        pat = re.compile(rf"^({re.escape(key)}:)[ \t]*((?:\"[^\"\n]*\"|\[[^\]\n]*\]|[^#\n])*?)([ \t]*#.*)?$", re.M)
        new = fmt_yaml_value(val)

        def repl(m, new=new):
            comment = m.group(3) or ""
            head = f"{m.group(1)} {new}".rstrip() if new else m.group(1)
            if comment:
                head = head.ljust(max(len(head) + 1, 28)) + comment.strip()
            return head
        if pat.search(text):
            text = pat.sub(repl, text, count=1)
        else:
            text = text.rstrip("\n") + f"\n{key}: {new}\n"
    path.write_text(text, encoding="utf-8")


# ======================================================================
# 데이터
# ======================================================================
def read_csv(path):
    if not path.exists():
        return []
    with open(path, encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def jload(name, default):
    p = STAGES / name
    if not p.exists():
        return default
    try:
        with open(p, encoding="utf-8-sig") as f:
            return json.load(f)
    except Exception:
        return default


def jsave(name, data):
    p = STAGES / name
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    tmp.replace(p)


def now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def mapping():
    return {r["접수번호"]: r for r in read_csv(PRIVATE / "mapping.csv")}


def person_label(cid, mp=None, with_org=False):
    mp = mp if mp is not None else mapping()
    r = mp.get(cid, {})
    name = r.get("성명", "")
    if not name:
        return cid
    org = " ".join(x for x in (r.get("소속2", ""), r.get("소속3", "")) if x)
    return f"{cid} · {name}" + (f" ({org})" if with_org and org else "")


def extracted(cid):
    p = EXTRACTED / f"{cid}.json"
    if not p.exists():
        return {}
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def load_results():
    p = WORK / "results.json"
    if not p.exists():
        return None
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def ai_by_id():
    r = load_results()
    return {x["id"]: x for x in (r or {}).get("results", [])}


def run_script(name):
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    p = subprocess.run([sys.executable, str(SCRIPTS / f"{name}.py")], cwd=ROOT,
                       capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    out = (p.stdout or "") + (("\n" + p.stderr) if p.stderr else "")
    return p.returncode == 0, out.strip()


def show_run(name, label):
    with st.status(f"{label} 실행 중…", expanded=False) as s:
        ok, out = run_script(name)
        if out:
            st.code(out, language=None)
        s.update(label=f"{label} {'완료' if ok else '실패'}", state="complete" if ok else "error")
    return ok


def input_files():
    if not INPUT.exists():
        return []
    return sorted(p for p in INPUT.iterdir()
                  if p.is_file() and p.suffix.lower() in (".docx", ".doc") and not p.name.startswith("~$"))


def other_input_files():
    if not INPUT.exists():
        return []
    return sorted(p.name for p in INPUT.iterdir() if p.is_file() and p.name != ".gitkeep"
                  and p.suffix.lower() not in (".docx", ".doc") and not p.name.startswith("~$"))


def report_by_file():
    return {r["파일명"]: r for r in read_csv(WORK / "extract_report.csv")}


def pending_files():
    rep = report_by_file()
    return [p for p in input_files() if p.name not in rep]


def input_signature():
    return tuple((p.name, int(p.stat().st_mtime), p.stat().st_size) for p in input_files())


def applicant_ids():
    """블라인드 원고 '파일 이름'만으로 접수번호 목록을 얻는다 (내용은 열지 않음)."""
    return sorted(p.stem for p in BLIND.glob("*.md")) if BLIND.exists() else []


def run_progress(n_runs, ids):
    prog = {}
    for r in range(1, n_runs + 1):
        d = SCORES / f"run{r}"
        done = {p.stem for p in d.glob("*.json")} if d.exists() else set()
        prog[r] = {"done": sorted(done & set(ids)), "missing": [i for i in ids if i not in done]}
    return prog


def invalid_files():
    d = SCORES / "invalid"
    return sorted(p.name for p in d.glob("*.json")) if d.exists() else []


def snapshot():
    s = settings()
    ids = applicant_ids()
    n = int(s.get("runs") or 3)
    return {"settings": s, "rubric": load_yaml("rubric.yaml"), "n_runs": n, "files": input_files(),
            "ids": ids, "prog": run_progress(n, ids), "results": load_results(), "invalid": invalid_files(),
            "report": read_csv(WORK / "extract_report.csv"), "pending": pending_files()}


def zip_paths(paths_with_names):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for arc, data in paths_with_names:
            if isinstance(data, Path):
                z.write(data, arc)
            else:
                z.writestr(arc, data)
    return buf.getvalue()


def zip_folder(folder):
    return zip_paths([(str(p.relative_to(folder.parent)), p) for p in sorted(folder.rglob("*")) if p.is_file()])


def open_folder(path):
    if DEMO:
        st.toast("데모(웹) 버전에서는 폴더 열기 대신 화면의 다운로드 버튼을 이용하세요.")
        return
    path.mkdir(parents=True, exist_ok=True)
    try:
        os.startfile(str(path))
    except Exception as e:
        st.toast(f"폴더를 열 수 없습니다: {e}")


# ======================================================================
# AI 채점 실행 (앱 버튼 → Claude Code CLI 백그라운드 실행)
# ======================================================================
LOGS = WORK / "logs"
SCORE_JOB = "score_job.json"
# /score 가 쓰는 도구만 허용: 서브에이전트 실행, 파일 읽기·쓰기, 검증 스크립트
SCORE_TOOLS = ["Agent", "Task", "Read", "Write", "Glob",
               "PowerShell(python scripts/verify.py:*)", "Bash(python scripts/verify.py:*)"]


def claude_path():
    import shutil
    p = shutil.which("claude")
    if p:
        return p
    cand = Path.home() / ".local" / "bin" / "claude.exe"
    return str(cand) if cand.exists() else None


def pid_alive(pid):
    if not pid:
        return False
    try:
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        k.GetExitCodeProcess(h, ctypes.byref(code))
        k.CloseHandle(h)
        return code.value == 259  # STILL_ACTIVE
    except Exception:
        return False


def score_job():
    """현재(또는 마지막) 채점 작업 정보. running 여부를 실제 프로세스로 확인한다."""
    job = jload(SCORE_JOB, {})
    if job:
        job["running"] = pid_alive(job.get("pid"))
    return job


def start_scoring(run=None):
    if DEMO:
        return False, ("데모 버전에서는 AI 채점(Claude Code)을 실행하지 않습니다. "
                       "가상 공적서 12건은 3회 채점이 끝난 상태로 들어 있습니다.")
    exe = claude_path()
    if not exe:
        return False, "Claude Code CLI(claude)를 찾을 수 없습니다."
    job = score_job()
    if job.get("running"):
        return False, "이미 채점이 진행 중입니다."
    LOGS.mkdir(parents=True, exist_ok=True)
    label = f"run{run}" if run else "all"
    log = LOGS / f"score_{label}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
    cmd = [exe, "-p", f"/score {run}" if run else "/score", "--permission-mode", "acceptEdits",
           "--allowedTools", *SCORE_TOOLS]
    flags = 0x08000000 | 0x00000200  # CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
    f = open(log, "w", encoding="utf-8")
    p = subprocess.Popen(cmd, cwd=ROOT, stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                         creationflags=flags)
    f.close()  # 자식 프로세스가 자체 핸들로 계속 기록한다
    jsave(SCORE_JOB, {"pid": p.pid, "run": run, "started": now_str(), "started_ts": time.time(),
                      "log": str(log.relative_to(ROOT))})
    return True, f"{f'{run}회차' if run else '남은 회차 전체'} 채점을 시작했습니다."


def stop_scoring():
    job = score_job()
    if not job.get("running"):
        return
    subprocess.run(["taskkill", "/PID", str(job["pid"]), "/T", "/F"], capture_output=True)
    job["stopped"] = now_str()
    job.pop("running", None)
    jsave(SCORE_JOB, job)


def log_tail(rel, n=15):
    p = ROOT / rel if rel else None
    if not p or not p.exists():
        return ""
    lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    return "\n".join(lines[-n:])


# ======================================================================
# 2단계 집계 (2·4단계·대시보드가 함께 씀)
# ======================================================================
def rank_pairs(entry):
    """순위 입력 → [(기입 순위, 접수번호)]. 저장 형식 {"3": "접수번호"} 또는 공동순위 {"3": ["접수번호", ...]}."""
    out = []
    for k, v in (entry.get("ranks") or {}).items():
        for cid in (v if isinstance(v, list) else [v]):
            out.append((int(k), cid))
    return sorted(out)


def effective_ranks(entry):
    """{접수번호: (기입 순위, 집계 순위)}. 공동순위는 차지하는 자리의 평균으로 계산
    (예: 공동 3위 2명 → 3·4위 평균 3.5위, 공동 3위 3명 → 4위). 공동이 아니면 기입 순위 그대로."""
    pairs = rank_pairs(entry)
    cnt = {}
    for r, _ in pairs:
        cnt[r] = cnt.get(r, 0) + 1
    return {cid: (r, r + (cnt[r] - 1) / 2) for r, cid in pairs}


def judge_aggregate(s=None):
    s = s or settings()
    shortlist = jload("shortlist.json", {}).get("ids", [])
    judges = jload("judges.json", {}).get("judges", [])
    ranks = jload("judge_ranks.json", {})
    top_n = int(s.get("judge_top_n") or 10)
    miss = top_n + 1
    # 입력 방식: mode="rank"(1~N위) | "select"(순위 없이 선택만 → 고른 k명 모두 평균 순위 (k+1)/2, 예: 10명이면 5.5위)
    select_ids = {j["id"] for j in judges if j.get("mode") == "select"}

    def has_input(j):
        e = ranks.get(j["id"], {})
        return bool(e.get("selected")) if j["id"] in select_ids else bool(e.get("ranks"))

    submitted = [j for j in judges if has_input(j)]
    eff = {j["id"]: effective_ranks(ranks[j["id"]]) for j in submitted if j["id"] not in select_ids}
    rows = []
    for cid in shortlist:
        per, written, joint = {}, {}, set()
        for j in submitted:
            jid = j["id"]
            if jid in select_ids:
                chosen = ranks[jid]["selected"]
                per[jid] = (len(chosen) + 1) / 2 if cid in chosen else None
            else:
                w, v = eff[jid].get(cid, (None, None))
                per[jid] = int(v) if v is not None and v == int(v) else v
                written[jid] = w
                if w is not None and v != w:
                    joint.add(jid)
        sel = [r for r in per.values() if r]
        rows.append({"id": cid, "per": per, "written": written, "joint": joint,
                     "rank_sum": round(sum((r or miss) for r in per.values()), 2),
                     "n_sel": len(sel), "n_first": sum(w == 1 for w in written.values()),
                     "best": min(sel) if sel else None,
                     "avg": round(statistics.mean(sel), 2) if sel else None})
    rows.sort(key=lambda r: (r["rank_sum"], -r["n_sel"], -r["n_first"], r["best"] or 99, r["id"]))
    prev_key, prev_rank = None, 0
    for i, r in enumerate(rows, 1):
        key = (r["rank_sum"], r["n_sel"], r["n_first"], r["best"])
        r["final_rank"] = prev_rank if key == prev_key else i
        prev_key, prev_rank = key, r["final_rank"]
    tied = {r["final_rank"] for r in rows if sum(x["final_rank"] == r["final_rank"] for x in rows) > 1}
    for r in rows:
        r["tie"] = r["final_rank"] in tied
    return {"rows": rows, "judges": judges, "submitted": submitted, "top_n": top_n, "shortlist": shortlist,
            "select_ids": select_ids}


# ======================================================================
# 스타일
# ======================================================================
CSS = """
<style>
@import url('https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/static/pretendard.min.css');
.stApp, .stApp p, .stApp div, .stApp label, .stApp button, .stApp input, .stApp textarea, .stApp li, .stApp td, .stApp th {
  font-family: 'Pretendard', 'Malgun Gothic', -apple-system, sans-serif;
}
.block-container { padding-top: 1.6rem; padding-bottom: 3rem; max-width: 1360px; }
header[data-testid="stHeader"] { background: transparent; }
section[data-testid="stSidebar"] { border-right: 1px solid #E3E7EE; }
section[data-testid="stSidebar"] [data-testid="stPageLink"] a { padding: .38rem .7rem; border-radius: 8px; }
section[data-testid="stSidebar"] [data-testid="stPageLink"] p { font-size: .93rem; font-weight: 500; }

.brand { display:flex; align-items:center; gap:.7rem; padding:.2rem .2rem 1rem; border-bottom:1px solid #EEF1F6; margin-bottom:.4rem; }
.brand-logo { width:38px; height:38px; border-radius:10px; background:linear-gradient(135deg,#2F5BEA,#5B8CFF);
  color:#fff; display:flex; align-items:center; justify-content:center; font-weight:800; font-size:1.05rem; }
.brand-name { font-weight:700; font-size:1rem; color:#1B2333; line-height:1.2; }
.brand-sub { font-size:.78rem; color:#7A8496; }
.nav-label { font-size:.72rem; font-weight:700; color:#9AA3B2; letter-spacing:.03em; margin:.7rem 0 .15rem .3rem; }
.brand-hero { text-align:center; padding:.2rem .2rem 1rem; border-bottom:1px solid #EEF1F6; margin-bottom:.6rem; }
.brand-hero img { width:82%; max-width:220px; height:auto; display:block; margin:0 auto .5rem; }
.brand-hero .brand-sub { font-size:.82rem; color:#5F6B7E; font-weight:600; letter-spacing:.02em; }
/* ---- 사이드바 단계별 펼치기 메뉴 ----
   큰 메뉴(단계) = 색 바탕 + 굵은 글씨, 작은 메뉴 = 들여쓰기 + 왼쪽 세로선 + 가는 글씨,
   현재 화면 = 파란 글씨 + 왼쪽 파란 막대 (app.py가 st-key-nav-on 컨테이너로 감싼다) */
section[data-testid="stSidebar"] [data-testid="stPageLink"] p { color:#1B2333; }
/* 메뉴 간격: 모든 큰 메뉴 사이를 같은 간격(.55rem)으로 */
section[data-testid="stSidebar"] [data-testid="stVerticalBlock"] { gap:.55rem; }
section[data-testid="stSidebar"] [data-testid="stExpander"] { margin:0; }
section[data-testid="stSidebar"] [class*="st-key-nav-top"], section[data-testid="stSidebar"] [class*="st-key-nav-on-top"] { margin:.25rem 0; }
/* 테두리는 none 대신 투명 1px: Streamlit이 펼친 높이를 계산할 때 테두리 2px을 더하므로, 없애면 끝에 2px 튄다 */
section[data-testid="stSidebar"] [data-testid="stExpander"] details { border:1px solid transparent; background:transparent; border-radius:10px; }
section[data-testid="stSidebar"] [data-testid="stExpander"] summary {
  padding:.55rem .7rem; border-radius:10px; background:#E9EEF7; border:1px solid #DCE3EF; }
section[data-testid="stSidebar"] [data-testid="stExpander"] summary:hover { background:#DFE6F3; }
section[data-testid="stSidebar"] [data-testid="stExpander"] summary p { font-size:.9rem; font-weight:800; color:#1B2A4A; }
section[data-testid="stSidebar"] [data-testid="stExpander"] summary [data-testid="stIconMaterial"] { color:#2F5BEA; }
/* 진한 색: 현재 화면이 속한 단계만 (app.py가 st-key-navgrp-on-* 으로 감싼다) */
section[data-testid="stSidebar"] [class*="st-key-navgrp-on"] summary,
section[data-testid="stSidebar"] [class*="st-key-navgrp-on"] summary:hover { background:#2F5BEA; border-color:#2F5BEA; }
section[data-testid="stSidebar"] [class*="st-key-navgrp-on"] summary p,
section[data-testid="stSidebar"] [class*="st-key-navgrp-on"] summary [data-testid="stIconMaterial"] { color:#fff; }
section[data-testid="stSidebar"] [data-testid="stExpanderDetails"] {
  /* margin 대신 padding: 펼치기 애니메이션이 높이를 잴 때 margin은 빠져서 끝에 화면이 한 번 튄다 */
  margin:0; padding:.35rem 0 .5rem 1.05rem !important; border:none !important; }
section[data-testid="stSidebar"] [data-testid="stExpanderDetails"] [data-testid="stVerticalBlock"] { gap:.1rem; }
section[data-testid="stSidebar"] [data-testid="stExpanderDetails"] [data-testid="stPageLink"] a {
  padding:.32rem .6rem; border-radius:6px; background:transparent !important; }
section[data-testid="stSidebar"] [data-testid="stExpanderDetails"] [data-testid="stPageLink"] a:hover { background:#F0F3F9 !important; }
section[data-testid="stSidebar"] [data-testid="stExpanderDetails"] [data-testid="stPageLink"] p { font-size:.86rem; font-weight:500; color:#4A5568; }
section[data-testid="stSidebar"] [data-testid="stExpanderDetails"] [data-testid="stPageLink"] [data-testid="stIconMaterial"] { color:#8A94A6; }
/* 현재 화면 */
section[data-testid="stSidebar"] [class*="st-key-nav-on"] [data-testid="stPageLink"] a {
  background:transparent !important; box-shadow:none; }
section[data-testid="stSidebar"] [class*="st-key-nav-on"] [data-testid="stPageLink"] p { color:#2F5BEA !important; font-weight:700 !important; }
section[data-testid="stSidebar"] [class*="st-key-nav-on"] [data-testid="stIconMaterial"] { color:#2F5BEA !important; }
/* 단계 밖 메뉴(심사 진행 현황·환경설정): 선택 안 된 상태는 바탕 없음 */
section[data-testid="stSidebar"] [class*="st-key-nav-top"] [data-testid="stPageLink"] a { background:transparent !important; }
section[data-testid="stSidebar"] [class*="st-key-nav-top"] [data-testid="stPageLink"] p { font-weight:700; }

.page-head { margin:.2rem 0 1.2rem; }
.page-head .eyebrow { font-size:.8rem; font-weight:600; color:#2F5BEA; margin-bottom:.2rem; }
.page-head .title { font-size:1.65rem; font-weight:800; color:#1B2333; letter-spacing:-.02em; }
.page-head .desc { font-size:.92rem; color:#6B7486; margin-top:.25rem; }

.kpi { background:#fff; border:1px solid #E3E7EE; border-radius:14px; padding:1rem 1.1rem; height:100%;
  box-shadow:0 1px 2px rgba(16,24,40,.04); }
.kpi-label { font-size:.82rem; color:#6B7486; font-weight:600; }
.kpi-value { font-size:1.9rem; font-weight:800; color:#1B2333; margin-top:.35rem; letter-spacing:-.02em; }
.kpi-unit { font-size:.95rem; font-weight:600; color:#7A8496; margin-left:.2rem; }
.kpi-sub { font-size:.8rem; color:#8A93A5; margin-top:.15rem; }
.kpi-bar { height:6px; background:#EEF1F6; border-radius:99px; margin-top:.6rem; overflow:hidden; }
.kpi-bar > div { height:100%; background:#2F5BEA; border-radius:99px; }
.kpi.accent-green .kpi-bar > div { background:#1E9E5A; }
.kpi.accent-amber .kpi-value { color:#B26A00; }
.kpi.accent-red .kpi-value { color:#C0392B; }

.section-title { font-size:1.05rem; font-weight:700; color:#1B2333; margin:.2rem 0 .6rem; }
.muted { color:#7A8496; font-size:.85rem; }

.stepper { display:flex; background:#fff; border:1px solid #E3E7EE; border-radius:14px; padding:1.1rem 1.2rem; gap:.4rem; margin-bottom:1rem; }
.step { flex:1; display:flex; flex-direction:column; align-items:center; text-align:center; position:relative; }
.step:not(:last-child)::after { content:''; position:absolute; top:15px; left:calc(50% + 20px); right:calc(-50% + 20px); height:2px; background:#E3E7EE; }
.step.done:not(:last-child)::after { background:#1E9E5A; }
.dot { width:32px; height:32px; border-radius:50%; display:flex; align-items:center; justify-content:center; font-weight:700; font-size:.85rem;
  background:#EEF1F6; color:#8A93A5; z-index:1; }
.step.done .dot { background:#1E9E5A; color:#fff; }
.step.current .dot { background:#2F5BEA; color:#fff; box-shadow:0 0 0 4px rgba(47,91,234,.15); }
.step-name { font-size:.84rem; font-weight:600; color:#1B2333; margin-top:.45rem; }
.step-note { font-size:.75rem; color:#8A93A5; }
.step.current .step-name { color:#2F5BEA; }

.pill { display:inline-block; padding:.12rem .55rem; border-radius:99px; font-size:.76rem; font-weight:600; margin:0 .25rem .25rem 0; white-space:nowrap; }
.pill-green { background:#E6F4EA; color:#1E7B3A; } .pill-amber { background:#FFF4E0; color:#B26A00; }
.pill-gray { background:#EEF0F3; color:#5B6474; } .pill-red { background:#FDECEA; color:#B3261E; }
.pill-blue { background:#E8EEFF; color:#2F5BEA; } .pill-purple { background:#F1EAFE; color:#6B3FD1; }

.todo { display:flex; gap:.7rem; align-items:flex-start; padding:.65rem .2rem; border-bottom:1px solid #F0F2F6; font-size:.9rem; }
.todo:last-child { border-bottom:none; }
.todo .ic { width:26px; height:26px; border-radius:8px; display:flex; align-items:center; justify-content:center; flex-shrink:0; font-size:.85rem; }

.run-row { display:flex; align-items:center; gap:.8rem; margin:.55rem 0; }
.run-name { width:58px; font-weight:600; font-size:.88rem; }
.run-bar { flex:1; height:10px; background:#EEF1F6; border-radius:99px; overflow:hidden; }
.run-bar > div { height:100%; background:#2F5BEA; border-radius:99px; }
.run-bar.full > div { background:#1E9E5A; }
.run-num { width:70px; text-align:right; font-size:.85rem; color:#5B6474; font-variant-numeric:tabular-nums; }

.score-hero { background:linear-gradient(135deg,#2F5BEA,#5B8CFF); color:#fff; border-radius:14px; padding:1.1rem 1.3rem; }
.score-hero .big { font-size:2.4rem; font-weight:800; line-height:1.1; }
.score-hero .lbl { font-size:.82rem; opacity:.85; }
.item-row { display:grid; grid-template-columns:56px 1fr 150px 70px 120px; align-items:center; gap:.6rem;
  padding:.6rem .8rem; border-bottom:1px solid #F0F2F6; font-size:.88rem; }
.item-row.head { font-size:.75rem; color:#8A93A5; font-weight:600; }
.code { font-weight:700; color:#2F5BEA; }
.sc { display:inline-flex; width:24px; height:24px; border-radius:6px; align-items:center; justify-content:center; font-weight:700; font-size:.8rem; margin-right:3px; }
.sc1 { background:#FDECEA; color:#B3261E; } .sc2 { background:#FFF1E5; color:#B4530B; } .sc3 { background:#FFF8DB; color:#8A6D00; }
.sc4 { background:#E8F3FF; color:#1D5FBF; } .sc5 { background:#E6F4EA; color:#1E7B3A; }
.final { font-size:1.1rem; font-weight:800; }
.wbar { height:8px; background:#EEF1F6; border-radius:99px; overflow:hidden; } .wbar > div { height:100%; background:#2F5BEA; }
.quote { background:#F7F9FC; border-left:3px solid #2F5BEA; padding:.5rem .8rem; border-radius:6px; margin:.35rem 0; font-size:.88rem; }
.quote .loc { font-size:.72rem; color:#7A8496; font-weight:600; margin-right:.4rem; }

.watch { font-size:.8rem; color:#5B6474; background:#F4F6FA; border:1px solid #E6EAF1; border-radius:10px; padding:.6rem .75rem; line-height:1.5; }
/* AI 채점 > 루브릭 항목별 상세 (펼친 내용만 작은 글씨) */
[class*="st-key-rubric-detail"] [data-testid="stExpanderDetails"] p,
[class*="st-key-rubric-detail"] [data-testid="stExpanderDetails"] li,
[class*="st-key-rubric-detail"] [data-testid="stExpanderDetails"] td,
[class*="st-key-rubric-detail"] [data-testid="stExpanderDetails"] th { font-size:.82rem; line-height:1.55; }
[class*="st-key-rubric-detail"] [data-testid="stExpanderDetails"] td,
[class*="st-key-rubric-detail"] [data-testid="stExpanderDetails"] th { padding:.35rem .6rem; }
[class*="st-key-rubric-detail"] summary p { font-size:.85rem; }
[class*="st-key-rubric-detail"] summary { padding:.5rem .7rem; }
.anc-list { border:1px solid rgba(128,128,128,.25); border-radius:8px; overflow:hidden; margin-top:.2rem; }
.anc { display:grid; grid-template-columns:2.4rem 1fr; gap:.4rem; padding:.4rem .55rem; font-size:.8rem; line-height:1.5;
  border-top:1px solid rgba(128,128,128,.18); }
.anc:first-child { border-top:none; }
.anc b { color:#1B2A4A; white-space:nowrap; }
.anc.mid span, .anc.mid b { color:#9AA3B2; font-weight:500; }
/* 같은 문항의 A·B를 둘 다 펼치면 두 칸 높이를 맞춘다 (닫힌 칸은 원래 높이).
   details 높이는 Streamlit 펼치기 애니메이션이 직접 계산하므로 건드리지 않고,
   테두리를 바깥 stExpander로 옮겨 그 상자만 옆 칸 높이까지 늘린다. */
[class*="st-key-rubric-detail"] [data-testid="stColumn"] { display:flex; flex-direction:column; }
[class*="st-key-rubric-detail"] [data-testid="stColumn"] > [data-testid="stVerticalBlock"] { flex:1 1 auto; }
[class*="st-key-rubric-detail"] [data-testid="stColumn"] [data-testid="stLayoutWrapper"]:has(details[open]) { flex:1 1 auto; display:flex; flex-direction:column; }
[class*="st-key-rubric-detail"] [data-testid="stColumn"] [data-testid="stExpander"] {
  border:1px solid rgba(49,51,63,.16); border-radius:.5rem; background:#fff; }
[class*="st-key-rubric-detail"] [data-testid="stColumn"] [data-testid="stExpander"]:has(details[open]) { flex:1 1 auto; }
[class*="st-key-rubric-detail"] [data-testid="stColumn"] [data-testid="stExpander"] details { border-color:transparent; }
.rubric-q { font-size:.82rem; font-weight:700; color:#1B2A4A; margin:.2rem .1rem .1rem; }
.rubric-q span { color:#7A8496; font-weight:500; margin-left:.25rem; }
.watch-row { display:flex; align-items:center; color:#1B2333; }
.watch-row b { font-weight:700; font-size:.82rem; }
.watch-time { margin-left:auto; font-size:.72rem; color:#9AA3B2; font-variant-numeric:tabular-nums; }
.watch-sub { margin:.15rem 0 0 1rem; font-size:.76rem; color:#7A8496; }
.side-note { margin:.7rem .2rem 0; font-size:.72rem; color:#9AA3B2; line-height:1.5; text-align:center; }
.live { display:inline-block; width:8px; height:8px; border-radius:50%; background:#1E9E5A; margin-right:.4rem; animation:pulse 2s infinite; }
.live.off { background:#B0B7C3; animation:none; }
@keyframes pulse { 0%{box-shadow:0 0 0 0 rgba(30,158,90,.45);} 70%{box-shadow:0 0 0 7px rgba(30,158,90,0);} 100%{box-shadow:0 0 0 0 rgba(30,158,90,0);} }

/* 단계 카드 (대시보드) */
.stage { background:#fff; border:1px solid #E3E7EE; border-radius:14px; padding:1rem 1.1rem; height:100%; }
.stage .no { font-size:.75rem; font-weight:700; color:#2F5BEA; }
.stage .nm { font-size:1.02rem; font-weight:700; color:#1B2333; margin:.15rem 0 .5rem; }
.stage .st { margin-bottom:.5rem; }
.stage .ln { font-size:.85rem; color:#5B6474; padding:.15rem 0; display:flex; justify-content:space-between; }
.stage .ln b { color:#1B2333; }

/* 최종 후보 카드 */
.cand { background:#fff; border:1px solid #E3E7EE; border-radius:16px; overflow:hidden; height:100%; box-shadow:0 1px 3px rgba(16,24,40,.05); }
.cand-top { background:linear-gradient(135deg,#1F2F5C,#2F5BEA); color:#fff; padding:1rem 1.1rem; }
.cand-top .rk { font-size:.75rem; opacity:.8; font-weight:600; }
.cand-top .nm { font-size:1.25rem; font-weight:800; margin-top:.1rem; }
.cand-top .og { font-size:.8rem; opacity:.85; }
.cand-sec { padding:.75rem 1.1rem; border-bottom:1px solid #F0F2F6; }
.cand-sec:last-child { border-bottom:none; }
.cand-sec .h { font-size:.72rem; font-weight:700; color:#8A93A5; margin-bottom:.35rem; letter-spacing:.02em; }
.cand-sec .row { display:flex; justify-content:space-between; font-size:.86rem; padding:.1rem 0; }
.cand-sec .row b { font-variant-numeric:tabular-nums; }
.cand-sec .txt { font-size:.84rem; color:#2B3445; line-height:1.5; }
.meter { height:8px; background:#EEF1F6; border-radius:99px; overflow:hidden; display:flex; margin:.35rem 0 .2rem; }
.meter .g { background:#1E9E5A; } .meter .a { background:#F2B13A; } .meter .r { background:#D9534F; } .meter .n { background:#C9CFD8; }

div[data-testid="stVerticalBlockBorderWrapper"] { background:#fff; }
</style>
"""


def inject_css():
    st.markdown(CSS, unsafe_allow_html=True)


# ======================================================================
# 화면 조각
# ======================================================================
HELP_CSS = """<style>
.help-tip{position:relative;display:inline-flex;align-items:center;justify-content:center;width:18px;height:18px;
  margin-left:6px;border-radius:50%;border:1px solid currentColor;font-size:12px;font-weight:700;line-height:1;
  cursor:help;opacity:.6;vertical-align:middle}
.help-tip:hover{opacity:1}
.help-tip .help-body{visibility:hidden;opacity:0;transition:opacity .15s;position:absolute;top:26px;left:-12px;z-index:1000;
  width:min(460px,80vw);padding:12px 14px;border-radius:8px;background:#1f2430;color:#f2f4f8;
  font-size:13px;font-weight:400;line-height:1.6;text-align:left;box-shadow:0 6px 20px rgba(0,0,0,.18);white-space:normal}
.help-tip:hover .help-body{visibility:visible;opacity:1}
.help-body ul{margin:0;padding-left:18px}.help-body li{margin:2px 0}
</style>"""


def page_head(title, desc, stage=None, help_items=None):
    """help_items: 설명 끝 ? 아이콘에 마우스를 올리면 보이는 안내 문장 목록 (**굵게** 지원)."""
    eyebrow = f"{award_name()} · {stage}" if stage else award_name()
    tip = ""
    if help_items:
        lis = "".join("<li>" + re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", E(t)) + "</li>" for t in help_items)
        tip = f'{HELP_CSS}<span class="help-tip" tabindex="0">?<span class="help-body"><ul>{lis}</ul></span></span>'
    st.markdown(f"""<div class="page-head"><div class="eyebrow">{E(eyebrow)}</div>
      <div class="title">{E(title)}</div><div class="desc">{E(desc)}{tip}</div></div>""", unsafe_allow_html=True)


def kpi(col, label, value, unit="", sub="", bar=None, accent=""):
    bar_html = f'<div class="kpi-bar"><div style="width:{max(0, min(100, bar)):.0f}%"></div></div>' if bar is not None else ""
    col.markdown(f"""<div class="kpi {accent}"><div class="kpi-label">{E(label)}</div>
      <div class="kpi-value">{E(str(value))}<span class="kpi-unit">{E(unit)}</span></div>
      <div class="kpi-sub">{E(sub)}</div>{bar_html}</div>""", unsafe_allow_html=True)


def pill(text, color="gray"):
    return f'<span class="pill pill-{color}">{E(str(text))}</span>'


TIER_COLOR = {"진출": "green", "경계": "amber", "미진출": "gray", "-": "blue", "채점 없음": "gray"}


def qmark(tip):
    """물음표 아이콘 (마우스를 올리면 tip 표시). 줄바꿈은 \\n으로."""
    return (f'<span title="{E(tip)}" style="display:inline-flex;align-items:center;justify-content:center;width:17px;height:17px;'
            f'margin-left:.35rem;border-radius:50%;border:1.5px solid #9AA3B2;color:#7A8496;font-size:.7rem;font-weight:800;'
            f'line-height:1;cursor:help;vertical-align:middle">?</span>')


def compact_uploader(up_key_prefix, btn_key_prefix, h=52):
    """파일 업로드 칸을 낮추고 옆 버튼을 같은 높이(h px)로 맞춘다. key 접두어로 대상을 고른다.
    빈 줄이 생기지 않게 해당 영역의 맨 끝에서 부른다."""
    st.markdown(f"""<style>
    [class*="st-key-{up_key_prefix}"] [data-testid="stFileUploaderDropzone"]{{padding:.45rem .8rem;min-height:0;height:{h}px}}
    [class*="st-key-{up_key_prefix}"] [data-testid="stFileUploaderDropzone"] button{{padding:.2rem .7rem;min-height:0}}
    [class*="st-key-{btn_key_prefix}"] button{{height:{h}px}}
    </style>""", unsafe_allow_html=True)


def section(title, sub=None, tip=None):
    """tip: 제목 옆 물음표에 마우스를 올리면 보이는 짧은 설명."""
    q = qmark(tip) if tip else ""
    st.markdown(f'<div class="section-title">{E(title)}{q}</div>' +
                (f'<div class="muted" style="margin:-.4rem 0 .6rem">{E(sub)}</div>' if sub else ""),
                unsafe_allow_html=True)


def mini_tiles(items, min_w=150, cols=None):
    """작은 지표 타일 묶음. items: [(라벨, 값, 단위, 보조설명, 강조색 또는 None)]. cols를 주면 한 줄에 그 개수로 고정"""
    cells = ""
    for label, value, unit, sub, accent in items:
        bar = f"border-left:3px solid {accent};" if accent else "border-left:3px solid #DCE3EF;"
        cells += (f'<div style="background:#fff;border:1px solid #E3E7EE;{bar}border-radius:8px;padding:.45rem .6rem;min-width:0">'
                  f'<div style="font-size:.74rem;color:#5F6B7E;white-space:nowrap;overflow:hidden;text-overflow:ellipsis" title="{E(label)}">{E(label)}</div>'
                  f'<div style="font-size:1.15rem;font-weight:800;color:#1B2333;line-height:1.35">{E(str(value))}'
                  f'<span style="font-size:.74rem;font-weight:600;color:#7A8496;margin-left:.15rem">{E(unit)}</span></div>'
                  f'<div style="font-size:.7rem;color:#8A94A6;white-space:nowrap;overflow:hidden;text-overflow:ellipsis" title="{E(sub)}">{E(sub)}</div></div>')
    tmpl = f"repeat({cols},minmax(0,1fr))" if cols else f"repeat(auto-fit,minmax({min_w}px,1fr))"
    st.markdown(f'<div style="display:grid;grid-template-columns:{tmpl};gap:.45rem;margin:.2rem 0 .5rem">'
                f'{cells}</div>', unsafe_allow_html=True)


def stepper(steps):
    cur = next((i for i, s in enumerate(steps) if not s[1]), None)
    parts = []
    for i, (name, done, note) in enumerate(steps):
        cls = "done" if done else ("current" if i == cur else "")
        mark = "✓" if done else str(i + 1)
        parts.append(f'<div class="step {cls}"><div class="dot">{mark}</div>'
                     f'<div class="step-name">{E(name)}</div><div class="step-note">{E(note)}</div></div>')
    st.markdown(f'<div class="stepper">{"".join(parts)}</div>', unsafe_allow_html=True)
    return steps[cur][0] if cur is not None else None


def todo_list(todos):
    colors = {"blue": ("#E8EEFF", "#2F5BEA"), "amber": ("#FFF4E0", "#B26A00"), "red": ("#FDECEA", "#B3261E"),
              "gray": ("#EEF0F3", "#5B6474"), "green": ("#E6F4EA", "#1E7B3A")}
    st.markdown("".join(
        f'<div class="todo"><div class="ic" style="background:{colors[c][0]};color:{colors[c][1]}">{ic}</div><div>{t}</div></div>'
        for c, ic, t in todos), unsafe_allow_html=True)


def clean_records(df):
    """data_editor 결과 → JSON 저장용 list[dict] (빈 행 제거, NaN → '')."""
    out = []
    for rec in df.to_dict("records"):
        rec = {k: ("" if v is None or (isinstance(v, float) and v != v) else v) for k, v in rec.items()}
        if any(str(v).strip() for v in rec.values() if not isinstance(v, bool)):
            out.append(rec)
    return out


# ======================================================================
# 폴더 감시 (사이드바)
# ======================================================================
@st.fragment(run_every=WATCH_SECONDS)
def watcher():
    s = settings()
    auto = bool(s.get("auto_prep", True))
    sig = input_signature()
    pending = pending_files()
    now = time.time()
    ready = [p for p in pending if now - p.stat().st_mtime > SETTLE_SECONDS]

    if auto and ready and st.session_state.get("auto_tried") != sig:
        st.session_state["auto_tried"] = sig
        ok, out = run_script("extract")
        st.session_state["last_extract"] = {"ok": ok, "out": out, "at": datetime.now().strftime("%H:%M:%S"),
                                            "auto": True, "n": len(ready)}
        st.session_state["toast"] = (f"새 공적서 {len(ready)}건을 자동 전처리했습니다" if ok
                                     else "자동 전처리 중 오류가 있습니다 — 공적서 업로드 화면을 확인하세요")
        st.session_state["sig"] = input_signature()
        st.rerun(scope="app")

    prev = st.session_state.get("sig")
    st.session_state["sig"] = sig
    if prev is not None and prev != sig:
        st.rerun(scope="app")

    dot = "live" if auto else "live off"
    title = "공적서 자동 접수 중" if auto else "자동 접수 꺼짐"
    if pending:
        sub = f'새 파일 <b>{len(pending)}</b>건 {"처리 대기" if auto else "— 공적서 업로드에서 전처리"}'
    else:
        sub = "새 파일이 들어오면 자동 전처리" if auto else "공적서 업로드에서 직접 전처리"
    st.markdown(f'<div class="watch"><div class="watch-row"><span class="{dot}"></span><b>{title}</b>'
                f'<span class="watch-time">{datetime.now().strftime("%H:%M")}</span></div>'
                f'<div class="watch-sub">{sub}</div></div>',
                unsafe_allow_html=True)
