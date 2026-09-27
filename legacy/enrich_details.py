# -*- coding: utf-8 -*-
"""
enrich_details.py — 블로그 후기로 카드 상세정보 채우기 (무과금: 네이버 검색 API 무료 할당량만 사용)

추출 항목(모두 '후기 원문에 실제로 적힌 내용'만, 없으면 null + 화면에 '정보 없음'):
  · corkage_free  : 콜키지프리/무료 여부
  · corkage_fee   : 병당 콜키지 요금 문자열 (예: "병당 20,000원")
  · parking       : 주차 가능 여부 / parking_note: 무료·발렛 등
  · room          : 룸 유무 / room_max: "최대 20명" 형태 인원
  · summary       : 후기 한 줄 요약(원문 문장 그대로 잘라 사용 — 창작 금지)
  · sources       : 근거가 된 블로그 글 URL 배열

재개 가능: 이미 verified 된 곳은 건너뜀. 실행: python enrich_details.py [예산초] [최대건수]
"""
import os, sys, json, time, re
import urllib.request, urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); os.chdir(HERE)
import netfix

env = {}
for line in open("keys.env", encoding="utf-8"):
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip().strip('"').strip("'")
NID, NSEC = env["NAVER_HUB_ID"], env["NAVER_HUB_SECRET"]
BUDGET = float(sys.argv[1]) if len(sys.argv) > 1 else 420.0
MAXN = int(sys.argv[2]) if len(sys.argv) > 2 else 100000
T0 = time.time()


def fetch(u, h):
    return netfix.urlopen(urllib.request.Request(u, headers=h), timeout=20)


def clean(s):
    s = re.sub(r"<[^>]+>", "", s or "")
    for a, b in (("&amp;", "&"), ("&quot;", '"'), ("&#39;", "'"), ("&lt;", "<"), ("&gt;", ">")):
        s = s.replace(a, b)
    return re.sub(r"\s+", " ", s).strip()


def core(n):
    x = re.sub(r"[\s()\[\]·.,\-&/+]", "", n)
    for suf in ["영통구청점", "영통점", "수원점", "망포점", "광교점", "수지점", "기흥점", "본점", "지점", "호점", "점"]:
        x = x.replace(suf, "")
    return x


def relevant(name, texts):
    full = re.sub(r"\s", "", name); cx = core(name)
    for t in texts:
        j = re.sub(r"\s", "", t)
        if full and full in j:
            return True
        if len(cx) >= 2 and cx in j:
            return True
    return False


def naver(q, n=4):
    qs = urllib.parse.urlencode({"query": q, "display": n, "sort": "sim"})
    for a in range(2):
        try:
            with fetch("https://naverapihub.apigw.ntruss.com/search/v1/blog?" + qs,
                       {"X-NCP-APIGW-API-KEY-ID": NID, "X-NCP-APIGW-API-KEY": NSEC}) as r:
                d = json.loads(r.read().decode("utf-8"))
            return [{"title": clean(i["title"]), "link": i["link"], "blogger": i.get("bloggername", ""),
                     "date": i.get("postdate", ""), "excerpt": clean(i["description"])[:220]}
                    for i in d.get("items", [])]
        except Exception:
            if a == 0:
                time.sleep(0.6)
    return []


MONEY = r"(\d{1,3}(?:,\d{3})+|\d{2,3})\s*원"
FEE_PATS = [
    r"콜키지[^.\n]{0,12}?(?:병당|1병|한\s?병|와인\s?1병)\s*[:은는]?\s*" + MONEY,
    r"(?:병당|1병|한병|와인\s?1병)[^.\n]{0,8}?" + MONEY + r"[^.\n]{0,8}?(?:콜키지|콜키지비|콜키지차지)",
    r"콜키지[^.\n]{0,20}?" + MONEY,
    r"콜키지\s*(?:차지|비|요금)?\s*[:은는]?\s*" + MONEY,
]
PARK_NEG = ["주차 불가", "주차가 불가", "주차 어려", "주차 힘들", "주차 공간 없", "주차 없음", "주차 안", "주차가 안"]
PARK_POS = ["주차 가능", "주차가 가능", "주차 공간", "주차장", "무료 주차", "주차 무료", "발렛", "기계식 주차",
            "주차 완", "주차 편", "주차 되", "주차가 되", "주차 여유", "주차 OK", "주차ok"]
