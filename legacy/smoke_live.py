# -*- coding: utf-8 -*-
"""
smoke_live.py — 집(개방망)에서 API 3종이 열려 있는지 '한 줄'로 확인하는 스모크 테스트

    python smoke_live.py

출력 예:
    카카오 : PASS (식당 15곳)
    네이버 : PASS (블로그 total 29,455)
    Gemini : PASS
    => DATA_SOURCE=live 로 전환 가능

실패하면 원인 한 줄과 함께 exit code 1 을 돌려준다.
"""
import os
import sys
import json
import urllib.parse
import urllib.request
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from providers import _urlopen, load_env, KAKAO_URL, NAVER_URL, GEMINI_URL, \
    CENTER_LNG, CENTER_LAT, RADIUS_M

env = load_env()
fails = 0


def line(name, ok, detail):
    print(f"  {'PASS' if ok else 'FAIL'}  {name:6s}: {detail}")
    return ok


# 카카오
try:
    qs = urllib.parse.urlencode({"query": "양꼬치", "x": CENTER_LNG, "y": CENTER_LAT,
                                 "radius": RADIUS_M, "category_group_code": "FD6", "size": 5})
    req = urllib.request.Request(f"{KAKAO_URL}?{qs}",
                                 headers={"Authorization": f"KakaoAK {env.get('KAKAO_REST_KEY','')}"})
    with _urlopen(req, timeout=25) as r:
        d = json.loads(r.read().decode("utf-8"))
    if not line("카카오", True, f"HTTP 200 · 식당 {len(d.get('documents', []))}곳"):
        fails += 1
except Exception as e:
    line("카카오", False, f"{type(e).__name__}: {str(e)[:80]}")
    fails += 1

# 네이버
try:
    qs = urllib.parse.urlencode({"query": "양꼬치 콜키지", "display": 1})
    req = urllib.request.Request(f"{NAVER_URL}?{qs}", headers={
        "X-NCP-APIGW-API-KEY-ID": env.get("NAVER_HUB_ID", ""),
        "X-NCP-APIGW-API-KEY": env.get("NAVER_HUB_SECRET", "")})
    with _urlopen(req, timeout=25) as r:
        d = json.loads(r.read().decode("utf-8"))
    line("네이버", True, f"HTTP 200 · 블로그 total {int(d.get('total') or 0):,}")
except Exception as e:
    line("네이버", False, f"{type(e).__name__}: {str(e)[:80]}")
    fails += 1

# Gemini
try:
    body = json.dumps({"model": env.get("GEMINI_MODEL", "gemini-3.6-flash"),
                       "input": "ping"}).encode("utf-8")
    req = urllib.request.Request(GEMINI_URL, data=body, headers={
        "Content-Type": "application/json", "x-goog-api-key": env.get("GEMINI_API_KEY", "")})
    with _urlopen(req, timeout=40) as r:
        line("Gemini", True, f"HTTP {r.status}")
except urllib.error.HTTPError as e:
    line("Gemini", e.code == 429, f"HTTP {e.code}" + (" (속도제한, 정상)" if e.code == 429 else ""))
    fails += 0 if e.code == 429 else 1
except Exception as e:
    line("Gemini", False, f"{type(e).__name__}: {str(e)[:80]}")
    fails += 1

print()
if fails == 0:
    print("  => 전부 통과. 다음 명령으로 실측 데이터 사이트를 만들 수 있습니다:")
    print("     python build_site.py --source live --query 양꼬치")
else:
    print(f"  => {fails}건 실패. (실패해도 build_site.py 는 자동으로 샘플 데이터로 폴백합니다)")
sys.exit(0 if fails == 0 else 1)
