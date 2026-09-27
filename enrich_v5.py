# -*- coding: utf-8 -*-
"""
enrich_v5.py — 식당별 '정밀' 후기 수집기 (블로그 원문 읽기 + 다건 교차검증)  ※ 무과금 전제

v4 까지의 문제
  · 지역×속성어 검색 결과 1건을 여러 식당에 뿌려서 오매칭(삼겹살집에 초밥 후기)
  · 검색 API 의 description(약 100자 발췌)만 읽어 근거가 빈약, 식당당 후기 1건 수준

v5 방식 (식당 1곳 기준)
  1) 네이버 블로그 검색 1~2콜 : "상호 + 구" 로 30건 받기 → review_match 로 1차 판정
  2) 후보 상위 N건(기본 5)의 '원문 본문'을 직접 읽음 (네이버 모바일 PostView / 티스토리)
       - 지도카드 상호·주소, 본문 속 전화번호·도로명주소로 '이 식당 글'인지 확정
  3) 확정된 글들에서 콜키지·주차·룸·메뉴를 원문 문장 인용과 함께 추출
       - 여러 글의 표를 모아 '있음/없음' 다수결, 2건 이상 일치하면 신뢰도 high
  4) (선택) Gemini 무료 티어로 보조 판정 — 모델이 준 인용문이 원문에 실제로 있을 때만 채택

무과금 장치
  · 네이버 HUB 검색: 월 775,000건 무료, 초과 시 429(과금 아님). 하루 상한 --max-naver (기본 20,000)
  · 카카오: 이 스크립트는 호출하지 않음
  · 블로그 원문: 일반 웹페이지 열람(요금 없음). 서버 부담을 줄이려 요청 간격을 둠
  · Gemini: 기본 꺼짐(--gemini 0). 켜도 하루 상한 적용

사용 예
  python enrich_v5.py --limit 200                 # 가까운 곳부터 200곳
  python enrich_v5.py --query 초밥 --limit 100     # 업종/상호에 '초밥' 계열이 있는 곳만
  python enrich_v5.py --radius 3 --workers 3       # 3km 이내 전부
  python enrich_v5.py --id 10186458                # 한 곳만 디버그(판정 이유 출력)
"""
import os, sys, json, time, re, argparse, datetime, threading, random
import urllib.request, urllib.parse, urllib.error
from concurrent.futures import ThreadPoolExecutor, as_completed

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.chdir(HERE)
try:
    import netfix  # Windows 사내망 SSL 보정 (없어도 동작)
    _open = netfix.urlopen
except Exception:
    def _open(req, timeout=20):
        return urllib.request.urlopen(req, timeout=timeout)

from review_match import (place_signals, match_text, match_body, count_other_names, norm, clean_html,
                          naver_mobile_url, parse_blog_html, extract_facts, apply_flat, good_summary, split_branch, is_generic, sentences)
from search_terms import expand_query, category_matches


# ── 설정/키 ───────────────────────────────────────────────────────
def load_env():
    env = dict(os.environ)
    p = os.path.join(HERE, "keys.env")
    if os.path.exists(p):
        for line in open(p, encoding="utf-8-sig"):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    return env


ENV = load_env()
NID, NSEC = ENV.get("NAVER_HUB_ID", ""), ENV.get("NAVER_HUB_SECRET", "")
GKEY, GMODEL = ENV.get("GEMINI_API_KEY", ""), ENV.get("GEMINI_MODEL", "gemini-2.5-flash")
UA = "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Mobile Safari/537.36"

ap = argparse.ArgumentParser()
ap.add_argument("--data", default="restaurants_all.json")
ap.add_argument("--limit", type=int, default=150, help="이번 실행에서 처리할 식당 수")
ap.add_argument("--radius", type=float, default=10.0, help="km 이내만")
ap.add_argument("--query", default="", help="업종/상호 키워드(동의어 확장) 로 대상 제한. 예: 초밥")
ap.add_argument("--id", default="", help="특정 카카오 ID(쉼표로 여러 개) — 수집 기간과 무관하게 강제 재수집")
ap.add_argument("--fetch-per", type=int, default=5, help="식당당 원문을 읽을 최대 글 수")
ap.add_argument("--keep", type=int, default=6, help="식당당 저장할 최대 후기 수")
ap.add_argument("--workers", type=int, default=2)
ap.add_argument("--max-naver", type=int, default=20000, help="하루 네이버 검색 호출 상한")
ap.add_argument("--refresh-days", type=int, default=45, help="이 기간 안에 수집한 곳은 건너뜀")
ap.add_argument("--gemini", type=int, default=0, help="Gemini 보조 판정 하루 최대 호출(0=끔)")
ap.add_argument("--budget-min", type=float, default=0, help="실행 시간 상한(분, 0=무제한)")
args = ap.parse_args()

