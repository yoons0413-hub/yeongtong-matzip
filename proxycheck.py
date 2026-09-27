# -*- coding: utf-8 -*-
"""
proxycheck.py  -  "카카오/네이버만 실패"의 진짜 원인(네트워크 경로) 판정

앞선 두 결과가 서로 모순처럼 보입니다.
  * raw TCP(직접 연결)로 kakao/naver  -> timeout(연결 자체가 안 됨)
  * urllib(프록시를 자동 사용)으로 시도 -> SSL 인증서 단계까지 도달
즉, "직접 나가는 길은 막혀 있고, 프록시를 거치는 길이 따로 있다"는 뜻입니다.

이 스크립트가 확인하는 것
  [1] 이 PC에 프록시가 설정돼 있는가 (환경변수 / 레지스트리 / WinHTTP)
  [2] 같은 주소를 (A)직접 (B)프록시경유 (C)프록시무시 로 각각 열어보면 어디로 통하는가
  [3] netfix 보정을 적용한 상태로 실제 도메인에 접속되는가
  [4] 결론 + 다음 조치
"""
import os, sys, ssl, socket, platform, subprocess
import urllib.request, urllib.parse, urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

try:
    import netfix
    HAVE_NETFIX = True
except Exception as e:
    HAVE_NETFIX = False
    print("[경고] netfix.py 를 불러오지 못했습니다:", e)
    print("       netfix.py 를 이 폴더에 함께 두세요.")

print("=" * 68)
print("  [0] 환경")
print("=" * 68)
print("  Python :", sys.version.split()[0])
print("  OS     :", platform.platform())
print("  폴더   :", HERE)

# ---------------------------------------------------------------- [1]
print()
print("=" * 68)
print("  [1] 프록시 설정 탐지")
print("=" * 68)

FOUND_ENV = False
for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy",
          "ALL_PROXY", "NO_PROXY", "no_proxy"):
    v = os.environ.get(k)
    if v:
        FOUND_ENV = True
        print(f"  환경변수 {k} = {v}")
if not FOUND_ENV:
    print("  환경변수 프록시 : (없음)")

try:
    proxies_env = urllib.request.getproxies()
except Exception as e:
    proxies_env = {}
    print("  getproxies() 실패:", e)
print("  파이썬이 자동 인식한 프록시 :", proxies_env if proxies_env else "(없음)")

REG_PROXY = None
try:
    import winreg
    p = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"
    kk = winreg.OpenKey(winreg.HKEY_CURRENT_USER, p)

    def _q(n):
        try:
            return winreg.QueryValueEx(kk, n)[0]
        except Exception:
            return None

    en, sv, ov = _q("ProxyEnable"), _q("ProxyServer"), _q("ProxyOverride")
    print(f"  레지스트리 : ProxyEnable={en}  ProxyServer={sv}  ProxyOverride={ov}")
    if en and sv:
        REG_PROXY = str(sv) if "://" in str(sv) else "http://" + str(sv)
except Exception as e:
    print("  레지스트리 읽기 실패 :", type(e).__name__, e)

try:
    out = subprocess.run(["netsh", "winhttp", "show", "proxy"],
                         capture_output=True, text=True, timeout=10)
    print("  [netsh winhttp show proxy]")
    for line in (out.stdout or "").strip().splitlines():
        print("     ", line.strip())
except Exception as e:
    print("  netsh 실행 실패 :", type(e).__name__, e)

# ---------------------------------------------------------------- [2]
print()
print("=" * 68)
print("  [2] 경로 비교 (직접 / 프록시 경유 / 프록시 무시)")
print("=" * 68)

HOSTS = [("카카오", "dapi.kakao.com"),
         ("네이버", "naverapihub.apigw.ntruss.com"),
         ("구글  ", "generativelanguage.googleapis.com")]


def tcp_direct(host, port=443, t=8):
    try:
        with socket.create_connection((host, port), timeout=t):
            return True, "OK"
    except Exception as e:
        return False, type(e).__name__


