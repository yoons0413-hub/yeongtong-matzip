# -*- coding: utf-8 -*-
"""enrich_v3.py — 지역 × 키워드 '검색 API 조준' 방식으로 콜키지/룸/주차 수집량 극대화.
핵심: 식당 1곳당 1콜(낭비) 대신, '영통 콜키지프리'·'광교 룸 단체석' 같은 키워드 검색 1콜로
      결과 30건을 받아 데이터셋 전체 식당명과 매칭 → 소수 콜로 다수 식당에 근거 부여.
플래그는 매칭된 텍스트에 실제로 적힌 경우에만 세우고, 근거 문장(snippet)+출처 URL 저장. 추측 금지."""
import os,sys,json,time,re
import urllib.request,urllib.parse
HERE=os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0,HERE); os.chdir(HERE)
import netfix
env={}
for line in open("keys.env",encoding="utf-8"):
    line=line.strip()
    if line and not line.startswith("#") and "=" in line:
        k,v=line.split("=",1); env[k.strip()]=v.strip().strip('"').strip("'")
NID,NSEC=env["NAVER_HUB_ID"],env["NAVER_HUB_SECRET"]
BUDGET=float(sys.argv[1]) if len(sys.argv)>1 else 420.0
T0=time.time()
def fetch(u,h): return netfix.urlopen(urllib.request.Request(u,headers=h),timeout=18)
def clean(s):
    s=re.sub(r"<[^>]+>","",s or "")
    for a,b in (("&amp;","&"),("&quot;",'"'),("&#39;","'"),("&lt;","<"),("&gt;",">")): s=s.replace(a,b)
    return re.sub(r"\s+"," ",s).strip()
def naver(q,n=30):
    qs=urllib.parse.urlencode({"query":q,"display":n,"sort":"sim"})
    for a in range(2):
        try:
            with fetch("https://naverapihub.apigw.ntruss.com/search/v1/blog?"+qs,
                       {"X-NCP-APIGW-API-KEY-ID":NID,"X-NCP-APIGW-API-KEY":NSEC}) as r:
                d=json.loads(r.read().decode("utf-8"))
            return [{"t":clean(i["title"]),"l":i["link"],"b":i.get("bloggername",""),"d":i.get("postdate",""),
                     "x":clean(i["description"])} for i in d.get("items",[])]
        except Exception:
            if a==0: time.sleep(0.5)
    return []
MONEY=r"(\d{1,3}(?:,\d{3})+|\d{2,3})\s*원"
def snip(t,kw,pad=30):
    i=t.find(kw); return None if i<0 else t[max(0,i-pad):i+len(kw)+pad].strip()
d=json.load(open("restaurants_all.json",encoding="utf-8")); R=d["restaurants"]
before={k:sum(1 for r in R if r.get(k)) for k in ("corkage_free","corkage_fee","parking","room","room_max")}
print(f"[v3] BEFORE 콜키지무료 {before['corkage_free']} · 콜키지요금 {before['corkage_fee']} · 주차 {before['parking']} · 룸 {before['room']} · 룸인원 {before['room_max']}",flush=True)
# 이름 인덱스(긴 이름 우선 매칭)
idx=[]
for r in R:
    key=re.sub(r"\s","",r["name"])
    if len(key)>=3: idx.append((key,r))
