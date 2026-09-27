# -*- coding: utf-8 -*-
"""
netfix.py  (v2)  -  SSL/프록시 보정 모듈  (Windows 사내망·학교망 대응)

■ 해결하는 두 가지 문제
  1) 인증서 검증 실패
     Python 3.13 부터 기본 SSL 검증에 '엄격(RFC5280 세부규칙)모드'
     (VERIFY_X509_STRICT)가 켜집니다. 사내망 SSL 검사(프록시) 인증서는
     basicConstraints 를 critical 로 표시하지 않아 이 규칙에 걸립니다
     -> "Basic Constraints of CA cert not marked critical"
  2) 신뢰할 수 있는 루트 CA 부재
     회사/학교의 SSL 검사용 루트 CA 는 Windows 인증서 저장소에는 있지만
     파이썬의 기본 번들(certifi)에는 없습니다.
     -> Windows 저장소의 CA 를 SSL 컨텍스트에 직접 불러옵니다. (pip 불필요)

■ 보안 수준
  * 체인 검증(verify_mode=CERT_REQUIRED) : 유지
  * 호스트명 검증(check_hostname)        : 유지
  * 추가로 신뢰하는 CA                    : Windows가 이미 신뢰하는 CA만
  * 끄는 것                               : Python 3.13+ 에서 새로 켜진 세부규칙 1개
  => Windows 브라우저가 신뢰하는 수준과 사실상 동일하게 동작합니다.

■ 사용법
  import netfix
  with netfix.urlopen(req, timeout=60) as r: ...
"""
import os
import ssl
import sys
import urllib.request

_state = {"strict_off": False, "win_certs": 0, "proxy": None}


# ── Windows 레지스트리에 프록시가 있으면 환경변수로 승격 ─────────────
def install_proxy_from_registry():
    if any(os.environ.get(k) for k in ("HTTPS_PROXY", "https_proxy",
                                       "HTTP_PROXY", "http_proxy")):
        return None                      # 이미 설정돼 있으면 그대로 사용
    if not sys.platform.startswith("win"):
        return None
    try:
        import winreg
        k = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Internet Settings")
        enabled = winreg.QueryValueEx(k, "ProxyEnable")[0]
        server = winreg.QueryValueEx(k, "ProxyServer")[0]
        if enabled and server:
            url = str(server) if "://" in str(server) else "http://" + str(server)
            os.environ["HTTP_PROXY"] = url
            os.environ["HTTPS_PROXY"] = url
            return url
    except Exception:
        return None
    return None


# ── Windows 인증서 저장소(ROOT/CA)의 CA 를 컨텍스트에 적재 ───────────
def _load_windows_certs(ctx):
    n = 0
    if not hasattr(ssl, "enum_certificates"):     # Windows 전용 API
        return 0
    for store in ("ROOT", "CA"):
        try:
            for der, _enc, _trust in ssl.enum_certificates(store):
                try:
                    ctx.load_verify_locations(cadata=der)
                    n += 1
                except Exception:
                    pass
        except Exception:
            pass
    return n


# ── SSL 컨텍스트 생성 ───────────────────────────────────────────────
def make_context():
    ctx = ssl.create_default_context()
    strict = getattr(ssl, "VERIFY_X509_STRICT", 0)
    if strict:
        ctx.verify_flags &= ~strict
        _state["strict_off"] = True
    _state["win_certs"] = _load_windows_certs(ctx)
    return ctx


_state["proxy"] = install_proxy_from_registry()
_CTX = make_context()


# ── urllib.request.urlopen 의 대체 함수 ─────────────────────────────
def urlopen(req, timeout=60):
    return urllib.request.urlopen(req, timeout=timeout, context=_CTX)


def diagnose():
    ctx = make_context()
    strict = getattr(ssl, "VERIFY_X509_STRICT", 0)
    return {
        "strict_mode_off": bool(strict and not (ctx.verify_flags & strict)),
        "windows_certs_loaded": _state["win_certs"],
        "proxy_from_registry": _state["proxy"],
        "check_hostname": ctx.check_hostname,
        "verify_mode": str(ctx.verify_mode),
    }


if __name__ == "__main__":
    import json as _json
    print(_json.dumps(diagnose(), ensure_ascii=False, indent=2))
