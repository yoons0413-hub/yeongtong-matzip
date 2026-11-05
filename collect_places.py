# -*- coding: utf-8 -*-
"""
collect_places.py — 카카오 로컬로 반경 내 음식점을 '빠짐없이' 수집 (적응형 4분할 스윕)

왜 새로 만들었나
  카카오 카테고리 검색은 한 번에 최대 45곳(15개 × 3쪽)까지만 돌려준다.
  이전 rebuild_final2.py 는 900m 원으로 훑어서, 식당이 밀집한 곳(영통구청·인계동 등)은
  45곳에서 잘려 나머지가 통째로 빠졌다. (예: 영통구 효원로 '스시선' 누락)

방식
  1) 반경 원을 감싸는 사각형에서 시작
  2) 사각형 안 음식점 수(meta.total_count)가 45를 넘으면 4등분해서 다시 조회 (재귀)
  3) 45 이하가 된 칸에서만 1~3쪽을 받아 모은다 → 누락 없음
  4) 원 밖 사각형은 건너뛴다

기존 데이터 처리
  · 같은 카카오 ID 는 후기·근거·메뉴·수집일을 그대로 보존하고, 이름/주소/전화/업종만 최신으로 갱신
  · 이번 스윕에서 안 나온 기존 식당은 (스윕이 오류 없이 끝났을 때만) 폐업/이전으로 보고 제외

무과금: 카카오 로컬 무료 쿼터 안에서만 동작 (--max-calls 로 상한, 기본 30,000콜).
사용: python collect_places.py [--radius 10] [--max-calls 30000] [--dry]
"""
import os, sys, json, math, time, argparse, datetime
import urllib.request, urllib.parse, urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import store
os.chdir(HERE)
try:
    import netfix
    _open = netfix.urlopen
except Exception:
    def _open(req, timeout=20):
        return urllib.request.urlopen(req, timeout=timeout)


def load_env():
    env = dict(os.environ)
    p = os.path.join(HERE, "keys.env")
    if os.path.exists(p):
        for line in open(p, encoding="utf-8-sig"):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    return env


ENV = load_env()
KEY = ENV.get("KAKAO_REST_KEY", "")
ap = argparse.ArgumentParser()
ap.add_argument("--data", default="restaurants_all.json")
ap.add_argument("--radius", type=float, default=0, help="(선택) 모든 기준점 반경을 이 값(km)으로 덮어씀. 0이면 기준점별 기본 반경")
ap.add_argument("--centers", default="", help="이번에 훑을 기준점 key (쉼표). 비우면 전체. 예: gn  → 강남만 수집, 다른 지역 데이터는 그대로")
ap.add_argument("--max-calls", type=int, default=30000)
ap.add_argument("--code", default="FD6", help="카카오 카테고리 코드 (FD6=음식점, CE7=카페)")
ap.add_argument("--dry", action="store_true", help="저장하지 않고 개수만 출력")
ap.add_argument("--dists-only", action="store_true", help="스윕 없이 기준점 좌표만 확인해 기존 식당의 기준점별 거리를 다시 계산 (카카오 호출 = 기준점 수)")
ap.add_argument("--new-only", action="store_true", help="첫 기준점 원 안(이미 수집한 구역)은 건너뛰고 새 구역만 훑음")
args = ap.parse_args()

CLAT, CLNG = 37.2596035813079, 127.04662480454          # 영통구청 (첫 번째 기준점, dist_m 기준)
# 기준점 목록 (지역 region 별로 사이트 페이지가 나뉨). 좌표는 실행 시 카카오 키워드 검색으로 확인
CENTERS = [{"key": "yt", "name": "영통구청", "query": "영통구청", "lat": CLAT, "lng": CLNG, "km": 10, "region": "suwon"},
           {"key": "gg", "name": "광교중앙역", "query": "광교중앙역 신분당선", "lat": None, "lng": None, "km": 10, "region": "suwon"},
           {"key": "gn", "name": "강남역", "query": "강남역 2호선", "lat": None, "lng": None, "km": 5, "region": "gangnam"},
           # 역·명소 기준점(반경 5km, 2026-11 추가) — 영통구청 10km 안이라 식당 목록은 그대로, 거리 기준·후기 우선 수집에 사용
           # ap = 카카오 확인 전 임시 좌표(수집 워크플로가 카카오 키워드 검색으로 정확한 좌표로 바꿈)
           {"key": "ytst", "name": "영통역", "query": "영통역 수인분당선", "lat": None, "lng": None, "km": 5, "region": "suwon", "focus": True, "ap": (37.251568, 127.071183)},
           {"key": "mp", "name": "망포역", "query": "망포역 수인분당선", "lat": None, "lng": None, "km": 5, "region": "suwon", "focus": True, "ap": (37.245795, 127.057353)},
           {"key": "mtg", "name": "매탄권선역", "query": "매탄권선역 수인분당선", "lat": None, "lng": None, "km": 5, "region": "suwon", "focus": True, "ap": (37.252321, 127.040550)},
           {"key": "swch", "name": "수원시청역", "query": "수원시청역 수인분당선", "lat": None, "lng": None, "km": 5, "region": "suwon", "focus": True, "ap": (37.261911, 127.030736)},
           {"key": "mg", "name": "매교역", "query": "매교역 수인분당선", "lat": None, "lng": None, "km": 5, "region": "suwon", "focus": True, "ap": (37.265481, 127.015678)},
           {"key": "hh", "name": "화성행궁", "query": "화성행궁", "lat": None, "lng": None, "km": 5, "region": "suwon", "focus": True, "ap": (37.281870, 127.013778)}]
