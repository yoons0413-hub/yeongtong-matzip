# -*- coding: utf-8 -*-
"""enrich_v4.py — (지역)×(속성어) 카테시안 쿼리 + Gemini 구조화 판정 수집기

개선:
  1) 쿼리를 하드코딩 목록이 아니라 '지역 × 속성어' 카테시안 조합으로 자동 생성  (예: "광교 콜키지", "수지 주차", "죽전 룸")
  2) 유무 판단은 Gemini가 수행하되, 출력을 JSON 스키마로 강제:
     각 항목 '있음/없음/불명' + 근거 문장 인용 + (요금·인원은 원문 문자열) → 근거 없으면 반드시 '불명'
  3) Gemini 호출은 결과 캐시(enrich_cache.json)로 중복 제거, 429는 지수 백오프, 재개 가능
무과금: 네이버 검색 API(무료 할당량) + Gemini 무료 티어만 사용. 유료 결제 없음.
사용법: python enrich_v4.py [예산초] [Gemini최대콜] [지역수]
"""
import os,sys,json,time,re,hashlib
import urllib.request,urllib.parse
HERE=os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0,HERE); os.chdir(HERE)
import netfix
env={}
for line in open("keys.env",encoding="utf-8"):
    line=line.strip()
    if line and not line.startswith("#") and "=" in line:
        k,v=line.split("=",1); env[k.strip()]=v.strip().strip('"').strip("'")
NID,NSEC=env["NAVER_HUB_ID"],env["NAVER_HUB_SECRET"]
GKEY=env["GEMINI_API_KEY"]; GMODEL=env.get("GEMINI_MODEL","gemini-3.6-flash")
BUDGET=float(sys.argv[1]) if len(sys.argv)>1 else 400.0
GMAX=int(sys.argv[2]) if len(sys.argv)>2 else 60
NDIST=int(sys.argv[3]) if len(sys.argv)>3 else 13
T0=time.time()
JBUDGET=float(sys.argv[5]) if len(sys.argv)>5 else 120.0   # jina 보강 전용 예산(수집 예산과 분리)
JT0=[0.0]
def fetch(req,timeout=20): return netfix.urlopen(req,timeout=timeout)
def clean(s):
    s=re.sub(r"<[^>]+>","",s or "")
    for a,b in (("&amp;","&"),("&quot;",'"'),("&#39;","'"),("&lt;","<"),("&gt;",">")): s=s.replace(a,b)
    return re.sub(r"\s+"," ",s).strip()

# ── 1) 카테시안 쿼리 생성 ─────────────────────────────────────────────
DISTRICTS=["영통","광교","수지","죽전","상현","기흥","망포","매탄","신갈","성복","영덕","권선","수원"][:NDIST]
ATTRS=["콜키지","콜키지프리","주차","발렛","룸","단체석","회식","예약","룸 인원","주차 무료"]
QUERIES=[(d,a,f"{d} {a}") for d in DISTRICTS for a in ATTRS]      # ← 카테시안(지역×속성어)
print(f"[v4] 쿼리 {len(QUERIES)}개 생성 = 지역 {len(DISTRICTS)} × 속성어 {len(ATTRS)}",flush=True)
print("     예시:",", ".join(q[2] for q in QUERIES[:6]),flush=True)

def naver(q,n=30):
    qs=urllib.parse.urlencode({"query":q,"display":n,"sort":"sim"})
    for a in range(2):
        try:
            req=urllib.request.Request("https://naverapihub.apigw.ntruss.com/search/v1/blog?"+qs,
                headers={"X-NCP-APIGW-API-KEY-ID":NID,"X-NCP-APIGW-API-KEY":NSEC})
            with fetch(req) as r: d=json.loads(r.read().decode("utf-8"))
            return [{"t":clean(i["title"]),"l":i["link"],"b":i.get("bloggername",""),"d":i.get("postdate",""),"x":clean(i["description"])} for i in d.get("items",[])]
        except Exception:
            if a==0: time.sleep(0.5)
    return []

