# 백엔드: 레시피 데이터 수집 및 가공 로직 (UI 의존성 없음)
#
# 데이터 소스 우선순위:
#   1) 식품안전나라 조리식품 레시피 DB API (메인, 한국 음식 + 영양정보)
#   2) 만개의레시피 크롤링 (보조)
# 그리고 OpenAI가 위에서 모은 "실제 레시피"를 정리/필터링/추천 (RAG 방식)
#
# 환경 변수:
#   FOODSAFETY_API_KEY : 식품안전나라 (data.go.kr 또는 foodsafetykorea.go.kr) 인증키
#   OPENAI_API_KEY     : OpenAI 키 (없으면 AI 정리 단계를 건너뜀)

import html
import json
import os
import re
from dataclasses import dataclass, field
from typing import List, Optional
from urllib.parse import quote, quote_plus, urljoin
from urllib import request, error

from dotenv import load_dotenv
load_dotenv()


FOODSAFETY_BASE = "http://openapi.foodsafetykorea.go.kr/api"
RECIPE_SITE_URL = "https://www.10000recipe.com"

INGREDIENTS = ["감자", "김치", "달걀", "당근", "두부", "마늘", "밥", "양파", "파", "햄"]
SEASONINGS = ["소금", "설탕", "간장", "고추장", "식용유", "참기름"]


@dataclass
class Recipe:
    """레시피 데이터 모델."""
    name: str = "이름 없는 레시피"
    image_description: str = "따뜻한 집밥 한 접시"
    image_url: str = ""
    ingredients: List[str] = field(default_factory=list)
    steps: List[str] = field(default_factory=lambda: ["재료를 손질한 뒤 알맞게 조리합니다."])
    extra_purchase: bool = False
    missing_ingredients: List[str] = field(default_factory=list)
    source_url: str = ""
    source: str = ""          # 출처 표시: "식품안전나라" / "만개의레시피"
    nutrition: str = ""       # 열량/영양 요약 (있으면)
    category: str = ""        # 요리종류 (밥, 국&찌개 등)

    @classmethod
    def from_dict(cls, data, selected_ingredients=None):
        selected_ingredients = selected_ingredients or []
        return cls(
            name=data.get("name", "이름 없는 레시피"),
            image_description=data.get("image_description", "따뜻한 집밥 한 접시"),
            image_url=data.get("image_url", ""),
            ingredients=data.get("ingredients") or list(selected_ingredients),
            steps=data.get("steps") or ["재료를 손질한 뒤 알맞게 조리합니다."],
            extra_purchase=bool(data.get("extra_purchase", False)),
            missing_ingredients=data.get("missing_ingredients", []),
            source_url=data.get("source_url", ""),
            source=data.get("source", ""),
            nutrition=data.get("nutrition", ""),
            category=data.get("category", ""),
        )


# ===========================================================================
# 공개 진입점: 이 함수 하나만 프론트엔드가 호출하면 된다.
# ===========================================================================

class AIRequestError(Exception):
    """AI 정리 단계 실패 시 발생 (프론트엔드 경고용)."""


def get_recommended_recipes(selected_ingredients):
    """선택 재료로 최종 추천 레시피(최대 5개)를 반환.

    1) 실제 레시피를 여러 소스에서 수집
    2) 재료 조건(보유 재료만 / 1~2개 추가구매)으로 필터링
    3) OpenAI가 있으면 AI에게 정리·재순위·문장 다듬기를 맡김
    AI 실패 시에는 수집한 실제 레시피를 그대로 반환 (정확도 우선).
    """
    candidates = collect_recipes(selected_ingredients)

    if not candidates:
        return _no_result_recipe(selected_ingredients), None

    try:
        refined = refine_with_ai(candidates, selected_ingredients)
        return refined, None
    except AIRequestError as exc:
        # AI 실패해도 실제 레시피는 있으므로 그대로 사용
        return _select_final(candidates), str(exc)


# ===========================================================================
# 1단계: 실제 레시피 수집 (식품안전나라 → 만개의레시피)
# ===========================================================================

