"""공통 유틸: 경로, 설정 로딩, 텍스트 정규화, docx 문단 순회."""
import json
import re
import unicodedata
from pathlib import Path

import yaml
from docx.oxml.ns import qn

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config"
INPUT = ROOT / "input"
WORK = ROOT / "work"
OUTPUT = ROOT / "output"

EXTRACTED = WORK / "extracted"   # 지원자별 구조화 JSON (원문, 비공개 정보 제외)
BLIND = WORK / "blind"           # 채점자(서브에이전트)가 읽는 블라인드 텍스트
PRIVATE = WORK / "private"       # 접수번호 ↔ 성명·소속 매핑 (채점자 접근 금지)
SCORES = WORK / "scores"         # scores/run1/A001.json ...


def load_yaml(name):
    with open(CONFIG / name, encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


_PUNCT = re.compile(r"[\s​ '\"‘’“”`·.,!?~…\-–—()\[\]{}<>「」『』:;/]")


def norm(text):
    """인용문 대조용 정규화: 공백·따옴표·문장부호 차이를 무시한다."""
    text = unicodedata.normalize("NFKC", text or "")
    return _PUNCT.sub("", text)


def paragraphs_in(element):
    """요소 안의 모든 문단(중첩 표·텍스트상자 포함)을 순서대로 돌려준다.
    텍스트상자의 호환용 사본(mc:Fallback)은 중복이므로 건너뛴다."""
    fallback = qn("mc:Fallback") if "mc" in _nsmap() else None
    for p in element.iter(qn("w:p")):
        if fallback is not None and _has_ancestor(p, fallback):
            continue
        text = "".join(t.text or "" for t in p.iter(qn("w:t")))
        n_img = len(list(p.iter(qn("w:drawing")))) + len(list(p.iter(qn("w:pict"))))
        yield text, n_img


def _nsmap():
    from docx.oxml.ns import nsmap
    return nsmap


def _has_ancestor(el, tag):
    parent = el.getparent()
    while parent is not None:
        if parent.tag == tag:
            return True
        parent = parent.getparent()
    return False
