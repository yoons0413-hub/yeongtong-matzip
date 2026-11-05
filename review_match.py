# -*- coding: utf-8 -*-
"""
review_match.py — '이 블로그 글이 정말 이 식당 이야기인가?'를 판정하고,
원문 본문에서 콜키지·주차·룸·메뉴 근거를 뽑아내는 공용 모듈 (외부 호출 없음, 표준 라이브러리만)

핵심 원칙
  1) 식당명이 '들어있다'만으로는 부족하다. 지역·지점·주소·전화 같은 2차 신호로 교차검증한다.
  2) 여러 식당을 나열한 글(TOP10, 가맹점 목록, 맛집 모음)은 근거로 쓰지 않는다.
  3) '영통맛집'처럼 이름 자체가 일반명사인 식당은 본문에 주소/전화가 있어야만 인정한다.
  4) 값은 원문 문장에서만 뽑는다(추정 금지). 근거 문장 + URL을 함께 저장한다.

match level
  "strong" : 본문(또는 발췌)에 이 식당의 전화번호/도로명주소가 있거나, 지도카드 상호가 일치
  "name"   : 제목에 정확한 상호(지점 포함)가 있고 나열형 글이 아님
  "weak"   : 핵심 상호 + 지역 단서는 있으나 확신 부족 → 본문 확인 전까지 화면에 쓰지 않음
  None     : 불일치(버림)
"""
import re
import datetime
import html as _html

# ── 정규화 ────────────────────────────────────────────────────────
_PUNCT = re.compile(r"[\s()\[\]{}<>·.,\-&/+~!?'\"`:;|_#@*’‘“”「」『』【】]")


def norm(s):
    return _PUNCT.sub("", (s or "")).lower()


def clean_html(s):
    s = re.sub(r"<[^>]+>", "", s or "")
    s = _html.unescape(s)
    return re.sub(r"\s+", " ", s).strip()


REGION_WORDS = ["수원", "영통", "광교", "수지", "죽전", "상현", "기흥", "망포", "매탄", "신갈", "성복",
                "영덕", "권선", "장안", "팔달", "인계", "원천", "이의", "하동", "신동", "태장", "동탄",
                "화성", "용인", "보정", "구갈", "흥덕", "서천", "청명", "곡반정", "권선", "세류", "우만",
                "경기", "경기도", "아주대", "경희대", "영통역", "망포역", "광교중앙", "상현역", "청명역",
                "수원시청", "영통구청", "본점", "직영점",
                "매교", "매교역", "매탄권선", "수원시청역", "행궁", "행궁동", "화성행궁", "팔달문", "남문", "인계동", "나혜석거리",
                # 서울 강남권
                "서울", "강남", "강남역", "역삼", "역삼역", "선릉", "삼성", "삼성역", "논현", "신논현", "신사", "가로수길",
                "압구정", "청담", "대치", "도곡", "개포", "양재", "서초", "교대", "방배", "반포", "잠원", "학동", "언주",
                "봉은사", "코엑스", "테헤란로", "한티", "매봉", "뱅뱅사거리", "강남구", "서초구"]
GENERIC_WORDS = ["맛집", "식당", "밥집", "고기집", "고깃집", "횟집", "분식", "중국집", "중화요리", "치킨",
                 "피자", "카페", "주점", "포차", "술집", "한식", "중식", "일식", "양식", "뷔페", "국밥",
                 "해장국", "칼국수", "김밥", "족발", "보쌈", "삼겹살", "갈비", "곱창", "초밥", "스시",
                 "돈까스", "돈가스", "라멘", "우동", "냉면", "짜장", "짬뽕", "순대", "순대국", "감자탕",
                 "닭갈비", "막국수", "쌀국수", "마라탕", "훠궈", "양꼬치", "부대찌개", "찌개", "백반",
                 "도시락", "반찬", "떡볶이", "호프", "이자카야", "레스토랑", "키친", "하우스", "집", "가게",
                 "원조", "명가", "전문점", "본가"]