def collect_recipes(selected_ingredients):
    """여러 소스에서 레시피를 모아 재료 조건으로 분류해 반환."""
    owned_only, extra_purchase = [], []
    seen_names = set()

    sources = [
        fetch_foodsafety_recipes(selected_ingredients),
        # 식품안전나라에서 충분치 않을 때만 크롤링 (네트워크 절약)
    ]

    # 1차로 식품안전나라 결과를 분류
    for recipe in sources[0]:
        _classify(recipe, selected_ingredients, owned_only, extra_purchase, seen_names)

    # 부족하면 만개의레시피로 보충
    if len(owned_only) < 4 or len(extra_purchase) < 1:
        for recipe in fetch_10000recipe_recipes(selected_ingredients):
            _classify(recipe, selected_ingredients, owned_only, extra_purchase, seen_names)

    return owned_only[:6] + extra_purchase[:2]   # AI가 고를 여유분 포함


def _classify(recipe, selected, owned_only, extra_purchase, seen_names):
    key = normalize_recipe_name(recipe.name)
    if not key or key in seen_names:
        return
    missing = find_missing_ingredients(recipe.ingredients, selected)
    recipe.missing_ingredients = missing
    recipe.extra_purchase = bool(missing)

    if not missing and len(owned_only) < 6:
        seen_names.add(key)
        owned_only.append(recipe)
    elif 1 <= len(missing) <= 2 and len(extra_purchase) < 2:
        seen_names.add(key)
        extra_purchase.append(recipe)


def _select_final(candidates):
    """AI 없이 최종 5개를 고른다 (보유 재료 4 + 추가구매 1)."""
    owned = [r for r in candidates if not r.extra_purchase][:4]
    extra = [r for r in candidates if r.extra_purchase][:1]
    return dedupe_recipes(owned + extra)[:5]


# ---------------------------------------------------------------------------
# 식품안전나라 조리식품 레시피 DB API
# ---------------------------------------------------------------------------

def fetch_foodsafety_recipes(selected_ingredients, max_rows=200):
    """식품안전나라 API에서 레시피를 받아 Recipe 리스트로 변환.

    이 API는 재료 검색 파라미터가 빈약해서, 전체에서 받아온 뒤
    파이썬에서 선택 재료 기준으로 거른다.
    """
    api_key = os.getenv("FOODSAFETY_API_KEY")
    if not api_key:
        return []

    # 형식: /api/{KEY}/COOKRCP01/json/{startIdx}/{endIdx}
    url = f"{FOODSAFETY_BASE}/{quote(api_key)}/COOKRCP01/json/1/{max_rows}"
    try:
        raw = fetch_html(url, timeout=10)
        data = json.loads(raw)
    except (error.URLError, TimeoutError, json.JSONDecodeError):
        return []

    rows = data.get("COOKRCP01", {}).get("row", []) or []
    recipes = [_parse_foodsafety_row(row) for row in rows]
    return [r for r in recipes if r]


def _parse_foodsafety_row(row):
    name = clean_text(row.get("RCP_NM", ""))
    if not name:
        return None

    # 재료: RCP_PARTS_DTLS 한 덩어리 → 쉼표/줄바꿈 기준으로 분해
    parts = clean_text(row.get("RCP_PARTS_DTLS", ""))
    ingredients = _split_ingredient_block(parts)

    # 조리 단계: MANUAL01 ~ MANUAL20
    steps = []
    for i in range(1, 21):
        step = clean_text(row.get(f"MANUAL{i:02d}", ""))
        if step:
            steps.append(re.sub(r"^\d+\.\s*", "", step))

    image_url = row.get("ATT_FILE_NO_MK") or row.get("ATT_FILE_NO_MAIN") or ""

    # 영양 요약
    cal = clean_text(row.get("INFO_ENG", ""))
    nutrition = f"열량 약 {cal}kcal (1인분 기준)" if cal else ""

    return Recipe(
        name=name,
        image_description=name,
        image_url=image_url,
        ingredients=ingredients or ["재료 정보가 제공되지 않았습니다."],
        steps=steps or ["조리 단계가 제공되지 않았습니다."],
        source="식품안전나라",
        source_url="",
        nutrition=nutrition,
        category=clean_text(row.get("RCP_PAT2", "")),
    )


def _split_ingredient_block(parts):
    """'두부 110g, 양파 5g \n 양념: 간장 ...' 형태를 항목 리스트로."""
    if not parts:
        return []
    # 그룹 라벨(예: "양념", "소스")은 콜론 뒤만 남기고, 줄/쉼표로 분해
    text = re.sub(r"[•·\u2022]", " ", parts)
    chunks = re.split(r"[,\n]", text)
    items = []
    for chunk in chunks:
        item = chunk.strip()
        item = re.sub(r"^\S+\s*:\s*", "", item)  # "양념 : " 라벨 제거
        if item and item not in items:
            items.append(item)
    return items