FOCUS_SINCE = "2026-11-05"      # 역·명소 기준점 추가일: 이 날 이전에 수집했는데 후기가 없던 곳은 한 번 더 찾아봄
REGIONS = {"suwon": "수원 영통·광교", "gangnam": "서울 강남"}
for c in CENTERS:
    if args.radius:
        c["km"] = args.radius
    c["rm"] = c["km"] * 1000
RM = CENTERS[0]["rm"]
ACTIVE_KEYS = set(x.strip() for x in args.centers.split(",") if x.strip()) or set(c["key"] for c in CENTERS)
ACTIVE = [c for c in CENTERS if c["key"] in ACTIVE_KEYS]
C = {"calls": 0, "fail": 0, "cells": 0, "split": 0, "dense": 0}
DENSE_WORDS = ["한식", "중식", "일식", "양식", "분식", "치킨", "피자", "고기", "국밥", "면", "술집", "카페", "베이커리", "패스트푸드", "아시아", "뷔페", "음식점"]
FOUND = {}


def hav(la, lo, cla=None, clo=None):
    cla = CLAT if cla is None else cla; clo = CLNG if clo is None else clo
    p1, p2 = math.radians(cla), math.radians(la)
    dp, dl = p2 - p1, math.radians(lo - clo)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371000 * 2 * math.asin(math.sqrt(a))


def kw_api(params):
    return api(params, "https://dapi.kakao.com/v2/local/search/keyword.json")


def api(params, url="https://dapi.kakao.com/v2/local/search/category.json"):
    if C["calls"] >= args.max_calls:
        raise RuntimeError("호출 상한 도달(--max-calls)")
    qs = urllib.parse.urlencode(params)
    delay = 1.0
    for a in range(5):
        C["calls"] += 1
        try:
            req = urllib.request.Request(url + "?" + qs,
                                         headers={"Authorization": f"KakaoAK {KEY}"})
            with _open(req, timeout=20) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise RuntimeError(f"카카오 인증/권한 오류 HTTP {e.code} — KAKAO_REST_KEY 확인")
            if e.code == 429:
                print(f"   [429] 카카오 속도 제한 → {delay:.0f}초 대기 (과금 아님)")
        except Exception:
            pass
        time.sleep(delay); delay *= 2
    C["fail"] += 1
    return None


def rect_outside_circle(x1, y1, x2, y2):
    # 모든 기준점 원 밖이면 건너뜀. --new-only 면 첫 기준점(이미 수집한 원) 안에 완전히 들어간 칸도 건너뜀
    out_all = True
    for c in ACTIVE:
        nx, ny = min(max(c["lng"], x1), x2), min(max(c["lat"], y1), y2)
        if hav(ny, nx, c["lat"], c["lng"]) <= c["rm"] + 50:
            out_all = False
            break
    if out_all:
        return True
    if args.new_only:
        c0 = CENTERS[0]
        if all(hav(y, x, c0["lat"], c0["lng"]) <= RM - 50 for x in (x1, x2) for y in (y1, y2)):
            return True
    return False


def in_union(la, lo, centers=None):
    return any(hav(la, lo, c["lat"], c["lng"]) <= c["rm"] for c in (centers or ACTIVE))


def region_of(la, lo):
    best = None
    for c in CENTERS:
        dd = hav(la, lo, c["lat"], c["lng"])
        if dd <= c["rm"] and (best is None or dd < best[0]):
            best = (dd, c["region"])
    return best[1] if best else None


def resolve_centers():
    for c in CENTERS:
        if c["lat"] is not None:
            continue
        d = kw_api({"query": c["query"], "size": 1})
        doc = (d or {}).get("documents", [{}])[0] if d and d.get("documents") else None
        if not doc:
            raise RuntimeError(f"기준점 '{c['name']}' 좌표를 찾지 못함")
        c["lat"], c["lng"] = float(doc["y"]), float(doc["x"])
        print(f"[기준점] {c['name']} = {doc['place_name']} ({c['lat']:.5f}, {c['lng']:.5f})", flush=True)