def http_via(url, use_proxy):
    """use_proxy=True  -> 환경/레지스트리 프록시 사용
       use_proxy=False -> 프록시 무시하고 직접"""
    try:
        ph = urllib.request.ProxyHandler(proxies_env if use_proxy else {})
        op = urllib.request.build_opener(ph)
        op.addheaders = [("User-Agent", "Mozilla/5.0")]
        with op.open(url, timeout=15) as r:
            return True, f"HTTP {r.status}"
    except urllib.error.HTTPError as e:
        return True, f"HTTP {e.code}(서버 도달)"
    except Exception as e:
        return False, f"{type(e).__name__}: {str(e)[:60]}"


RESULT = {}
for label, host in HOSTS:
    url = f"https://{host}/"
    d_ok, d_msg = tcp_direct(host)
    p_ok, p_msg = http_via(url, True)
    n_ok, n_msg = http_via(url, False)
    RESULT[label.strip()] = {"direct": d_ok, "proxy": p_ok, "noproxy": n_ok}
    print(f"  {label} ({host})")
    print(f"      직접 TCP 443        : {'OK' if d_ok else '실패'}  {d_msg}")
    print(f"      프록시 경유 HTTPS   : {'도달' if p_ok else '실패'}  {p_msg}")
    print(f"      프록시 무시 HTTPS   : {'도달' if n_ok else '실패'}  {n_msg}")

# ---------------------------------------------------------------- [3]
print()
print("=" * 68)
print("  [3] netfix 보정 적용 후 실제 접속")
print("=" * 68)

if HAVE_NETFIX:
    print("  netfix 상태:", netfix.diagnose())

    def netfix_get(url):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with netfix.urlopen(req, timeout=20) as r:
                return True, f"HTTP {r.status}"
        except urllib.error.HTTPError as e:
            return True, f"HTTP {e.code}(서버 도달)"
        except Exception as e:
            return False, f"{type(e).__name__}: {str(e)[:70]}"

    for label, host in HOSTS:
        ok, msg = netfix_get(f"https://{host}/")
        print(f"  {label} : {'도달' if ok else '실패'}  {msg}")
else:
    print("  (netfix.py 없음 → 건너뜀)")

# ---------------------------------------------------------------- [4]
print()
print("=" * 68)
print("  [4] 결론")
print("=" * 68)

core = ["카카오", "네이버"]
core_direct = [RESULT[c]["direct"] for c in core]
core_proxy = [RESULT[c]["proxy"] for c in core]

if not any(core_direct) and any(core_proxy):
    print("  >> 원인 확정 A : '직접 연결 차단 + 프록시 경유 필요'")
    print("     카카오/네이버는 프록시를 통해서만 나갈 수 있는 망입니다.")
    print("     (구글은 직접 통과되므로 유독 구글만 성공한 것)")
    print("     조치: netfix.py 를 둔 채 실행하면 프록시+인증서를 자동 처리합니다.")
elif not any(core_direct) and not any(core_proxy):
    print("  >> 원인 확정 B : '카카오/네이버 도메인 완전 차단'")
    print("     사내 보안장비가 이 도메인 자체를 막고 있습니다.")
    print("     조치 1) 휴대폰 핫스팟/집 와이파이로 실행  ← 가장 빠름")
    print("     조치 2) 사내망 관리자에게 dapi.kakao.com, naverapihub.apigw.ntruss.com 허용 요청")
elif any(core_direct):
    print("  >> 결론 : 이 PC 에서는 직접 연결도 열려 있습니다.")
    print("     남은 문제는 '인증서 검증 방식'뿐입니다 → netfix 로 해결됩니다.")
else:
    print("  >> 추가 확인 필요 : 위 [2]/[3] 출력 전체를 보내주세요.")

print("  " + "-" * 62)
print("  ※ [3] 결과도 함께 보여주시면 최종 해법을 확정할 수 있습니다.")