# ── 2) Gemini 구조화 판정 ────────────────────────────────────────────
SCHEMA={"type":"OBJECT","properties":{
    "restaurant":{"type":"STRING","description":"판단 대상 식당명(텍스트에 등장한 그대로)"},
    "corkage":{"type":"STRING","enum":["있음","없음","불명"],"description":"외부 주류 반입(콜키지) 가능 여부"},
    "corkage_fee":{"type":"STRING","description":"병당 콜키지 요금을 원문 그대로. 없으면 빈 문자열"},
    "parking":{"type":"STRING","enum":["있음","없음","불명"],"description":"주차 가능 여부"},
    "parking_note":{"type":"STRING","description":"무료/유료/발렛 등 원문 근거 짧게. 없으면 빈 문자열"},
    "room":{"type":"STRING","enum":["있음","없음","불명"],"description":"룸·단체석 여부"},
    "room_max":{"type":"STRING","description":"룸 최대 인원 원문 그대로. 없으면 빈 문자열"},
    "evidence":{"type":"STRING","description":"판단 근거가 된 문장을 원문 그대로 인용. 근거가 없으면 빈 문자열"},
    "confidence":{"type":"STRING","enum":["높음","중간","낮음"]}},
  "required":["restaurant","corkage","parking","room","evidence"]}
_cache_path="enrich_cache.json"
CACHE=json.load(open(_cache_path,encoding="utf-8")) if os.path.exists(_cache_path) else {}
gcount={"n":0,"err":0,"hit":0}
def gemini_judge(name,blob):
    h=hashlib.md5((name+"||"+blob[:600]).encode("utf-8")).hexdigest()
    if h in CACHE: gcount["hit"]+=1; return CACHE[h]
    if gcount["n"]>=GMAX: return None
    prompt=("너는 맛집 정보 검증기다. 아래 '검색 결과 텍스트'만 근거로 판단하라. 절대 추측하거나 상식을 동원하지 말 것.\n"
            f"대상 식당명: {name}\n"
            "규칙: 텍스트에 근거 문장이 없으면 해당 항목은 반드시 '불명'. 요금·최대인원은 텍스트에 적힌 숫자 문자열만 그대로 옮겨라.\n"
            "evidence 에는 근거가 된 문장을 원문 그대로 인용하라(없으면 빈 문자열).\n\n"
            "=== 검색 결과 텍스트 ===\n"+blob[:1800])
    body={"contents":[{"parts":[{"text":prompt}]}],
          "generationConfig":{"temperature":0,"responseMimeType":"application/json","responseSchema":SCHEMA}}
    url=f"https://generativelanguage.googleapis.com/v1beta/models/{GMODEL}:generateContent?key={GKEY}"
    for a in range(3):
        try:
            gcount["n"]+=1
            req=urllib.request.Request(url,data=json.dumps(body).encode("utf-8"),headers={"Content-Type":"application/json"})
            with fetch(req,timeout=40) as r: d=json.loads(r.read().decode("utf-8"))
            txt=d["candidates"][0]["content"]["parts"][0]["text"]
            out=json.loads(txt); CACHE[h]=out
            return out
        except Exception as e:
            msg=str(e)
            if "429" in msg or "RESOURCE_EXHAUSTED" in msg:
                time.sleep(4+6*a); continue
            gcount["err"]+=1
            if a==2: return None
            time.sleep(1.5+a*2)
    return None

def apply_verdict(r,v):
    ev=r.get("ev") or {}
    if v["corkage"]=="있음":
        r["corkage_free"]=True
        if v.get("corkage_fee"): r["corkage_fee"]=v["corkage_fee"].strip()
        if v.get("evidence"): ev["corkage"]=v["evidence"][:100]
    elif v["corkage"]=="없음":
        ev["corkage"]=ev.get("corkage") or "콜키지 불가(후기 근거)"
    if v["parking"]=="있음":
        r["parking"]=True; r["parking_note"]=(v.get("parking_note") or "주차 가능").strip()[:24]
        if v.get("evidence"): ev["parking"]=v["evidence"][:100]
    elif v["parking"]=="없음":
        ev["parking"]=ev.get("parking") or "주차 어려움(후기 근거)"
    if v["room"]=="있음":
        r["room"]=True
        if v.get("room_max"): r["room_max"]=v["room_max"].strip()[:24]
        if v.get("evidence"): ev["room"]=v["evidence"][:100]
    elif v["room"]=="없음":
        ev["room"]=ev.get("room") or "룸 없음(후기 근거)"
    if not r.get("summary") and v.get("evidence"): r["summary"]=v["evidence"][:150]
    r["ev"]=ev
    r["verified"]=bool(v.get("evidence")) or r.get("verified")
    r["judge"]={"model":GMODEL,"confidence":v.get("confidence",""),"evidence":v.get("evidence","")[:160]}

d=json.load(open("restaurants_all.json",encoding="utf-8")); R=d["restaurants"]
before={k:sum(1 for r in R if r.get(k)) for k in ("corkage_free","corkage_fee","parking","room","room_max")}
idx=[]
for r in R:
    key=re.sub(r"\s","",r["name"])
    if len(key)>=3: idx.append((key,r))
