"""환경분석용 외부 API (카카오 로컬 · 나이스 교육정보 개방포털)

API 키는 OneDrive 동기화·회차 보관(archive)에 섞이지 않도록 프로젝트 폴더 밖에 저장한다:
  C:\\Users\\<사용자>\\.award_review\\api_keys.json
환경변수 KAKAO_REST_KEY / NEIS_API_KEY가 있으면 그 값을 우선한다.
"""
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

KEY_DIR = Path.home() / ".award_review"
KEY_FILE = KEY_DIR / "api_keys.json"
KEY_NAMES = {"kakao": "KAKAO_REST_KEY", "neis": "NEIS_API_KEY", "schoolinfo": "SCHOOLINFO_API_KEY"}
TIMEOUT = 10


def load_keys():
    if (Path(__file__).resolve().parent.parent / "demo" / "seed").is_dir() and os.environ.get("BONGAM_DEMO", "1") != "0":
        return {}  # 데모: 외부 API를 쓰지 않는다
    keys = {}
    if KEY_FILE.exists():
        try:
            keys = json.loads(KEY_FILE.read_text(encoding="utf-8"))
        except Exception:
            keys = {}
    for k, env in KEY_NAMES.items():
        if os.environ.get(env):
            keys[k] = os.environ[env].strip()
    return keys


def save_keys(updates):
    """빈 값은 무시, None은 삭제."""
    keys = {}
    if KEY_FILE.exists():
        try:
            keys = json.loads(KEY_FILE.read_text(encoding="utf-8"))
        except Exception:
            keys = {}
    for k, v in updates.items():
        if v is None:
            keys.pop(k, None)
        elif v.strip():
            keys[k] = v.strip()
    KEY_DIR.mkdir(parents=True, exist_ok=True)
    tmp = KEY_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(keys, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(KEY_FILE)


def mask(key):
    if not key:
        return ""
    return key[:4] + "•" * 8 + key[-4:] if len(key) > 10 else "•" * len(key)


def _get(url, headers=None):
    req = urllib.request.Request(url, headers={"User-Agent": "award-review/1.0", **(headers or {})})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return json.loads(r.read().decode("utf-8"))


def _net_error(e):
    if isinstance(e, urllib.error.URLError) and not isinstance(e, urllib.error.HTTPError):
        return (f"서버에 연결하지 못했습니다 ({e.reason}). 인터넷 연결이나 회사 방화벽·프록시가 "
                "외부 API를 막고 있는지 확인하세요.")
    return f"알 수 없는 오류: {e}"


# ----------------------------------------------------------------------
# 카카오 로컬
# ----------------------------------------------------------------------
def kakao_geocode(address, key):
    """주소 → (경도 x, 위도 y, 정리된 주소). 못 찾으면 None."""
    q = urllib.parse.urlencode({"query": address})
    data = _get(f"https://dapi.kakao.com/v2/local/search/address.json?{q}", {"Authorization": f"KakaoAK {key}"})
    docs = data.get("documents") or []
    if not docs:
        return None
    d = docs[0]
    return float(d["x"]), float(d["y"]), d.get("address_name", "")


def test_kakao(key):
    """(성공 여부, 메시지)"""
    if not key:
        return False, "키가 비어 있습니다."
    try:
        r = kakao_geocode("서울 종로구 세종대로 209", key)
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "ignore")
        if e.code == 401:
            return False, "키가 올바르지 않습니다 (401). REST API 키를 다시 복사해 넣었는지 확인하세요."
        if e.code == 403:
            return False, ("권한이 없습니다 (403). 카카오 개발자 사이트의 앱 설정 > 제품 설정 > 카카오맵에서 "
                           f"사용 설정을 ON으로 바꿨는지 확인하세요. ({body[:120]})")
        if e.code == 429:
            return False, "오늘 사용량 한도를 넘었습니다 (429). 내일 다시 시도하세요."
        return False, f"카카오 응답 오류 {e.code}: {body[:160]}"
    except Exception as e:  # noqa: BLE001
        return False, _net_error(e)
    if not r:
        return False, "연결은 됐지만 테스트 주소를 찾지 못했습니다."
    return True, f"정상 — 테스트 주소를 좌표로 변환했습니다 ({r[2]} → 위도 {r[1]:.4f}, 경도 {r[0]:.4f})"


