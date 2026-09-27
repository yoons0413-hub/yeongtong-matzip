# -*- coding: utf-8 -*-
"""[장소 목록 갱신용] 카카오 로컬로 반경 10km 음식점 전수 재수집. 기존 후기/근거는 보존한다.
전 지역(영통구청 반경 10km) 전 업종 전수 재수집(원형 격자) + 출처 기반 상세정보(정확 이름 일치) 주입"""
import os,sys,json,math,time
import urllib.request,urllib.parse
HERE=os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0,HERE); os.chdir(HERE)
import netfix
env={}
for line in open("keys.env",encoding="utf-8"):
    line=line.strip()
    if line and not line.startswith("#") and "=" in line:
        k,v=line.split("=",1); env[k.strip()]=v.strip().strip('"').strip("'")
KKEY=env["KAKAO_REST_KEY"]
def fetch(u,h=None): return netfix.urlopen(urllib.request.Request(u,headers=h or {}),timeout=20)
def api(params,base="https://dapi.kakao.com/v2/local/search/category.json"):
    for a in range(3):
        try:
            with fetch(base+"?"+urllib.parse.urlencode(params),{"Authorization":f"KakaoAK {KKEY}"}) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception:
            if a==2: return None
            time.sleep(0.6+a*0.9)
CLAT,CLNG=37.2596,127.0466
d=api({"query":"영통구청","size":1},"https://dapi.kakao.com/v2/local/search/keyword.json")
if d and d["documents"]:
    CLAT,CLNG=float(d["documents"][0]["y"]),float(d["documents"][0]["x"]); print("[중심] 영통구청",CLAT,CLNG,flush=True)
R=10000.0; T0=time.time(); FOUND={}; C={"n":0,"fail":0}
def hav(la,lo):
    p1,p2=math.radians(CLAT),math.radians(la); dp,dl=p2-p1,math.radians(lo-CLNG)
    a=math.sin(dp/2)**2+math.cos(p1)*math.cos(p2)*math.sin(dl/2)**2
    return 6371000*2*math.asin(math.sqrt(a))
def circle(la,lo,rad):
    docs=[]
    for page in (1,2,3):
        dd=api({"category_group_code":"FD6","x":lo,"y":la,"radius":rad,"size":15,"page":page,"sort":"distance"})
        if not dd: C["fail"]+=1; break
        C["n"]+=1; docs+=dd.get("documents",[])
        if dd["meta"]["is_end"]: break
    return docs
# 원형 격자(1km 반경, 1km 간격)로 반경 10km 원판 전역 스윕 — 사각형 격자 실패를 대체
STEP=0.00900                      # 위도 약 1.0km
LSTEP=STEP/math.cos(math.radians(CLAT))
lat=CLAT-R/111320.0
while lat<=CLAT+R/111320.0 and time.time()-T0<430:
    lng=CLNG-LSTEP*121
    while lng<=CLNG+LSTEP*121 and time.time()-T0<430:
        if hav(lat,lng)<=R+900:
            for d0 in circle(lat,lng,900):
                FOUND[d0["id"]]=d0
        lng+=LSTEP
    lat+=STEP
print(f"[1] 수집 {len(FOUND)}곳 (콜 {C['n']} 실패 {C['fail']}, {time.time()-T0:.0f}s)",flush=True)
# 기존 후기 보존
old={}
try: old={r["id"]:r for r in json.load(open("restaurants_all.json",encoding="utf-8"))["restaurants"]}
except Exception: pass
recs=[]
for d0 in FOUND.values():
    la,lo=float(d0["y"]),float(d0["x"]); dm=hav(la,lo)
    if dm>R: continue
    r={"id":d0["id"],"name":d0["place_name"],"category":d0.get("category_name",""),
       "phone":d0.get("phone",""),"addr":d0.get("road_address_name") or d0.get("address_name",""),
       "lat":round(la,6),"lng":round(lo,6),"place_url":d0.get("place_url",""),"dist_m":round(dm),
       "reviews":[],"corkage_free":False,"corkage_fee":None,"parking":False,"parking_note":None,
       "room":False,"room_max":None,"summary":None,"sources":[],"verified":False}
    o=old.get(r["id"])
    if o:   # v5: 이미 검증·수집한 후기/근거/메뉴를 그대로 보존 (장소 목록만 새로 고침)
        for k in ("reviews","facts","menu","summary","sources","verified","collected","ev","corkage_free","corkage_fee",
                  "corkage_no","parking","parking_note","room","room_max"):
            if k in o: r[k]=o[k]
    recs.append(r)
