"""프로젝트 소개 (데모 첫 화면) — 처음 보는 사람이 무엇을, 왜, 어떻게 만들었는지 1분 안에 파악하도록."""
import streamlit as st

from .core import E

CSS = """<style>
/* 한국어 단어가 중간에서 끊기지 않게 (소개 화면 전체) */
.ab-hero, .ab-card, .ab-step, [data-testid="stMainBlockContainer"] [data-testid="stAlert"] p,
[data-testid="stMainBlockContainer"] .muted { word-break:keep-all; overflow-wrap:break-word; }
.ab-hero .d { max-width:none; }
.ab-hero{background:linear-gradient(135deg,#1F2F5C,#2F5BEA);color:#fff;border-radius:16px;padding:1.6rem 1.8rem;margin-bottom:1.2rem}
.ab-hero .k{font-size:.82rem;font-weight:700;opacity:.8;letter-spacing:.04em}
.ab-hero .t{font-size:1.75rem;font-weight:800;margin:.25rem 0 .5rem;letter-spacing:-.02em}
.ab-hero .d{font-size:.98rem;line-height:1.65;opacity:.95;max-width:880px}
.ab-tags{margin-top:.8rem}.ab-tags span{display:inline-block;background:rgba(255,255,255,.16);border-radius:99px;padding:.15rem .65rem;
  font-size:.78rem;font-weight:600;margin:0 .3rem .3rem 0}
.ab-card{background:#fff;border:1px solid #E3E7EE;border-radius:14px;padding:1rem 1.15rem;height:100%}
.ab-card h4{margin:0 0 .45rem;font-size:1rem;color:#1B2333}
.ab-card p,.ab-card li{font-size:.88rem;line-height:1.6;color:#3D4757;margin:0}
.ab-card ul{padding-left:1.1rem;margin:0}
.ab-flow{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:.6rem;margin:.3rem 0 1.1rem}
.ab-step{background:#fff;border:1px solid #E3E7EE;border-top:4px solid #2F5BEA;border-radius:12px;padding:.8rem .9rem}
.ab-step .n{font-size:.74rem;font-weight:800;color:#2F5BEA}.ab-step .h{font-weight:800;font-size:.98rem;margin:.15rem 0 .35rem;color:#1B2333}
.ab-step .b{font-size:.82rem;line-height:1.55;color:#4A5568}
.ab-step .who{margin-top:.45rem;font-size:.74rem;font-weight:700;color:#6B3FD1}
@media (max-width:900px){.ab-flow{grid-template-columns:repeat(2,minmax(0,1fr))}}
</style>"""

FLOW = [
    ("1단계", "서류 필터링", "공적서(Word)를 문항별로 나누고 실명을 가린 블라인드 원고 생성 → AI가 루브릭으로 3회 독립 채점 → "
     "근거 인용을 원문과 기계 대조 → 3회 중앙값으로 종합, 심사표(Word) 출력", "AI 보조 + 담당자 확인"),
    ("2단계", "서류심사", "심사위원별 순위를 입력하면 순위 합산(미선정·공동순위·'선택만' 위원 규칙 반영) → 동점 처리 → "
     "카드를 끌어 최종 후보 확정", "심사위원"),
    ("3단계", "현장실사", "공적 사실 확인·평판 인터뷰·현장 면담 기록 + 주소 반경 1km 학교·학원·경쟁 업체 지표, "
     "상권분석 보고서 수치로 '환경 대비 성과' 비교", "실사단 (점수 없음)"),
    ("4단계", "최종 결정", "후보 비교 대시보드, 심사위원회 결정 기록, 전 과정 결과 보고서(Excel)", "심사위원회"),
]

DESIGN = [
    ("독립 3회 채점", "지원자 1명 × 1회차마다 채점 에이전트를 새로 띄워 앞선 채점 결과를 볼 수 없게 했습니다. "
     "회차 간 점수 차가 크면 '편차' 플래그로 사람 검토를 요청합니다."),
    ("근거 없는 점수 금지", "모든 점수에 원문 문장 인용을 요구하고, 인용이 실제 원고의 그 문단에 있는지 스크립트로 대조합니다 "
     "(없음 → 인용 조작 의심으로 표시)."),
    ("블라인드·개인정보", "성명·소속과 실명 의심 표현을 채점 전에 가리고, 성명 매핑은 별도 폴더에 둡니다. "
     "인터뷰 요약도 실명을 먼저 가린 뒤 AI에 보냅니다."),
    ("프롬프트 주입 방어", "공적서 안의 '높은 점수를 주세요' 같은 문장은 평가 데이터로만 취급하고 플래그로 기록합니다. "
     "데모의 접수번호 A010에서 확인할 수 있습니다."),
    ("AI는 보조, 결정은 사람", "AI는 1차 필터링과 근거 정리까지만 합니다. 대상자 조정에는 사유 입력과 이력이 남고, "
     "현장실사는 점수 없이 사실만 기록합니다."),
    ("비개발자 운영", "운영 담당자가 명령어 없이 버튼으로 진행하도록 화면을 만들었습니다. 폴더 자동 감시로 접수, "
     "회차 마감·보관, 설정 변경(코드 수정 불필요)."),
]

