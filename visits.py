# -*- coding: utf-8 -*-
"""
visits.py — '가본 식당 기록'(GitHub 이슈 양식)을 모아 visits.json 으로 저장

· 제목이 [가봄] 으로 시작하는 이슈를 전부 읽어 매번 visits.json 을 새로 만든다(수정·삭제가 자연스럽게 반영됨)
· 저장소 주인·협업자가 쓴 이슈만 인정 (공개 저장소라 다른 사람이 써도 사이트에 반영되지 않음)
· 빼고 싶으면: 이슈를 '완료 안 함(Close as not planned)'으로 닫거나 '삭제' 라벨을 붙인다
· 이번에 새로 반영한 이슈 번호는 new_issues.txt 에 적는다(워크플로가 댓글 달고 닫음)

사용: GH_TOKEN=... GITHUB_REPOSITORY=owner/repo python visits.py
"""
import os, re, json, datetime, urllib.request

REPO = os.environ.get("GITHUB_REPOSITORY", "yoons0413-hub/yeongtong-matzip")
TOKEN = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN", "")
OK_AUTHORS = {"OWNER", "MEMBER", "COLLABORATOR"}
LABELS = {"식당 ID": "id", "식당 이름": "name", "방문일": "date", "다시 갈래요?": "rating", "콜키지": "corkage",
          "콜키지 요금": "cork_fee", "주차": "parking", "주차 메모": "park_note", "룸": "room", "룸 최대 인원": "room_max",
          "단체": "group", "단체 최대 인원": "group_max", "추천 메뉴·가격": "menu", "메모": "memo"}
MAP = {"rating": {"또 갈래요": "good", "괜찮아요": "ok", "별로예요": "bad"},
       "corkage": {"무료": "free", "유료": "paid", "불가": "no"},
       "parking": {"가능": True, "어려움": False}, "room": {"있음": True, "없음": False},
       "group": {"가능": True, "어려움": False}}


def api(path):
    req = urllib.request.Request("https://api.github.com/repos/" + REPO + path,
                                 headers={"Accept": "application/vnd.github+json", "User-Agent": "matzip-visits",
                                          **({"Authorization": "Bearer " + TOKEN} if TOKEN else {})})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def parse(body):
    out = {}
    for m in re.finditer(r"^###\s*(.+?)\s*\n(.*?)(?=^###\s|\Z)", body or "", re.S | re.M):
        k = LABELS.get(m.group(1).strip())
        v = m.group(2).strip()
        if not k or not v or v in ("_No response_", "선택 안 함", "모름", "None"):
            continue
        if k in MAP:
            if v not in MAP[k]:
                continue
            v = MAP[k][v]
        elif k in ("room_max", "group_max"):
            n = re.search(r"\d{1,3}", v)
            if not n:
                continue
            v = int(n.group())
        elif k == "id":
            n = re.search(r"\d{4,}", v)          # 카카오 장소 번호 (place.map.kakao.com/123 형식도 허용)
            if not n:
                continue
            v = n.group()
        elif k == "date":
            n = re.search(r"(20\d\d)[-./ ]?(\d{1,2})[-./ ]?(\d{1,2})", v)
            if not n:
                continue
            v = f"{n.group(1)}-{int(n.group(2)):02d}-{int(n.group(3)):02d}"
        else:
            v = v[:300 if k == "memo" else 80]
        out[k] = v
    return out


def main():
    issues, page = [], 1
    while True:
        b = api(f"/issues?state=all&per_page=100&page={page}")
        issues += [i for i in b if "pull_request" not in i]
        if len(b) < 100:
            break
        page += 1
    old = json.load(open("visits.json", encoding="utf-8")) if os.path.exists("visits.json") else {}
    old_nos = {v["no"] for vs in old.values() for v in vs}
    V, new, skipped = {}, [], []
    for i in sorted(issues, key=lambda x: x["number"]):
        if not (i.get("title") or "").startswith("[가봄]"):
            continue
        labels = {l["name"] for l in i.get("labels") or []}
        if i.get("author_association") not in OK_AUTHORS:
            skipped.append((i["number"], "작성자 권한 없음")); continue
        if "삭제" in labels or i.get("state_reason") == "not_planned":
            continue
        f = parse(i.get("body"))
        if not f.get("id"):
            skipped.append((i["number"], "식당 ID 없음")); continue
        f.setdefault("date", (i.get("created_at") or "")[:10] or datetime.date.today().isoformat())
        f["no"] = i["number"]; f["by"] = i["user"]["login"]
        V.setdefault(f.pop("id"), []).append(f)
        if i["number"] not in old_nos and i.get("state") == "open":
            new.append(i["number"])
    for vs in V.values():
        vs.sort(key=lambda v: (v["date"], v["no"]))
    if V != old:
        json.dump(V, open("visits.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1, sort_keys=True)
    open("new_issues.txt", "w").write("\n".join(map(str, new)))
    print(f"[가봄] 기록 {sum(len(v) for v in V.values())}건 / 식당 {len(V)}곳 · 새로 반영 {new or '없음'}"
          + (f" · 제외 {skipped}" if skipped else ""))


if __name__ == "__main__":
    main()
