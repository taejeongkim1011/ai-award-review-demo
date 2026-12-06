"""실명 가림 (공적서 블라인드 원고 · 현장실사 인터뷰 정리본 공용).

외부 AI(Claude)로 글을 보내기 전에 이 PC에서 먼저 가린다.
- 본인(지원자·후보) 성명: 띄어쓰기 변형, '이름+선생님', '성+선생님' 포함
- 소속(본부·교육국명): 띄어쓰기 변형 포함
- 실명 의심 표현: 성씨로 시작하는 2~3글자 + 관계·호칭어 ('김민수 학생', '지은 어머님', '홍길동 씨')
- (인터뷰 전용) 줄 앞 화자 이름 '홍길동:' , 역할 뒤 괄호 이름 '학부모(홍길동)', 3글자 이름+님

규칙에 맞지 않는 이름(예: 문장 속 '민수가')은 남을 수 있다 → 작성 단계 안내와 사람 확인을 함께 쓴다.
외부 라이브러리 없이 re만 쓴다 (scripts/와 appkit/ 양쪽에서 불러씀).
"""
import re

HONORIFIC = r"(?:선생님|선생|쌤|샘|교사|씨|님)"
SURNAMES = set("김이박최정강조윤장임한오서신권황안송류유전홍고문양손배백허남심노하곽성차주우구민진나지엄채원천방공현함변염여추도소석선설마길연위표명기반왕금옥육인맹제탁국봉")
RELATION = (r"(?:학생|학습자|회원|어머니|어머님|아버지|아버님|학부모|할머니|할아버지|친구|원장님|지국장님|국장님"
            r"|선생님|쌤|씨(?!앗))")
SUSPECT = re.compile(r"(?<![가-힣])([가-힣]{2,3})(?=\s?" + RELATION + ")")
NOT_NAMES = {
    "이번", "이전", "이후", "이런", "이와", "이에", "이미", "이제", "이웃", "이상", "이하", "이름",
    "모든", "모두", "여러", "여러명", "우리", "우리반", "우수", "우수한", "기존", "기타", "신규", "신입", "신청",
    "고등", "초등", "중등", "고학년", "저학년", "전체", "전학", "전원", "전년", "정규", "정말", "정도",
    "남은", "남자", "여자", "성실한", "장애", "조용한", "강한", "한명", "한분", "한부모", "다문화",
    "주변", "주위", "학습지", "학교", "동네", "지역", "해당", "같은", "다른", "많은", "어떤", "그런",
    "선배", "후배", "동료", "담당", "담임", "원장", "지국", "국장", "교육", "학원", "공부방",
    "유아", "유치원", "방문", "최근", "최초", "문제", "변화", "도전", "연령", "위탁", "양육", "육아",
    "노력", "현재", "현장", "함께", "추가", "진도", "진학", "지난", "지금", "지도", "왕따", "명의",
    # 인터뷰 화자·호칭에 자주 나오는 말
    "진행자", "진행", "지국장", "주무관", "센터장", "본부장", "교육국장", "선생", "선생님", "원장님",
    "답변자", "인터뷰", "기록자", "참석자", "녹취", "정리", "요약", "내용", "기타", "학부모",
}
# 화자 표시로 쓰이는 역할어 (가리지 않음)
ROLES = {"면담자", "질문자", "응답자", "인터뷰어", "진행자", "기록자", "답변자", "질문", "답변", "문", "답",
         "학부모", "어머니", "어머님", "아버지", "아버님", "학생", "동료", "선생님", "원장", "원장님",
         "지국장", "지국장님", "국장", "국장님", "담당자", "실사단", "심사위원", "후보", "참석자"}
SPEAKER = re.compile(r"(?m)^(\s*)([가-힣]{2,4})(\s*(?:\([^)\n]{0,20}\))?\s*[:：])")
PAREN_NAME = re.compile(r"((?:학부모|어머니|어머님|아버지|아버님|학생|동료|응답자|선생님|원장|지국장)\s?)\(([가-힣]{2,4})\)")
NIM3 = re.compile(r"(?<![가-힣])([가-힣]{3})(?=님)")


def _flex(term):
    """띄어쓰기 차이를 허용하는 패턴: '서울본부' ↔ '서울 본부'"""
    return r"\s?".join(re.escape(c) for c in term.replace(" ", ""))


def build_masks(name, orgs=(), self_token="[지원자]"):
    """본인 성명·소속 가림 규칙 [(정규식, 바꿀 말)]. 순서대로 적용한다."""
    rules = []
    name = (name or "").replace(" ", "")
    if len(name) >= 2:
        rules.append((re.compile(_flex(name)), self_token))
        sur_len = 2 if len(name) == 4 else 1          # 남궁민수 → 남궁 / 민수
        surname, given = name[:sur_len], name[sur_len:]
        if len(given) >= 2:                           # '영희 선생님', '영희쌤'
            rules.append((re.compile(r"(?<![가-힣])" + re.escape(given) + r"(?=\s?" + HONORIFIC + ")"),
                          self_token))
        # '김 선생님' — 다른 선생님일 수도 있으므로 본인으로 단정하지 않고 ○○로 가림
        rules.append((re.compile(r"(?<![가-힣])" + re.escape(surname) + r"(?=\s?(?:선생님|쌤|샘|교사))"),
                      "○○"))
    for o in orgs or ():
        if o and len(o.replace(" ", "")) >= 2:
            rules.append((re.compile(_flex(o)), "[소속]"))
    return rules


def _is_name(w):
    return w[0] in SURNAMES and w not in NOT_NAMES and w not in ROLES


def mask(text, rules=(), found=None, interview=False):
    """rules(본인 성명·소속)를 적용하고, 실명 의심 표현은 ○○로 바꾼다.
    found(list)를 주면 가린 의심 표현 원문을 모아 둔다 (담당자 확인용, 외부로 보내지 않음).
    interview=True면 화자 이름·괄호 이름·'3글자+님'도 가린다."""
    for pat, rep in rules:
        text = pat.sub(rep, text)
    hits = []

    def hit(w):
        hits.append(w)
        return "○○"

    if interview:
        text = SPEAKER.sub(lambda m: m.group(1) + (hit(m.group(2)) if _is_name(m.group(2)) else m.group(2))
                           + m.group(3), text)
        text = PAREN_NAME.sub(lambda m: m.group(1) + "(" + hit(m.group(2)) + ")", text)
        text = NIM3.sub(lambda m: hit(m.group(1)) if _is_name(m.group(1)) else m.group(1), text)
    text = SUSPECT.sub(lambda m: hit(m.group(1)) if _is_name(m.group(1)) else m.group(1), text)
    text = propagate(text, hits)
    if found is not None:
        found.extend(hits)
    return text


def propagate(text, hits):
    """한 번 잡힌 이름은 글의 다른 곳('민수가', '박민수는', 3글자면 이름만 '민수야')도 가린다."""
    names = set()
    for w in hits:
        names.add(w)
        if len(w) == 3:
            names.add(w[1:])
    for w in sorted(names, key=len, reverse=True):
        text = re.sub(r"(?<![가-힣])" + re.escape(w), "○○", text)
    return text


def mask_many(texts, rules=(), found=None, interview=False):
    """문단 여러 개를 한 문서로 보고 가린다 — 한 문단에서 잡힌 이름을 다른 문단에서도 가린다."""
    hits = []
    out = [mask(t, rules, hits, interview) for t in texts]
    out = [propagate(t, hits) for t in out]
    if found is not None:
        found.extend(hits)
    return out