# ----------------------------------------------------------------------
# 나이스 교육정보 개방포털
# ----------------------------------------------------------------------
NEIS = "https://open.neis.go.kr/hub/"


def neis_get(dataset, key, **params):
    """나이스 Open API 호출. 반환: (전체 건수, rows). 오류면 RuntimeError(코드: 메시지)."""
    q = urllib.parse.urlencode({"KEY": key, "Type": "json", "pIndex": 1, "pSize": 1, **params})
    data = _get(f"{NEIS}{dataset}?{q}")
    if dataset not in data:  # 오류 응답: {"RESULT": {"CODE": ..., "MESSAGE": ...}}
        res = data.get("RESULT", {})
        raise RuntimeError(f"{res.get('CODE', '?')}: {res.get('MESSAGE', '응답 형식을 알 수 없습니다')}")
    head, body = data[dataset][0]["head"], data[dataset][1]
    total = next((h["list_total_count"] for h in head if "list_total_count" in h), 0)
    return total, body.get("row", [])


def neis_all(dataset, key, **params):
    """전체 페이지를 받아 rows 리스트로 (1,000건씩)."""
    rows, page = [], 1
    while True:
        q = urllib.parse.urlencode({"KEY": key, "Type": "json", "pIndex": page, "pSize": 1000, **params})
        data = _get(f"{NEIS}{dataset}?{q}")
        if dataset not in data:
            res = data.get("RESULT", {})
            if res.get("CODE") == "INFO-200":  # 데이터 없음
                return rows
            raise RuntimeError(f"{res.get('CODE', '?')}: {res.get('MESSAGE', '')}")
        head, body = data[dataset][0]["head"], data[dataset][1]
        total = next((h["list_total_count"] for h in head if "list_total_count" in h), 0)
        rows += body.get("row", [])
        if len(rows) >= total or not body.get("row"):
            return rows
        page += 1


def test_neis(key):
    if not key:
        return False, "키가 비어 있습니다."
    try:
        n_school, _ = neis_get("schoolInfo", key)
        n_aca, _ = neis_get("acaInsTiInfo", key, ATPT_OFCDC_SC_CODE="B10")  # 서울 교육청
    except urllib.error.HTTPError as e:
        return False, f"나이스 응답 오류 {e.code}"
    except RuntimeError as e:
        msg = str(e)
        if msg.startswith("ERROR-290"):
            return False, "키가 올바르지 않습니다 (ERROR-290). 마이페이지의 인증키를 다시 복사해 넣었는지 확인하세요."
        return False, f"나이스 오류 — {msg}"
    except Exception as e:  # noqa: BLE001
        return False, _net_error(e)
    return True, f"정상 — 전국 학교 {n_school:,}곳, 서울 학원·교습소 {n_aca:,}곳 정보를 조회할 수 있습니다"


# ----------------------------------------------------------------------
# 학교알리미 (학교별 공시: 학생 수 등)
# ----------------------------------------------------------------------
SCHOOLINFO = "https://www.schoolinfo.go.kr/openApi.do"


def schoolinfo_get(key, api_type, kind="02", sido=None, sgg=None, year=None):
    """학교알리미 Open API. 반환: list(rows). 실패하면 RuntimeError(resultMsg)."""
    p = {"apiKey": key, "apiType": api_type, "schulKndCode": kind}
    if sido:
        p["sidoCode"] = sido
    if sgg:
        p["sggCode"] = sgg
    if year:
        p["pbanYr"] = year
    data = _get(f"{SCHOOLINFO}?{urllib.parse.urlencode(p)}")
    if data.get("resultCode") != "success":
        raise RuntimeError(data.get("resultMsg") or "학교알리미 응답 오류")
    return data.get("list") or []


SI_KIND = {"초등학교": "02", "중학교": "03", "고등학교": "04"}


def _si_call(key, api_type, kind, sgg, year):
    """시도 코드는 시군구 코드 앞 2자리. 행정구역 통합(예: 광주·전남 → 12)으로 안 맞으면 12로 한 번 더."""
    try:
        return schoolinfo_get(key, api_type, kind, sido=sgg[:2], sgg=sgg, year=year)
    except RuntimeError:
        if sgg[:2] in ("29", "46"):
            return schoolinfo_get(key, api_type, kind, sido="12", sgg=sgg, year=year)
        raise