def sweep(x1, y1, x2, y2, depth=0):
    if rect_outside_circle(x1, y1, x2, y2):
        return
    rect = f"{x1:.6f},{y1:.6f},{x2:.6f},{y2:.6f}"
    base = {"category_group_code": args.code, "rect": rect, "size": 15}
    d = api(dict(base, page=1))
    if d is None:
        return
    total = d.get("meta", {}).get("total_count", 0)
    if total == 0:
        return
    # 45곳 초과 → 4분할 (칸 한 변이 약 20m 미만이면 더 못 쪼갬)
    if total > 45 and (x2 - x1) > 0.0002:
        C["split"] += 1
        mx, my = (x1 + x2) / 2, (y1 + y2) / 2
        for a, b, c, e in ((x1, y1, mx, my), (mx, y1, x2, my), (x1, my, mx, y2), (mx, my, x2, y2)):
            sweep(a, b, c, e, depth + 1)
        return
    C["cells"] += 1
    if total > 45:
        # 더 못 쪼개는 칸(대형 건물·푸드코트 등에 수십 곳이 같은 좌표) → 업종 단어별 키워드 검색으로 보충
        C["dense"] += 1
        for kw in DENSE_WORDS:
            for page in (1, 2, 3):
                dd = kw_api(dict(query=kw, category_group_code=args.code, rect=rect, size=15, page=page))
                if not dd:
                    break
                for doc in dd.get("documents", []):
                    FOUND[doc["id"]] = doc
                if dd.get("meta", {}).get("is_end", True):
                    break
    docs = list(d.get("documents", []))
    page = 1
    while not d.get("meta", {}).get("is_end", True) and page < 3:
        page += 1
        d = api(dict(base, page=page))
        if d is None:
            break
        docs += d.get("documents", [])
    for doc in docs:
        FOUND[doc["id"]] = doc
    if C["cells"] % 50 == 0:
        print(f"   ...칸 {C['cells']} · 분할 {C['split']} · 수집 {len(FOUND):,}곳 · 콜 {C['calls']:,}", flush=True)


def centers_meta():
    return [dict({k: c[k] for k in ("key", "name", "lat", "lng", "km", "region")},
                 **({"focus": True, "since": FOCUS_SINCE} if c.get("focus") else {}),
                 **({"approx": True} if c.get("approx") else {}))
            for c in CENTERS if c["lat"] is not None]


def dists_only():
    """기준점 좌표 확인(카카오 키워드 검색) → 모든 식당의 기준점별 거리 재계산. 식당 목록·후기는 그대로."""
    d = store.load(args.data)
    old_c = {c["key"]: c for c in (d["meta"].get("centers") or [])}
    for c in CENTERS:
        oc = old_c.get(c["key"])
        if c["lat"] is None and oc and not oc.get("approx"):
            c["lat"], c["lng"] = oc["lat"], oc["lng"]          # 이미 카카오로 확인한 좌표는 다시 묻지 않음
            continue
        if c["lat"] is None and KEY:
            try:
                dd = kw_api({"query": c["query"], "size": 1})
                doc = (dd or {}).get("documents") or []
                if doc:
                    c["lat"], c["lng"] = float(doc[0]["y"]), float(doc[0]["x"])
                    print(f"[기준점] {c['name']} = {doc[0]['place_name']} ({c['lat']:.5f}, {c['lng']:.5f})")
            except RuntimeError as e:
                print("[기준점] 카카오 확인 실패:", e)
        if c["lat"] is None and c.get("ap"):
            c["lat"], c["lng"] = c["ap"]; c["approx"] = True
        if c["lat"] is None and oc:
            c["lat"], c["lng"] = oc["lat"], oc["lng"]
    for c in CENTERS:
        if c["lat"] is not None:
            c["rm"] = c["km"] * 1000
    changed = centers_meta() != d["meta"].get("centers")
    for r in d["restaurants"]:
        nd = {c["key"]: round(hav(r["lat"], r["lng"], c["lat"], c["lng"])) for c in CENTERS if c["lat"] is not None
              if (c["region"] == (r.get("region") or "suwon"))}
        if nd != r.get("dists"):
            r["dists"] = nd; changed = True
    if not changed:
        print("[기준점] 변경 없음"); return
    d["meta"]["centers"] = centers_meta()
    store.save(d, args.data)
    print("[기준점] 거리 재계산 저장: " + ", ".join(f"{c['name']}{'(임시좌표)' if c.get('approx') else ''}" for c in CENTERS if c["lat"] is not None))