LIST_PAT = re.compile(r"(top\s*\d+|best\s*\d+|베스트\s*\d+|\d+\s*곳|\d+\s*선|모아보기|총정리|리스트|가맹점|"
                      r"맛집\s*모음|맛집\s*추천\s*\d|추천\s*\d+|\d+\s*군데|정리해|지도\s*모음|순위)", re.I)


def split_branch(name):
    """'일일양 수원매탄점' -> ('일일양', '수원매탄') / '남경' -> ('남경', '')"""
    parts = (name or "").split()
    if len(parts) >= 2 and parts[-1].endswith("점") and len(parts[-1]) >= 2:
        return " ".join(parts[:-1]), parts[-1][:-1]
    m = re.match(r"^(.{2,}?)([가-힣]{2,6})점$", (name or "").replace(" ", ""))
    if m and any(w in m.group(2) for w in REGION_WORDS):
        return m.group(1), m.group(2)
    return name or "", ""


def is_generic(core):
    """상호가 '지역어+일반명사'로만 이뤄졌는지 (예: 영통맛집, 수원갈비집)"""
    rest = norm(core)
    for w in sorted(REGION_WORDS + GENERIC_WORDS, key=len, reverse=True):
        rest = rest.replace(w, "")
    return len(rest) < 2


def place_signals(r):
    """식당 레코드에서 교차검증용 신호를 뽑는다."""
    name = r.get("name", "")
    core, branch = split_branch(name)
    addr = r.get("addr") or ""
    phone = re.sub(r"\D", "", r.get("phone") or "")
    toks = addr.split()
    gu = next((t[:-1] for t in toks if t.endswith("구") and len(t) >= 3), "")
    city = next((t[:-1] for t in toks if t.endswith("시") and len(t) >= 3), "")
    road = next((t for t in toks if re.search(r"(로|길)$", t)), "")
    road_root = re.sub(r"(\d+번?길|로|길)$", "", re.sub(r"\d+번길$", "", road))
    # '매탄로108번길 52' 처럼 번지까지 포함한 주소 꼬리(가장 강한 신호)
    m = re.search(r"([가-힣0-9]+(?:로|길)(?:\s*\d+번?길)?\s*\d+(?:-\d+)?)", addr)
    addr_tail = norm(m.group(1)) if m else ""
    regions = set(x for x in [gu, city, road_root, branch] if x and len(x) >= 2)
    for w in REGION_WORDS:
        if w in branch:
            regions.add(w)
    return {
        "full": norm(name), "core": norm(core), "branch": norm(branch),
        "generic": is_generic(core), "phone": phone if len(phone) >= 9 else "",
        "addr_tail": addr_tail, "regions": set(norm(x) for x in regions),
    }


def _phone_in(text_digits, phone):
    return bool(phone) and phone in text_digits