def schoolinfo_schools(key, sgg, kind, year):
    """시군구 1곳의 학교 목록 + 위치 + 학생 수 (30일 캐시). 반환: (rows, 공시연도)"""
    def load():
        for yr in (year, year - 1):
            base = _si_call(key, "0", kind, sgg, yr)
            stu = {r["SCHUL_CODE"]: r for r in _si_call(key, "09", kind, sgg, yr)}
            if base and stu:
                break
        rows = []
        for b in base:
            s = stu.get(b.get("SCHUL_CODE"), {})
            if b.get("LTTUD") in (None, "") or b.get("LGTUD") in (None, ""):
                continue
            rows.append({"code": b.get("SCHUL_CODE"), "name": b.get("SCHUL_NM", ""), "lat": float(b["LTTUD"]),
                         "lon": float(b["LGTUD"]), "students": s.get("COL_S_SUM"), "classes": s.get("COL_C_SUM"),
                         "office": b.get("ATPT_OFCDC_ORG_CODE", ""), "office_nm": b.get("ATPT_OFCDC_ORG_NM", ""),
                         "closed": b.get("ABSCH_YN") == "Y"})
        return {"year": yr, "rows": rows}
    data = _cache(f"si_{sgg}_{kind}_{year}", load)
    return data["rows"], data["year"]


def test_schoolinfo(key):
    if not key:
        return False, "키가 비어 있습니다."
    try:
        rows = schoolinfo_get(key, "0", "02", sido="11", sgg="11350")  # 서울 노원구 초등학교
    except RuntimeError as e:
        if "apiKey" in str(e):
            return False, "키가 올바르지 않습니다. 학교알리미 OpenAPI 화면에서 발급된 키를 다시 복사해 넣었는지 확인하세요."
        return False, f"학교알리미 오류 — {e}"
    except urllib.error.HTTPError as e:
        return False, f"학교알리미 응답 오류 {e.code}"
    except Exception as e:  # noqa: BLE001
        return False, _net_error(e)
    return True, f"정상 — 테스트 조회: 서울 노원구 초등학교 {len(rows)}곳"


# ======================================================================
# 환경 지표 자동 계산 (후보 1명 = 학원·공부방 주소 1개)
# ======================================================================
CACHE_DIR = KEY_DIR / "cache"   # 공개 데이터 캐시 (학원 목록 등, 개인정보 없음)
CACHE_DAYS = 30
METRO = ("서울", "부산", "대구", "인천", "광주", "대전", "울산")
SCHOOL_TYPES = ("초등학교", "중학교", "고등학교")
DEFAULT_COMPETITORS = ["학습지 A", "학습지 B", "학습지 C", "공부방"]


def _cache(name, loader):
    """name.json이 CACHE_DAYS 안이면 재사용, 아니면 loader()로 새로 받아 저장."""
    import time
    p = CACHE_DIR / f"{name}.json"
    if p.exists() and time.time() - p.stat().st_mtime < CACHE_DAYS * 86400:
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            pass
    data = loader()
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return data


def kakao_locate(address, key):
    """주소 → 좌표·행정구역. 못 찾으면 None."""
    q = urllib.parse.urlencode({"query": address})
    data = _get(f"https://dapi.kakao.com/v2/local/search/address.json?{q}", {"Authorization": f"KakaoAK {key}"})
    docs = data.get("documents") or []
    if not docs:
        return None
    d = docs[0]
    a = d.get("address") or {}
    r = d.get("road_address") or {}
    src = a or r
    dong = src.get("region_3depth_name", "")
    if " " in dong:  # 읍면 지역은 '공도읍 만정리'처럼 리까지 붙어 온다 → 읍·면 단위로
        dong = dong.split()[0]
    return {"x": float(d["x"]), "y": float(d["y"]),
            "address": (r.get("address_name") or d.get("address_name", "")),
            "jibun": a.get("address_name", ""),
            "sido": src.get("region_1depth_name", ""), "sigungu": src.get("region_2depth_name", ""),
            "dong": dong, "hdong": a.get("region_3depth_h_name", ""),
            "b_code": a.get("b_code", "")}


def kakao_region(x, y, key):
    """좌표 → (법정동 코드 10자리, 시군구 이름). 바다·경계 밖이면 ('', '')."""
    q = urllib.parse.urlencode({"x": x, "y": y})
    data = _get(f"https://dapi.kakao.com/v2/local/geo/coord2regioncode.json?{q}", {"Authorization": f"KakaoAK {key}"})
    d = next((d for d in data.get("documents", []) if d.get("region_type") == "B"), {})
    return d.get("code", ""), d.get("region_2depth_name", "")


