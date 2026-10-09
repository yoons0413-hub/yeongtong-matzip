# 먹을 지도 (영통·광교 / 서울 강남)

영통구청 반경 10km 음식점 8,897곳을 카카오 로컬로 모으고, 네이버 블로그 **원문**에서 콜키지·주차·룸·메뉴 근거를 찾아 보여주는 정적 지도 웹앱입니다.
**무과금 전제**: 네이버 API HUB 무료 한도(월 775,000건), 카카오 첫 번째 앱 무료 쿼터, (선택) Gemini 무료 티어만 사용합니다.

## 파일 구성

| 파일 | 역할 |
|---|---|
| `site_template.html` | 화면(HTML·CSS·JS 한 파일). 데이터와 지도 키가 빌드 때 주입됨 |
| `build_site.py` | `data/` → `index.html`·`gangnam.html` 빌드 |
| `data/` | 원본 데이터 (장소 + 검증된 후기 + 근거). 지역별·60MB 조각으로 나눠 저장 (GitHub 파일당 100MB 제한) |
| `store.py` | 데이터 읽기/쓰기 — 모든 스크립트가 이걸 통해 `data/` 를 다룸 |
| `enrich_v5.py` | **후기 수집기** — 식당별 검색 → 블로그 원문 읽기 → 이 식당 글인지 교차검증 → 근거 추출 |
| `review_match.py` | 매칭·원문 파싱·근거 추출 규칙 (수집기/정리기 공용) |
| `search_terms.py` | 검색 동의어·업종 사전 (예: 초밥 → 스시·오마카세·초밥,롤) — 화면 검색도 이 사전을 사용 |
| `reextract.py` | 저장된 블로그 원문으로 조건(룸·단체 등)만 재분류 — 네이버 호출 0 |
| `clean_reviews.py` | 기존 데이터의 잘못 붙은 후기 재판정 (API 호출 없음) |
| `collect_places.py` | **장소 목록 수집** — 카카오 로컬 적응형 4분할 스윕(45곳 제한 우회, 누락 없음). 기존 후기 보존 |
| `rebuild_final2.py` | (구버전) 900m 원 스윕 — 밀집 지역에서 식당이 누락되므로 사용 금지 |
| `netfix.py`, `diag.py`, `check.py`, `proxycheck.py` | 사내망 SSL/프록시 보정·진단 |
| `legacy/` | 이전 버전 수집기 (참고용, 실행하지 않음) |

## 내 PC에서 실행

```bash
copy keys.env.example keys.env      # (맥/리눅스: cp) 후 키 입력
python enrich_v5.py --limit 100     # 가까운 100곳 후기 수집 (원문 읽기 포함)
python enrich_v5.py --query 초밥     # 초밥 계열 식당만 집중 수집
python build_site.py                # index.html 생성
python -m http.server 8000          # 브라우저에서 http://localhost:8000
```

수집기 옵션: `--limit` 처리 수 · `--radius` km · `--query` 업종 · `--fetch-per` 식당당 원문 수(기본 5) · `--workers` 동시 처리(기본 2) · `--max-naver` 하루 검색 상한(기본 20,000) · `--gemini N` Gemini 보조 판정 하루 N콜(기본 0=끔) · `--id` 한 곳 디버그(판정 이유 출력)

## 정확도를 지키는 규칙

1. 블로그 글 1건은 **그 글의 주인공 식당 1곳**에만 붙입니다. 지도카드 상호·주소, 본문 전화번호·도로명주소가 맞으면 `strong`, 제목에 정확한 상호와 지역이 있으면 `name`. 그 외에는 버립니다.
2. `TOP10`·`가맹점 모아보기` 같은 목록 글, 다른 식당이 여럿 등장하는 글은 근거에서 뺍니다.
3. `영통맛집`처럼 이름이 일반명사인 식당은 주소나 전화가 일치할 때만 인정합니다.
4. 값은 원문 문장에서만 가져오고 인용문과 출처를 함께 저장합니다. 여러 글에서 같은 값이 나오면 신뢰도 `확실`, 글마다 다르면 `후기마다 다름`으로 표시합니다.
5. Gemini를 켜도 모델이 준 인용문이 원문에 실제로 없으면 버립니다.

## GitHub 자동 배포 (한 번만 설정)

1. 이 폴더를 **공개(Public) 저장소**로 올립니다. (비공개 저장소의 GitHub Pages는 유료 플랜 필요) `keys.env`는 `.gitignore`로 제외됩니다.
2. 저장소 **Settings → Secrets and variables → Actions → New repository secret**에 등록:
   `NAVER_HUB_ID`, `NAVER_HUB_SECRET`, `KAKAO_JS_KEY`, `KAKAO_REST_KEY`(장소 목록 갱신용), (선택) `GEMINI_API_KEY`
3. **Settings → Pages → Build and deployment → Source: GitHub Actions** 선택
4. 카카오 개발자 콘솔 → 내 앱 → 플랫폼 → Web → 사이트 도메인에 `https://<아이디>.github.io` 추가
5. 이후 main에 push하면 `사이트 배포`가, 매일 새벽 4시 17분에는 `후기 수집` → `사이트 배포`가 자동으로 실행됩니다.

## 무과금 안전장치

- 네이버 HUB: 한도 초과 시 HTTP 429로 막힐 뿐 과금되지 않습니다(유료 플랜 예고 → 공지 확인 권장). 수집기는 하루 20,000콜에서 스스로 멈춥니다.
- 카카오: **비즈월렛 연결·유료 설정을 하지 마세요.** 무료 쿼터는 계정의 첫 번째 앱에만 적용됩니다.
- 블로그 원문 열람은 일반 웹페이지 열람이라 요금이 없습니다. 요청 사이에 간격을 두어 부하를 줄입니다.


## 지역 (2026-10 추가)
- 수원 영통·광교: 영통구청·광교중앙역 반경 10km → `index.html`
- 서울 강남: 강남역 반경 5km → `gangnam.html`
- 기준점 추가는 `collect_places.py` 의 `CENTERS` 에 한 줄(key·이름·반경·region) 추가 후 `장소 목록 갱신`을 `centers` 입력으로 실행
- 페이지 용량을 줄이려고 후기 목록·근거 문장은 `*_rv.json` 으로 분리해, 식당을 처음 열 때 한 번만 불러옴