def match_text(sig, title, body, other_names_hit=0):
    """
    title/body(발췌 또는 원문)로 매칭 수준을 판정.
    other_names_hit: 같은 글에 등장한 '다른 데이터셋 식당명' 개수(나열형 글 탐지)
    반환 (level, reasons[])
    """
    t, b = norm(title), norm(body)
    tb = t + " " + b
    digits = re.sub(r"\D", "", title + " " + body)
    reasons = []

    strong = False
    if _phone_in(digits, sig["phone"]):
        strong = True; reasons.append("전화번호 일치")
    if sig["addr_tail"] and sig["addr_tail"] in tb:
        strong = True; reasons.append("도로명주소 일치")

    core, full = sig["core"], sig["full"]
    if not core:
        return None, ["상호 없음"]
    name_in_title = (full in t) or (core in t and len(core) >= 3)
    name_in_any = (full in tb) or (core in tb)
    if not name_in_any:
        return None, ["상호 미등장"]

    if LIST_PAT.search(title or ""):
        return None, reasons + ["나열형 글(제목)"]      # 목록 글은 주소가 겹쳐도 근거로 쓰지 않음
    is_list = other_names_hit >= 3
    if is_list:
        reasons.append("나열형 글")

    region_hit = any(rg and rg in tb for rg in sig["regions"])
    if region_hit:
        reasons.append("지역 일치")

    if strong and not is_list:
        return "strong", reasons
    if strong and is_list:
        return "weak", reasons
    if sig["generic"] or len(core) <= 2:
        # 이름이 너무 흔하거나 짧으면 주소/전화 없이는 인정하지 않음
        return ("weak" if (name_in_title and region_hit and not is_list) else None), reasons + ["일반/짧은 상호"]
    if is_list:
        return None, reasons
    if name_in_title and (region_hit or sig["branch"] == "" or sig["branch"] in t):
        return "name", reasons + ["제목에 상호"]
    if name_in_title or (full in b and region_hit):
        return "weak", reasons
    return None, reasons


def count_other_names(text_norm, name_index, self_full):
    """글에 등장하는 '다른 식당' 이름 수 (4글자 이상 상호만)"""
    n = 0
    for key in name_index:
        if key != self_full and key in text_norm:
            n += 1
            if n >= 8:
                break
    return n


# ── 원문 본문 파싱 ────────────────────────────────────────────────
def naver_mobile_url(link):
    """blog.naver.com/{id}/{logNo} 또는 ?blogId=&logNo= → 모바일 PostView URL"""
    m = re.search(r"blog\.naver\.com/([A-Za-z0-9_\-]+)/(\d+)", link or "")
    if not m:
        m2 = re.search(r"blogId=([A-Za-z0-9_\-]+).*?logNo=(\d+)", link or "")
        if not m2:
            return None
        bid, no = m2.group(1), m2.group(2)
    else:
        bid, no = m.group(1), m.group(2)
    return f"https://m.blog.naver.com/PostView.naver?blogId={bid}&logNo={no}"


def parse_blog_html(raw):
    """네이버(스마트에디터 ONE/구에디터)·티스토리·일반 페이지 본문 텍스트 + 지도카드 추출"""
    maps = []
    for m in re.finditer(r'class="se-map-title"[^>]*>(.*?)</', raw, re.S):
        maps.append({"title": clean_html(m.group(1))})
    for i, m in enumerate(re.finditer(r'class="se-map-address"[^>]*>(.*?)</', raw, re.S)):
        if i < len(maps):
            maps[i]["addr"] = clean_html(m.group(1))
    body = ""
    for pat in (r'<div class="se-main-container"(.*?)<div class="(?:comment_area|post_footer|se_footer|wrap_postcomment)',
                r'<div class="se-main-container"(.*)',
                r'id="postViewArea"(.*?)</div>\s*</div>',
                r'<div class="(?:tt_article_useless_p_margin|entry-content|article-view|contents_style)[^"]*"(.*?)</article>',
                r"<article(.*?)</article>"):
        m = re.search(pat, raw, re.S)
        if m:
            body = m.group(1)
            body = body[body.find(">") + 1:] if not body.lstrip().startswith("<") else body   # 여는 태그의 나머지 제거
            break
    if not body:
        body = raw
    body = re.sub(r"<(script|style|noscript)[^>]*>.*?</\1>", " ", body, flags=re.S)
    body = re.sub(r"<br\s*/?>|</p>|</div>|</li>|</h\d>", "\n", body)
    text = clean_html(re.sub(r"\n", " ¶ ", body)).replace(" ¶ ", "\n").replace("¶", "\n")
    text = re.sub(r"\n\s*\n+", "\n", text).strip()
    return text[:20000], maps