TODAY = datetime.date.today().isoformat()
STATE_P = os.path.join(HERE, "collect_state.json")
STATE = json.load(open(STATE_P, encoding="utf-8")) if os.path.exists(STATE_P) else {}
if STATE.get("date") != TODAY:
    STATE.update({"date": TODAY, "naver": 0, "gemini": 0})
LOCK = threading.Lock()
T0 = time.time()
RUNLOG = []
STAT = {"naver": 0, "fetch_ok": 0, "fetch_fail": 0, "kept": 0, "reject": 0, "gemini": 0, "gem_rejected_quote": 0}


def over_budget():
    return args.budget_min and (time.time() - T0) > args.budget_min * 60


# ── 네이버 블로그 검색 ────────────────────────────────────────────
def naver_blog(q, n=100):
    with LOCK:
        if STATE["naver"] >= args.max_naver:
            raise RuntimeError("하루 네이버 호출 상한 도달")
        STATE["naver"] += 1
        STAT["naver"] += 1
    qs = urllib.parse.urlencode({"query": q, "display": n, "start": 1, "sort": "sim"})
    delay = 2.0
    for a in range(4):
        try:
            req = urllib.request.Request("https://naverapihub.apigw.ntruss.com/search/v1/blog?" + qs,
                                         headers={"X-NCP-APIGW-API-KEY-ID": NID, "X-NCP-APIGW-API-KEY": NSEC})
            with _open(req, timeout=20) as r:
                d = json.loads(r.read().decode("utf-8"))
            return [{"title": clean_html(i.get("title")), "link": i.get("link", ""),
                     "blogger": i.get("bloggername", ""), "date": i.get("postdate", ""),
                     "excerpt": clean_html(i.get("description"))} for i in d.get("items", [])]
        except urllib.error.HTTPError as e:
            if e.code == 429:
                print(f"    [429] 네이버 속도/한도 제한 → {delay:.0f}초 대기 (과금 아님)")
                time.sleep(delay); delay *= 2; continue
            if e.code in (401, 403):
                raise RuntimeError(f"네이버 인증 오류 HTTP {e.code} — keys.env 확인")
            time.sleep(delay)
        except Exception:
            time.sleep(delay)
    return []


# ── 원문 본문 가져오기 ─────────────────────────────────────────────
BODY_CACHE_P = os.path.join(HERE, "body_cache.json")
BODY_CACHE = json.load(open(BODY_CACHE_P, encoding="utf-8")) if os.path.exists(BODY_CACHE_P) else {}


def fetch_body(link):
    """반환 (text, maps) 또는 (None, [])"""
    if link in BODY_CACHE:
        c = BODY_CACHE[link]
        return c.get("t"), c.get("m", [])
    url = naver_mobile_url(link) if "blog.naver.com" in link else (link if "tistory.com" in link else None)
    if not url:
        return None, []
    time.sleep(0.35 + random.random() * 0.4)   # 서버 배려(요청 간격)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "ko-KR,ko;q=0.9",
                                                   "Referer": "https://m.search.naver.com/"})
        with _open(req, timeout=20) as r:
            raw = r.read().decode("utf-8", "ignore")
        text, maps = parse_blog_html(raw)
        if len(text) < 80:
            raise ValueError("본문 짧음")
        with LOCK:
            STAT["fetch_ok"] += 1
            BODY_CACHE[link] = {"t": text[:12000], "m": maps}
        return text, maps
    except Exception:
        with LOCK:
            STAT["fetch_fail"] += 1
            BODY_CACHE[link] = {"t": None, "m": []}
        return None, []


