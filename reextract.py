# -*- coding: utf-8 -*-
"""
reextract.py — 이미 읽어둔 블로그 원문(body_cache.json)으로 조건 정보를 '다시 분류'만 한다.
  · 네이버 검색 호출 0회, 블로그 재열람 0회 (무과금·무부하)
  · 원문 캐시가 없는 후기는 저장된 제목+발췌문으로 판정
  · 기본 대상 항목: room, group  (--keys corkage,parking,room,group 처럼 지정 가능)
  · 사람이 직접 확인한 사실(블로그 외 출처, 신뢰도 high)은 보존

사용: python reextract.py [--keys room,group]
"""
import os, sys, json, argparse
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); os.chdir(HERE)
import re
from review_match import extract_facts, aggregate, apply_flat, norm, ROOM_KW, GROUP_KW

ap = argparse.ArgumentParser()
ap.add_argument("--data", default="restaurants_all.json")
ap.add_argument("--keys", default="room,group")
args = ap.parse_args()
KEYS = [k.strip() for k in args.keys.split(",") if k.strip()]

cache = json.load(open("body_cache.json", encoding="utf-8")) if os.path.exists("body_cache.json") else {}
d = json.load(open(args.data, encoding="utf-8"))
R = d["restaurants"]
st = {"records": 0, "from_body": 0, "from_excerpt": 0, "kept_missing": 0}
before = {k: sum(1 for r in R if (r.get("facts") or {}).get(k)) for k in KEYS}

for r in R:
    rv = r.get("reviews") or []
    if not rv:
        continue
    st["records"] += 1
    evid, missing = [], False
    for v in rv:
        c = cache.get(v.get("link") or "")
        text, maps = (c.get("t"), c.get("m") or []) if c else (None, [])
        multi = len(maps) >= 2 and len(set(norm(m.get("title")) for m in maps)) >= 2
        if multi:
            continue                                       # 여러 식당 글은 조건 추출 제외(수집기와 같은 규칙)
        if text:
            st["from_body"] += 1
            fx = extract_facts(text)
        else:
            if v.get("body"):
                missing = True                              # 원문으로 판정했던 글인데 캐시에 없음
            st["from_excerpt"] += 1
            fx = extract_facts((v.get("title") or "") + ". " + (v.get("excerpt") or ""))
        evid.append((fx, v.get("link"), v.get("lv", "name"), v.get("date", "")))
    new, _ = aggregate(evid)
    facts = r.get("facts") or {}
    for k in KEYS:
        old = facts.get(k)
        manual = old and old.get("conf") == "high" and "blog.naver" not in (old.get("src") or "") and old.get("n") == 1
        if manual and k != "group":
            continue
        if new.get(k):
            if missing and old and not new[k].get("max") and old.get("max"):
                continue                                    # 근거가 부족한 새 판정이 더 자세한 기존 값을 덮지 않게
            facts[k] = new[k]
        elif k in facts and not manual and not missing:
            del facts[k]                                    # 원문이 다 있을 때만 '근거 없음'으로 삭제
        elif missing:
            kw = {"room": ROOM_KW, "group": GROUP_KW}.get(k)
            if kw and old and not re.search(kw, old.get("q") or "") and not manual:
                del facts[k]                                # 유지하려던 옛 값의 근거 문장이 이 항목과 무관 → 삭제
            else:
                st["kept_missing"] += 1
    r["facts"] = facts
    apply_flat(r)

after = {k: sum(1 for r in R if (r.get("facts") or {}).get(k)) for k in KEYS}
json.dump(d, open(args.data, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(f"[재분류] 대상 {st['records']:,}곳 · 원문 캐시 사용 {st['from_body']:,}건 · 발췌 사용 {st['from_excerpt']:,}건 · 네이버 호출 0 · 캐시 누락으로 기존값 유지 {st['kept_missing']:,}")
for k in KEYS:
    print(f"   {k}: {before[k]:,} → {after[k]:,}곳")
p = os.environ.get("GITHUB_STEP_SUMMARY")
if p:
    open(p, "a", encoding="utf-8").write(
        "## 조건 재분류 (네이버 호출 0)\n\n| 항목 | 전 | 후 |\n|---|---|---|\n" +
        "".join(f"| {k} | {before[k]:,} | {after[k]:,} |\n" for k in KEYS) +
        f"\n원문 캐시 {st['from_body']:,}건 · 발췌 {st['from_excerpt']:,}건 사용\n")
