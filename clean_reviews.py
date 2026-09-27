# -*- coding: utf-8 -*-
"""
clean_reviews.py — 기존 restaurants_all.json 의 '잘못 붙은 후기'를 오프라인으로 걸러낸다. (API 호출 0회)

이전 수집기(enrich_v3/v4)는 블로그 글 1건에 상호가 '포함'만 되면 최대 6곳에 같은 글을 붙였다.
→ 예: 삼겹살집 '흑돈상회'에 '망포초밥' 후기, 이름이 '영통맛집'인 식당에 영통 맛집 글 전부.
이 스크립트는 review_match 규칙으로 후기를 재판정해 strong/name 만 남기고,
남은 후기 텍스트에서만 콜키지·주차·룸을 다시 계산한다(근거 없는 값은 모두 삭제).

사용: python clean_reviews.py [입력=restaurants_all.json] [출력=같은 파일]
"""
import json, os, sys, re
from collections import Counter
from review_match import good_summary, apply_flat, place_signals, match_text, count_other_names, norm, extract_facts, is_generic, split_branch

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
src = sys.argv[1] if len(sys.argv) > 1 else "restaurants_all.json"
dst = sys.argv[2] if len(sys.argv) > 2 else src

# 사람이 직접 확인한 사실(출처 URL 보유) — rebuild_final2.py 의 FACTS 와 동일
MANUAL = {
    "윤세영식당": ({"corkage": {"v": "free", "fee": None}, "parking": {"v": True, "note": "무료(매장 앞 노상)"}},
               "https://m.blog.naver.com/bluewindowss/224118735441", "콜키지 프리 레스토랑"),
    "칠프로칠백식당 영통점": ({"corkage": {"v": "free", "fee": None}, "parking": {"v": True, "note": "무료(3시간)"}},
                     "https://m.blog.naver.com/mayjinique/223394353404", "주종 상관없이 콜키지 프리"),
    "불꽃상회": ({"corkage": {"v": "free", "fee": None}, "parking": {"v": True, "note": "무료(기본2시간·최대4시간)"}},
             "https://blog.naver.com/yesminn6158/223973968775", "영통 콜키지 프리, 건물 3~5층 주차"),
    "진라이": ({"room": {"v": True, "max": "최대 10인(4~6인석 별도)"}},
            "https://blog.naver.com/hmy_home/223541169023", "상견례·회식 룸식당(4~6인석, 10인석)"),
    "명헌": ({"room": {"v": True, "max": "6~10인"}, "corkage": {"v": "paid", "fee": "유료(가능·문의)"}},
           "https://m.blog.naver.com/tae_kim_/223845924785", "광교중앙역 중국집, 룸 6인이상 예약"),
    "료단": ({"corkage": {"v": "paid", "fee": "병당 30,000원(와인·사케)"}},
           "https://app.catchtable.co.kr/ct/shop/rhyodan", "콜키지 유료, 와인·사케 병당 3만원"),
    "더레이크뷰": ({"corkage": {"v": "paid", "fee": "병당 30,000원"}},
              "https://www.instagram.com/p/DCJFDIWS4-Z/", "와인다이닝, 콜키지 1병 3만원"),
}



def main():
    d = json.load(open(src, encoding="utf-8"))
    R = d["restaurants"]
    name_index = set()
    for r in R:
        core, _ = split_branch(r["name"])
        if len(norm(r["name"])) >= 4 and not is_generic(core):
            name_index.add(norm(r["name"]))

    st = Counter()
    for r in R:
        sig = place_signals(r)
        kept = []
        for v in r.get("reviews") or []:
            title, ex = v.get("title") or v.get("t") or "", v.get("excerpt") or v.get("x") or ""
            if not (title or ex):
                st["빈 후기 삭제"] += 1
                continue
            others = count_other_names(norm(title + ex), name_index, sig["full"])
            lv, why = match_text(sig, title, ex, others)
            if lv in ("strong", "name"):
                kept.append({"title": title, "link": v.get("link") or v.get("l") or "", "blogger": v.get("blogger") or "",
                             "date": v.get("date") or "", "excerpt": ex, "lv": lv, "why": why, "body": False})
                st["유지"] += 1
            else:
                st["삭제(" + (why[-1] if why else "불일치") + ")"] += 1
        r["reviews"] = kept
        # 속성 재계산: 남은 후기 텍스트에서만
        facts = {}
        for v in kept:
            fx = extract_facts(v["title"] + ". " + v["excerpt"])
            for k in ("corkage", "parking", "room"):
                if fx[k] and k not in facts:
                    fx[k]["src"] = v["link"]; fx[k]["n"] = 1; fx[k]["conf"] = "low"
                    facts[k] = fx[k]
        if r["name"] in MANUAL:
            mf, url, summ = MANUAL[r["name"]]
            for k, val in mf.items():
                facts[k] = dict(val, src=url, n=1, conf="high", q=summ)
            r["summary"] = summ
        else:
            r["summary"] = None
            for v in kept:
                for s in re.split(r"(?<=[.!?])\s+|\.\.\.", v["excerpt"]):
                    if good_summary(s, sig) and norm(split_branch(r["name"])[0]) in norm(s):
                        r["summary"] = s.strip()[:140]; break
                if r["summary"]:
                    break
        r["facts"] = facts
        r["menu"] = []
        r["sources"] = list(dict.fromkeys([v["link"] for v in kept if v["link"]] +
                                          ([MANUAL[r["name"]][1]] if r["name"] in MANUAL else [])))
        r["verified"] = bool(kept) or r["name"] in MANUAL
        r.pop("judge", None)
        apply_flat(r)

    d["meta"]["cleaned"] = "review_match v1 (strict name+region/addr/phone)"
    json.dump(d, open(dst, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("[정리] 후기 판정:", dict(st))
    print(f"[정리] 후기 보유 {sum(1 for r in R if r['reviews'])}곳 · 콜키지무료 {sum(r['corkage_free'] for r in R)} · "
          f"콜키지유료 {sum(1 for r in R if r['corkage_fee'])} · 주차 {sum(r['parking'] for r in R)} · 룸 {sum(r['room'] for r in R)}")
    bad = sum(1 for r in R if (r["corkage_free"] or r["corkage_fee"] or r["parking"] or r["room"]) and not r["sources"])
    print("[정리] 출처 없는 값:", bad)


if __name__ == "__main__":
    main()