# ── (선택) Gemini 보조 판정: 인용문이 원문에 있을 때만 채택 ──────────
GSCHEMA = {"type": "OBJECT", "properties": {
    "corkage": {"type": "STRING", "enum": ["free", "paid", "no", "unknown"]},
    "corkage_fee": {"type": "STRING"}, "corkage_quote": {"type": "STRING"},
    "parking": {"type": "STRING", "enum": ["yes", "no", "unknown"]},
    "parking_note": {"type": "STRING"}, "parking_quote": {"type": "STRING"},
    "room": {"type": "STRING", "enum": ["yes", "no", "unknown"]},
    "room_max": {"type": "STRING"}, "room_quote": {"type": "STRING"},
    "menu": {"type": "ARRAY", "items": {"type": "STRING"}}},
    "required": ["corkage", "parking", "room"]}


def gemini_facts(name, text):
    with LOCK:
        if not GKEY or STATE["gemini"] >= args.gemini:
            return None
        STATE["gemini"] += 1; STAT["gemini"] += 1
    prompt = (f"다음은 식당 '{name}'에 대한 블로그 글 본문이다. 본문에 적힌 내용만 근거로 판단하라. 추측 금지.\n"
              "각 *_quote 에는 근거 문장을 본문에서 글자 그대로 복사하라. 근거가 없으면 unknown 과 빈 문자열.\n"
              "menu 는 이 식당에서 실제 먹은/판매하는 메뉴명만(최대 8개).\n\n=== 본문 ===\n" + text[:6000])
    body = {"contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0, "responseMimeType": "application/json", "responseSchema": GSCHEMA}}
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GMODEL}:generateContent"
    for a in range(3):
        try:
            req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={
                "Content-Type": "application/json", "x-goog-api-key": GKEY})
            with _open(req, timeout=45) as r:
                d = json.loads(r.read().decode("utf-8"))
            return json.loads(d["candidates"][0]["content"]["parts"][0]["text"])
        except urllib.error.HTTPError as e:
            if e.code == 429:
                time.sleep(8 + 10 * a); continue
            return None
        except Exception:
            time.sleep(2)
    return None


def _quote_ok(q, text):
    q = norm(q)
    return len(q) >= 6 and q in norm(text)


def gemini_to_facts(g, text):
    out = {"corkage": None, "parking": None, "room": None, "menu": []}
    if not g:
        return out
    if g.get("corkage") in ("free", "paid", "no"):
        if _quote_ok(g.get("corkage_quote", ""), text):
            out["corkage"] = {"v": g["corkage"], "fee": (g.get("corkage_fee") or None) if g["corkage"] == "paid" else None,
                              "q": g["corkage_quote"][:110]}
        else:
            STAT["gem_rejected_quote"] += 1
    if g.get("parking") in ("yes", "no") and _quote_ok(g.get("parking_quote", ""), text):
        out["parking"] = {"v": g["parking"] == "yes", "note": g.get("parking_note") or None, "q": g["parking_quote"][:110]}
    if g.get("room") in ("yes", "no") and _quote_ok(g.get("room_quote", ""), text):
        out["room"] = {"v": g["room"] == "yes", "max": g.get("room_max") or None, "q": g["room_quote"][:110]}
    out["menu"] = [m for m in (g.get("menu") or []) if norm(m) and norm(m) in norm(text)][:8]
    return out


# ── 집계 ──────────────────────────────────────────────────────────
def aggregate(evid):
    """evid: [(facts_dict, link, level, date)] → facts{corkage,parking,room} + menu[]"""
    facts = {}
    for key in ("corkage", "parking", "room"):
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


def pick_summary(core, kept_bodies, sig=None):
    TASTE = r"(맛|유명|인기|분위기|추천|재방문|친절|양이|식감|고소|담백|얼큰|부드|신선|쫄깃|푸짐|깔끔)"
    for text, link in kept_bodies:          # 1순위: 상호 + 맛 표현
        for s in sentences(text):
            if good_summary(s, sig) and norm(core) in norm(s) and re.search(TASTE, s):
                return s
    for text, link in kept_bodies:          # 2순위: 맛 표현 문장
        for s in sentences(text):
            if good_summary(s, sig) and len(s) >= 24 and re.search(TASTE, s):
                return s
    return None


