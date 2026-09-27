# -*- coding: utf-8 -*-
"""
providers.py — 데이터 소스 어댑터 (mock ↔ live)

설계 규칙
  1) MockProvider 와 LiveProvider 는 '완전히 같은 레코드 스키마'를 반환한다.
     -> 화면·필터·정렬 코드는 데이터 출처를 몰라도 동작한다.
  2) 전환은 환경변수 DATA_SOURCE=mock|live 하나로만 한다.
  3) live 호출이 실패하면(사내망 차단 / SSL / 키 오류) 자동으로 mock 으로 폴백하고
     폴백 사실을 호출측에 함께 돌려준다.

[고정 레코드 스키마]  (공식 응답 필드 확인 후 확정)
  id, name, category, category_major, category_sub, genre, menu[],
  corkage, corkage_text, room, room_size_bucket, group_capacity_bucket, parking,
  lat, lng, address, road_address, phone, place_url,
  dist_m, sources, verified, confidence, note, data_source

  * 정보가 없는 값은 절대 지어내지 않고 null / [] 로 둔다. (필터에서 자동 제외)
  * corkage 0 = '무료'(확인된 사실), null = '미확인' — 서로 다른 값이다.

[확인한 실 API 필드]
  카카오 로컬: documents[] = id, place_name, category_name, category_group_code,
    category_group_name, phone, address_name, road_address_name, x, y, place_url, distance
    헤더 Authorization: KakaoAK ${REST_API_KEY}
  네이버 API HUB 블로그: GET /search/v1/blog -> lastBuildDate, total, start, display,
    items[]{title, link, description, bloggername, bloggerlink, postdate}
    헤더 X-NCP-APIGW-API-KEY-ID / X-NCP-APIGW-API-KEY
"""
import os
import sys
import json
import time
import urllib.parse
import urllib.request
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

try:                                  # 사내망 SSL 보정(있으면 사용)
    import netfix
except Exception:
    netfix = None

CENTER_LNG, CENTER_LAT = 127.0465, 37.2596     # 영통구청
RADIUS_M = 10000

KAKAO_URL = "https://dapi.kakao.com/v2/local/search/keyword.json"
NAVER_URL = "https://naverapihub.apigw.ntruss.com/search/v1/blog"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"

MOCK_PATH = os.path.join(HERE, "mock_data.json")


def _urlopen(req, timeout=60):
    if netfix:
        return netfix.urlopen(req, timeout=timeout)
    return urllib.request.urlopen(req, timeout=timeout)


def load_env(path=None):
    path = path or os.path.join(HERE, "keys.env")
    if not os.path.exists(path):
        return {}
    env = {}
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def parse_category(cat_name):
    """'음식점 > 중식 > 양꼬치' -> ('중식', '양꼬치', '양꼬치')"""
    p = [x.strip() for x in (cat_name or "").split(">") if x.strip()]
    if p and p[0] in ("음식점", "식당"):
        p = p[1:]
    major = p[0] if p else ""
    sub = p[1] if len(p) > 1 else ""
    genre = p[-1] if p else ""
    return major, sub, genre


def normalize(doc, query):
    """카카오 document -> 고정 스키마 1건"""
    major, sub, genre = parse_category(doc.get("category_name", ""))
    return {
        "id": str(doc.get("id", "")),
        "name": doc.get("place_name", ""),
        "category": query,
        "category_major": major,
        "category_sub": sub,
        "genre": genre,
        "menu": [],                 # AI/수동 확인 전에는 빈 배열
        "corkage": None,            # 0=무료, null=미확인
        "corkage_text": None,
        "room": None,
        "room_size_bucket": None,
        "group_capacity_bucket": None,
        "parking": None,
        "lat": float(doc.get("y", 0)),
        "lng": float(doc.get("x", 0)),
        "address": doc.get("address_name", ""),
        "road_address": doc.get("road_address_name", ""),
        "phone": doc.get("phone", ""),
        "place_url": doc.get("place_url", ""),
        "dist_m": int(doc.get("distance") or 0),
        "sources": 0,
        "verified": None,
        "confidence": "none",
        "note": "",
        "data_source": "live",
    }