def dist_m(lat1, lon1, lat2, lon2):
    import math
    r = 6371000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def sgg_codes_around(x, y, radius, key, b_code="", sgg_name=""):
    """반경 원이 걸치는 시군구 {코드(5자리): 이름}: 중심 + 8방향 경계 지점."""
    import math
    codes = {b_code[:5]: sgg_name} if b_code else {}
    for i in range(8):
        ang = math.pi / 4 * i
        dy = radius * math.cos(ang) / 111320
        dx = radius * math.sin(ang) / (111320 * math.cos(math.radians(y)))
        try:
            c, name = kakao_region(x + dx, y + dy, key)
        except Exception:  # noqa: BLE001
            c, name = "", ""
        if c and (c[:5] not in codes or not codes[c[:5]]):
            codes[c[:5]] = name
    return dict(sorted(codes.items()))


def kakao_keyword(query, key, x, y, radius, category=None, pages=3):
    """반경 내 키워드 검색 (거리순, 최대 45건). 반환: (docs, 전체 건수)"""
    docs, total = [], 0
    for page in range(1, pages + 1):
        p = {"query": query, "x": x, "y": y, "radius": int(radius), "sort": "distance", "page": page, "size": 15}
        if category:
            p["category_group_code"] = category
        data = _get(f"https://dapi.kakao.com/v2/local/search/keyword.json?{urllib.parse.urlencode(p)}",
                    {"Authorization": f"KakaoAK {key}"})
        meta = data.get("meta", {})
        total = meta.get("total_count", total)
        docs += data.get("documents", [])
        if meta.get("is_end", True):
            break
    return docs, total


def region_type(loc):
    """(지역 구분, 읍면 여부) — 대도시/중소도시/읍면"""
    dong = loc.get("dong", "")
    if dong.endswith(("읍", "면")):
        return "읍면", True
    return ("대도시" if loc.get("sido", "").startswith(METRO) else "중소도시"), False


def _same_sigungu(a, b):
    a, b = (a or "").replace(" ", ""), (b or "").replace(" ", "")
    return bool(a and b) and (a in b or b in a)


FEE_MIN, FEE_MAX, FEE_MIN_ACA = 30000, 2000000, 3  # 교습비 이상값 제외 범위, 교습비 계산 최소 학원 수


def academy_fee(r):
    """보습 과정 학원의 대표 교습비(등록된 과목별 교습비의 중간값, 원). 없으면 None."""
    import re
    import statistics
    if "보습" not in (r.get("LE_CRSE_NM") or ""):
        return None
    vals = [int(v) for v in re.findall(r":\s*(\d+)", (r.get("PSNBY_THCC_CNTNT") or "").replace(",", ""))]
    vals = [v for v in vals if FEE_MIN <= v <= FEE_MAX]
    return statistics.median(vals) if vals else None


# ----------------------------------------------------------------------
# 학원 주소 → 좌표 (나이스 학원 목록에는 좌표가 없어 카카오로 변환, 영구 캐시)
# ----------------------------------------------------------------------
GEO_CACHE = CACHE_DIR / "aca_coords.json"


def geocode_addresses(addrs, key, log=print):
    """주소 목록 → {주소: (경도, 위도) 또는 None}. 이미 변환한 주소는 캐시에서 꺼낸다.
    처음 보는 주소만 카카오에 묻는다 (동시 8건). 못 찾은 주소도 캐시해 다시 묻지 않는다."""
    from concurrent.futures import ThreadPoolExecutor
    cache = {}
    if GEO_CACHE.exists():
        try:
            cache = json.loads(GEO_CACHE.read_text(encoding="utf-8"))
        except Exception:
            cache = {}
    todo = sorted({a for a in addrs if a and a not in cache})
    if todo:
        log(f"학원 주소 {len(todo):,}곳을 좌표로 바꾸는 중… (처음 한 번만, 1천 곳에 약 30초~1분)")
        failed = 0

        def one(a):
            try:
                r = kakao_geocode(a, key)
                return a, ([r[0], r[1]] if r else None), True
            except urllib.error.HTTPError as e:
                if e.code in (401, 403, 429):
                    raise
                return a, None, False
            except Exception:  # noqa: BLE001
                return a, None, False

        with ThreadPoolExecutor(max_workers=8) as ex:
            for i, (a, xy, ok) in enumerate(ex.map(one, todo), 1):
                if ok:
                    cache[a] = xy
                else:
                    failed += 1
                if i % 500 == 0:
                    log(f"　{i:,}/{len(todo):,}곳 변환")
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = GEO_CACHE.with_suffix(".tmp")
        tmp.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
        tmp.replace(GEO_CACHE)
        if failed > len(todo) / 2:
            raise RuntimeError(f"학원 주소 좌표 변환이 많이 실패했습니다 ({failed:,}/{len(todo):,}). 잠시 뒤 다시 불러오세요.")
    return {a: (tuple(cache[a]) if cache.get(a) else None) for a in addrs if a}


