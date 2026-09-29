# -*- coding: utf-8 -*-
"""build_site.py — 데이터 경량화 후 템플릿에 주입 → index.html

사용: python build_site.py [데이터=restaurants_all.json] [출력=index.html] [--key 카카오JS키]
  --key 를 생략하면 환경변수 KAKAO_JS_KEY 또는 keys.env 의 KAKAO_JS_KEY 를 사용한다.
  (JS 키는 브라우저에 노출되는 용도라 공개돼도 되지만, 카카오 콘솔에서 '사이트 도메인'을 꼭 등록/제한할 것)
"""
import json, os, sys, re
from search_terms import to_js

HERE = os.path.dirname(os.path.abspath(__file__))
args = list(sys.argv[1:]); key = ""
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
d = json.load(open(os.path.join(HERE, dp), encoding="utf-8"))
R = d.get("restaurants", [])


def fact(f, extra):
    if not f:
        return None
    v = f.get("v")
    return [v, f.get(extra), (f.get("q") or "")[:120], f.get("src") or "", f.get("conf") or "low",
            int(f.get("n") or 1), int(f.get("conflict") or 0)]


slim = []
for r in R:
    f = r.get("facts") or {}
    rv = []
    for v in (r.get("reviews") or [])[:6]:
        t = (v.get("title") or "").strip(); l = (v.get("link") or "").strip()
        if not (t or l):
            continue
        rv.append({"t": t[:80], "l": l, "b": (v.get("blogger") or "")[:24], "d": v.get("date", ""),
                   "x": re.sub(r"\s{2,}", " ", re.sub(r"#\S+", "", v.get("excerpt") or "")).strip(" .")[:150], "lv": v.get("lv", "name"), "o": 1 if v.get("body") else 0})
    o = {"id": r["id"], "n": r["name"], "c": r.get("category", ""), "p": r.get("phone", ""), "a": r.get("addr", ""),
         "la": r["lat"], "lo": r["lng"], "d": r["dist_m"]}
    fc = {"c": fact(f.get("corkage"), "fee"), "p": fact(f.get("parking"), "note"), "r": fact(f.get("room"), "max"),
          "g": fact(f.get("group"), "max")}
    fc = {k: v for k, v in fc.items() if v}
    if fc: o["f"] = fc
    if r.get("kmenu"):
        o["mk"] = {"i": [[m["n"][:20], m.get("p"), 1 if m.get("r") else 0] for m in r["kmenu"][:10]]}
        if r.get("kmenu_upd"): o["mk"]["u"] = r["kmenu_upd"]
    elif r.get("bmenu"):
        o["mb"] = [[m["n"][:20], m["p"], m.get("c", 1)] for m in r["bmenu"][:6]]
    elif r.get("menu"): o["m"] = r["menu"][:8]
    if r.get("summary"): o["s"] = r["summary"][:150]
    if rv: o["rv"] = rv
    ds = r.get("dists") or {}
    if len(ds) > 1: o["dd"] = {k: v for k, v in ds.items() if k != "yt"}
    slim.append(o)

meta = dict(d.get("meta", {}))
meta["count"] = len(slim)
meta["collected_n"] = sum(1 for r in R if r.get("collected"))      # 진행률: 빌드 때마다 데이터에서 직접 계산
meta["with_reviews"] = sum(1 for r in slim if r.get("rv"))
meta["with_facts"] = sum(1 for r in slim if r.get("f"))
site = {"meta": meta, "restaurants": slim, "terms": to_js()}
html = tpl.replace("/*__SITE_DATA__*/null", json.dumps(site, ensure_ascii=False, separators=(",", ":"))) \
          .replace("__KAKAO_JS_KEY__", key)
open(os.path.join(HERE, op), "w", encoding="utf-8").write(html)
bad = [t for t in ("openstreetmap", "base64", "data:image", "map_base", "leaflet") if t in html.lower()]
print(f"[빌드] {op} {len(html)/1024:.1f} KB | 식당 {len(slim)} | 후기보유 {meta['with_reviews']} | 속성보유 {meta['with_facts']}")
print(f"[키] {'내장 ' + key[:6] + '…' if key else '미내장(좌표 지도로 표시)'} | 금지문자열 검사: {bad if bad else '0건(통과)'}")
