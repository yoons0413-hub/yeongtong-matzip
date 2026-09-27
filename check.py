# -*- coding: utf-8 -*-
# 키 3개 단건 점검용. Gemini는 여러 모델/엔드포인트를 자동으로 시도합니다.
# 사용법:  python check.py
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import netfix  # SSL 검증 보정(Windows 엄격검증 대응)
import os, json, urllib.request, urllib.parse

def load_env(path="keys.env"):
    if not os.path.exists(path):
        print("[오류] keys.env 파일이 없습니다."); return False
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    return True

def raw_call(url, headers=None, data=None):
    req = urllib.request.Request(url, data=data, headers=headers or {})
    with netfix.urlopen(req, timeout=40) as r:
        return json.loads(r.read().decode("utf-8"))

def call(url, headers=None, data=None, label="", hint=""):
    print(f"\n{'='*50}\n  {label}\n{'='*50}")
    try:
        body = raw_call(url, headers, data)
        print("  [성공] 인증 통과!")
        print(f"  응답 일부: {json.dumps(body, ensure_ascii=False)[:350]}")
        return True, body
    except urllib.error.HTTPError as e:
        err = e.read().decode("utf-8")[:350]
        print(f"  [실패] HTTP {e.code}")
        print(f"  서버 응답: {err}")
        return False, None
    except Exception as e:
        print(f"  [실패] {e}")
        return False, None

# ---- Gemini: 모델/엔드포인트 자동 탐색 ----
GEMINI_MODELS = ["gemini-3.6-flash", "gemini-3.8-flash",
                 "gemini-2.5-flash", "gemini-flash-latest"]

def try_gemini(key):
    print(f"\n{'='*50}\n  3) Gemini (모델/엔드포인트 자동 탐색)\n{'='*50}")
    # (a) interactions 엔드포인트
    for m in GEMINI_MODELS:
        body = json.dumps({"model": m, "input": "1+1=?"}).encode()
        ok, resp = call("https://generativelanguage.googleapis.com/v1beta/interactions",
                        {"Content-Type": "application/json",
                         "x-goog-api-key": key}, body,
                        f"  (a) interactions + {m}")
        if ok:
            print(f"\n  >>> 성공 조합: interactions / {m}")
            return ("interactions", m)
    # (b) generateContent 엔드포인트
    for m in GEMINI_MODELS:
        url = (f"https://generativelanguage.googleapis.com/v1beta/"
               f"models/{m}:generateContent")
        body = json.dumps({"contents": [{"parts": [{"text": "1+1=?"}]}]}).encode()
        ok, resp = call(url, {"Content-Type": "application/json",
                              "x-goog-api-key": key}, body,
                        f"  (b) generateContent + {m}")
        if ok:
            print(f"\n  >>> 성공 조합: generateContent / {m}")
            return ("generateContent", m)
    print("\n  >>> Gemini: 사용 가능한 조합을 찾지 못했습니다.")
    return (None, None)

def main():
    if not load_env():
        return
    results = {}

    qs = urllib.parse.urlencode({
        "query": "양꼬치", "x": 127.0465, "y": 37.2596,
        "radius": 10000, "category_group_code": "FD6", "size": 3})
    ok, _ = call(f"https://dapi.kakao.com/v2/local/search/keyword.json?{qs}",
                 {"Authorization": f"KakaoAK {os.getenv('KAKAO_REST_KEY','')}"},
                 None, "1) 카카오 로컬 (식당 검색)")
    results["카카오"] = ok

    qs = urllib.parse.urlencode({"query": "양꼬치 콜키지", "display": 2,
                                 "start": 1, "sort": "sim", "format": "json"})
    ok, _ = call(f"https://naverapihub.apigw.ntruss.com/search/v1/blog?{qs}",
                 {"X-NCP-APIGW-API-KEY-ID": os.getenv("NAVER_HUB_ID", ""),
                  "X-NCP-APIGW-API-KEY":    os.getenv("NAVER_HUB_SECRET", "")},
                 None, "2) NAVER API HUB (블로그 검색)")
    results["네이버"] = ok

    gkey = os.getenv("GEMINI_API_KEY", "")
    if not gkey or "붙여넣기" in gkey:
        print("\n  3) Gemini - [건너뜀] 키 없음")
        results["Gemini"] = None
        combo = (None, None)
    else:
        combo = try_gemini(gkey)
        results["Gemini"] = combo[0] is not None

    print(f"\n{'='*50}\n  결과 요약\n{'='*50}")
    for k, v in results.items():
        print(f"  {'✅' if v else ('⏭️ 건너뜀' if v is None else '❌')}  {k}")
    if combo[0]:
        print(f"\n  ★ Gemini 성공 조합 → 엔드포인트: {combo[0]}, 모델: {combo[1]}")
        print("  (이 두 값을 알려주시면 collect.py에 반영합니다.)")

if __name__ == "__main__":
    main()