def _near(points, lat, lon, radius):
    """points [(lat, lon, item)] 중 (lat, lon)에서 radius(m) 안 item들. 사각형으로 먼저 거른다."""
    import math
    dlat = radius / 111320
    dlon = radius / (111320 * max(math.cos(math.radians(lat)), 0.1))
    return [it for la, lo, it in points
            if abs(la - lat) <= dlat and abs(lo - lon) <= dlon and dist_m(lat, lon, la, lo) <= radius]


def academy_stats(pool, x, y, radius, refs):
    """반경 안 학원·교습소 수·보습 교습비 + 비교 기준(같은 시군구 초등학교 주변 같은 반경) 백분위.
    pool = [(위도, 경도, 나이스 학원 행)], refs = [(위도, 경도)] 비교 기준 지점."""
    import statistics
    mine = _near(pool, y, x, radius)
    n = len(mine)
    my_fees = [f for f in (academy_fee(r) for r in mine) if f is not None]
    fee = statistics.median(my_fees) if len(my_fees) >= FEE_MIN_ACA else None

    counts, ref_fees = [], []
    for la, lo in refs:
        near = _near(pool, la, lo, radius)
        counts.append(len(near))
        fs = [f for f in (academy_fee(r) for r in near) if f is not None]
        if len(fs) >= FEE_MIN_ACA:
            ref_fees.append(statistics.median(fs))
    pct = round(sum(c <= n for c in counts) / len(counts) * 100) if counts else None
    fee_pct = round(sum(v <= fee for v in ref_fees) / len(ref_fees) * 100) if fee is not None and ref_fees else None
    all_fees = [f for f in (academy_fee(r) for _, _, r in pool) if f is not None]
    return {"basis": "radius", "radius": radius, "total": n,
            "tutoring": sum("보습" in (r.get("REALM_SC_NM") or "") for r in mine),
            "gyoseupso": sum((r.get("ACA_INSTI_SC_NM") or "") == "교습소" for r in mine),
            "density_pct": pct, "n_refs": len(counts), "max_in_refs": max(counts) if counts else 0,
            "fee_median": fee, "fee_n": len(my_fees), "fee_pct": fee_pct, "fee_n_refs": len(ref_fees),
            "fee_area_median": statistics.median(all_fees) if all_fees else None}