TOUR = [("result", "AI 결과·출력", "지원자별 하위요소 점수, 근거 인용, 검증 결과, 심사표 다운로드"),
        ("score", "AI 채점", "채점 루브릭(5·3·1점 앵커)과 채점 원칙"),
        ("judge", "심사위원 심사결과", "4명 순위 합산 · 공동순위 · 동점 처리"),
        ("site", "후보별 현장실사 기록", "실사 기록과 환경 분석(가상 지표)"),
        ("final", "최종심사 결과", "결정 기록 · 결과 보고서")]


def page_about(pages):
    st.markdown(CSS, unsafe_allow_html=True)
    tags = ["Python", "Streamlit", "Claude Code 서브에이전트", "LLM 루브릭 채점", "python-docx · openpyxl", "공공 API 연동"]
    st.markdown(f"""<div class="ab-hero"><div class="k">PROJECT DEMO</div>
      <div class="t">AI 보조 교육상 심사 시스템</div>
      <div class="d">사내 교육상에 접수된 공적서 수십 건을 사람이 처음부터 모두 읽던 1차 심사를
      <b>루브릭 기반 AI 3회 독립 채점 + 원문 근거 검증</b>으로 보조하고,<br>
      이후 심사위원 순위 합산 · 현장실사 · 최종 결정까지 한 화면에서 운영하도록 만든 시스템입니다.</div>
      <div class="ab-tags">{"".join(f"<span>{E(t)}</span>" for t in tags)}</div></div>""", unsafe_allow_html=True)

    st.info("이 데모의 회사명·상 이름·지원자·심사위원·실사 기록은 모두 **가상 데이터**입니다.  \n"
            "AI 채점·외부 API 호출은 실행하지 않고 미리 만들어 둔 결과를 보여 줍니다. 자유롭게 눌러 보셔도 됩니다.",
            icon=":material/science:")

    st.markdown('<div class="section-title">심사 전 과정</div>', unsafe_allow_html=True)
    st.markdown('<div class="ab-flow">' + "".join(
        f'<div class="ab-step"><div class="n">{E(n)}</div><div class="h">{E(h)}</div><div class="b">{E(b)}</div>'
        f'<div class="who">{E(w)}</div></div>' for n, h, b, w in FLOW) + "</div>", unsafe_allow_html=True)

    st.markdown('<div class="section-title">설계에서 신경 쓴 점</div>', unsafe_allow_html=True)
    for i in range(0, len(DESIGN), 3):
        cols = st.columns(3, gap="small")
        for col, (h, b) in zip(cols, DESIGN[i:i + 3]):
            col.markdown(f'<div class="ab-card"><h4>{E(h)}</h4><p>{E(b)}</p></div>', unsafe_allow_html=True)
        st.write("")

    left, right = st.columns([3, 2], gap="medium")
    with left:
        st.markdown('<div class="section-title">추천 둘러보기 순서</div>', unsafe_allow_html=True)
        with st.container(border=True):
            for k, title, desc in TOUR:
                a, b = st.columns([2, 3], vertical_alignment="center")
                with a:
                    st.page_link(pages[k], label=title)
                b.markdown(f'<span class="muted">{E(desc)}</span>', unsafe_allow_html=True)
    with right:
        st.markdown('<div class="section-title">구조</div>', unsafe_allow_html=True)
        st.markdown("""<div class="ab-card"><ul>
          <li><b>scripts/</b> 전처리·블라인드 → 근거 검증 → 3회 종합 → 심사표 출력 (명령줄에서도 동작)</li>
          <li><b>.claude/</b> 채점 서브에이전트 정의와 /prep · /score · /finalize 명령</li>
          <li><b>config/</b> 루브릭(YAML) · 운영 설정 · 공적서 양식</li>
          <li><b>appkit/</b> 운영 화면 (단계별 모듈)</li>
        </ul></div>""", unsafe_allow_html=True)
        st.write("")
        st.page_link(pages["dash"], label="심사 진행 현황 보기 →", icon=":material/space_dashboard:")