def match_body(sig, body_text, maps):
    """원문 본문 기준 재판정 (지도카드/주소/전화가 가장 강한 근거)"""
    other_branch = False
    for mp in maps:
        maddr = norm(mp.get("addr"))
        if sig["addr_tail"] and sig["addr_tail"] in maddr:
            return "strong", ["지도카드 주소 일치"]
        title_ok = norm(mp.get("title")) and (norm(mp.get("title")) == sig["full"] or
                                              (sig["core"] and sig["core"] in norm(mp.get("title")) and not sig["generic"]))
        if title_ok:
            # 지도카드에 주소가 있으면 우리 식당 지역(구/도로명)과 맞아야 함 → 다른 지점 글 차단
            if maddr and not any(rg and rg in maddr for rg in sig["regions"]):
                other_branch = True
                continue
            return "strong", ["지도카드 상호 일치"]
    if other_branch:
        return None, ["지도카드 주소가 다른 지점"]
    level, why = match_text(sig, "", body_text)
    if level == "strong":
        return level, why
    b = norm(body_text)
    cnt = b.count(sig["core"]) if sig["core"] else 0
    if cnt >= 2 and not sig["generic"] and len(sig["core"]) >= 3:
        return "name", why + [f"본문 상호 {cnt}회"]
    return level, why


# ── 근거 추출(규칙 기반, 원문 문장 인용) ──────────────────────────
MONEY = r"(\d{1,3}(?:,\d{3})+|\d{1,6})\s*(원|만\s*원|천\s*원)"
ROOM_KW = r"(룸|프라이빗\s?(룸|공간|한\s?(방|공간))|개별실|별실|독립\s?공간|(?<![가-힣])방이\s?(따로\s?)?있|(?<![가-힣])방으로\s?(된|나뉜)|(따로|별도의?|안쪽|독립된)\s?방(?![가-힣]))"
ROOM_FALSE = r"(원룸|투룸|룸메|쇼룸|룸서비스|파우더룸|레스트룸|드레스룸|룸미러|베이비룸|키즈룸|룸카페)"
GROUP_KW = (r"(단체석|단체\s?(예약|손님|모임|회식|이용|가능|방문|석)|대관|회식\s?(하기|장소|자리|모임)|"
            r"\d{2,3}\s?(명|인)\s?(까지|이상)?\s?(수용|단체|대관)|좌석\s?(수)?[이가]?\s?많|넓은\s?(홀|매장|공간)|대형\s?(홀|매장))")
SENT_SPLIT = re.compile(r"(?<=[.!?。~])\s+|\n+")


def sentences(text):
    return [s.strip() for s in SENT_SPLIT.split(text or "") if 4 <= len(s.strip()) <= 220]


def _q(s, n=110):
    s = s.strip()
    return s if len(s) <= n else s[:n - 1] + "…"