def analyze(address, kakao_key, neis_key, radius=1000, competitors=None, log=print, schoolinfo_key=None, **_old):
    """후보 주소 1개의 환경 지표를 계산해 dict로 돌려준다. 모든 지표는 주소 기준 같은 반경(기본 1km) 안에서 센다.
    학교: 학교알리미 키가 있으면 학교알리미(위치·학생 수, 공시 기준), 없으면 카카오 지도 검색.
    학원·교습소: 나이스 등록 학원(개원) 주소를 좌표로 바꿔 반경 안만 센다."""
    from datetime import date
    log("주소를 좌표로 바꾸는 중…")
    loc = kakao_locate(address, kakao_key)
    if not loc:
        raise RuntimeError("주소를 찾지 못했습니다. 도로명 주소(예: 경기도 안성시 공도읍 ○○로 12)로 다시 입력하세요.")
    rtype, _ = region_type(loc)
    x, y = loc["x"], loc["y"]
    sggs = sgg_codes_around(x, y, radius, kakao_key, loc.get("b_code", ""), loc.get("sigungu", ""))

    log(f"반경 {radius / 1000:g}km 안 학교를 찾는 중…")
    schools, school_src = {}, "카카오 지도"
    sgg_office, refs = {}, []   # 시군구별 교육청 코드(나이스 3자리), 비교 기준 지점(초등학교 위치)
    if schoolinfo_key:
        year = date.today().year
        pyear = None
        for t, kind in SI_KIND.items():
            found = []
            for sgg in sggs:
                rows, pyear = schoolinfo_schools(schoolinfo_key, sgg, kind, year)
                for r in rows:
                    if r["closed"]:
                        continue
                    sgg_office.setdefault(sgg, r["office"][:3])
                    if t == "초등학교":
                        refs.append((r["lat"], r["lon"]))
                    d = dist_m(y, x, r["lat"], r["lon"])
                    if d <= radius:
                        found.append({"name": r["name"], "dist": int(d), "students": r["students"], "classes": r["classes"]})
            schools[t] = sorted({f["name"]: f for f in found}.values(), key=lambda f: f["dist"])
        school_src = f"학교알리미 {pyear}년 공시 (시군구 {', '.join(sggs)})"
    else:
        for t in SCHOOL_TYPES:
            docs, _ = kakao_keyword(t, kakao_key, x, y, radius, category="SC4")
            hit = [d for d in docs if d.get("category_name", "").split(" > ")[-1] == t]
            schools[t] = [{"name": d["place_name"], "dist": int(d.get("distance") or 0)} for d in hit]
    elem_students = sum(s.get("students") or 0 for s in schools.get("초등학교", [])) if schoolinfo_key else None

    log("경쟁 학습지·공부방을 찾는 중…")
    comp = {}
    for kw in (competitors or DEFAULT_COMPETITORS):
        docs, _ = kakao_keyword(kw, kakao_key, x, y, radius)
        hit = [d for d in docs if kw.replace(" ", "") in d.get("place_name", "").replace(" ", "")]
        comp[kw] = {"count": len(hit), "capped": len(docs) >= 45,
                    "places": [f"{d['place_name']} ({int(d.get('distance') or 0)}m)" for d in hit[:15]]}

    # 관할 교육청: 학교알리미 학교의 교육청 코드, 없으면 반경 안 학교 이름으로 나이스에서 찾는다
    offices = sorted(set(sgg_office.values()))
    office = ""
    if not offices:
        probe = (schools.get("초등학교") or schools.get("중학교") or schools.get("고등학교") or [None])[0]
        if probe:
            log("관할 교육청을 확인하는 중…")
            found = neis_all("schoolInfo", neis_key, SCHUL_NM=probe["name"])
            found = [r for r in found if loc["sido"][:2] in (r.get("LCTN_SC_NM") or "")] or found
            if found:
                offices, office = [found[0]["ATPT_OFCDC_SC_CODE"]], found[0].get("ATPT_OFCDC_SC_NM", "")

    aca = None
    if offices:
        names = [n for n in sggs.values() if n] or [loc["sigungu"]]
        rows = []
        for code in offices:
            log(f"교육청({code}) 학원·교습소 목록을 불러오는 중… (처음 한 번은 1~2분 걸릴 수 있습니다)")
            got = _cache(f"neis_aca_{code}", lambda c=code: neis_all("acaInsTiInfo", neis_key, ATPT_OFCDC_SC_CODE=c))
            office = office or next((r.get("ATPT_OFCDC_SC_NM", "") for r in got[:1]), "")
            # 반경 원이 걸치는 시군구의 개원 학원만 (나이스 시군구 이름은 '수원시'처럼 시 단위일 수 있다)
            rows += [r for r in got if (r.get("REG_STTUS_NM") or "개원") == "개원"
                     and any(_same_sigungu(r.get("ADMST_ZONE_NM"), n) for n in names)]
        coords = geocode_addresses([r.get("FA_RDNMA") or "" for r in rows], kakao_key, log)
        pool = [(xy[1], xy[0], r) for r in rows if (xy := coords.get(r.get("FA_RDNMA") or ""))]
        log("반경 안 학원·교습소를 세는 중…")
        aca = academy_stats(pool, x, y, radius, refs)
        aca.update({"pool": len(rows), "pool_located": len(pool), "areas": names})

    return {"input_address": address, "loc": loc, "region_type": rtype, "radius": radius,
            "schools": schools, "school_source": school_src, "elem_students": elem_students,
            "competitors": comp, "academies": aca, "office": office,
            "fetched": date.today().isoformat()}
