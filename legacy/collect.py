# -*- coding: utf-8 -*-
"""
나만의 맛집지도 - 데이터 수집기 v4
변경점(v3 -> v4):
  1) 스키마 확장: genre / category_major / category_sub / menu[] /
     room_available / room_size_bucket / group_capacity_bucket /
     confidence / source  (schema.py 규칙과 동일)
  2) 429(Too Many Requests) 대응: 지수 백오프 재시도 (v3는 전부 실패했음)
  3) 이어하기(resume): 이미 성공한 항목은 건너뛰고 실패분만 재시도
     -> 429 로 죽은 앞선 수집을 무료 한도 안에서 이어서 복구 가능
  4) 룸 크기·단체 수용은 '텍스트에 근거가 있을 때만' 채우고, 없으면 null.
     (지어내지 않음 — schema.py 의 null 규칙 준수)

사용:
  python collect.py 양꼬치              # 신규 수집
  python collect.py 양꼬치 --resume     # 실패분만 재시도
  python collect.py 양꼬치 --sleep 8    # 호출 간격(초) 조정
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import netfix  # SSL 검증 보정(Windows 엄격검증 대응)
import os, sys, json, re, time, math, random
import urllib.request, urllib.parse, urllib.error, datetime
from schema import parse_kakao_category

def load_env(path="keys.env"):
    if not os.path.exists(path):
        print("[오류] keys.env 없음"); return False
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    return True
load_env()

KAKAO_REST_KEY   = os.getenv("KAKAO_REST_KEY", "")
NAVER_HUB_ID     = os.getenv("NAVER_HUB_ID", "")
NAVER_HUB_SECRET = os.getenv("NAVER_HUB_SECRET", "")
GEMINI_API_KEY   = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL     = os.getenv("GEMINI_MODEL", "gemini-3.6-flash")

CENTER_LNG, CENTER_LAT = 127.0465, 37.2596
RADIUS_M = 10000

def get_json(url, headers=None, data=None, retries=4, label=""):
    """429/5xx 는 지수 백오프로 재시도. 인증오류(401/403)는 즉시 중단."""
    delay = 5
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, data=data, headers=headers or {})
            with netfix.urlopen(req, timeout=60) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504):
                if attempt == retries:
                    raise
                wait = delay + random.uniform(0, 2)
                print(f"      [재시도 {attempt}/{retries-1}] HTTP {e.code} "
                      f"→ {wait:.1f}초 대기")
                time.sleep(wait); delay *= 2
                continue
            raise
        except Exception:
            if attempt == retries: raise
            time.sleep(delay); delay *= 2
    raise RuntimeError("unreachable")

def strip_tags(s):
    return re.sub(r"</?b>", "", s or "").replace("&quot;", '"').replace("&amp;", "&")

def haversine(lat1,lng1,lat2,lng2):
    R=6371000; p1,p2=math.radians(lat1),math.radians(lat2)
    dp,dl=math.radians(lat2-lat1),math.radians(lng2-lng1)
    a=math.sin(dp/2)**2+math.cos(p1)*math.cos(p2)*math.sin(dl/2)**2
    return R*2*math.asin(math.sqrt(a))

# ── 1단계 ──────────────────────────────────────────────
def kakao_places(keyword):
    print(f"[1단계] 카카오 로컬 '{keyword}' 검색 (무료 쿼터)")
    out=[]
    for page in range(1,4):
        qs=urllib.parse.urlencode({"query":keyword,"x":CENTER_LNG,"y":CENTER_LAT,
            "radius":RADIUS_M,"category_group_code":"FD6","page":page,
            "size":15,"sort":"distance"})
        d=get_json(f"https://dapi.kakao.com/v2/local/search/keyword.json?{qs}",
                   {"Authorization":f"KakaoAK {KAKAO_REST_KEY}"})
        for p in d.get("documents",[]):
            lat,lng=float(p["y"]),float(p["x"])
            major,sub,genre = parse_kakao_category(p.get("category_name",""))
            out.append({"id":p["id"],"name":p["place_name"],"category":keyword,
                "category_major":major,"category_sub":sub,"genre":genre,
                "menu":[],  # AI가 채움. 못 채우면 빈 배열(날조 금지)
                "addr":p.get("road_address_name") or p.get("address_name"),
                "lat":lat,"lng":lng,"phone":p.get("phone"),
                "place_url":p.get("place_url"),
                "dist_m":round(haversine(CENTER_LAT,CENTER_LNG,lat,lng))})
        if d.get("meta",{}).get("is_end"): break
    print(f"  -> {len(out)}곳")
    return out

# ── 2단계 ──────────────────────────────────────────────
def naver_blogs(name):
    qs=urllib.parse.urlencode({"query":f'"{name}" 콜키지 룸 단체 주차',
        "display":5,"start":1,"sort":"sim","format":"json"})
    d=get_json(f"https://naverapihub.apigw.ntruss.com/search/v1/blog?{qs}",
        {"X-NCP-APIGW-API-KEY-ID":NAVER_HUB_ID,
         "X-NCP-APIGW-API-KEY":NAVER_HUB_SECRET})
    return [{"title":strip_tags(i.get("title")),"desc":strip_tags(i.get("description")),
             "link":i.get("link"),"date":i.get("postdate")} for i in d.get("items",[])]

# ── 3단계 ──────────────────────────────────────────────
PROMPT = """아래는 '{name}' 식당에 대한 네이버 블로그 검색 결과다.
이 내용만 근거로 판단하라. 근거가 없으면 반드시 null. 절대 추측하지 마라.

