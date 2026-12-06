"""사내 상권분석 시스템 보고서 PDF → 환경 분석 데이터

담당자가 compass에서 '지역분석 보고서'를 PDF로 저장해 3단계 > 환경 분석 탭에 올리면
앞쪽 5쪽(요약·인구·소비·교육 인프라)의 숫자를 읽어 dict로 돌려준다.
보고서 양식이 바뀌면 이 파일의 정규식만 고치면 된다.
"""
import io
import re

HOUSEHOLD_TYPES = ["1인가구", "2인가구", "키즈맘_미취학", "키즈맘_초등생", "키즈맘_중등생",
                   "중년_1인", "중년_2인", "중년_자녀동거", "시니어"]
CARD_TYPES = ["의료/건강", "소매/유통", "생활서비스", "여가/오락", "음식", "학문/교육"]
HOUSING = ["아파트", "단독주택", "복합주택"]


def pdf_text(data, max_pages=6):
    from pypdf import PdfReader
    r = PdfReader(io.BytesIO(data))
    return "\n".join((p.extract_text() or "") for p in r.pages[:max_pages])


def _n(s):
    """'8,331' → 8331, '2.4' → 2.4"""
    if s is None:
        return None
    s = s.replace(",", "").strip()
    try:
        return int(s) if re.fullmatch(r"-?\d+", s) else float(s)
    except ValueError:
        return None


def _find(pat, text, group=1, conv=_n):
    m = re.search(pat, text)
    return conv(m.group(group)) if m else None


def _pct_row(label, text, n=4):
    """'키즈맘_초등생 10.2% 7.4% 7.7% 6.3%' → [10.2, 7.4, 7.7, 6.3]"""
    m = re.search(rf"^{re.escape(label)}\s+((?:[\d.]+%\s*){{{n}}})", text, re.M)
    return [float(x) for x in re.findall(r"([\d.]+)%", m.group(1))] if m else None


def parse(text):
    t = text
    out = {"ok": False}
    # ── 요약 ──
    out["report_id"] = _find(r"보고서\s*식별\s*번호\s*:\s*(\d+)", t, conv=str)
    out["month"] = _find(r"조회년월\s*\[([\d.]+)\]", t, conv=str)
    out["facilities"] = _find(r"사내\s*시설\s*수\s*([\d,]+)\s*개", t)
    m = re.search(r"사내\s*시설\s*수\s*[\d,]+\s*개\s*\[([^\]]*)\]", t)
    out["facilities_detail"] = re.sub(r"\s+", "", m.group(1)).replace(",", ", ") if m else ""
    m = re.search(r"학교\s*및\s*학생\s*수\s*([\d,]+)\s*개\s*\(초\s*:\s*(\d+),\s*중\s*:\s*(\d+),\s*고\s*:\s*(\d+)\),\s*총\s*([\d,]+)\s*명", t)
    if m:
        out["schools"] = {"total": _n(m.group(1)), "초": _n(m.group(2)), "중": _n(m.group(3)), "고": _n(m.group(4)),
                          "students": _n(m.group(5))}
    out["academies"] = _find(r"학원\s*:?\s*\n?\s*([\d,]+)\s*개\s*\(", t)
    out["academies_regular"] = _find(r"\(\s*보통교과\s*:\s*([\d,]+)", t)
    out["daycare"] = _find(r"어린이집\s*([\d,]+)\s*개", t)
    m = re.search(r"월\s*평균\s*교육비\s*([\d.]+)\s*만원\s*\(\s*전국\s*평균\s*([\d.]+)\s*만원", t)
    if m:
        out["edu_spend"] = {"local": _n(m.group(1)), "national": _n(m.group(2))}
    out["resident_pop"] = _find(r"상주\s*인구\s*수\s*([\d,]+)\s*명", t)
    out["apt_households"] = _find(r"(?m)^\s*아파트\s*([\d,]+)\s*세대", t)
    out["non_apt_households"] = _find(r"비\s*아파트\s*([\d,]+)\s*세대", t)

    # ── 손익 Simulation (사내 기대값) ──
    out["hq"] = _find(r"(사내\s*\S+본부)를\s*기준으로", t, conv=lambda s: re.sub(r"\s+", " ", s))
    out["target_pop"] = _find(r"대상인구\s*수\s*\n?\s*([\d,]+)\s*명", t)
    out["expected_members"] = _find(r"설정\s*회원\s*수\s*([\d,]+)\s*명", t)
    out["expected_spm"] = _find(r"설정\s*과목\s*수\s*([\d.]+)\s*과목", t)

    # ── 인구: 가구유형 비율 (전국 / 시도 / 시군구 / 선택지역) ──
    m = re.search(r"구분\s+전국\s+(\S+)\s+(\S+)\s+선택\s*지역", t)
    out["region_names"] = [m.group(1), m.group(2)] if m else ["시도", "시군구"]
    out["households"] = {k: v for k in HOUSEHOLD_TYPES if (v := _pct_row(k, t))}
    out["housing_pct"] = {k: v for k in HOUSING if (v := _pct_row(k, t))}
    out["card"] = {k: v for k in CARD_TYPES if (v := _pct_row(k, t))}

    # ── 추세 (분기) ──
    m = re.search(r"구분\s+((?:\d{2}\.\dQ\s*)+)", t)
    quarters = re.findall(r"\d{2}\.\dQ", m.group(1)) if m else []
    out["quarters"] = quarters
    nq = len(quarters)
    if nq:
        m = re.search(rf"상주인구\s*수\s+((?:[\d,]+\s*){{{nq}}})", t)
        out["trend_resident"] = [_n(x) for x in m.group(1).split()] if m else None
        for key, label in (("trend_kids_elem", "키즈맘_초등학생"), ("trend_kids_pre", "키즈맘_미취학"),
                           ("trend_kids_mid", "키즈맘_중등생")):
            # 추세 표는 지역 비교 표보다 뒤에 있으므로 마지막 일치를 쓴다
            rows = re.findall(rf"^{label}\s+((?:[\d.]+%\s*){{{nq}}})$", t, re.M)
            out[key] = [float(x) for x in re.findall(r"([\d.]+)%", rows[-1])] if rows else None

    # ── 행정동별 연령대 인구 (10~20세 합계) ──
    ages = re.findall(r"^\s*(\S*?동)?\s*([\d,]+)\s+([\d,]+)\s+[\d,]+\s+[\d,]+\s+[\d,]+\s+[\d,]+\s+[\d,]+\s+[\d,]+\s+([\d,]+)\s*$",
                      t[t.find("10~20세"):t.find("손익")] if "10~20세" in t else "", re.M)
    if ages:
        out["age_under10"] = sum(_n(a[1]) or 0 for a in ages)
        out["age_10s"] = sum(_n(a[2]) or 0 for a in ages)
        out["age_total"] = sum(_n(a[3]) or 0 for a in ages)
        out["n_hdong"] = len(ages)

    core = ("target_pop", "expected_members", "expected_spm")
    out["ok"] = all(out.get(k) is not None for k in core) or bool(out.get("households"))
    out["missing"] = [k for k in core + ("households", "edu_spend", "card") if not out.get(k)]
    return out