# ── 식당 1곳 처리 ─────────────────────────────────────────────────
def process(r, name_index, debug=False):
    sig = place_signals(r)
    core, branch = split_branch(r["name"])
    gu = next((t[:-1] for t in (r.get("addr") or "").split() if t.endswith("구") and len(t) >= 3), "")
    city = next((t[:-1] for t in (r.get("addr") or "").split() if t.endswith("시") and len(t) >= 3), "")
    area = gu or city
    # 업종 단어를 붙여야 네이버가 음식 글을 돌려준다 (상호만 넣으면 병원·약국 목록 같은 엉뚱한 글이 섞임)
    parts = [x.strip() for x in (r.get("category") or "").split(">") if x.strip() and x.strip() != "음식점"]
    leaf = re.split(r"[,/]", parts[-1])[0] if parts else ""
    if leaf in ("한식", "양식", "중식", "일식", "분식", "술집", "간식", "아시아음식", "퓨전요리") or not leaf:
        leaf = "맛집"                                    # 대분류뿐이면 '맛집'이 검색 품질이 더 좋음
    if leaf in core:
        leaf = ""
    br = "" if re.fullmatch(r"(본|직영|\d+호)?", branch or "") else branch
    region = area if not (area and area in r["name"]) else ""
    q1 = " ".join(x for x in [core, br or region, leaf] if x)
    items = naver_blog(q1, 100)
    cands = []
    log = {"id": r["id"], "name": r["name"], "q": [q1], "search": [], "body": []}

    def judge(items):
        for it in items:
            if any(c["link"] == it["link"] for c in cands):
                continue
            others = count_other_names(norm(it["title"] + it["excerpt"]), name_index, sig["full"])
            lv, why = match_text(sig, it["title"], it["excerpt"], others)
            log["search"].append([lv, it["title"][:60], why[:3], others])
            if debug:
                print(f"   [{lv or '-':6s}] {it['title'][:50]}  {why}")
            if lv:
                cands.append(dict(it, lv=lv, why=why, others=others))

    judge(items)
    if sum(1 for c in cands if c["lv"] in ("strong", "name")) < 2 and not over_budget():
        road = re.search(r"([가-힣]+)(?:로|길)", r.get("addr") or "")
        q2 = f"{core} {road.group(1) if road else area} 맛집"
        log["q"].append(q2)
        judge(naver_blog(q2, 100))

    rank = {"strong": 0, "name": 1, "weak": 2}
    cands.sort(key=lambda c: (rank[c["lv"]], -int(c["date"] or 0)))
    kept, evid, bodies = [], [], []
    for c in cands[:max(args.fetch_per, 1) + 2]:
        if len(kept) >= args.keep:
            break
        text, maps = (fetch_body(c["link"]) if len([k for k in kept if k["body"]]) < args.fetch_per else (None, []))
        lv, why, used_body = c["lv"], c["why"], False
        if text:
            others = count_other_names(norm(text[:4000]), name_index, sig["full"])
            blv, bwhy = match_body(sig, text, maps)
            if others >= 6 and blv != "strong":
                blv, bwhy = None, bwhy + [f"본문에 다른 식당 {others}곳(나열형)"]
            # 본문 판정이 더 신뢰할 만하므로 우선. 단, 본문 판정이 None 이면 버림
            lv, why, used_body = blv, bwhy, True
        log["body"].append([lv, c["title"][:60], why[:4], bool(text), len(text or "")])
        if lv not in ("strong", "name"):
            STAT["reject"] += 1
            if debug:
                print(f"   ✗ 제외 {c['title'][:40]} {why}")
            continue
        src_text = text if text else (c["title"] + ". " + c["excerpt"])
        multi = len(maps) >= 2 and len(set(norm(m.get("title")) for m in maps)) >= 2
        if multi:
            # 한 글에 여러 식당 지도카드 → 후기로는 남기되 조건·메뉴는 추출하지 않음(다른 식당 정보 혼입 방지)
            fx = {"corkage": None, "parking": None, "room": None, "menu": []}
            why = why + ["여러 식당 글(조건 추출 제외)"]
        else:
            fx = extract_facts(src_text)
        fx["menu"] = [m for m in fx["menu"] if norm(m) not in name_index and norm(core) not in norm(m)]
        if args.gemini and text and not multi and re.search(r"콜키지|주차|발렛|룸|단체|개별실", text):
            gfx = gemini_to_facts(gemini_facts(r["name"], text), text)
            for k in ("corkage", "parking", "room"):
                if gfx[k] and not fx[k]:
                    fx[k] = gfx[k]
            if gfx["menu"]:
                fx["menu"] = list(dict.fromkeys(gfx["menu"] + fx["menu"]))[:12]
        evid.append((fx, c["link"], lv, c["date"]))
        if text:
            bodies.append((text, c["link"]))
        # 카드에 보여줄 발췌: 본문에서 상호가 나오는 문장 우선
        snip = c["excerpt"]
        if text:
            for s in sentences(text):
                if norm(core) in norm(s) and 20 <= len(s) <= 160:
                    snip = s; break
        kept.append({"title": c["title"], "link": c["link"], "blogger": c["blogger"], "date": c["date"],
                     "excerpt": snip[:160], "lv": lv, "why": why[:3], "body": used_body})
        if debug:
            print(f"   ✓ 채택[{lv}] {c['title'][:40]} {why[:3]} body={used_body}")

    facts, menu = aggregate(evid)
    RUNLOG.append(log)
    return kept, facts, menu, pick_summary(core, bodies, sig)


