# -*- coding: utf-8 -*-
"""build_site.py — 데이터 경량화 후 템플릿에 주입 → index.html

사용: python build_site.py [데이터=restaurants_all.json] [출력=index.html] [--key 카카오JS키]
  --key 를 생략하면 환경변수 KAKAO_JS_KEY 또는 keys.env 의 KAKAO_JS_KEY 를 사용한다.
  (JS 키는 브라우저에 노출되는 용도라 공개돼도 되지만, 카카오 콘솔에서 '사이트 도메인'을 꼭 등록/제한할 것)
"""
import json, os, sys, re
from search_terms import to_js
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import store

HERE = os.path.dirname(os.path.abspath(__file__))
args = list(sys.argv[1:]); key = ""; region = "suwon"
if "--region" in args:
    i = args.index("--region"); region = args[i + 1]; args = args[:i] + args[i + 2:]
if "--key" in args:
    i = args.index("--key"); key = args[i + 1]; args = args[:i] + args[i + 2:]
if not key:
    key = os.environ.get("KAKAO_JS_KEY", "")
    p = os.path.join(HERE, "keys.env")
    if not key and os.path.exists(p):
        for line in open(p, encoding="utf-8-sig"):
            if line.strip().startswith("KAKAO_JS_KEY="):
                key = line.split("=", 1)[1].strip().strip('"').strip("'")
dp = args[0] if args else "restaurants_all.json"
op = args[1] if len(args) > 1 else "index.html"

tpl = open(os.path.join(HERE, "site_template.html"), encoding="utf-8").read()
d = store.load(os.path.join(HERE, dp))
REG_FILES = {"suwon": "index.html", "gangnam": "gangnam.html"}       # 지역별 페이지 파일명
meta0 = d.get("meta", {})
REG_NAMES = meta0.get("regions") or {"suwon": "수원 영통·광교"}
CENTERS = [c for c in (meta0.get("centers") or []) if (c.get("region") or "suwon") == region] or \
          [{"key": "yt", "name": "영통구청", "lat": 37.2596035813079, "lng": 127.04662480454, "km": 10, "region": "suwon"}]
R = [r for r in d.get("restaurants", []) if (r.get("region") or "suwon") == region]
C0 = CENTERS[0]["key"]


def fact(f, extra):
    if not f:
        return None
    v = f.get("v")
    return [v, f.get(extra), (f.get("q") or "")[:120], f.get("src") or "", f.get("conf") or "low",
            int(f.get("n") or 1), int(f.get("conflict") or 0)]


# 직접 가본 기록(visits.json, GitHub 이슈 '가본 식당 기록'에서 생성) — 블로그 근거보다 우선
VISITS = {}
_vp = os.path.join(HERE, "visits.json")
if os.path.exists(_vp):
    VISITS = json.load(open(_vp, encoding="utf-8"))


def visit_facts(vs):
    """방문 기록 → 조건 정보. 같은 항목은 가장 최근 방문 값."""
    out = {}
    for v in vs:                                  # 날짜순 정렬돼 있음 → 뒤가 최근
        tag = "직접 가봄 · " + v["date"][5:].replace("-", "/")
        if "corkage" in v:
            out["c"] = [v["corkage"], v.get("cork_fee") if v["corkage"] == "paid" else None, tag, "", "visit", 1, 0]
        if "parking" in v:
            out["p"] = [v["parking"], (v.get("park_note") or "주차 가능") if v["parking"] else "주차 어려움", tag, "", "visit", 1, 0]
        if "room" in v or "room_max" in v:
            on = v.get("room", True)
            out["r"] = [on, ("최대 %d명" % v["room_max"]) if on and v.get("room_max") else None, tag, "", "visit", 1, 0]
        if "group" in v or "group_max" in v:
            on = v.get("group", True)
            out["g"] = [on, ("최대 %d명" % v["group_max"]) if on and v.get("group_max") else None, tag, "", "visit", 1, 0]
    return out


