# -*- coding: utf-8 -*-
"""menu_probe.py — (진단) 메뉴·가격 추출 가능성 확인. 데이터는 바꾸지 않고 probe_menu.json 만 기록"""
import os, sys, json, random, urllib.request
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE); os.chdir(HERE)
from review_match import extract_menu_prices, merge_menu_prices, norm, split_branch, is_generic
cache = json.load(open("body_cache.json", encoding="utf-8")) if os.path.exists("body_cache.json") else {}
R = json.load(open("restaurants_all.json", encoding="utf-8"))["restaurants"]
name_index = set(norm(r["name"]) for r in R if len(norm(r["name"])) >= 4 and not is_generic(split_branch(r["name"])[0]))
out = {"cache_entries": len(cache), "with_reviews": 0, "with_body": 0, "with_menu": 0, "menu_counts": {}, "samples": [], "kakao": []}
rows = []
for r in R:
    rv = r.get("reviews") or []
    if not rv: continue
    out["with_reviews"] += 1
    lists = []
    for v in rv:
        c = cache.get(v.get("link") or "") or {}
        t = c.get("t")
        maps = c.get("m") or []
        if len(set(norm(m.get("title")) for m in maps)) >= 2: continue
        if t: lists.append(extract_menu_prices(t))
    if lists: out["with_body"] += 1
    mp = merge_menu_prices(lists, name_index, split_branch(r["name"])[0])
    if mp:
        out["with_menu"] += 1
        out["menu_counts"][str(min(len(mp), 8))] = out["menu_counts"].get(str(min(len(mp), 8)), 0) + 1
        rows.append((r["name"], r.get("category", "").split(">")[-1].strip(), mp))
random.seed(7)
for n, c, mp in random.sample(rows, min(25, len(rows))):
    out["samples"].append({"name": n, "cat": c, "menu": [f"{m['n']} {m['p']:,}원 ({m['c']})" for m in mp]})
# 카카오맵 가게 페이지(공식 메뉴판) 접근 시험 — 3곳
ids = [r["id"] for r in R if r["name"] in ("스시선 영통구청점", "온미관 본점", "남경", "행화촌", "착한참치상회")][:5]
for pid in ids:
    for url, hd in [("https://place-api.map.kakao.com/places/panel3/" + pid, {"pf": "web", "Referer": "https://place.map.kakao.com/"})]:
        try:
            req = urllib.request.Request(url, headers=dict({"User-Agent": "Mozilla/5.0", "Accept": "application/json"}, **hd))
            raw = urllib.request.urlopen(req, timeout=15).read().decode("utf-8", "ignore")
            menu_hint = [k for k in ("menuInfo", "menus", "menu_info", "menuList", "price") if k in raw]
            info = {"url": url, "ok": True, "len": len(raw), "menu_keys": menu_hint}
            try:
                j = json.loads(raw); mn = j.get("menu") or {}
                info["top_keys"] = list(j.keys())[:20]
                info["menu_keys2"] = {k: (list(v.keys()) if isinstance(v, dict) else type(v).__name__) for k, v in mn.items()}
                ms = (mn.get("menus") or {})
                info["items"] = (ms.get("items") or [])[:6]
                info["total"] = ms.get("total_count") or len(ms.get("items") or [])
            except Exception as e:
                info["parse_err"] = str(e)[:80]; info["head"] = raw[:300]
            out["kakao"].append(info)
        except Exception as e:
            out["kakao"].append({"url": url, "ok": False, "err": str(e)[:120]})
json.dump(out, open("probe_menu.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(json.dumps({k: out[k] for k in ("cache_entries", "with_reviews", "with_body", "with_menu", "menu_counts")}, ensure_ascii=False))