idx.sort(key=lambda x:-len(x[0]))
DISTRICTS=["영통","광교","수지","죽전","상현","기흥","망포","매탄","신갈","성복","영덕","권선","수원"]
KEYWORDS=["콜키지프리","콜키지 무료","콜키지 병당","룸 단체석","룸 최대 인원","단체석 예약","발렛 주차","무료주차","주차 가능","회식 룸"]
hits={"corkage_free":0,"corkage_fee":0,"parking":0,"room":0,"room_max":0}
processed=set()
for dist in DISTRICTS:
    if time.time()-T0>BUDGET: break
    for kw in KEYWORDS:
        if time.time()-T0>BUDGET: break
        posts=naver(f"{dist} 맛집 {kw}",30)
        for p in posts:
            blob=p["t"]+" "+p["x"]; blobf=re.sub(r"\s","",blob)
            matched=[]
            for key,r in idx:
                if len(matched)>=6: break
                if key in blobf: matched.append(r)
            for r in matched:
                r["sources"]=list(dict.fromkeys((r.get("sources") or [])+[p["l"]]))[:4]
                if not r.get("reviews"): r["reviews"]=[p]
                ev=r.get("ev") or {}
                if "콜키지프리" in blobf or "콜키지무료" in blobf or "콜키지없" in blobf:
                    if not r["corkage_free"]: hits["corkage_free"]+=1
                    r["corkage_free"]=True; ev["corkage"]=snip(blob,"콜키지프리") or snip(blob,"콜키지무료") or ev.get("corkage")
                elif not r["corkage_fee"]:
                    m=re.search(r"(?:병당|1병|한병)[^\d]{0,8}"+MONEY,blob) or re.search(r"콜키지[^\d]{0,14}"+MONEY,blob)
                    if m:
                        r["corkage_fee"]="병당 "+m.group(m.lastindex if m.lastindex else 1)+"원"
                        ev["corkage"]=snip(blob,"콜키지"); hits["corkage_fee"]+=1
                if any(k in blobf for k in ("주차불가","주차어려","주차없음")):
                    ev["parking"]=snip(blob,"주차불가") or ev.get("parking")
                elif any(k in blobf for k in ("주차가능","주차공간","주차장","무료주차","주차무료","발렛","주차완","주차편")):
                    if not r["parking"]: hits["parking"]+=1
                    r["parking"]=True
                    r["parking_note"]="발렛" if "발렛" in blobf else ("무료" if ("무료주차" in blobf or "주차무료" in blobf) else "주차 가능")
                    ev["parking"]=snip(blob,"무료주차") or snip(blob,"발렛") or snip(blob,"주차")
                if any(k in blobf for k in ("룸","단체석","회식")):
                    if not r["room"]: hits["room"]+=1
                    r["room"]=True
                    if not r.get("room_max"):
                        mm=re.search(r"룸[^\d]{0,14}(\d{1,3})\s*(?:명|인)",blob) or re.search(r"(\d{1,3})\s*(?:명|인)[^\d]{0,10}(?:룸|단체|회식)",blob)
                        if mm: r["room_max"]="최대 "+mm.group(1)+"명"; hits["room_max"]+=1
                    ev["room"]=ev.get("room") or snip(blob,"룸") or snip(blob,"단체석")
                if not r.get("summary"):
                    for s in re.split(r"(?<=[.!?])\s+",blob):
                        if len(s)>=32: r["summary"]=s.strip()[:150]; break
                r["ev"]=ev; r["verified"]=True
        processed.add((dist,kw))
        time.sleep(0.05)
json.dump(d,open("restaurants_all.json","w",encoding="utf-8"),ensure_ascii=False,indent=1)
after={k:sum(1 for r in R if r.get(k)) for k in ("corkage_free","corkage_fee","parking","room","room_max")}
print(f"[v3] 키워드 검색 {len(processed)}회 처리 ({time.time()-T0:.0f}s)",flush=True)
print(f"[v3] AFTER  콜키지무료 {after['corkage_free']} · 콜키지요금 {after['corkage_fee']} · 주차 {after['parking']} · 룸 {after['room']} · 룸인원 {after['room_max']}",flush=True)
print(f"[v3] 순증가 콜키지무료 +{after['corkage_free']-before['corkage_free']} · 콜키지요금 +{after['corkage_fee']-before['corkage_fee']} · 주차 +{after['parking']-before['parking']} · 룸 +{after['room']-before['room']} · 룸인원 +{after['room_max']-before['room_max']}",flush=True)
print("[v3] 출처없는값:",sum(1 for r in R if (r.get("corkage_fee") or r.get("room_max") or r.get("corkage_free") or r.get("room")) and not r.get("sources")),flush=True)