# ---------------------------------------------------------------------------
# 만개의레시피 크롤링 (보조)
# ---------------------------------------------------------------------------

def fetch_10000recipe_recipes(selected_ingredients, limit=6, max_detail_checks=10):
    results = []
    seen_urls, seen_names = set(), set()
    detail_checks = 0

    for query in build_recipe_queries(selected_ingredients):
        if len(results) >= limit or detail_checks >= max_detail_checks:
            break
        search_url = f"{RECIPE_SITE_URL}/recipe/list.html?q={quote_plus(query)}&order=reco"
        try:
            list_html = fetch_html(search_url)
        except (error.URLError, TimeoutError):
            continue

        for item in parse_recipe_search_results(list_html):
            if len(results) >= limit or detail_checks >= max_detail_checks:
                break
            if item.source_url in seen_urls:
                continue
            seen_urls.add(item.source_url)
            if normalize_recipe_name(item.name) in seen_names:
                continue

            detail_checks += 1
            try:
                detail_html = fetch_html(item.source_url)
                recipe = parse_recipe_detail(detail_html, item)
            except (error.URLError, TimeoutError):
                recipe = item

            key = normalize_recipe_name(recipe.name)
            if key in seen_names:
                continue
            seen_names.add(key)
            results.append(recipe)

    return results


def fetch_html(url, timeout=6):
    req = request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) RecipeDemo/1.0",
        "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.8",
    })
    with request.urlopen(req, timeout=timeout) as response:
        charset = response.headers.get_content_charset() or "utf-8"
        return response.read().decode(charset, errors="replace")


def parse_recipe_search_results(page_html):
    results = []
    blocks = re.findall(
        r'<li[^>]+class="[^"]*common_sp_list_li[^"]*"[^>]*>(.*?)</li>',
        page_html, re.DOTALL)
    for body in blocks:
        href_match = (re.search(r'<a[^>]+href="(?P<href>/recipe/\d+)"[^>]*class="[^"]*common_sp_link[^"]*"', body)
                      or re.search(r'<a[^>]+class="[^"]*common_sp_link[^"]*"[^>]+href="(?P<href>/recipe/\d+)"', body))
        if not href_match:
            continue
        name_match = re.search(
            r'<div[^>]+class="[^"]*common_sp_caption_tit[^"]*"[^>]*>(?P<name>.*?)</div>',
            body, re.DOTALL)
        image_match = re.search(r'<img[^>]+src="(?P<src>[^"]+)"', body)
        name = clean_text(name_match.group("name")) if name_match else "만개의레시피 추천"
        results.append(Recipe(
            name=name,
            image_description=name,
            image_url=urljoin(RECIPE_SITE_URL, image_match.group("src")) if image_match else "",
            ingredients=["상세 페이지에서 재료를 확인해주세요."],
            steps=["상세 페이지에서 조리법을 확인해주세요."],
            source="만개의레시피",
            source_url=urljoin(RECIPE_SITE_URL, href_match.group("href")),
        ))
    return results


def parse_recipe_detail(page_html, base_recipe):
    title = find_meta_content(page_html, "og:title")
    image_url = find_meta_content(page_html, "og:image")
    if title:
        base_recipe.name = title
        base_recipe.image_description = title
    if image_url:
        base_recipe.image_url = image_url
    ingredients = parse_ingredients(page_html)
    steps = parse_steps(page_html)
    if ingredients:
        base_recipe.ingredients = ingredients
    if steps:
        base_recipe.steps = steps
    return base_recipe


def find_meta_content(page_html, property_name):
    pattern = re.compile(
        rf'<meta[^>]+property="{re.escape(property_name)}"[^>]+content="(?P<content>[^"]*)"',
        re.DOTALL)
    match = pattern.search(page_html)
    return clean_text(match.group("content")) if match else ""