idx.sort(key=lambda x:-len(x[0]))
print(f"[v4] BEFORE 콜키지무료 {before['corkage_free']} · 콜키지요금 {before['corkage_fee']} · 주차 {before['parking']} · 룸 {before['room']} · 룸인원 {before['room_max']}",flush=True)
verdicts={"있음":0,"없음":0,"불명":0}; judged=set(); done_q=0
for dist,attr,q in QUERIES:
    if time.time()-T0>BUDGET or gcount["n"]>=GMAX: break
    posts=naver(q,30); done_q+=1
    for p in posts:
        blob=p["t"]+" "+p["x"]; blobf=re.sub(r"\s","",blob)
        matched=[]
        for key,r in idx:
            if len(matched)>=4: break
            if key in blobf: matched.append(r)
        for r in matched:
            r["sources"]=list(dict.fromkeys((r.get("sources") or [])+[p["l"]]))[:4]
            if not r.get("reviews"): r["reviews"]=[p]
            if r["id"] in judged: continue
            v=gemini_judge(r["name"],blob)
            if not v: continue
            judged.add(r["id"]); verdicts[v.get("corkage","불명")]=verdicts.get(v.get("corkage","불명"),0)+1
            apply_verdict(r,v)
            if time.time()-T0>BUDGET: break
    if done_q%10==0:
        json.dump(d,open("restaurants_all.json","w",encoding="utf-8"),ensure_ascii=False,indent=1)
        json.dump(CACHE,open(_cache_path,"w",encoding="utf-8"),ensure_ascii=False)
        print(f"    ...쿼리 {done_q}/{len(QUERIES)} · Gemini {gcount['n']}콜(캐시 {gcount['hit']}) · 판정 {len(judged)}곳 ({time.time()-T0:.0f}s)",flush=True)
    time.sleep(0.05)
json.dump(d,open("restaurants_all.json","w",encoding="utf-8"),ensure_ascii=False,indent=1)
json.dump(CACHE,open(_cache_path,"w",encoding="utf-8"),ensure_ascii=False)

# ── 3) r.jina.ai 본문 열람 보강 (신뢰도 '낮음'만 자동 대상) ──────────────
JMIN=400                                   # 본문 최소 길이(공백 제거 후)
JMAX2=int(sys.argv[4]) if len(sys.argv)>4 else 12   # 보강할 최대 건수
jpath="jina_cache.json"
JC=json.load(open(jpath,encoding="utf-8")) if os.path.exists(jpath) else {}
jstat={"tried":0,"ok":0,"fail":0,"up":0,"nodef":0,"calls":0,"noname":0}
def jina_body(u):
    k=hashlib.md5(u.encode("utf-8")).hexdigest()
    if k in JC: return JC[k]
    if jstat["calls"]>=JMAX2 or time.time()-JT0[0]>JBUDGET: return None
    jstat["calls"]+=1
    for a in range(2):
        try:
            req=urllib.request.Request("https://r.jina.ai/"+u,
                headers={"User-Agent":"Mozilla/5.0","X-Robots-Txt":"true","X-Return-Format":"text"})
            with fetch(req,timeout=30) as r: body=r.read().decode("utf-8","ignore")
            JC[k]=body
            return body
        except Exception:
            time.sleep(2+3*a)
    return None
