# -*- coding: utf-8 -*-
"""
store.py — 식당 데이터 저장소 (GitHub 파일 100MB 제한 대응)

예전: restaurants_all.json 한 파일(들여쓰기 포함) → 2026-10-08 에 100MB를 넘어 GitHub 가 push 를 거부함
지금: data/ 폴더에 지역별·조각별로 나눠 저장
  data/meta.json                         메타 정보
  data/restaurants_<지역>_<번호>.json     한 줄에 식당 1곳(압축 JSON). 조각 하나 최대 약 60MB → 자동 분할

모든 스크립트는 이전과 똑같이 load("restaurants_all.json") / save(d, "restaurants_all.json") 를 쓰면 된다.
(경로 이름이 restaurants_all.json 이면 data/ 폴더를 읽고 쓴다. 옛 단일 파일이 있으면 처음 한 번 읽어 옮긴다)

저장할 때 빼는 값(언제든 다시 만들 수 있어 중복):
  sources(후기 링크 모음) · ev(근거 문장 요약) · place_url(id 로 생성) · reviews[].why(판정 이유 — collect_log.json 에 기록)
"""
import os, json, glob

LEGACY = "restaurants_all.json"
CHUNK_BYTES = 60_000_000          # 조각 하나의 최대 크기
WARN_BYTES = 90_000_000           # GitHub 한도(100MiB) 전에 경고
DROP_KEYS = ("sources", "ev", "place_url")


def _dir(path):
    return os.path.join(os.path.dirname(os.path.abspath(path)), "data")


def _sharded(path):
    return os.path.basename(path) == LEGACY


def load(path=LEGACY):
    if _sharded(path):
        dd = _dir(path)
        if os.path.exists(os.path.join(dd, "meta.json")):
            meta = json.load(open(os.path.join(dd, "meta.json"), encoding="utf-8"))
            R = []
            for f in sorted(glob.glob(os.path.join(dd, "restaurants_*.json"))):
                R.extend(json.load(open(f, encoding="utf-8")))
            for r in R:
                r.setdefault("place_url", "http://place.map.kakao.com/" + str(r["id"]))
            return {"meta": meta, "restaurants": R}
    if os.path.exists(path):
        return json.load(open(path, encoding="utf-8"))
    return {"meta": {}, "restaurants": []}


def _slim(r):
    o = {k: v for k, v in r.items() if k not in DROP_KEYS}
    if o.get("reviews"):
        o["reviews"] = [{k: v for k, v in x.items() if k != "why"} for x in o["reviews"]]
    return o


def save(d, path=LEGACY):
    """반환: [(파일, 바이트)]. 지역별·조각별로 저장하고 옛 단일 파일은 지운다."""
    if not _sharded(path):
        json.dump(d, open(path, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
        return [(path, os.path.getsize(path))]
    dd = _dir(path)
    os.makedirs(dd, exist_ok=True)
    json.dump(d.get("meta", {}), open(os.path.join(dd, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    by_region = {}
    for r in d.get("restaurants", []):
        by_region.setdefault(r.get("region") or "suwon", []).append(r)
    written = set(); out = []
    for reg, rs in sorted(by_region.items()):
        rs.sort(key=lambda r: str(r["id"]))        # 순서를 고정해 git 변경 이력을 작게
        lines = [json.dumps(_slim(r), ensure_ascii=False, separators=(",", ":")) for r in rs]
        part, buf, size = 1, [], 0
        def flush(part, buf):
            fn = os.path.join(dd, f"restaurants_{reg}_{part}.json")
            with open(fn, "w", encoding="utf-8") as f:
                f.write("[\n" + ",\n".join(buf) + "\n]\n")
            written.add(os.path.abspath(fn)); out.append((fn, os.path.getsize(fn)))
        for ln in lines:
            b = len(ln.encode("utf-8")) + 2
            if buf and size + b > CHUNK_BYTES:
                flush(part, buf); part += 1; buf, size = [], 0
            buf.append(ln); size += b
        flush(part, buf)
    for f in glob.glob(os.path.join(dd, "restaurants_*.json")):     # 줄어든 조각 정리
        if os.path.abspath(f) not in written:
            os.remove(f)
    legacy = os.path.join(os.path.dirname(os.path.abspath(path)), LEGACY)
    if os.path.exists(legacy):
        os.remove(legacy)
    big = [(f, s) for f, s in out if s > WARN_BYTES]
    if big:
        msg = "⚠️ 데이터 조각이 90MB를 넘었습니다: " + ", ".join(f"{os.path.basename(f)} {s/1e6:.0f}MB" for f, s in big)
        print(msg)
        p = os.environ.get("GITHUB_STEP_SUMMARY")
        if p:
            open(p, "a", encoding="utf-8").write("\n> " + msg + "\n")
    return out