def parse_ingredients(page_html):
    ingredients = []
    area = re.search(
        r'<div[^>]+class="[^"]*ready_ingre3[^"]*"[^>]*>(?P<body>.*?)</div>\s*</div>',
        page_html, re.DOTALL)
    if not area:
        return ingredients
    for item_html in re.findall(r"<li[^>]*>(.*?)</li>", area.group("body"), re.DOTALL):
        text = re.sub(r"\s*구매\s*", " ", clean_text(item_html)).strip()
        if text and text not in ingredients:
            ingredients.append(text)
    return ingredients


def parse_steps(page_html):
    steps = []
    for step_html in re.findall(
        r'<div[^>]+class="[^"]*view_step_cont[^"]*"[^>]*>(.*?)</div>',
        page_html, re.DOTALL):
        text = clean_text(step_html)
        if text and text not in steps:
            steps.append(text)
    return steps


# ===========================================================================
# 2단계: OpenAI로 정리·재순위 (RAG — 수집한 실제 레시피를 근거로 사용)
# ===========================================================================

def refine_with_ai(candidates, selected_ingredients):
    """수집한 실제 레시피를 AI에게 넘겨 정리·재순위시킨다.

    AI는 새 레시피를 '창작'하지 않고, 주어진 후보 중에서 고르고
    조리법 문장을 자취생 눈높이로 다듬기만 한다. (환각 최소화)
    """
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return _select_final(candidates)

    catalog = [
        {
            "id": i,
            "name": r.name,
            "ingredients": r.ingredients,
            "category": r.category,
            "source": r.source,
        }
        for i, r in enumerate(candidates)
    ]

    prompt = f"""아래는 외부 레시피 DB에서 가져온 '실제 레시피 후보' 목록이야.
사용자가 가진 재료: {", ".join(selected_ingredients)}

후보(JSON): {json.dumps(catalog, ensure_ascii=False)}

규칙:
1. 반드시 위 후보 중에서만 고를 것. 목록에 없는 레시피를 새로 만들지 마라.
2. 앞 4개는 사용자가 가진 재료(+물)만으로 만들 수 있는 것을 우선 추천.
3. 5번째 1개는 1~2가지만 더 사면 만들 수 있는 것으로 추천.
4. 자취생에게 적합한 순서로 재정렬하고, intro(한 줄 소개)를 한국어로 붙여라.
5. 반드시 아래 JSON만 반환. id는 후보의 id를 그대로 사용.

형식:
{{"recipes": [{{"id": 0, "intro": "한 줄 소개", "extra_purchase": false, "missing_ingredients": []}}]}}"""

    body = {
        "model": "gpt-4o-mini",
        "input": [
            {"role": "system",
             "content": "너는 주어진 실제 레시피 목록에서 적합한 것을 고르고 정리하는 도우미야. 절대 목록에 없는 레시피를 지어내지 않아."},
            {"role": "user", "content": prompt},
        ],
        "text": {"format": {"type": "json_object"}},
    }
    req = request.Request(
        "https://api.openai.com/v1/responses",
        data=json.dumps(body).encode("utf-8"),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST")

    try:
        with request.urlopen(req, timeout=45) as response:
            data = json.loads(response.read().decode("utf-8"))
            content = extract_response_text(data)
            picks = json.loads(content).get("recipes", [])
    except (error.URLError, error.HTTPError, TimeoutError,
            json.JSONDecodeError, KeyError) as exc:
        raise AIRequestError(str(exc)) from exc

    # AI가 고른 id로 실제 Recipe 객체를 복원 (데이터는 실제 DB 것 사용)
    final = []
    used = set()
    for pick in picks:
        idx = pick.get("id")
        if not isinstance(idx, int) or idx < 0 or idx >= len(candidates) or idx in used:
            continue
        used.add(idx)
        recipe = candidates[idx]
        intro = clean_text(pick.get("intro", ""))
        if intro:
            recipe.image_description = intro
        # 재료 조건은 우리 로직 결과를 신뢰 (AI 값으로 덮어쓰지 않음)
        final.append(recipe)

    return dedupe_recipes(final)[:5] if final else _select_final(candidates)


def extract_response_text(data):
    if "output_text" in data:
        return data["output_text"]
    for item in data.get("output", []):
        for content in item.get("content", []):
            if content.get("type") == "output_text":
                return content.get("text", "")
    raise KeyError("AI 응답에서 텍스트를 찾을 수 없습니다.")


# ===========================================================================
# 공통 유틸 (재료/이름 정규화)
# ===========================================================================

def _no_result_recipe(selected_ingredients):
    picked = selected_ingredients or ["달걀", "밥", "파"]
    return [Recipe(
        name="조건에 맞는 레시피를 찾지 못했습니다",
        image_description="선택한 재료만 쓰는 레시피 없음",
        ingredients=[f"{item} 보유" for item in picked],
        steps=[
            "선택한 재료만 사용하는 레시피를 찾지 못했습니다.",
            f"검색 기준: {', '.join(picked)}",
            "FOODSAFETY_API_KEY 환경 변수가 설정되어 있는지, 인터넷 연결이 되는지 확인해주세요.",
        ],
        source="안내",
    )]


def dedupe_recipes(recipes):
    deduped, seen = [], set()
    for recipe in recipes:
        key = normalize_recipe_name(recipe.name)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(recipe)
    return deduped


def build_recipe_queries(selected_ingredients):
    cleaned = [item.strip() for item in selected_ingredients if item.strip()]
    queries = []
    if cleaned:
        queries.append(" ".join(cleaned[:3]))
    queries.extend(cleaned)
    return list(dict.fromkeys(queries))


def find_missing_ingredients(recipe_ingredients, selected_ingredients):
    owned = [normalize_ingredient_name(item) for item in selected_ingredients]
    missing = []
    for ingredient in recipe_ingredients:
        ingredient_text = normalize_ingredient_text(ingredient)
        name = extract_main_ingredient_name(ingredient_text)
        if not ingredient_text or ingredient_text == "물":
            continue
        if is_owned_ingredient(ingredient_text, owned):
            continue
        if name and name not in missing:
            missing.append(name)
    return missing


def normalize_recipe_name(name):
    text = clean_text(str(name)).lower()
    text = re.sub(r"[\[\(].*?[\]\)]", " ", text)
    text = re.sub(r"(황금레시피|레시피|만드는법|만들기|초간단|간단|백종원|쉬운|맛있는|끓이기|찌기|굽기|볶기)", " ", text)
    text = re.sub(r"[^0-9a-z가-힣]+", " ", text)
    text = normalize_recipe_aliases(text)
    return re.sub(r"\s+", " ", text).strip()


def normalize_recipe_aliases(text):
    replacements = {"달걀": "계란", "대파": "파", "쪽파": "파",
                    "통조림햄": "햄", "스팸": "햄", "배추김치": "김치", "익은김치": "김치"}
    for old, new in replacements.items():
        text = text.replace(old, new)
    return text


def is_owned_ingredient(name, owned_ingredients):
    aliases = {
        "달걀": ["계란", "달걀"], "계란": ["계란", "달걀"],
        "파": ["파", "대파", "쪽파"], "햄": ["햄", "스팸", "통조림햄"],
        "김치": ["김치", "배추김치", "익은김치"],
    }
    owned_names = set(owned_ingredients)
    for owned in owned_ingredients:
        owned_names.update(aliases.get(owned, []))
    for owned in owned_names:
        if owned and (name == owned or name in owned or owned in name):
            return True
    return False


def normalize_ingredient_name(ingredient):
    return extract_main_ingredient_name(normalize_ingredient_text(ingredient))


def normalize_ingredient_text(ingredient):
    text = clean_text(str(ingredient))
    text = re.sub(r"\[[^\]]+\]", " ", text)
    text = re.sub(r"\([^)]*\)", " ", text)
    text = re.sub(r"\b\d+(/\d+)?\b", " ", text)
    text = re.sub(r"\d+(\.\d+)?", " ", text)
    text = re.sub(
        r"(큰술|작은술|숟가락|스푼|컵|공기|개|모|대|쪽|알|줌|캔|봉|팩|장|g|kg|ml|l|L|T|t|분량|적당량|약간|조금|넉넉히|구매)",
        " ", text)
    text = re.sub(r"[^0-9A-Za-z가-힣]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def extract_main_ingredient_name(ingredient_text):
    ignored = {"익은", "다진", "간", "송송", "썬", "자른", "삶은", "데친", "냉동",
               "통조림", "작은", "큰", "중간", "필수재료", "양념재료", "재료", "준비"}
    words = [w for w in ingredient_text.split() if w and w not in ignored]
    return words[0].strip() if words else ""


def clean_text(raw_html):
    text = re.sub(r"<br\s*/?>", "\n", str(raw_html), flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()