def apply_record(r, kept, facts, menu, summary):
    old_manual = {k: v for k, v in (r.get("facts") or {}).items() if v.get("conf") == "high" and v.get("n") == 1
                  and "blog.naver" not in (v.get("src") or "")}
    r["reviews"] = kept
    r["facts"] = facts
    for k, v in old_manual.items():   # 사람이 확인한 사실(캐치테이블 등)은 보존
        r["facts"].setdefault(k, v)
    r["menu"] = menu
    r["summary"] = summary or r.get("summary")
    r["sources"] = list(dict.fromkeys([v["link"] for v in kept] + [v.get("src") for v in old_manual.values()]))
    r["verified"] = bool(kept)
    r["collected"] = TODAY
    apply_flat(r)


def write_summary(d, done, targets):
    """GitHub Actions 실행 화면(Summary)에 보이는 요약표"""
    p = os.environ.get("GITHUB_STEP_SUMMARY")
    if not p:
        return
    R = d["restaurants"]; m = d["meta"]
    tids = set(r["id"] for r in targets)
    got = [r for r in R if r["id"] in tids and r.get("collected") == TODAY]
    newrev = [r for r in got if r.get("reviews")]
    lines = [f"## 후기 수집 결과 ({m.get('reviews_updated','')} KST)", "",
             "| 항목 | 값 |", "|---|---|",
             f"| 이번에 처리 | {done:,}곳 |",
             f"| 이번에 후기 확보 | {len(newrev):,}곳 (후기 {sum(len(r['reviews']) for r in newrev):,}건) |",
             f"| 이번에 조건정보 확보 | {sum(1 for r in got if r.get('facts')):,}곳 |",
             f"| 네이버 검색 호출 | {STAT['naver']:,}건 (오늘 누적 {STATE['naver']:,}) |",
             f"| 블로그 원문 열람 | 성공 {STAT['fetch_ok']:,} / 실패 {STAT['fetch_fail']:,} |",
             f"| **전체 진행률** | **{m.get('collected_n',0):,} / {len(R):,}곳 수집 · 후기 보유 {m.get('with_reviews_n',0):,}곳** |", ""]
    if newrev:
        lines += ["### 이번에 후기가 붙은 곳 (최대 20곳)", "", "| 식당 | 업종 | 후기 | 콜키지 | 주차 | 룸 |", "|---|---|---|---|---|---|"]
        for r in newrev[:20]:
            f = r.get("facts") or {}
            cell = lambda k, t: (t(f[k]) if f.get(k) else "-")
            lines.append(f"| {r['name']} | {(r.get('category') or '').split('>')[-1].strip()} | {len(r['reviews'])} | "
                         f"{cell('corkage', lambda x: {'free':'무료','paid':x.get('fee') or '가능','no':'불가'}[x['v']])} | "
                         f"{cell('parking', lambda x: '가능' if x['v'] else '어려움')} | {cell('room', lambda x: '있음' if x['v'] else '없음')} |")
    if STAT["fetch_ok"] == 0 and STAT["fetch_fail"] > 20:
        lines += ["", "> ⚠️ 블로그 원문 열람이 모두 실패했습니다. 네이버가 접속을 막았을 수 있습니다(발췌 기준으로만 판정됨)."]
    open(p, "a", encoding="utf-8").write("\n".join(lines) + "\n")


