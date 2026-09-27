# -*- coding: utf-8 -*-
"""검색으로 확인한 실제 후기 근거를, 데이터셋의 '이름 정확 일치' 식당에만 주입 (출처 URL 필수)"""
import json,re
FACTS=[
 (r"윤세영",{"corkage_free":True,"parking":True,"parking_note":"무료(매장 앞 노상)","summary":"콜키지 프리 레스토랑(영통 웰빙타운)"},
   "https://m.blog.naver.com/bluewindowss/224118735441"),
 (r"칠프로칠백",{"corkage_free":True,"parking":True,"parking_note":"무료(3시간)","summary":"주종 상관없이 콜키지 프리, 주차 3시간 무료"},
   "https://m.blog.naver.com/mayjinique/223394353404"),
 (r"불꽃상회",{"corkage_free":True,"parking":True,"parking_note":"무료(기본2시간·최대4시간)","summary":"영통 콜키지 프리, 건물 주차 3~5층"},
   "https://blog.naver.com/yesminn6158/223973968775"),
 (r"진라이",{"room":True,"room_max":"최대 10인(4~6인석 별도)","summary":"상견례·회식 룸식당(4~6인석, 10인석)"},
   "https://blog.naver.com/hmy_home/223541169023"),
 (r"명헌",{"room":True,"room_max":"6~10인","corkage_fee":"유료(가능·문의)","summary":"광교중앙역 중국집, 룸 6인 이상 10인 이하 예약"},
   "https://m.blog.naver.com/tae_kim_/223845924785"),
 (r"북경오리",{"corkage_free":True,"room":True,"room_max":"단독 룸","summary":"광교 아브뉴프랑 · 콜키지 프리 & 단독 룸"},
   "https://swleekka.tistory.com/317"),
 (r"료단",{"corkage_fee":"병당 30,000원(와인·사케)","summary":"콜키지 유료, 와인·사케 병당 3만원"},
   "https://app.catchtable.co.kr/ct/shop/rhyodan"),
 (r"레이크뷰",{"corkage_fee":"병당 30,000원","summary":"와인다이닝, 콜키지 와인 1병당 3만원"},
   "https://www.instagram.com/p/DCJFDIWS4-Z/"),
 (r"그래니살룬",{"parking":True,"parking_note":"무료","summary":"주차 무료(건물 뒷편 골목 진입)"},
   "https://app.catchtable.co.kr/ct/shop/granisaloon"),
]
d=json.load(open("restaurants_all.json",encoding="utf-8")); R=d["restaurants"]
applied=[]
for pat,vals,src in FACTS:
    hits=[r for r in R if re.search(pat,re.sub(r"\s","",r["name"]))]
    for r in hits:
        r.update(vals); r["sources"]=list(dict.fromkeys((r.get("sources") or [])+[src])); r["verified"]=True
        applied.append((r["name"],pat,src))
json.dump(d,open("restaurants_all.json","w",encoding="utf-8"),ensure_ascii=False,indent=1)
print("주입 결과:",len(applied),"건")
for n,p,s in applied: print("  ·",n,"(패턴",p,")")
miss=[p for p,_,_ in FACTS if not any(p==ap[1] for ap in applied)]
print("데이터셋에 없어 미적용:",miss)
print("콜키지무료",sum(1 for r in R if r["corkage_free"]),"| 콜키지요금",sum(1 for r in R if r.get("corkage_fee")),
      "| 주차",sum(1 for r in R if r["parking"]),"| 룸",sum(1 for r in R if r["room"]),
      "| 출처없는값",sum(1 for r in R if (r.get("corkage_fee") or r.get("room_max") or r["corkage_free"] or r["room"]) and not r.get("sources")))