다음 JSON만 출력(설명/코드블록 없이):
{{
  "menu": ["블로그에 등장한 대표 메뉴명(최대 5개), 없으면 []"],
  "corkage_won": 콜키지 비용 숫자(무료 0, 정보없음 null),
  "room_available": 룸/프라이빗룸 존재 true/false/null,
  "room_size_bucket": 룸 수용인원 버킷. "0-6"|"6-8"|"8+" 중 하나, 근거없으면 null,
  "group_capacity_bucket": 단체수용 버킷. "~20"|"21-40" 중 하나, 근거없으면 null,
  "parking": 주차 가능 true/false/null,
  "sources": 근거가 된 글 수(정수),
  "evidence": "각 판단의 근거 한 줄",
  "confidence": "confirmed(2건 이상 일관) | estimated(1건뿐) | unknown(근거없음)"
}}

[블로그 결과]
{blogs}
"""

def gemini_text(d):
    steps=d.get("steps") if isinstance(d,dict) else None
    if isinstance(steps,list):
        for st in steps:
            if isinstance(st,dict) and st.get("type")=="model_output":
                for c in st.get("content",[]) or []:
                    if isinstance(c,dict) and c.get("text"): return c["text"]
    return json.dumps(d,ensure_ascii=False)

def gemini_extract(name, blogs):
    if not blogs:
        return {"menu":[],"corkage_won":None,"room_available":None,
                "room_size_bucket":None,"group_capacity_bucket":None,
                "parking":None,"sources":0,"evidence":"블로그 결과 없음",
                "confidence":"unknown"}
    blog_text="\n".join(f'- {b["title"]} ({b.get("date","")}): {b["desc"]}' for b in blogs)
    body=json.dumps({"model":GEMINI_MODEL,
                     "input":PROMPT.format(name=name,blogs=blog_text)}).encode()
    raw=get_json("https://generativelanguage.googleapis.com/v1beta/interactions",
                 {"Content-Type":"application/json",
                  "x-goog-api-key":GEMINI_API_KEY}, data=body)
    text=gemini_text(raw)
    text=re.sub(r"^```(json)?|```$","",text.strip(),flags=re.M).strip()
    m=re.search(r"\{.*\}",text,re.S)
    if not m:
        print(f"    [파싱실패] {text[:200]}")
        return None
    return json.loads(m.group(0))

def looks_done(it):
    """성공 판정: 근거가 있거나, '정보 없음'이 명확히 기록된 경우"""
    note = it.get("note","") or ""
    if "오류" in note or "재시도" in note: return False
    return (it.get("sources",0) > 0) or (note == "블로그 결과 없음")

def main():
    raw = sys.argv[1:]
    keyword, resume, sleep_s = "양꼬치", False, 8
    i = 0
    while i < len(raw):
        a = raw[i]
        if a == "--resume":
            resume = True
        elif a.startswith("--sleep="):
            sleep_s = int(a.split("=", 1)[1])
        elif a == "--sleep" and i + 1 < len(raw):
            sleep_s = int(raw[i + 1]); i += 1
        elif not a.startswith("--"):
            keyword = a
        i += 1
    out_path = "restaurants_raw.json"

    if not GEMINI_API_KEY or "붙여넣기" in GEMINI_API_KEY:
        print("[오류] keys.env 의 Gemini 키를 확인하세요."); return

    if resume and os.path.exists(out_path):
        places = json.load(open(out_path, encoding="utf-8"))
        print(f"[이어하기] 기존 {len(places)}곳 로드")
    else:
        places = kakao_places(keyword)

    targets = [p for p in places if not looks_done(p)] if resume else places
    print(f"[2-3단계] 처리 대상 {len(targets)}곳 "
          f"(간격 {sleep_s}초 · 429시 자동 백오프)\n")

    for i, p in enumerate(places, 1):
        if p not in targets:
            print(f"  ({i}/{len(places)}) {p['name']}  [건너뜀-이미 완료]")
            continue
        print(f"  ({i}/{len(places)}) {p['name']}")
        try:
            info = gemini_extract(p["name"], naver_blogs(p["name"]))
            if info is None: raise ValueError("응답 파싱 실패")
        except Exception as e:
            print(f"    [실패] {e} → note에 기록, 다음에 --resume 으로 재시도")
            p.update({"corkage":None,"room_available":None,"room_size_bucket":None,
                      "group_capacity_bucket":None,"parking":None,"sources":0,
                      "menu":p.get("menu",[]) or [],
                      "note":f"오류: {e}","confidence":"unknown",
                      "source":"gemini:error",
                      "verified":datetime.date.today().isoformat()})
            json.dump(places, open(out_path,"w",encoding="utf-8"),
                      ensure_ascii=False, indent=2)
            time.sleep(sleep_s); continue

        p.update({
            "menu": info.get("menu") or [],
            "corkage": info.get("corkage_won"),
            "room_available": info.get("room_available"),
            "room_size_bucket": info.get("room_size_bucket"),
            "group_capacity_bucket": info.get("group_capacity_bucket"),
            "parking": info.get("parking"),
            "sources": info.get("sources", 0),
            "note": info.get("evidence", ""),
            "confidence": info.get("confidence", "unknown"),
            "source": "gemini:blog-extract",
            "verified": datetime.date.today().isoformat(),
        })
        print(f"      -> 콜키지:{p['corkage']} 룸:{p['room_available']}"
              f"/{p['room_size_bucket']} 단체:{p['group_capacity_bucket']}"
              f" 주차:{p['parking']} [{p['confidence']}]")
        json.dump(places, open(out_path,"w",encoding="utf-8"),
                  ensure_ascii=False, indent=2)   # 중간 저장(중단 대비)
        time.sleep(sleep_s)

    print(f"\n[완료] {out_path} ({len(places)}곳)")
    left = [p['name'] for p in places if not looks_done(p)]
    if left:
        print(f"[안내] 미완료 {len(left)}곳 → python collect.py {keyword} --resume")

if __name__ == "__main__":
    main()