def extract_facts(text):
    """
    반환 dict:
      corkage: {"v": "free"|"paid"|"no", "fee": str|None, "q": 인용문} | None
      parking: {"v": True|False, "note": str|None, "q": ...} | None
      room:    {"v": True|False, "max": str|None, "q": ...} | None
      menu:    [메뉴명...] (가격이 함께 적힌 것만)
    """
    out = {"corkage": None, "parking": None, "room": None, "group": None, "menu": []}
    for s in sentences(text):
        f = s.replace(" ", "")
        if out["corkage"] is None and "콜키지" in f:
            if re.search(r"콜키지(프리|무료|free|없|0원|노차지|nocharge)", f, re.I) or "콜키지 프리" in s:
                out["corkage"] = {"v": "free", "fee": None, "q": _q(s)}
            elif re.search(r"콜키지[^.]{0,10}(불가|안\s?돼|안\s?됨|안되|금지|不)", s):
                out["corkage"] = {"v": "no", "fee": None, "q": _q(s)}
            else:
                m = re.search(r"콜키지[^.\n]{0,20}?" + MONEY, s) or re.search(r"(?:병당|1병|한\s?병)[^.\n]{0,10}?" + MONEY, s)
                fee = None
                if m:
                    fee = m.group(1) + m.group(2).replace(" ", "")
                if fee or re.search(r"콜키지[^.]{0,8}(가능|유료|있)", s):
                    out["corkage"] = {"v": "paid", "fee": ("병당 " + fee) if fee else None, "q": _q(s)}
        if out["parking"] is None and ("주차" in f or "발렛" in f):
            if re.search(r"주차(불가|어려|힘들|공간없|안\s?돼|안되|X|x|불편)|주차장(이)?없", f):
                out["parking"] = {"v": False, "note": "주차 어려움", "q": _q(s)}
            elif re.search(r"주차(가능|장|공간|무료|편|되|완료|지원|등록|\d+시간)|주차.{0,10}(가능|넉넉|여유|무료|\d+대)|발렛|무료주차|전용주차", f):
                note = "발렛" if "발렛" in f else ("무료" if re.search(r"무료주차|주차무료|주차\S{0,6}무료", f) else None)
                m = re.search(r"(\d)\s*시간\s*무료", s)
                if m:
                    note = f"{m.group(1)}시간 무료"
                out["parking"] = {"v": True, "note": note or "주차 가능", "q": _q(s)}
        if out["room"] is None and re.search(ROOM_KW, s) and not re.search(ROOM_FALSE, s):
            if re.search(r"(룸|개별실|별실)[^.]{0,6}(없|X|는 없)", s):
                out["room"] = {"v": False, "max": None, "q": _q(s)}
            else:
                m = (re.search(r"\d{1,2}\s*[~\-]\s*(\d{1,2})\s*(?:명|인)[^.\n]{0,14}(?:룸|개별실|별실|방)", s)
                     or re.search(r"(?:룸|개별실|별실|방)[^.\n]{0,16}?\d{1,2}\s*[~\-]\s*(\d{1,2})\s*(?:명|인)", s)
                     or re.search(r"(?:룸|개별실|별실|방)[^.\n]{0,16}?(?:최대\s*)?(\d{1,2})\s*(?:명|인)", s)
                     or re.search(r"(\d{1,2})\s*(?:명|인)\s*(?:까지|이상)?\s*(?:이용\s?가능한\s?|정도\s?)?(?:룸|개별실|별실|방)", s))
                mx = f"최대 {m.group(1)}명" if (m and 2 <= int(m.group(1)) <= 40) else None
                out["room"] = {"v": True, "max": mx, "q": _q(s)}
        if out["group"] is None and re.search(GROUP_KW, s):
            if re.search(r"단체[^.]{0,6}(불가|안\s?돼|안\s?됨|어려|힘들)", s):
                out["group"] = {"v": False, "max": None, "q": _q(s)}
            else:
                m = (re.search(r"(?:단체|최대|대관|수용|회식)[^.\n]{0,14}?(\d{1,3})\s*(?:명|인)", s)
                     or re.search(r"(\d{1,3})\s*(?:명|인)\s*(?:까지|이상)?\s*(?:수용|단체|대관|예약\s?가능|가능)", s))
                mx = f"최대 {m.group(1)}명" if (m and 8 <= int(m.group(1)) <= 300) else None
                out["group"] = {"v": True, "max": mx, "q": _q(s)}
        for m in re.finditer(r"([가-힣A-Za-z][가-힣A-Za-z\s]{1,14}?)\s*[:：\-]?\s*(\d{1,3},\d{3}|\d{4,6})\s*원", s):
            nm = m.group(1).strip()
            nm = re.sub(r"^(?:[가-힣]\s|메뉴\s*|가격\s*)", "", nm).strip()          # '인 세트' 같은 잘린 앞머리 제거
            if len(out["menu"]) < 12 and 2 <= len(nm) <= 12 and nm.count(" ") <= 1 and not re.search(
                    r"(콜키지|주차|총|합계|결제|가격|금액|할인|원래|정가|기본|추가|인당|1인|포장|배달|예약금|병당|리뷰|영수증|통해|이벤트|쿠폰|정도|대략|저희|우리)", nm) \
                    and not re.search(r"(하나|두개|세개|해서|해요|어요|아요|는데|지만|으로|에서|이랑|하고|까지|부터|[을를은는이가도와과로에])$", nm):
                if nm not in out["menu"] and nm not in ("세트", "메뉴", "음식", "식사", "요리", "가격", "금액", "점심", "저녁", "런치", "디너", "시간", "공기밥", "음료", "주류", "사이다", "콜라", "현금", "카드", "계좌", "특선", "모듬", "기본"):
                    out["menu"].append(nm)
    return out