def summary_lines(c):
    """보고서에서 읽은 값으로 '환경 요약' 문장들 (판단 보조, 담당자가 최종 판단)."""
    lines = []
    names = c.get("region_names") or ["시도", "시군구"]
    hh = c.get("households", {})
    if "키즈맘_초등생" in hh:
        nat, sido, sgg, loc = hh["키즈맘_초등생"]
        word = "높음" if loc > nat * 1.1 else ("낮음" if loc < nat * 0.9 else "비슷")
        lines.append(("수요", f"초등 자녀 가구 비율 {loc:g}% — 전국 {nat:g}% · {names[1]} {sgg:g}% 대비 {word}", word))
    tr = c.get("trend_kids_elem")
    if tr and len(tr) >= 2:
        d = tr[-1] - tr[0]
        word = "증가" if d > 0.3 else ("감소" if d < -0.3 else "유지")
        lines.append(("수요 추세", f"초등 자녀 가구 비율 {tr[0]:g}% → {tr[-1]:g}% ({len(tr)}분기, {d:+.1f}%p) {word}", word))
    rp = c.get("trend_resident")
    if rp and len(rp) >= 2 and rp[0]:
        d = (rp[-1] - rp[0]) / rp[0] * 100
        word = "증가" if d > 2 else ("감소" if d < -2 else "유지")
        lines.append(("인구 추세", f"상주인구 {rp[0]:,} → {rp[-1]:,}명 ({d:+.1f}%) {word}", word))
    es = c.get("edu_spend")
    if es:
        word = "높음" if es["local"] > es["national"] * 1.05 else ("낮음" if es["local"] < es["national"] * 0.95 else "비슷")
        lines.append(("교육 지출", f"월평균 교육비 {es['local']:g}만원 — 전국 평균 {es['national']:g}만원 대비 {word}", word))
    cd = c.get("card", {}).get("학문/교육")
    if cd:
        nat, sido, sgg, loc = cd
        word = "높음" if loc > sgg * 1.1 else ("낮음" if loc < sgg * 0.9 else "비슷")
        lines.append(("교육 소비 성향", f"카드 소비 중 학문/교육 비중 {loc:g}% — {names[1]} {sgg:g}% · 전국 {nat:g}% 대비 {word}", word))
    hp = c.get("housing_pct", {}).get("아파트")
    if hp:
        lines.append(("주거", f"아파트 비율 {hp[3]:g}% (전국 {hp[0]:g}%)", "높음" if hp[3] >= 70 else "낮음"))
    # 학교·학원·사내 시설 수 등 시설 집계는 환경 판단에 쓰지 않는다 (학교·학원은 공식 API 수치를 기준으로 본다)
    return lines