ROOM_PAT = [r"룸[^.\n]{0,12}?(?:최대|맥스)?\s*(\d{1,3})\s*(?:명|인|인용)",
            r"(\d{1,3})\s*(?:명|인)\s*(?:까지|수용)[^.\n]{0,10}(?:룸|단체|회식)",
            r"단체[^.\n]{0,12}?(?:최대)?\s*(\d{1,3})\s*(?:명|인)"]


def extract(texts, name):
    t = " ".join(texts)
    flat = re.sub(r"\s", "", t)
    out = {"corkage_free": False, "corkage_fee": None, "parking": False, "parking_note": None,
           "room": False, "room_max": None, "summary": None}
    if any(k in flat for k in ("콜키지프리", "콜키지무료", "콜키지없", "콜키지노", "콜키지no", "콜키지NO")):
        out["corkage_free"] = True
    for p in FEE_PATS:
        m = re.search(p, t)
        if m:
            out["corkage_fee"] = "병당 " + m.group(m.lastindex) + "원"
            break
    if any(k in t.replace(" ", "") for k in PARK_NEG):
        out["parking"] = False; out["parking_note"] = "주차 어려움(후기 언급)"
    elif any(k.replace(" ", "") in flat for k in PARK_POS):
        out["parking"] = True
        if "발렛" in flat:
            out["parking_note"] = "발렛"
        elif "무료주차" in flat or "주차무료" in flat:
            out["parking_note"] = "무료"
        else:
            out["parking_note"] = "주차 가능"
    if "룸" in flat or "단체석" in flat or "회식" in flat:
        out["room"] = True
        for p in ROOM_PAT:
            m = re.search(p, t)
            if m:
                out["room_max"] = "최대 " + m.group(1) + "명"
                break
    for s in texts:
        s = s.strip()
        if len(s) >= 25 and re.sub(r"\s", "", name) in re.sub(r"\s", "", s):
            out["summary"] = s[:150]
            break
    return out


data = json.load(open("restaurants_all.json", encoding="utf-8"))
R = data["restaurants"]
todo = [r for r in R if not r.get("verified")]
print(f"[enrich] 대상 {len(todo)}곳 / 전체 {len(R)} (예산 {BUDGET}s)", flush=True)
n = 0
for r in todo:
    if n >= MAXN or time.time() - T0 > BUDGET:
        break
    gu = "영통" if "영통" in (r.get("addr") or "") else ("수지" if "수지" in (r.get("addr") or "") else "수원")
    posts = naver(f'{r["name"]} {gu} 맛집', 4)
    keep = [p for p in posts if relevant(r["name"], [p["title"], p["excerpt"]])]
    r["reviews"] = keep
    r["sources"] = [p["link"] for p in keep]
    if keep:
        ex = extract([p["title"] + " " + p["excerpt"] for p in keep], r["name"])
        r.update(ex)
        r["verified"] = True
    n += 1
    if n % 200 == 0:
        json.dump(data, open("restaurants_all.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print(f"    ...{n}곳 ({time.time()-T0:.0f}s) 후기보유 {sum(1 for x in R if x.get('reviews'))}", flush=True)
    time.sleep(0.04)

json.dump(data, open("restaurants_all.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(f"[enrich] 완료 {n}곳 · 후기보유 {sum(1 for x in R if x.get('reviews'))}/{len(R)} · "
      f"콜키지프리 {sum(1 for x in R if x['corkage_free'])} · 콜키지요금 {sum(1 for x in R if x.get('corkage_fee'))} · "
      f"주차 {sum(1 for x in R if x['parking'])} · 룸 {sum(1 for x in R if x['room'])} · "
      f"룸인원 {sum(1 for x in R if x.get('room_max'))} · {time.time()-T0:.0f}s", flush=True)