JT0[0]=time.time()
GMAX+=JMAX2+2          # 보강 판정용 Gemini 콜을 수집 콜과 분리해서 별도 허용(예산 초과 방지)
low=[r for r in R if (r.get("judge") or {}).get("confidence")=="낮음" and (r.get("sources") or []) and (r.get("judge") or {}).get("jina")!="보강 판정"]
print(f"[v4] jina 보강 대상(신뢰도 낮음·출처보유) {len(low)}곳 · 상한 {JMAX2}건 · 보강판정용 Gemini 여유콜 {JMAX2+2}",flush=True)
for r in low:
    if jstat["tried"]>=JMAX2 or time.time()-JT0[0]>JBUDGET: break
    u=r["sources"][0]
    b=jina_body(u); jstat["tried"]+=1
    if not b or len(re.sub(r"\s","",b))<JMIN:
        jstat["fail"]+=1
        r.setdefault("judge",{})["jina"]="보강실패(본문 없음/짧음)"   # 승격 금지, 원판정 유지
        continue
    jstat["ok"]+=1
    blobf=re.sub(r"\s","",b)
    if re.sub(r"\s","",r["name"]) not in blobf:
        jstat["noname"]+=1
        r["judge"]["jina"]="본문에 식당명 없음(판정 보류)"
        continue
    v=gemini_judge(r["name"],b[:1800])
    if not v:
        r["judge"]["jina"]="재판정 불가(예산/오류)"
        continue
    cb=r["judge"].get("confidence","")
    ca=v.get("confidence","")
    r["judge"]["conf_before"]=cb; r["judge"]["confidence"]=ca; r["judge"]["jina"]="보강 판정"
    if v.get("evidence"): r["judge"]["evidence"]=v["evidence"][:160]
    ev=r.get("ev") or {}
    if v.get("corkage")=="있음" and not r.get("corkage_free"):
        r["corkage_free"]=True
        if v.get("corkage_fee"): r["corkage_fee"]=v["corkage_fee"].strip()
        if v.get("evidence"): ev["corkage"]=v["evidence"][:100]
    if v.get("parking")=="있음" and not r.get("parking"):
        r["parking"]=True; r["parking_note"]=(v.get("parking_note") or "주차 가능").strip()[:24]
        if v.get("evidence"): ev["parking"]=v["evidence"][:100]
    if v.get("room")=="있음" and not r.get("room"):
        r["room"]=True
        if v.get("room_max"): r["room_max"]=v["room_max"].strip()[:24]
        if v.get("evidence"): ev["room"]=v["evidence"][:100]
    r["ev"]=ev
    if ca in ("중간","높음"): jstat["up"]+=1
    if not v.get("evidence"): jstat["nodef"]+=1
    if jstat["tried"]%3==0:
        json.dump(d,open("restaurants_all.json","w",encoding="utf-8"),ensure_ascii=False,indent=1)
        json.dump(JC,open(jpath,"w",encoding="utf-8"),ensure_ascii=False)
        print(f"    ...jina {jstat['tried']}건 · 본문 {jstat['ok']} · 실패 {jstat['fail']} · 상승 {jstat['up']} ({time.time()-T0:.0f}s)",flush=True)
    time.sleep(0.2)
json.dump(JC,open(jpath,"w",encoding="utf-8"),ensure_ascii=False)
json.dump(d,open("restaurants_all.json","w",encoding="utf-8"),ensure_ascii=False,indent=1)  # 보강 결과 영구 반영
after={k:sum(1 for r in R if r.get(k)) for k in ("corkage_free","corkage_fee","parking","room","room_max")}
trans={}
for r in R:
    j=r.get("judge") or {}
    if j.get("jina")=="보강 판정":
        k=f"{j.get('conf_before','?')}→{j.get('confidence','?')}"; trans[k]=trans.get(k,0)+1
print(f"[v4] jina 보강 시도 {jstat['tried']}건 · 본문확보 {jstat['ok']} · 실패 {jstat['fail']} · 식당명불일치 {jstat['noname']} · 신뢰도상승 {jstat['up']} · 근거없음 {jstat['nodef']} · jina콜 {jstat['calls']}",flush=True)
print("[v4] 신뢰도 전이:", ", ".join(f"{k} {v}건" for k,v in trans.items()) or "없음",flush=True)
for r in R:
    if (r.get("judge") or {}).get("jina")=="보강 판정":
        print(f"     · {r['name']} [{r['judge'].get('conf_before')}→{r['judge'].get('confidence')}] {r['judge'].get('evidence','')[:70]}",flush=True)

print(f"[v4] 쿼리 {done_q}개 실행 · Gemini {gcount['n']}콜(오류 {gcount['err']}, 캐시 {gcount['hit']}) · 판정 {len(judged)}곳 ({time.time()-T0:.0f}s)",flush=True)
print(f"[v4] AFTER  콜키지무료 {after['corkage_free']} · 콜키지요금 {after['corkage_fee']} · 주차 {after['parking']} · 룸 {after['room']} · 룸인원 {after['room_max']}",flush=True)
print(f"[v4] 순증가 콜키지무료 +{after['corkage_free']-before['corkage_free']} · 콜키지요금 +{after['corkage_fee']-before['corkage_fee']} · 주차 +{after['parking']-before['parking']} · 룸 +{after['room']-before['room']} · 룸인원 +{after['room_max']-before['room_max']}",flush=True)
print("[v4] 출처없는값:",sum(1 for r in R if (r.get("corkage_fee") or r.get("room_max") or r.get("corkage_free") or r.get("room")) and not r.get("sources")),flush=True)