def main():
    if not (NID and NSEC):
        print("[오류] NAVER_HUB_ID / NAVER_HUB_SECRET 이 없습니다 (keys.env 또는 환경변수)"); return
    d = json.load(open(args.data, encoding="utf-8"))
    R = d["restaurants"]
    name_index = set(norm(r["name"]) for r in R if len(norm(r["name"])) >= 4 and not is_generic(split_branch(r["name"])[0]))

    if args.id:
        ids = set(x.strip() for x in args.id.split(",") if x.strip())
        targets = [r for r in R if r["id"] in ids]
    else:
        cutoff = (datetime.date.today() - datetime.timedelta(days=args.refresh_days)).isoformat()
        terms = expand_query(args.query) if args.query else None
        targets = [r for r in R if r["dist_m"] <= args.radius * 1000 and (r.get("collected") or "") < cutoff
                   and (not terms or category_matches(r, terms))]
        # 후기 없는 곳 → 가까운 곳 순
        targets.sort(key=lambda r: (bool(r.get("reviews")), r["dist_m"]))
        targets = targets[:args.limit]
    print(f"[v5] 대상 {len(targets)}곳 · 오늘 네이버 {STATE['naver']}/{args.max_naver}콜 사용 · 원문 최대 {args.fetch_per}건/곳"
          f" · Gemini {'끔' if not args.gemini else str(args.gemini)+'콜/일'}", flush=True)

    def save():
        with LOCK:
            json.dump(d, open(args.data, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            json.dump(STATE, open(STATE_P, "w", encoding="utf-8"), ensure_ascii=False)
            json.dump(BODY_CACHE, open(BODY_CACHE_P, "w", encoding="utf-8"), ensure_ascii=False)
            # 판정 기록(최근 실행분): 왜 채택/제외됐는지 확인용
            json.dump({"date": TODAY, "runs": RUNLOG[-400:]}, open(os.path.join(HERE, "collect_log.json"), "w", encoding="utf-8"),
                      ensure_ascii=False, indent=0)

    done = 0
    debug = bool(args.id) and len(targets) == 1

    def work(r):
        if over_budget():
            return r, None
        return r, process(r, name_index, debug)

    with ThreadPoolExecutor(max_workers=1 if debug else args.workers) as ex:
        futs = [ex.submit(work, r) for r in targets]
        for f in as_completed(futs):
            try:
                r, res = f.result()
            except RuntimeError as e:
                print("[중단]", e); break
            except Exception as e:
                print("   [오류]", type(e).__name__, e); continue
            if res is None:
                continue
            kept, facts, menu, summ = res
            with LOCK:
                apply_record(r, kept, facts, menu, summ)
                STAT["kept"] += len(kept)
            done += 1
            fl = " ".join(f"{k}:{v['v']}({v['conf']})" for k, v in facts.items())
            print(f"  ({done}/{len(targets)}) {r['name'][:18]:18s} 후기 {len(kept)}건 {fl}", flush=True)
            if done % 20 == 0:
                save()
    # 수집 현황을 meta 에 기록 → 사이트 헤더에 표시
    R2 = d["restaurants"]
    kst = datetime.datetime.utcnow() + datetime.timedelta(hours=9)
    d["meta"]["reviews_updated"] = kst.strftime("%Y-%m-%d %H:%M")
    d["meta"]["collected_n"] = sum(1 for r in R2 if r.get("collected"))
    d["meta"]["with_reviews_n"] = sum(1 for r in R2 if r.get("reviews"))
    save()
    write_summary(d, done, targets)
    print(f"\n[v5] 완료 {done}곳 · 네이버 {STAT['naver']}콜 · 원문 성공 {STAT['fetch_ok']}/실패 {STAT['fetch_fail']} · "
          f"채택 후기 {STAT['kept']} · 제외 {STAT['reject']} · Gemini {STAT['gemini']}콜(인용 불일치 거부 {STAT['gem_rejected_quote']})")
    print(f"[v5] 전체 후기보유 {sum(1 for r in R2 if r.get('reviews'))}곳 · 콜키지무료 {sum(1 for r in R2 if r.get('corkage_free'))} · "
          f"주차 {sum(1 for r in R2 if r.get('parking'))} · 룸 {sum(1 for r in R2 if r.get('room'))} · 메뉴보유 {sum(1 for r in R2 if r.get('menu'))}")
    print("[다음] python build_site.py  로 index.html 을 다시 만드세요.")


if __name__ == "__main__":
    main()