def apply_flat(r):
    """facts → 기존 화면/필터가 쓰던 평면 필드로 동기화"""
    f = r.get("facts") or {}
    c, p, m, g = f.get("corkage"), f.get("parking"), f.get("room"), f.get("group")
    r["corkage_free"] = bool(c and c["v"] == "free")
    r["corkage_fee"] = (c.get("fee") or "유료(금액 미상)") if (c and c["v"] == "paid") else None
    r["corkage_no"] = bool(c and c["v"] == "no")
    r["parking"] = bool(p and p["v"] is True)
    r["parking_note"] = (p.get("note") if p else None) if (p and p["v"]) else ("주차 어려움" if p else None)
    r["room"] = bool(m and m["v"] is True)
    r["room_max"] = m.get("max") if (m and m["v"]) else None
    r["group"] = bool(g and g["v"] is True)
    r["group_max"] = g.get("max") if (g and g["v"]) else None
    r["ev"] = {k: v.get("q") for k, v in (("corkage", c), ("parking", p), ("room", m), ("group", g)) if v and v.get("q")} or None


def good_summary(s, sig=None):
    """'후기 한 줄'로 쓸 만한 문장인지: 해시태그·주소·전화·영업시간·목록 문장 제외"""
    s = (s or "").strip()
    if not (16 <= len(s) <= 150):
        return False
    if s.count("#") >= 1 or s.count("*") >= 2 or re.search(r"https?://|\d{2,4}-\d{3,4}-\d{4}|영업시간|브레이크|라스트오더|협찬|제공받|원고료|번길\s*\d|로\s*\d+\s*(?:\d+호|층)?$|\d{4}년\s*\d{1,2}월", s):
        return False
    if sig and sig.get("addr_tail") and sig["addr_tail"] in norm(s):
        return False
    if len(re.findall(r"[가-힣]", s)) < 8:
        return False
    return True


def aggregate(evid):
    """evid: [(facts_dict, link, level, date)] → facts{corkage,parking,room,group} + menu[]"""
    facts = {}
    for key in ("corkage", "parking", "room", "group"):
        votes = {}
        for fx, link, lv, date in evid:
            f = fx.get(key)
            if not f:
                continue
            v = f["v"]
            w = 1.5 if lv == "strong" else 1.0
            w *= 1.2 if (date or "") >= str(datetime.date.today().year - 1) else 1.0   # 최근 글 가중
            e = votes.setdefault(str(v), {"w": 0, "n": 0, "best": None, "srcs": [], "dates": []})
            e["dates"].append(date or ""); e["w"] += w; e["n"] += 1; e["srcs"].append(link)
            if e["best"] is None or (f.get("fee") or f.get("max") or f.get("note")) and not (
                    e["best"].get("fee") or e["best"].get("max") or e["best"].get("note")):
                e["best"] = dict(f, src=link)
        if not votes:
            continue
        win_k = max(votes, key=lambda k: (votes[k]["w"], max(votes[k]["dates"])))
        win = votes[win_k]
        total = sum(v["n"] for v in votes.values())
        conflict = total - win["n"]
        conf = "high" if (win["n"] >= 2 and conflict == 0) else ("medium" if conflict == 0 else "low")
        facts[key] = dict(win["best"], n=win["n"], conflict=conflict, conf=conf, srcs=win["srcs"][:3])
    menu_cnt = {}
    for fx, *_ in evid:
        for m in fx.get("menu") or []:
            menu_cnt[m] = menu_cnt.get(m, 0) + 1
    menu = [m for m, _ in sorted(menu_cnt.items(), key=lambda x: -x[1])][:10]
    return facts, menu


