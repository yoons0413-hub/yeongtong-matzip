# 인수인계 — "영통 맛집 지도" 정적 웹앱 (v5, 2026-09-27)

> 다른 AI에게 이 문서를 그대로 전달하세요. 함수·필드·DOM id는 실제 코드 기준입니다.

## 0. 요약
카카오 로컬로 모은 **영통구청 반경 10km 음식점 8,897곳**을 네이버 블로그 **원문**으로 검증·보강(콜키지·주차·룸·메뉴)해 **단일 HTML**로 배포하는 지도 웹앱. `build_site.py`가 데이터를 경량화해 `site_template.html`에 주입한다. GitHub Actions로 수집과 Pages 배포를 자동화한다.

## 1. 반드시 지킬 제약
- **무과금**: 네이버 API HUB 무료 한도(월 775,000, 초과 시 429), 카카오 첫 앱 무료 쿼터(비즈월렛·유료 설정 금지), Gemini는 선택·무료 티어·하루 상한.
- 프런트: 바닐라 JS 단일 파일, ES5 스타일(`var`/`function`, IIFE). 외부 로드는 카카오 SDK와 Pretendard 폰트(jsdelivr)뿐.
- 지도: 카카오맵 SDK v2 동적 로드 → 타일 실패 시 Canvas 좌표 지도 폴백. OSM·Leaflet·base64 이미지 금지(빌드가 검사).
- 데이터 무결성: 속성 값은 반드시 **원문 인용(q) + 출처(src)** 동반. 추정 금지. `출처 없는 값 = 0` 유지.
- 비밀키는 `keys.env`(gitignore) 또는 GitHub Secrets. 저장소에 커밋 금지.

## 2. 파이프라인
1. `rebuild_final2.py` — 카카오 로컬 원형 격자 스윕으로 장소 목록 갱신(기존 후기·근거 보존).
2. `enrich_v5.py` — 식당별: 네이버 블로그 검색(`상호 + 구`, 부족하면 `"핵심상호" 도로명 맛집`) → `review_match.match_text`로 1차 판정 → 상위 N건 원문(`m.blog.naver.com/PostView.naver`, 티스토리) 파싱 → `match_body`로 재판정(지도카드 상호/주소, 전화, 도로명주소) → `extract_facts`로 근거 추출 → `aggregate`로 다건 투표·신뢰도 → 저장. 캐시 `body_cache.json`, 상태 `collect_state.json`(하루 호출 수).
3. `clean_reviews.py` — API 없이 기존 후기 재판정(목록 글·일반명 상호·지역 불일치 제거). 수동 확인 사실은 `MANUAL` 딕셔너리.
4. `build_site.py` — 경량화 + `search_terms.to_js()` 사전 주입 → `index.html`.

## 3. 매칭 규칙 (`review_match.py`)
- 수준: `strong`(전화/도로명주소/지도카드 일치) · `name`(제목에 정확 상호 + 지역/지점 일치, 또는 본문에 상호 2회 이상) · `weak`(본문 확인 전까지 미사용) · `None`.
- 제목이 `LIST_PAT`(TOP n, n곳, 모아보기, 가맹점, 총정리 …)에 걸리면 무조건 제외. 다른 데이터셋 상호가 3개 이상 등장하면 나열형으로 간주.
- `is_generic()` — 상호가 지역어+일반명사뿐이면(예: 영통맛집) 주소/전화 일치 없이는 불인정. 2글자 이하 상호도 동일.
- `good_summary()` — 해시태그·주소·전화·영업시간·협찬 문장은 '후기 한 줄'에서 제외.

## 4. 데이터 모델
`restaurants_all.json` = `{meta, restaurants[]}`. 레코드 주요 필드:
`id, name, category("음식점 > 일식 > 초밥,롤"), phone, addr, lat, lng, dist_m, reviews[], facts{}, menu[], summary, sources[], verified, collected(YYYY-MM-DD)`
- `reviews[]`: `{title, link, blogger, date, excerpt, lv(strong|name), why[], body(원문 확인 여부)}`
- `facts.corkage`: `{v: free|paid|no, fee, q(인용), src, n(동의 글 수), conflict, conf(high|medium|low), srcs[]}` / `facts.parking`: `{v: bool, note, …}` / `facts.room`: `{v: bool, max, …}`
- 하위 호환 평면 필드(`corkage_free, corkage_fee, parking, parking_note, room, room_max, ev`)는 `apply_flat()`이 facts에서 파생.

빌드 경량 스키마(키 축약): `{id, n, c, p, a, la, lo, d, f:{c|p|r:[v, fee/note/max, q, src, conf, n, conflict]}, m[], s, rv:[{t,l,b,d,x,lv,o}]}` + `terms:{groups, attrs}`.

## 5. 화면 (`site_template.html`)
- DOM: `#sidebar`(`#f-q` 검색, `#q-clear`, `#q-hint` 검색 해석, `#cats` 업종 칩, `#conds` 조건 칩 `#f-free/#f-fee/#f-park/#f-room/#f-rev`, `#f-rad`, `#f-sort`, `#list`), `#mapwrap`(`#map`, `#cv`, `#mapbar`, `#mapbtns`, `#detail` 상세 패널, `#tray`), `#cmp` 비교 모달.
- 검색: `parseQuery()` → 토큰별 `expand()`(사전 확장) → `scoreTerm()` 점수(상호 100 · 업종 85 · 사전 상호어 80 · 후기 메뉴 60 · 주소 45 · 검증된 후기 제목 30). **모든 토큰이 무엇이든 하나는 맞아야(AND)** 통과. 블로그 발췌문 전문 검색은 하지 않는다(오탐 원인). `콜키지/주차/룸` 같은 단어는 조건 필터로 해석.
- 목록은 40개씩 점진 렌더(`more()`), 카드 클릭 → `openDetail()`.
- 다크 모드: CSS 토큰 + `data-theme`.

## 6. 회귀 금지 (이미 고친 버그)
1. `#map`을 `display:none`으로 만들지 말 것(마커 미표시). 전환은 `visibility`.
2. 비교 체크박스 `.pick`은 `.c-top` 플렉스 슬롯 안에 둔다(절대배치 금지).
3. `href=""` 금지 — 링크는 `safeUrl()`로 http(s)만 허용, 없으면 텍스트.
4. 블로그 글 1건을 여러 식당에 붙이지 말 것(v3/v4의 오매칭 원인).

## 7. 남은 과제
- 전 식당 원문 수집 순환(하루 300~1,000곳 × 약 1~2콜 → 무료 한도 내 약 2~4주).
- 네이버가 데이터센터 IP의 원문 열람을 막으면 GitHub Actions에서는 발췌 기준으로만 수집됨 → 그 경우 PC에서 실행.
- 메뉴 추출 정확도(가격 패턴 기반) 개선, 영업시간·가격대 필드 추가 검토.
