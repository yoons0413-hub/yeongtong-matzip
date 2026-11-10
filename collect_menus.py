# -*- coding: utf-8 -*-
"""
collect_menus.py — 식당별 대표 메뉴·가격 수집

  1) 카카오맵 가게 메뉴판 (가게가 직접 등록한 메뉴명·가격·수정일) — 기본
     · 카카오맵 웹페이지가 쓰는 내부 주소(place-api.map.kakao.com/places/panel3/{id}).
       공개 API 가 아니므로 주소가 바뀌거나 막히면 이 단계만 건너뛴다(기존 메뉴는 유지, 사이트 영향 없음).
     · 식당 1곳당 1요청, 요금 없음. 요청 간격을 둬서 부하를 줄인다.
  2) 블로그 후기 속 가격 — 카카오 메뉴판이 없는 곳만, 저장된 원문(body_cache.json)에서
     '2개 이상 글에서 같은 메뉴가 언급된 것'만 채택 (추가 호출 0)

저장 필드
  kmenu    : [{"n": 메뉴명, "p": 가격, "r": 추천여부}]  (최대 10개, 가게 등록 순서/추천 우선)
  kmenu_upd: 카카오 메뉴판 수정일(YYYY-MM-DD)
  kmenu_at : 우리가 확인한 날짜 (메뉴판이 없으면 kmenu=[] 로 기록해 재시도하지 않음, 60일 뒤 재확인)
  bmenu    : [{"n", "p", "c"(언급 글 수)}]  블로그 속 가격

사용: python collect_menus.py [--limit 1200] [--refresh-days 60] [--sleep 0.4]
"""
import os, sys, json, time, random, argparse, datetime
import urllib.request, urllib.error
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); os.chdir(HERE)
try:
    import netfix
    _open = netfix.urlopen
except Exception:
    def _open(req, timeout=20):
        return urllib.request.urlopen(req, timeout=timeout)
import store
from review_match import extract_menu_prices, merge_menu_prices, norm, split_branch, is_generic

ap = argparse.ArgumentParser()
ap.add_argument("--data", default="restaurants_all.json")
ap.add_argument("--limit", type=int, default=1200)
ap.add_argument("--refresh-days", type=int, default=60)
ap.add_argument("--sleep", type=float, default=0.4)
ap.add_argument("--budget-min", type=float, default=20)
args = ap.parse_args()
TODAY = datetime.date.today().isoformat()
T0 = time.time()
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"
ST = {"ok": 0, "menu": 0, "empty": 0, "fail": 0, "blocked": False, "blog": 0}


def kakao_menu(pid):
    req = urllib.request.Request("https://place-api.map.kakao.com/places/panel3/" + pid,
                                 headers={"User-Agent": UA, "Accept": "application/json", "pf": "web",
                                          "Referer": "https://place.map.kakao.com/"})
    with _open(req, timeout=15) as r:
        j = json.loads(r.read().decode("utf-8", "ignore"))
    ms = ((j.get("menu") or {}).get("menus") or {})
    items = []
    for it in ms.get("items") or []:
        nm = (it.get("name") or "").strip()
        p = it.get("price")
        if not nm:
            continue
        try:
            p = int(p) if p not in (None, "") else None
            if p is not None and p <= 0:      # 카카오는 가격 미표기를 -1 로 줌
                p = None
        except (TypeError, ValueError):
            p = None
        items.append({"n": nm[:24], "p": p, "r": bool(it.get("is_recommend"))})
    items.sort(key=lambda x: not x["r"])            # 가게가 '추천' 표시한 메뉴 우선 (그 외는 등록 순서)
    upd = (ms.get("items_updated_at") or "")[:10]
    return items[:10], upd