def main():
    if args.dists_only:
        return dists_only()
    if not KEY:
        print("[오류] KAKAO_REST_KEY 가 없습니다 (keys.env 또는 환경변수)"); sys.exit(1)
    T0 = time.time()
    resolve_centers()
    print(f"[장소] {' + '.join(c['name'] + ' ' + str(c['km']) + 'km' for c in ACTIVE)} · 카테고리 {args.code}"
          f"{' · 새 구역만' if args.new_only else ''} · 적응형 4분할 스윕 시작", flush=True)
    try:
        # 서로 멀리 떨어진 지역(수원↔강남)은 각자 따로 훑는다 (사이 빈 땅을 훑지 않도록)
        groups = {}
        for c in ACTIVE:
            groups.setdefault(c["region"], []).append(c)
        for reg, cs in groups.items():
            ys = [c["lat"] for c in cs]; xs = [c["lng"] for c in cs]
            dlat = max(c["rm"] for c in cs) / 111320.0
            dlng = max(c["rm"] for c in cs) / (111320.0 * math.cos(math.radians(cs[0]["lat"])))
            sweep(min(xs) - dlng, min(ys) - dlat, max(xs) + dlng, max(ys) + dlat)
    except RuntimeError as e:
        print("[중단]", e)
        C["fail"] += 1
    recs_new = {}
    for doc in FOUND.values():
        la, lo = float(doc["y"]), float(doc["x"])
        dm = hav(la, lo)
        if in_union(la, lo):
            recs_new[doc["id"]] = (doc, la, lo, dm)
    print(f"[장소] 스윕 완료 {len(recs_new):,}곳 (반경 내) · 콜 {C['calls']:,} · 실패 {C['fail']} · 밀집칸 보충 {C['dense']} · {time.time()-T0:.0f}초", flush=True)
    if args.dry:
        return

    d = store.load(args.data)
    old = {r["id"]: r for r in d["restaurants"]}
    out, added = [], 0
    for pid, (doc, la, lo, dm) in recs_new.items():
        r = old.get(pid)
        if r is None:
            added += 1
            r = {"id": pid, "reviews": [], "facts": {}, "menu": [], "summary": None, "sources": [], "verified": False,
                 "corkage_free": False, "corkage_fee": None, "corkage_no": False, "parking": False, "parking_note": None,
                 "room": False, "room_max": None, "ev": None}
        r.update({"name": doc["place_name"], "category": doc.get("category_name", ""), "phone": doc.get("phone", ""),
                  "addr": doc.get("road_address_name") or doc.get("address_name", ""),
                  "lat": round(la, 6), "lng": round(lo, 6),
                  "place_url": doc.get("place_url", ""), "dist_m": round(dm)})
        out.append(r)
    kept_ids = set(recs_new)
    for pid, r in old.items():
        if pid in kept_ids:
            continue
        # 이번에 훑지 않은 지역(다른 기준점)의 식당, --new-only 로 건너뛴 구역의 식당은 그대로 유지
        if not in_union(r["lat"], r["lng"]) or (args.new_only and hav(r["lat"], r["lng"]) <= RM - 50):
            out.append(r); kept_ids.add(pid)
    for r in out:                       # 기준점별 거리 + 소속 지역 기록
        r["dists"] = {c["key"]: round(hav(r["lat"], r["lng"], c["lat"], c["lng"])) for c in CENTERS}
        r["region"] = region_of(r["lat"], r["lng"]) or r.get("region") or "suwon"
    gone = [r for pid, r in old.items() if pid not in kept_ids]
    if C["fail"]:
        # 스윕이 불완전하면 기존 식당을 지우지 않는다 (안전)
        out += [r for r in gone]
        print(f"[주의] 조회 실패가 있어 기존 {len(gone):,}곳은 삭제하지 않고 유지")
        gone_n = 0
    else:
        gone_n = len(gone)
    out.sort(key=lambda r: r["dist_m"])
    d["restaurants"] = out
    old_c = {c["key"]: c for c in (d["meta"].get("centers") or [])}
    for c in CENTERS:                    # 이번에 좌표를 확인 못 한 기준점은 기존 좌표 사용
        if c["lat"] is None and c["key"] in old_c:
            c["lat"], c["lng"] = old_c[c["key"]]["lat"], old_c[c["key"]]["lng"]
    d["meta"].update({"center": [CLAT, CLNG], "center_name": "영통구청", "radius_m": RM, "regions": REGIONS,
                      "centers": centers_meta(),
                      "generated": datetime.date.today().isoformat(),
                      "source": "Kakao Local FD6 (adaptive quadtree sweep) + 네이버 블로그 원문 검증"})
    store.save(d, args.data)
    print(f"[장소] 저장 {len(out):,}곳 · 신규 {added:,} · 제외(폐업/이전 추정) {gone_n:,} · 후기 보존 {sum(1 for r in out if r.get('reviews')):,}곳")


if __name__ == "__main__":
    main()