# ── 메뉴 + 가격 (원문 문장에서만) ─────────────────────────────────
MENU_BAD = re.compile(r"(아메리카노|라떼|에이드|커피|주스|하이볼|막걸리|와인|환타|스프라이트|제로|캔|병맥|생맥|사리|공깃밥|"
                      r"접시당|하나당|개당|판에|보면|이내|시간당|변경시|추가시|"
                      r"콜키지|주차|총|합계|결제|금액|할인|원래|정가|기본|추가|인당|포장|배달|예약금|병당|리뷰|영수증|통해|이벤트|쿠폰|"
                      r"정도|대략|저희|우리|가격|현금|카드|계좌|주류|음료|공기밥|소주|맥주|사이다|콜라|생수|입장|주차비|배달비|팁|원$)")
MENU_END_BAD = re.compile(r"(하나|두개|세개|해서|해요|어요|아요|는데|지만|으로|에서|이랑|하고|까지|부터|[을를은는이가도와과로에])$")
PRICE_PAT = re.compile(r"((?:\d인\s?)?[가-힣A-Za-z][가-힣A-Za-z0-9()\u4e00-\u9fff\s]{0,16}?)\s*[:：\-·…]?\s*"
                       r"(\d{1,3}(?:,\d{3})+|\d{4,6}|\d{1,2}(?:\.\d)?\s*만)\s*원")


def _won(p):
    p = p.replace(" ", "")
    if p.endswith("만"):
        return int(float(p[:-1]) * 10000)
    return int(p.replace(",", ""))


def extract_menu_prices(text):
    """[(메뉴명, 가격)] — '모듬회 45,000원', '오마카세 : 8만원' 형태만. 1천~50만원 범위."""
    out, seen = [], set()
    for s in sentences(text):
        for m in PRICE_PAT.finditer(s):
            nm = re.sub(r"^(?:메뉴\s*|가격\s*)", "", m.group(1)).strip()
            if nm.count("(") != nm.count(")"):
                nm = nm.replace("(", " ").replace(")", " ").strip()
            nm = re.sub(r"\s+", " ", nm)
            if not (2 <= len(nm) <= 14) or nm.count(" ") > 2 or MENU_BAD.search(nm) or MENU_END_BAD.search(nm):
                continue
            if nm in ("세트", "메뉴", "음식", "식사", "요리", "점심", "저녁", "런치", "디너", "시간", "특선", "모듬", "기본", "성인", "소인", "아이"):
                continue
            try:
                won = _won(m.group(2))
            except ValueError:
                continue
            if not (1000 <= won <= 500000):
                continue
            key = norm(nm)
            if key in seen:
                continue
            seen.add(key); out.append((nm, won))
            if len(out) >= 20:
                return out
    return out


def merge_menu_prices(lists, name_index=None, core=""):
    """여러 글의 [(메뉴, 가격)] → 메뉴별 대표가격(최근 글 우선=먼저 온 목록 우선) + 언급 수. 언급 많은 순 상위 8개"""
    agg = {}
    for lst in lists:
        for nm, won in lst:
            k = norm(nm)
            if name_index and k in name_index:
                continue
            if core and norm(core) in k:
                continue
            a = agg.setdefault(k, {"n": nm, "p": won, "c": 0})
            a["c"] += 1
    items = sorted(agg.values(), key=lambda a: (-a["c"], a["p"]))
    return [{"n": a["n"], "p": a["p"], "c": a["c"]} for a in items[:8]]
