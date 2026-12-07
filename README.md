# 사내 Award AI 심사 시스템 — 데모

현장 선생님이 낸 공적서를 **핵심 가치 기반 루브릭으로 AI가 3회 독립 채점**하고,
원문 근거가 담긴 심사표를 만들어 심사위원(사람)에게 넘기는 심사 운영 앱의 **데모 버전**입니다.
AI는 1차 필터링 보조이며, 최종 판단은 심사위원이 합니다.

> 🧪 이 저장소의 지원자·심사위원·실사 기록은 **모두 가상 데이터**입니다. 실제 공적서·성명·지역분석 자료는 들어 있지 않습니다.

## 데모에서 볼 수 있는 것

| 단계 | 화면 | 데모 내용 |
|---|---|---|
| 1. 서류 필터링 | 공적서 업로드 · AI 채점 · AI 결과·출력 · 서류심사 대상자 선정 | 가상 공적서 12건, 3회 채점 결과, 근거 인용 검증, 편차·지시문 의심 플래그, 심사표(Word)·종합결과(Excel) 다운로드 |
| 2. 서류심사 | 서류심사 대상자 · 심사위원 심사결과 · 최종 후보자 선정 | 심사위원 4명(순위 3명 + 선택만 1명, 공동순위 포함) 순위 합산, 후보 카드 배치 |
| 3. 현장실사 | 후보별 현장실사 기록 · 환경·성과 비교 | 사실 확인·평판 인터뷰·면담 기록, 반경 1km 환경 지표·지역분석 보고서 지표(가상), 실사기록 보고서(Word) |
| 4. 최종심사 | 최종심사 결과 | 심사위원회 결정 기록, 전 과정 결과 보고서(Excel) |

### 데모에서 실행하지 않는 기능
실제 운영판에서는 동작하지만, 데모에서는 안내 문구만 나옵니다.
- **AI 채점** — 운영판은 Claude Code CLI(`claude -p "/score N"`)로 지원자 1명 × 1회차마다 서브에이전트(`award-scorer`)를 새로 띄워 채점
- **인터뷰·면담 AI 요약** — 운영판은 녹음 정리본의 실명을 가린 뒤 Claude Code로 요약
- **환경 분석 외부 API** — 운영판은 카카오 로컬·나이스·학교알리미 API로 주변 학교·학원 수를 조회
- **폴더 열기 · 회차 마감**

화면에서 입력·수정한 내용은 서버에 저장되며 다른 방문자와 공유됩니다. 사이드바의 **데모 데이터 초기화**로 처음 상태로 되돌릴 수 있습니다.

## 실행

### 웹 (Streamlit Community Cloud)
[share.streamlit.io](https://share.streamlit.io)에서 이 저장소를 연결하고 메인 파일을 `app.py`로 지정하면 됩니다.

### 내 PC
```powershell
pip install -r requirements.txt
python -m streamlit run app.py
```
처음 실행하면 `demo/seed/`의 가상 데이터가 `input/` `work/` `output/`으로 자동 복원됩니다.

## 구조
```
app.py            운영 앱 진입점 (사이드바 · 단계별 메뉴)
appkit/           화면 코드 — core(공통) · home(현황·설정) · stage1~4 · geo(외부 API) · compass(지역분석 PDF) · interview(AI 요약)
scripts/          파이프라인 — extract(전처리·블라인드) → verify(근거 검증) → aggregate(3회 종합) → make_sheets(심사표)
config/           rubric.yaml(루브릭) · settings.yaml(운영 설정) · form_template.docx(공적서 양식)
.claude/          Claude Code 명령(/prep /score /finalize)과 채점 서브에이전트 정의
demo/build_demo.py  가상 데이터 생성 스크립트 → demo/seed/
```

## 가상 데이터 다시 만들기
```powershell
python demo/build_demo.py
```
양식에 맞춘 가상 공적서 12건을 만든 뒤, **실제 전처리·검증·집계·심사표 스크립트를 그대로** 돌리고
(채점 JSON만 가상으로 생성), 2~4단계 기록을 채워 `demo/seed/`에 저장합니다.

## 데모 모드 끄기
`demo/seed/` 폴더가 있으면 데모 모드가 켜집니다. 환경변수 `BONGAM_DEMO=0`으로 끌 수 있습니다.