slim = []
DET = {}                     # 상세 전용 데이터(후기 목록 v, 근거 문장 q) → 별도 파일
CATS, CAT_IX = [], {}
for r in R:
    f = r.get("facts") or {}
    rv = []
    for v in (r.get("reviews") or [])[:6]:
        t = (v.get("title") or "").strip(); l = (v.get("link") or "").strip()
        if not (t or l):
            continue
        rv.append({"t": t[:80], "l": l, "b": (v.get("blogger") or "")[:24], "d": v.get("date", ""),
                   "x": re.sub(r"\s{2,}", " ", re.sub(r"#\S+", "", v.get("excerpt") or "")).strip(" .")[:150], "lv": v.get("lv", "name"), "o": 1 if v.get("body") else 0})
    cat = r.get("category", "")
    if cat not in CAT_IX:
        CAT_IX[cat] = len(CATS); CATS.append(cat)
    o = {"id": r["id"], "n": r["name"], "c": CAT_IX[cat], "p": r.get("phone", ""), "a": r.get("addr", ""),
         "la": r["lat"], "lo": r["lng"], "d": (r.get("dists") or {}).get(C0, r["dist_m"])}
    fc = {"c": fact(f.get("corkage"), "fee"), "p": fact(f.get("parking"), "note"), "r": fact(f.get("room"), "max"),
          "g": fact(f.get("group"), "max")}
    fc = {k: v for k, v in fc.items() if v}
    vs = VISITS.get(str(r["id"]))
    if vs:
        fc.update(visit_facts(vs))
        o["vz"] = [{k: v[k] for k in ("date", "rating", "memo", "menu", "no") if v.get(k)} for v in vs][-5:]
    if fc:
        # 근거 문장·출처는 상세에서만 보이므로 후기 파일로 이동 (페이지 용량 절감)
        q = {k: [v[2], v[3]] for k, v in fc.items() if v[2] or v[3]}
        for v in fc.values(): v[2] = ""; v[3] = ""
        o["f"] = fc
        if q: DET.setdefault(r["id"], {})["q"] = q
    if r.get("kmenu"):
        o["mk"] = {"i": [[m["n"][:20], m.get("p") if (m.get("p") or 0) > 0 else None, 1 if m.get("r") else 0] for m in r["kmenu"][:10]]}   # 카카오는 가격 미표기를 -1 로 줌
        if r.get("kmenu_upd"): o["mk"]["u"] = r["kmenu_upd"]
    elif r.get("bmenu"):
        o["mb"] = [[m["n"][:20], m["p"], m.get("c", 1)] for m in r["bmenu"][:6]]
    elif r.get("menu"): o["m"] = r["menu"][:8]
    if r.get("summary"): o["s"] = r["summary"][:150]
    if rv:
        o["rc"] = [len(rv), sum(v["o"] for v in rv)]          # 후기 수 / 원문 확인 수 (목록은 별도 파일)
        DET.setdefault(r["id"], {})["v"] = rv
    ds = r.get("dists") or {}
    dd = {c["key"]: ds[c["key"]] for c in CENTERS[1:] if c["key"] in ds and not c.get("focus")}   # 역·명소 기준 거리는 화면에서 계산(용량 절감)
    if dd: o["dd"] = dd
    slim.append(o)

meta = dict(meta0)
meta["centers"] = CENTERS
meta["region"] = region
meta["region_name"] = REG_NAMES.get(region, region)
meta["radius_km"] = max(c.get("km", 10) for c in CENTERS if not c.get("focus")) if any(not c.get("focus") for c in CENTERS) else max(c.get("km", 10) for c in CENTERS)
present = sorted(set((r.get("region") or "suwon") for r in d.get("restaurants", [])), key=lambda k: list(REG_FILES).index(k) if k in REG_FILES else 99)
meta["regions_list"] = [{"key": k, "name": REG_NAMES.get(k, k), "file": REG_FILES.get(k, k + ".html")} for k in present]
meta["center"] = [CENTERS[0]["lat"], CENTERS[0]["lng"]]
meta["count"] = len(slim)
meta["collected_n"] = sum(1 for r in R if r.get("collected"))      # 진행률: 빌드 때마다 데이터에서 직접 계산
meta["with_reviews"] = sum(1 for r in slim if r.get("rc"))
rv_name = os.path.splitext(os.path.basename(op))[0] + "_rv.json"
meta["rv_file"] = rv_name
rv_path = os.path.join(os.path.dirname(os.path.join(HERE, op)), rv_name)
json.dump(DET, open(rv_path, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
meta["with_facts"] = sum(1 for r in slim if r.get("f"))
# 역·명소 기준점 진행률 (사이트 상단): 반경 안 식당 수·후기 수·다시 찾을 남은 곳
FOC = [c for c in CENTERS if c.get("focus")]
if FOC:
    since = min(c.get("since") or "" for c in FOC)
    rv_ids = set(o["id"] for o in slim if o.get("rc"))
    fr = [r for r in R if any((r.get("dists") or {}).get(c["key"], 10 ** 9) <= c["km"] * 1000 for c in FOC)]
    fb = {}
    bp = os.path.join(HERE, "focus_base.json")
    if os.path.exists(bp):
        fb = json.load(open(bp, encoding="utf-8"))
    meta["focus"] = {"since": since, "n": len(fr), "rv": sum(1 for r in fr if r["id"] in rv_ids),
                     "pend": sum(1 for r in fr if not r.get("reviews") and (r.get("collected") or "") < since),
                     "base": {k: fb[k] for k in ("n", "rv", "pend") if k in fb} if fb.get("since") == since else {}}
meta["repo"] = os.environ.get("GITHUB_REPOSITORY", "yoons0413-hub/yeongtong-matzip")
meta["visits_n"] = sum(1 for o in slim if o.get("vz"))
site = {"meta": meta, "cats": CATS, "restaurants": slim, "terms": to_js()}
html = tpl.replace("/*__SITE_DATA__*/null", json.dumps(site, ensure_ascii=False, separators=(",", ":"))) \
          .replace("__KAKAO_JS_KEY__", key)
open(os.path.join(HERE, op), "w", encoding="utf-8").write(html)
bad = [t for t in ("openstreetmap", "base64", "data:image", "map_base", "leaflet") if t in html.lower()]
print(f"[빌드] {region} → {op} {len(html.encode())/1e6:.1f}MB (+후기 {rv_name} {os.path.getsize(rv_path)/1e6:.1f}MB) | 식당 {len(slim)} | 후기보유 {meta['with_reviews']} | 속성보유 {meta['with_facts']}")
print(f"[키] {'내장 ' + key[:6] + '…' if key else '미내장(좌표 지도로 표시)'} | 금지문자열 검사: {bad if bad else '0건(통과)'}")