# 출처 기반 상세정보 — '이름 정확 일치'만 적용
FACTS={
 "윤세영식당":{"corkage_free":True,"parking":True,"parking_note":"무료(매장 앞 노상)","summary":"콜키지 프리 레스토랑"},
 "칠프로칠백식당 영통점":{"corkage_free":True,"parking":True,"parking_note":"무료(3시간)","summary":"주종 상관없이 콜키지 프리"},
 "불꽃상회":{"corkage_free":True,"parking":True,"parking_note":"무료(기본2시간·최대4시간)","summary":"영통 콜키지 프리, 건물 3~5층 주차"},
 "진라이":{"room":True,"room_max":"최대 10인(4~6인석 별도)","summary":"상견례·회식 룸식당(4~6인석, 10인석)"},
 "명헌":{"room":True,"room_max":"6~10인","corkage_fee":"유료(가능·문의)","summary":"광교중앙역 중국집, 룸 6인이상 예약"},
 "료단":{"corkage_fee":"병당 30,000원(와인·사케)","summary":"콜키지 유료, 와인·사케 병당 3만원"},
 "더레이크뷰":{"corkage_fee":"병당 30,000원","summary":"와인다이닝, 콜키지 1병 3만원"},
}
SRC={
 "윤세영식당":"https://m.blog.naver.com/bluewindowss/224118735441",
 "칠프로칠백식당 영통점":"https://m.blog.naver.com/mayjinique/223394353404",
 "불꽃상회":"https://blog.naver.com/yesminn6158/223973968775",
 "진라이":"https://blog.naver.com/hmy_home/223541169023",
 "명헌":"https://m.blog.naver.com/tae_kim_/223845924785",
 "료단":"https://app.catchtable.co.kr/ct/shop/rhyodan",
 "더레이크뷰":"https://www.instagram.com/p/DCJFDIWS4-Z/",
}
hit=[]
for r in recs:
    if False and r["name"] in FACTS:   # 수동 사실은 clean_reviews.py(MANUAL)로 이관
        r.update(FACTS[r["name"]]); r["sources"]=[SRC[r["name"]]]; r["verified"]=True; hit.append(r["name"])
recs.sort(key=lambda x:x["dist_m"])
json.dump({"meta":{"center":[CLAT,CLNG],"center_name":"영통구청","radius_m":R,
  "generated":time.strftime("%Y-%m-%d"),"source":"Kakao Local FD6 (circular grid sweep) + 네이버 블로그/웹 검색"},
  "restaurants":recs},open("restaurants_all.json","w",encoding="utf-8"),ensure_ascii=False,indent=1)
from collections import Counter
def region(a):
    for k in ["영통구","수지구","기흥구","권선구","장안구","팔달구","화성시","용인시"]:
        if k in (a or ""): return k
    return "기타"
print("[2] 저장",len(recs),"곳 |",dict(Counter(region(r["addr"]) for r in recs).most_common()),flush=True)
print("    1km",sum(1 for r in recs if r["dist_m"]<=1000),"| 3km",sum(1 for r in recs if r["dist_m"]<=3000),
      "| 5km",sum(1 for r in recs if r["dist_m"]<=5000),"| 최대",max(r["dist_m"] for r in recs),f"| {time.time()-T0:.0f}s",flush=True)
print("    후기보유",sum(1 for r in recs if r.get("reviews")),"| 상세주입",len(hit),hit,flush=True)
print("    출처없는 값:",sum(1 for r in recs if (r.get("corkage_fee") or r.get("room_max") or r.get("corkage_free") or r.get("room")) and not r.get("sources")),flush=True)
