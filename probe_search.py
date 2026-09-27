# -*- coding: utf-8 -*-
"""probe_search.py — 네이버 HUB 블로그 검색이 검색어를 어떻게 해석하는지 비교(진단용). 결과: probe_log.json"""
import os, sys, json, urllib.request, urllib.parse
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from review_match import clean_html
NID, NSEC = os.environ.get("NAVER_HUB_ID", ""), os.environ.get("NAVER_HUB_SECRET", "")
QS = sys.argv[1:] or ["스시선 영통구청점", "스시선 영통", "스시선", "\"스시선\" 영통", "영통구청 스시선", "온미관 영통"]
out = []
for q in QS:
    for mode in ("plus",):
        for sort in ("sim",):
            params = {"query": q, "display": 100, "start": 1, "sort": sort}
            qs = urllib.parse.urlencode(params) if mode == "plus" else urllib.parse.urlencode(params, quote_via=urllib.parse.quote)
            req = urllib.request.Request("https://naverapihub.apigw.ntruss.com/search/v1/blog?" + qs,
                                         headers={"X-NCP-APIGW-API-KEY-ID": NID, "X-NCP-APIGW-API-KEY": NSEC})
            try:
                d = json.loads(urllib.request.urlopen(req, timeout=20).read().decode("utf-8"))
                out.append({"q": q, "mode": mode, "total": d.get("total"), "titles": [str(n+1)+". "+clean_html(i["title"])[:60] for n, i in enumerate(d.get("items", [])) if q.replace('"','').split()[0] in clean_html(i["title"]+i["description"]).replace(" ","")]})
            except Exception as e:
                out.append({"q": q, "mode": mode, "err": str(e)})
json.dump(out, open(os.path.join(HERE, "probe_log.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(json.dumps(out, ensure_ascii=False)[:3000])