def main():
    d = store.load(args.data)
    R = d["restaurants"]
    cache = json.load(open("body_cache.json", encoding="utf-8")) if os.path.exists("body_cache.json") else {}
    name_index = set(norm(r["name"]) for r in R if len(norm(r["name"])) >= 4 and not is_generic(split_branch(r["name"])[0]))
    cutoff = (datetime.date.today() - datetime.timedelta(days=args.refresh_days)).isoformat()
    near = lambda r: min((r.get("dists") or {}).values() or [r["dist_m"]])
    todo = [r for r in R if (r.get("kmenu_at") or "") < cutoff]
    todo.sort(key=lambda r: (not r.get("reviews"), near(r)))     # 후기 있는 곳 → 가까운 곳 먼저
    todo = todo[:args.limit]
    print(f"[메뉴] 카카오 메뉴판 대상 {len(todo):,}곳 (미확인 전체 {sum(1 for r in R if not r.get('kmenu_at')):,}곳)", flush=True)
    fails_in_row = 0
    for i, r in enumerate(todo, 1):
        if args.budget_min and time.time() - T0 > args.budget_min * 60:
            print("[메뉴] 시간 예산 도달 → 다음 실행에서 이어서"); break
        try:
            items, upd = kakao_menu(r["id"])
            r["kmenu"] = items; r["kmenu_upd"] = upd or None; r["kmenu_at"] = TODAY
            ST["ok"] += 1; ST["menu" if items else "empty"] += 1; fails_in_row = 0
        except urllib.error.HTTPError as e:
            ST["fail"] += 1; fails_in_row += 1
            if e.code == 404:
                r["kmenu"] = []; r["kmenu_at"] = TODAY; fails_in_row = 0
        except Exception:
            ST["fail"] += 1; fails_in_row += 1
        if fails_in_row >= 15:
            ST["blocked"] = True
            print("[메뉴] 연속 실패 15회 → 카카오 쪽이 막혔거나 주소가 바뀐 것으로 보고 이번 실행 중단(기존 메뉴 유지)")
            break
        if i % 200 == 0:
            print(f"   ...{i:,}곳 · 메뉴 있음 {ST['menu']:,} · 없음 {ST['empty']:,} · 실패 {ST['fail']:,}", flush=True)
        time.sleep(args.sleep + random.random() * 0.3)

    # 블로그 속 가격: 카카오 메뉴판이 없는 곳만, 2개 이상 글에서 언급된 메뉴만
    for r in R:
        if r.get("kmenu") or not r.get("reviews"):
            r.pop("bmenu", None) if r.get("kmenu") else None
            continue
        lists = []
        for v in r["reviews"]:
            c = cache.get(v.get("link") or "") or {}
            maps = c.get("m") or []
            if len(set(norm(m.get("title")) for m in maps)) >= 2:
                continue
            if c.get("t"):
                lists.append(extract_menu_prices(c["t"]))
        mp = [m for m in merge_menu_prices(lists, name_index, split_branch(r["name"])[0]) if m["c"] >= 2]
        if mp:
            r["bmenu"] = mp[:6]; ST["blog"] += 1
        elif cache:
            r.pop("bmenu", None)

    store.save(d, args.data)
    have_k = sum(1 for r in R if r.get("kmenu")); checked = sum(1 for r in R if r.get("kmenu_at"))
    msg = (f"[메뉴] 이번 확인 {ST['ok']:,}곳(메뉴 있음 {ST['menu']:,} · 없음 {ST['empty']:,}) · 실패 {ST['fail']:,}"
           f" | 누적 카카오 메뉴 {have_k:,}곳 / 확인 {checked:,}곳 · 블로그 가격 {sum(1 for r in R if r.get('bmenu')):,}곳")
    print(msg)
    p = os.environ.get("GITHUB_STEP_SUMMARY")
    if p:
        open(p, "a", encoding="utf-8").write(
            "## 메뉴·가격 수집\n\n| 항목 | 값 |\n|---|---|\n"
            f"| 이번에 카카오 메뉴판 확인 | {ST['ok']:,}곳 (메뉴 있음 {ST['menu']:,} · 없음 {ST['empty']:,}) |\n"
            f"| 실패 | {ST['fail']:,} {'⚠️ 연속 실패로 중단 — 카카오 주소 변경/차단 가능성' if ST['blocked'] else ''} |\n"
            f"| 누적 | 카카오 메뉴 {have_k:,}곳 · 확인 완료 {checked:,}/{len(R):,}곳 · 블로그 가격 {sum(1 for r in R if r.get('bmenu')):,}곳 |\n")


if __name__ == "__main__":
    main()
