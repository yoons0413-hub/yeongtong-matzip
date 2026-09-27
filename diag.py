# -*- coding: utf-8 -*-
"""
진단 스크립트 (diag.py)
- 왜 카카오/네이버가 실패하는지 원인을 정확히 짚어줍니다.
- 실패를 삼키지 않고 HTTP 상태코드 + 응답 본문을 그대로 출력합니다.

실행:  python diag.py
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import netfix  # SSL 검증 보정(Windows 엄격검증 대응)
import os, sys, json, socket, platform
import urllib.request, urllib.parse, urllib.error

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

print("=" * 68)
print("  [1] 환경 진단")
print("=" * 68)
print(f"  Python   : {sys.version.split()[0]}")
print(f"  OS       : {platform.system()} {platform.release()}")
print(f"  현재폴더 : {os.getcwd()}")
print(f"  스크립트 : {os.path.abspath(__file__)}")

# ── keys.env 찾기 (keys.env.txt 사고 포함) ────────────────────
print("\n" + "=" * 68)
print("  [2] 키 파일 찾기")
print("=" * 68)
candidates = ["keys.env", "keys.env.txt", ".env", "env.txt", "keys.txt"]
found = None
for c in candidates:
    if os.path.exists(c):
        size = os.path.getsize(c)
        tag = "  <-- 사용" if c == "keys.env" else "  <-- 이름이 잘못됨!"
        print(f"  발견: {c}  ({size} bytes){tag}")
        if c == "keys.env":
            found = c
if found is None:
    print("  [!] keys.env 를 찾지 못했습니다.")
    print("      diag.py 와 같은 폴더에 있는지 확인하세요.")
    print("      위에 목록이 있으면 그 파일 이름을 'keys.env' 로 바꾸세요.")
    sys.exit(1)

# ── 파일 내용 진단 ───────────────────────────────────────────
print("\n" + "=" * 68)
print("  [3] 키 파일 내용 진단 (BOM / 줄바꿈 / 값 길이)")
print("=" * 68)
raw = open(found, "rb").read()
bom = raw[:3] == b"\xef\xbb\xbf"
crlf = b"\r\n" in raw
print(f"  BOM(눈에 안 보이는 앞머리 문자) : {'있음  <== 문제!' if bom else '없음  (정상)'}")
print(f"  Windows 줄바꿈(CRLF)            : {'있음' if crlf else '없음'}")
if bom:
    print("      BOM이 있으면 파일 첫 줄의 키 이름이 깨져서 그 키만 못 읽습니다.")

text = raw.decode("utf-8-sig")

def mask(v):
    v = v.strip()
    if not v:
        return "(빈 값)"
    if len(v) <= 8:
        return f"{v[:2]}** (길이 {len(v)})"
    return f"{v[:4]}...{v[-4:]} (길이 {len(v)})"

env = {}
print()
for lineno, line in enumerate(text.splitlines(), 1):
    if not line.strip() or line.strip().startswith("#"):
        continue
    if "=" not in line:
        print(f"  L{lineno}: '=' 없음 -> 무시됨 : {line[:40]}")
        continue
    k, v = line.split("=", 1)
    k, v = k.strip(), v.strip().strip('"').strip("'")
    env[k] = v
    print(f"  L{lineno}: {k:18s} = {mask(v)}")

print()
need = ["KAKAO_REST_KEY", "NAVER_HUB_ID", "NAVER_HUB_SECRET", "GEMINI_API_KEY"]
for n in need:
    ok = bool(env.get(n))
    print(f"  {n:18s} : {'OK  있음' if ok else '!!  없음 (문제)'}")

# ── 네트워크 도달성 ─────────────────────────────────────────
print("\n" + "=" * 68)
print("  [4] 네트워크 도달성 (DNS + TCP 443)")
print("=" * 68)
net_ok = {}
for host in ["dapi.kakao.com", "naverapihub.apigw.ntruss.com",
             "generativelanguage.googleapis.com"]:
    try:
        ip = socket.gethostbyname(host)
        s = socket.create_connection((host, 443), timeout=6)
        s.close()
        net_ok[host] = True
        print(f"  [정상]  {host}  (IP {ip})")
    except Exception as e:
        net_ok[host] = False
        print(f"  [차단?] {host}  -> {type(e).__name__}: {e}")

# ── API 호출 (실패 시 전부 출력) ─────────────────────────────
def interpret(code, body, label):
    print("  >> 원인 후보:")
    if "카카오" in label:
        if code == 401:
            print("     - REST API 키가 틀렸거나 비어 있음 (JavaScript 키를 넣은 경우도 동일)")
            print("     - 카카오 콘솔 > 앱 > 앱 키 > REST API 키 재확인")
        elif code == 403:
            print("     - 콘솔에서 카카오맵/로컬 사용 설정이 꺼져 있음")
            print("     - 무료 쿼터가 '첫 번째 활성화 앱'에만 주어지는 제한에 걸림")
        elif code == 400:
            print("     - 파라미터 형식 문제 (반경/좌표 등)")
    if "네이버" in label:
        if code == 401:
            print("     - 헤더 이름 오타 또는 키 값 오류")
            print("     - 반드시 X-NCP-APIGW-API-KEY-ID / X-NCP-APIGW-API-KEY 사용")
        elif code == 403:
            print("     - NAVER API HUB 콘솔에서 '서비스 이용 신청' 또는 Application에 블로그 API 미선택")
        elif code == 404:
            print("     - 경로 오타 (/search/v1/blog 인지 확인)")
        elif code == 400:
            print("     - 쿼리 파라미터 오류 (SE01~SE06 계열)")
    if body:
        t = body.strip()
        if t.startswith("{"):
            try:
                d = json.loads(t)
                if isinstance(d, dict):
                    for k in ("errorCode", "code", "error"):
                        if k in d:
                            print(f"     - 서버 오류 식별자 {k} = {d[k]}")
            except Exception:
                pass

def api_call(url, headers, label):
    print("\n" + "-" * 68)
    print(f"  [API 호출] {label}")
    print("-" * 68)
    print(f"  URL  : {url[:110]}")
    print(f"  헤더 : {', '.join(headers.keys())}")
    try:
        req = urllib.request.Request(url, headers=headers)
        with netfix.urlopen(req, timeout=30) as r:
            body = r.read().decode("utf-8", "replace")
        print(f"  결과 : [성공] HTTP {r.status}")
        print(f"  응답 : {body[:280]}")
        return True
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        print(f"  결과 : [실패] HTTP {e.code}")
        print(f"  응답 : {body[:400]}")
        interpret(e.code, body, label)
        return False
    except Exception as e:
        print(f"  결과 : [실패] 예외 {type(e).__name__}: {e}")
        if not net_ok.get("dapi.kakao.com", True):
            print("  >> 네트워크가 차단된 것으로 보입니다 (위 4번 항목 참고)")
        return False

print("\n" + "=" * 68)
print("  [5] 실제 API 호출")
print("=" * 68)

results = {}

qs = urllib.parse.urlencode({
    "query": "양꼬치", "x": 127.0465, "y": 37.2596,
    "radius": 10000, "category_group_code": "FD6", "size": 3})
results["카카오"] = api_call(
    f"https://dapi.kakao.com/v2/local/search/keyword.json?{qs}",
    {"Authorization": f"KakaoAK {env.get('KAKAO_REST_KEY','')}"},
    "카카오 로컬 - 키워드 장소 검색")

qs = urllib.parse.urlencode({
    "query": "양꼬치 콜키지", "display": 2, "start": 1,
    "sort": "sim", "format": "json"})
results["네이버"] = api_call(
    f"https://naverapihub.apigw.ntruss.com/search/v1/blog?{qs}",
    {"X-NCP-APIGW-API-KEY-ID": env.get("NAVER_HUB_ID", ""),
     "X-NCP-APIGW-API-KEY":    env.get("NAVER_HUB_SECRET", "")},
    "NAVER API HUB - 블로그 검색")

body = json.dumps({"model": env.get("GEMINI_MODEL", "gemini-3.6-flash"),
                   "input": "1+1=?"}).encode()
print("\n" + "-" * 68)
print("  [API 호출] Gemini")
print("-" * 68)
try:
    req = urllib.request.Request(
        "https://generativelanguage.googleapis.com/v1beta/interactions",
        data=body,
        headers={"Content-Type": "application/json",
                 "x-goog-api-key": env.get("GEMINI_API_KEY", "")})
    with netfix.urlopen(req, timeout=40) as r:
        d = json.loads(r.read().decode("utf-8", "replace"))
    print(f"  결과 : [성공] HTTP {r.status}")
    results["Gemini"] = True
except urllib.error.HTTPError as e:
    print(f"  결과 : [실패] HTTP {e.code}  {e.read().decode('utf-8','replace')[:200]}")
    results["Gemini"] = False
except Exception as e:
    print(f"  결과 : [실패] {type(e).__name__}: {e}")
    results["Gemini"] = False

print("\n" + "=" * 68)
print("  [6] 최종 요약")
print("=" * 68)
for k, v in results.items():
    print(f"  {'OK  성공' if v else '!!  실패'}   {k}")
print()
print("  * 위 [3]에서 키가 '없음'으로 나오면 -> 파일 인코딩(BOM)/이름 문제입니다.")
print("  * 위 [4]에서 '차단?'이 나오면 -> 회사/학교망 또는 백신 방화벽 문제입니다.")
print("  * 위 [5]에서 HTTP 401/403이 나오면 -> 키 종류/헤더/콘솔 설정 문제입니다.")
print("  * 이 화면 전체를 그대로 복사해서 보여주시면 원인을 특정할 수 있습니다.")