# ─────────────────────────────────────────────────────────────
class MockProvider:
    """외부 호출 0회. 로컬 mock_data.json 만 읽는다."""
    name = "mock"

    def _all(self):
        if not os.path.exists(MOCK_PATH):
            return []
        with open(MOCK_PATH, encoding="utf-8") as f:
            return json.load(f)

    def search(self, query="", **kw):
        recs = self._all()
        for r in recs:
            r["data_source"] = "mock"
        return recs, "mock", False


# ─────────────────────────────────────────────────────────────
class LiveProvider:
    """실제 카카오/네이버 호출. 실패하면 mock 으로 자동 폴백."""
    name = "live"

    def __init__(self, env=None):
        self.env = env if env is not None else load_env()

    # ---- 카카오 로컬 (지도층: 이름/좌표/주소/전화) ----
    def _kakao(self, query, pages=3):
        key = self.env.get("KAKAO_REST_KEY", "")
        if not key:
            raise RuntimeError("keys.env 에 KAKAO_REST_KEY 가 없습니다")
        out = []
        for page in range(1, pages + 1):
            qs = urllib.parse.urlencode({
                "query": query, "x": CENTER_LNG, "y": CENTER_LAT, "radius": RADIUS_M,
                "category_group_code": "FD6", "page": page, "size": 15, "sort": "distance"})
            req = urllib.request.Request(f"{KAKAO_URL}?{qs}",
                                         headers={"Authorization": f"KakaoAK {key}"})
            with _urlopen(req, timeout=30) as r:
                d = json.loads(r.read().decode("utf-8"))
            for doc in d.get("documents", []):
                out.append(normalize(doc, query))
            if d.get("meta", {}).get("is_end"):
                break
            time.sleep(0.3)
        return out

    # ---- 네이버 블로그 (품질층 근거 건수) ----
    def _naver_sources(self, recs, sleep=0.25):
        cid = self.env.get("NAVER_HUB_ID", "")
        sec = self.env.get("NAVER_HUB_SECRET", "")
        if not (cid and sec):
            return 0
        n = 0
        for r in recs:
            try:
                qs = urllib.parse.urlencode(
                    {"query": f"{r['name']} 콜키지 룸 주차", "display": 1})
                req = urllib.request.Request(
                    f"{NAVER_URL}?{qs}",
                    headers={"X-NCP-APIGW-API-KEY-ID": cid, "X-NCP-APIGW-API-KEY": sec})
                with _urlopen(req, timeout=20) as resp:
                    d = json.loads(resp.read().decode("utf-8"))
                r["sources"] = int(d.get("total") or 0)
                n += 1
                time.sleep(sleep)
            except Exception:
                pass
        return n

    def search(self, query="", with_sources=False, pages=3, **kw):
        try:
            recs = self._kakao(query or "맛집", pages)
            if not recs:
                raise RuntimeError("카카오 응답 0건")
            if with_sources:
                self._naver_sources(recs)
            return recs, "live", False
        except Exception as e:
            print(f"[폴백] live 호출 실패 → mock 사용  ({type(e).__name__}: {e})")
            recs = MockProvider()._all()
            for r in recs:
                r["data_source"] = "mock"
            return recs, "mock", True


# ─────────────────────────────────────────────────────────────
def get_provider(source=None, env=None):
    src = (source or os.environ.get("DATA_SOURCE") or "mock").strip().lower()
    if src == "live":
        return LiveProvider(env)
    return MockProvider()


def write_json(recs, path):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(recs, f, ensure_ascii=False, indent=1)
    return path


if __name__ == "__main__":
    p = get_provider()
    recs, src, fell = p.search()
    print(f"provider={type(p).__name__}  source={src}  fellback={fell}  records={len(recs)}")
