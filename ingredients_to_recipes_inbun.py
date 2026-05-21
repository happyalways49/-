# powershell에서 pip install customtkinter pillow 입력하여 설치한 후 실행하세요.
# OpenAI API를 사용하려면 실행 전 환경 변수 OPENAI_API_KEY를 설정하세요.

import html
import json
import os
import re
import textwrap
from io import BytesIO
from tkinter import messagebox
from urllib.parse import quote_plus, urljoin
from urllib import request, error

import customtkinter as ctk

try:
    from PIL import Image
except ImportError:
    Image = None


ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")


APP_WIDTH = 520
APP_HEIGHT = 820
RECIPE_SITE_URL = "https://www.10000recipe.com"
image_cache = []

ingredients = [
    "감자", "김치", "달걀", "당근", "두부",
    "마늘", "밥", "양파", "파", "햄",
]

seasonings = [
    "소금", "설탕", "간장", "고추장", "식용유", "참기름"
]

SERVINGS_OPTIONS = ["1인분", "2인분", "3인분", "4인분", "5인분"]


def request_ai_recipes(selected_ingredients, servings):
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return make_fallback_recipes(selected_ingredients, servings)

    prompt = f"""
다음 식재료만 기준으로 자취생이 만들 수 있는 레시피를 추천해줘.
사용자가 가진 식재료: {", ".join(selected_ingredients)}
조리할 인분 수: {servings}인분

조건:
1. 첫 4가지는 사용자가 가진 재료만 사용해야 함
2. 첫 4가지에는 사용자가 가진 재료 목록에 없는 식재료, 양념, 소스, 기름을 절대 넣지 말 것
3. 물은 예외로 사용 가능
4. 다섯 번째 레시피만 추가 재료 1~2가지를 구매하면 만들 수 있는 레시피로 추천
5. 다섯 번째 레시피에는 missing_ingredients에 추가 구매할 재료만 적을 것
6. 모든 답변은 한국어
7. 반드시 JSON만 반환
8. image_description은 실제 이미지 대신 앱에서 이미지 영역에 표시할 짧은 음식 묘사
9. 조건을 만족하는 레시피가 부족하면 억지로 만들지 말고 가능한 만큼만 반환
10. **재료의 분량은 반드시 {servings}인분 기준으로 계산해서 작성할 것**
    (예: 1인분이 달걀 2개라면 {servings}인분은 달걀 {2*servings}개)
11. 조리법(steps)도 {servings}인분 기준으로 시간, 양 등을 적절히 조절할 것

JSON 형식:
{{
  "recipes": [
    {{
      "name": "음식 이름",
      "image_description": "음식 이미지 묘사",
      "ingredients": ["재료명 분량", "재료명 분량"],
      "steps": ["상세 조리법 1", "상세 조리법 2"],
      "servings": {servings},
      "extra_purchase": false,
      "missing_ingredients": []
    }}
  ]
}}
"""

    body = {
        "model": "gpt-4o-mini",
        "input": [
            {
                "role": "system",
                "content": "너는 냉장고 속 재료로 현실적인 집밥 레시피를 추천하는 요리 도우미야. 인분 수에 맞게 재료 분량을 정확하게 계산해야 해.",
            },
            {"role": "user", "content": prompt},
        ],
        "text": {"format": {"type": "json_object"}},
    }

    req = request.Request(
        "https://api.openai.com/v1/responses",
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )

    try:
        with request.urlopen(req, timeout=45) as response:
            data = json.loads(response.read().decode("utf-8"))
            content = extract_response_text(data)
            recipes = json.loads(content).get("recipes", [])
            return normalize_recipes(recipes, selected_ingredients, servings)
    except (error.URLError, error.HTTPError, TimeoutError, json.JSONDecodeError, KeyError) as exc:
        messagebox.showwarning(
            "AI 연결 실패",
            f"AI 추천을 불러오지 못해 만개의레시피에서 조건에 맞는 레시피를 찾습니다.\n\n{exc}",
        )
        return make_fallback_recipes(selected_ingredients, servings)


def extract_response_text(data):
    if "output_text" in data:
        return data["output_text"]

    for item in data.get("output", []):
        for content in item.get("content", []):
            if content.get("type") == "output_text":
                return content.get("text", "")

    raise KeyError("AI 응답에서 텍스트를 찾을 수 없습니다.")


def normalize_recipes(recipes, selected_ingredients, servings):
    owned_only = []
    extra_purchase = []
    seen_recipe_names = set()

    for recipe in recipes:
        recipe_key = normalize_recipe_name(recipe.get("name", ""))
        if recipe_key in seen_recipe_names:
            continue
        seen_recipe_names.add(recipe_key)

        normalized = {
            "name": recipe.get("name", "이름 없는 레시피"),
            "image_description": recipe.get("image_description", "따뜻한 집밥 한 접시"),
            "image_url": recipe.get("image_url", ""),
            "ingredients": recipe.get("ingredients", selected_ingredients),
            "steps": recipe.get("steps", ["재료를 손질한 뒤 알맞게 조리합니다."]),
            "extra_purchase": bool(recipe.get("extra_purchase", False)),
            "missing_ingredients": recipe.get("missing_ingredients", []),
            "source_url": recipe.get("source_url", ""),
            "servings": recipe.get("servings", servings),
        }
        missing = find_missing_ingredients(normalized["ingredients"], selected_ingredients)
        if normalized["extra_purchase"]:
            missing = normalize_missing_ingredients(normalized["missing_ingredients"]) or missing

        normalized["missing_ingredients"] = missing
        normalized["extra_purchase"] = bool(missing)

        if not missing and len(owned_only) < 4:
            owned_only.append(normalized)
        elif 1 <= len(missing) <= 2 and len(extra_purchase) < 1:
            extra_purchase.append(normalized)

    if len(owned_only) < 4 or len(extra_purchase) < 1:
        fallback = make_fallback_recipes(selected_ingredients, servings)
        for recipe in fallback:
            recipe_key = normalize_recipe_name(recipe.get("name", ""))
            if recipe_key in seen_recipe_names:
                continue
            seen_recipe_names.add(recipe_key)

            if recipe.get("extra_purchase"):
                if len(extra_purchase) < 1:
                    extra_purchase.append(recipe)
            elif len(owned_only) < 4:
                owned_only.append(recipe)

    return dedupe_recipes(owned_only[:4] + extra_purchase[:1])[:5]


def make_fallback_recipes(selected_ingredients, servings):
    recipes = fetch_10000recipe_recipes(selected_ingredients, servings)
    if recipes:
        return recipes

    picked = selected_ingredients or ["달걀", "밥", "파"]
    keyword = ", ".join(picked)
    return [
        {
            "name": "조건에 맞는 레시피를 찾지 못했습니다",
            "image_description": "선택한 재료만 쓰는 레시피 없음",
            "image_url": "",
            "ingredients": [f"{item} 보유" for item in picked],
            "steps": [
                "선택한 재료만 사용하는 만개의레시피 결과를 찾지 못했습니다.",
                f"검색 기준: {keyword}",
                "양념이나 기름도 재료로 제한되므로, 필요하다면 직접 입력 칸에 보유한 양념을 함께 입력해주세요.",
            ],
            "extra_purchase": False,
            "missing_ingredients": [],
            "source_url": "",
            "servings": servings,
        }
    ]


def fetch_10000recipe_recipes(selected_ingredients, servings, limit=5, max_detail_checks=12):
    owned_only = []
    extra_purchase = []
    seen_urls = set()
    seen_recipe_names = set()
    detail_checks = 0

    for query in build_recipe_queries(selected_ingredients):
        if len(owned_only) >= 4 and len(extra_purchase) >= 1:
            break
        if detail_checks >= max_detail_checks:
            break

        search_url = f"{RECIPE_SITE_URL}/recipe/list.html?q={quote_plus(query)}&order=reco"
        try:
            list_html = fetch_html(search_url)
        except (error.URLError, TimeoutError):
            continue

        for item in parse_recipe_search_results(list_html):
            if len(owned_only) >= 4 and len(extra_purchase) >= 1:
                break
            if detail_checks >= max_detail_checks:
                break
            if item["source_url"] in seen_urls:
                continue

            seen_urls.add(item["source_url"])
            item_key = normalize_recipe_name(item["name"])
            if item_key in seen_recipe_names:
                continue

            detail_checks += 1
            try:
                detail_html = fetch_html(item["source_url"])
                recipe = parse_recipe_detail(detail_html, item)
            except (error.URLError, TimeoutError):
                recipe = item

            recipe_key = normalize_recipe_name(recipe["name"])
            if recipe_key in seen_recipe_names:
                continue
            seen_recipe_names.add(recipe_key)

            # 인분 수에 맞게 재료 분량 스케일링 (만개의레시피는 보통 1~2인분 기준)
            base_servings = recipe.get("base_servings", 1)
            recipe["ingredients"] = scale_ingredients(recipe["ingredients"], base_servings, servings)
            recipe["servings"] = servings

            missing = find_missing_ingredients(recipe["ingredients"], selected_ingredients)
            recipe["missing_ingredients"] = missing
            recipe["extra_purchase"] = bool(missing)

            if not missing and len(owned_only) < 4:
                owned_only.append(recipe)
            elif 1 <= len(missing) <= 2 and len(extra_purchase) < 1:
                extra_purchase.append(recipe)

    return dedupe_recipes(owned_only[:4] + extra_purchase[:1])[:limit]


def scale_ingredients(ingredient_list, base_servings, target_servings):
    """재료 문자열 안의 숫자를 인분 수에 맞게 스케일링"""
    if base_servings <= 0:
        base_servings = 1
    ratio = target_servings / base_servings
    if ratio == 1:
        return ingredient_list

    scaled = []
    for item in ingredient_list:
        scaled.append(scale_quantity_in_text(item, ratio))
    return scaled


def scale_quantity_in_text(text, ratio):
    """텍스트 내의 숫자(정수, 소수, 분수)를 ratio 배로 변환"""
    def replace_fraction(match):
        num = int(match.group(1))
        den = int(match.group(2))
        if den == 0:
            return match.group(0)
        value = (num / den) * ratio
        return format_number(value)

    def replace_number(match):
        value = float(match.group(0)) * ratio
        return format_number(value)

    # 분수 처리 (예: 1/2)
    text = re.sub(r"(\d+)\s*/\s*(\d+)", replace_fraction, text)
    # 소수/정수 처리
    text = re.sub(r"\d+(?:\.\d+)?", replace_number, text)
    return text


def format_number(value):
    """숫자를 보기 좋게 포맷팅"""
    if value == int(value):
        return str(int(value))
    return f"{value:.1f}"


def dedupe_recipes(recipes):
    deduped = []
    seen = set()

    for recipe in recipes:
        key = normalize_recipe_name(recipe.get("name", ""))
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
        if name not in missing:
            missing.append(name)

    return missing


def normalize_missing_ingredients(ingredients):
    normalized = []
    for ingredient in ingredients:
        name = extract_main_ingredient_name(normalize_ingredient_text(ingredient))
        if name and name not in normalized:
            normalized.append(name)
    return normalized


def normalize_recipe_name(name):
    text = clean_text(str(name)).lower()
    text = re.sub(r"[\[\(].*?[\]\)]", " ", text)
    text = re.sub(r"(황금레시피|레시피|만드는법|만들기|초간단|간단|백종원|쉬운|맛있는)", " ", text)
    text = re.sub(r"[^0-9a-z가-힣]+", " ", text)
    text = normalize_recipe_aliases(text)

    dish_type = ""
    for suffix in ["찌개", "볶음밥", "덮밥", "비빔밥", "국", "탕", "전", "조림", "볶음", "무침", "찜"]:
        if suffix in text:
            dish_type = suffix
            text = text.replace(suffix, " ")
            break

    tokens = []
    compact_text = text.replace(" ", "")
    for token in sorted(get_recipe_name_tokens(), key=len, reverse=True):
        if token in compact_text and token not in tokens:
            tokens.append(token)
            compact_text = compact_text.replace(token, " ")

    if tokens and dish_type:
        return " ".join(sorted(tokens) + ([dish_type] if dish_type else []))

    words = [word for word in re.sub(r"\s+", " ", compact_text).split() if len(word) > 1]
    tokens.extend(word for word in words if word not in tokens)

    if tokens:
        return " ".join(sorted(tokens))

    return re.sub(r"\s+", " ", text).strip()


def normalize_recipe_aliases(text):
    replacements = {
        "달걀": "계란", "대파": "파", "쪽파": "파",
        "통조림햄": "햄", "스팸": "햄",
        "배추김치": "김치", "익은김치": "김치",
    }
    for old, new in replacements.items():
        text = text.replace(old, new)
    return text


def get_recipe_name_tokens():
    base_tokens = set(ingredients + seasonings)
    base_tokens.update(["계란", "김치", "감자", "두부", "양파", "당근", "마늘", "밥", "파", "햄"])
    return {normalize_recipe_aliases(token.lower()) for token in base_tokens if token}


def is_owned_ingredient(name, owned_ingredients):
    aliases = {
        "달걀": ["계란", "달걀"], "계란": ["계란", "달걀"],
        "파": ["파", "대파", "쪽파"],
        "햄": ["햄", "스팸", "통조림햄"],
        "김치": ["김치", "배추김치", "익은김치"],
    }

    owned_names = set(owned_ingredients)
    for owned in owned_ingredients:
        owned_names.update(aliases.get(owned, []))

    for owned in owned_names:
        if name == owned or name in owned or owned in name:
            return True

    return False


def normalize_ingredient_name(ingredient):
    text = normalize_ingredient_text(ingredient)
    return extract_main_ingredient_name(text)


def normalize_ingredient_text(ingredient):
    text = clean_text(str(ingredient))
    text = re.sub(r"\[[^\]]+\]", " ", text)
    text = re.sub(r"\([^)]*\)", " ", text)
    text = re.sub(r"\b\d+(/\d+)?\b", " ", text)
    text = re.sub(r"\d+(\.\d+)?", " ", text)
    text = re.sub(
        r"(큰술|작은술|숟가락|스푼|컵|공기|개|모|대|쪽|알|줌|캔|봉|팩|장|g|kg|ml|l|L|T|t|분량|적당량|약간|조금|넉넉히|구매)",
        " ",
        text,
    )
    text = re.sub(r"[^0-9A-Za-z가-힣]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def extract_main_ingredient_name(ingredient_text):
    ignored_words = {
        "익은", "다진", "간", "송송", "썬", "자른", "삶은", "데친",
        "냉동", "통조림", "작은", "큰", "중간",
        "필수재료", "양념재료", "재료",
    }
    words = [word for word in ingredient_text.split() if word and word not in ignored_words]

    if not words:
        return ""

    return words[0].strip()


def fetch_html(url):
    req = request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) RecipeDemo/1.0",
            "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.8",
        },
    )
    with request.urlopen(req, timeout=6) as response:
        charset = response.headers.get_content_charset() or "utf-8"
        return response.read().decode(charset, errors="replace")


def parse_recipe_search_results(page_html):
    results = []
    blocks = re.findall(
        r'<li[^>]+class="[^"]*common_sp_list_li[^"]*"[^>]*>(.*?)</li>',
        page_html,
        re.DOTALL,
    )

    for body in blocks:
        href_match = re.search(r'<a[^>]+href="(?P<href>/recipe/\d+)"[^>]*class="[^"]*common_sp_link[^"]*"', body)
        if not href_match:
            href_match = re.search(r'<a[^>]+class="[^"]*common_sp_link[^"]*"[^>]+href="(?P<href>/recipe/\d+)"', body)
        if not href_match:
            continue

        name_match = re.search(
            r'<div[^>]+class="[^"]*common_sp_caption_tit[^"]*"[^>]*>(?P<name>.*?)</div>',
            body,
            re.DOTALL,
        )
        image_match = re.search(r'<img[^>]+src="(?P<src>[^"]+)"', body)

        name = clean_text(name_match.group("name")) if name_match else "만개의레시피 추천"
        image_url = image_match.group("src") if image_match else ""

        results.append(
            {
                "name": name,
                "image_description": name,
                "image_url": urljoin(RECIPE_SITE_URL, image_url),
                "ingredients": ["상세 페이지에서 재료를 확인해주세요."],
                "steps": ["상세 페이지에서 조리법을 확인해주세요."],
                "extra_purchase": False,
                "source_url": urljoin(RECIPE_SITE_URL, href_match.group("href")),
                "base_servings": 1,
            }
        )

    return results


def parse_recipe_detail(page_html, base_recipe):
    recipe = dict(base_recipe)

    title = find_meta_content(page_html, "og:title")
    image_url = find_meta_content(page_html, "og:image")
    if title:
        recipe["name"] = title
        recipe["image_description"] = title
    if image_url:
        recipe["image_url"] = image_url

    ingredients = parse_ingredients(page_html)
    steps = parse_steps(page_html)
    base_servings = parse_servings(page_html)

    if ingredients:
        recipe["ingredients"] = ingredients
    if steps:
        recipe["steps"] = steps
    recipe["base_servings"] = base_servings

    return recipe


def parse_servings(page_html):
    """레시피 페이지에서 기본 인분 수 파싱"""
    match = re.search(r'(\d+)\s*인분', page_html)
    if match:
        try:
            value = int(match.group(1))
            if 1 <= value <= 20:
                return value
        except ValueError:
            pass
    return 1


def find_meta_content(page_html, property_name):
    pattern = re.compile(
        rf'<meta[^>]+property="{re.escape(property_name)}"[^>]+content="(?P<content>[^"]*)"',
        re.DOTALL,
    )
    match = pattern.search(page_html)
    return clean_text(match.group("content")) if match else ""


def parse_ingredients(page_html):
    ingredients = []
    area_match = re.search(
        r'<div[^>]+class="[^"]*ready_ingre3[^"]*"[^>]*>(?P<body>.*?)</div>\s*</div>',
        page_html,
        re.DOTALL,
    )
    if not area_match:
        return ingredients

    for item_html in re.findall(r"<li[^>]*>(.*?)</li>", area_match.group("body"), re.DOTALL):
        text = clean_text(item_html)
        text = re.sub(r"\s*구매\s*", " ", text).strip()
        if text and text not in ingredients:
            ingredients.append(text)

    return ingredients


def parse_steps(page_html):
    steps = []
    for step_html in re.findall(
        r'<div[^>]+class="[^"]*view_step_cont[^"]*"[^>]*>(.*?)</div>',
        page_html,
        re.DOTALL,
    ):
        text = clean_text(step_html)
        if text and text not in steps:
            steps.append(text)

    return steps


def clean_text(raw_html):
    text = re.sub(r"<br\s*/?>", "\n", raw_html, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def collect_selected_ingredients():
    selected = []

    for cb in checkboxes:
        if cb.get() == 1:
            selected.append(cb.cget("text"))

    for cb in seasoning_checkboxes:
        if cb.get() == 1:
            selected.append(cb.cget("text"))

    custom_text = custom_entry.get()
    if custom_text.strip():
        custom_items = [item.strip() for item in custom_text.split(",") if item.strip()]
        selected.extend(custom_items)

    return list(dict.fromkeys(selected))


def get_selected_servings():
    """선택된 인분 수를 정수로 반환"""
    value = servings_selector.get()
    match = re.search(r"\d+", value)
    if match:
        return int(match.group(0))
    return 1


def clear_frame():
    for widget in app.winfo_children():
        widget.destroy()


def create_image_box(parent, text, height=120, image_url=""):
    box = ctk.CTkFrame(parent, height=height, fg_color="#263238", corner_radius=8)
    box.pack(fill="x")
    box.pack_propagate(False)

    image = load_recipe_image(image_url, width=430, height=max(height - 18, 90))
    if image:
        image_label = ctk.CTkLabel(box, image=image, text="")
        image_label.pack(expand=True)
        image_label.image = image
        return box

    icon = ctk.CTkLabel(box, text="이미지", font=("Arial", 18, "bold"), text_color="#90CAF9")
    icon.pack(pady=(24, 4))

    desc = ctk.CTkLabel(
        box,
        text=textwrap.fill(text, width=22),
        font=("Arial", 13),
        text_color="#ECEFF1",
        wraplength=360,
    )
    desc.pack()
    return box


def load_recipe_image(image_url, width, height):
    if not image_url or Image is None:
        return None

    try:
        req = request.Request(
            image_url,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) RecipeDemo/1.0"},
        )
        with request.urlopen(req, timeout=6) as response:
            image_data = response.read()

        pil_image = Image.open(BytesIO(image_data))
        pil_image.thumbnail((width, height))
        ctk_image = ctk.CTkImage(light_image=pil_image, dark_image=pil_image, size=pil_image.size)
        image_cache.append(ctk_image)
        return ctk_image
    except (error.URLError, TimeoutError, OSError):
        return None


def show_input_page():
    clear_frame()

    title = ctk.CTkLabel(app, text="냉장고 재료 선택", font=("Arial", 26, "bold"))
    title.pack(pady=(20, 10))

    subtitle = ctk.CTkLabel(app, text="가진 재료를 고르고, 없는 항목은 직접 입력하세요.")
    subtitle.pack(pady=(0, 10))

    if Image is None:
        image_notice = ctk.CTkLabel(
            app,
            text="음식 이미지를 보려면 pillow를 설치하세요.",
            text_color="#FFD54F",
        )
        image_notice.pack(pady=(0, 6))

    # === 인분 수 선택 영역 ===
    servings_frame = ctk.CTkFrame(app, fg_color="#37474F", corner_radius=8)
    servings_frame.pack(fill="x", padx=24, pady=(0, 12))

    servings_label = ctk.CTkLabel(
        servings_frame,
        text="🍽️ 몇 인분을 만들까요?",
        font=("Arial", 15, "bold"),
    )
    servings_label.pack(pady=(10, 6))

    global servings_selector
    servings_selector = ctk.CTkSegmentedButton(
        servings_frame,
        values=SERVINGS_OPTIONS,
        font=("Arial", 13),
    )
    servings_selector.set("1인분")
    servings_selector.pack(pady=(0, 12), padx=12)

    # === 재료 선택 영역 ===
    selection_frame = ctk.CTkFrame(app, fg_color="transparent")
    selection_frame.pack(fill="x", padx=24, pady=(0, 8))
    selection_frame.grid_columnconfigure(0, weight=1)
    selection_frame.grid_columnconfigure(1, weight=1)

    ingredient_panel = ctk.CTkFrame(selection_frame, fg_color="transparent")
    ingredient_panel.grid(row=0, column=0, sticky="nsew", padx=(0, 8))

    seasoning_panel = ctk.CTkFrame(selection_frame, fg_color="transparent")
    seasoning_panel.grid(row=0, column=1, sticky="nsew", padx=(8, 0))

    ingredient_title = ctk.CTkLabel(ingredient_panel, text="식재료", font=("Arial", 18, "bold"), anchor="w")
    ingredient_title.pack(fill="x", pady=(4, 8))

    list_frame = ctk.CTkScrollableFrame(ingredient_panel, width=210, height=300)
    list_frame.pack(fill="both", expand=True)

    global checkboxes
    checkboxes = []
    for item in ingredients:
        cb = ctk.CTkCheckBox(list_frame, text=item)
        cb.pack(anchor="w", pady=5)
        checkboxes.append(cb)

    seasoning_title = ctk.CTkLabel(seasoning_panel, text="양념", font=("Arial", 18, "bold"), anchor="w")
    seasoning_title.pack(fill="x", pady=(4, 8))

    seasoning_frame = ctk.CTkScrollableFrame(seasoning_panel, width=210, height=300)
    seasoning_frame.pack(fill="both", expand=True)

    global seasoning_checkboxes
    seasoning_checkboxes = []
    if seasonings:
        for item in seasonings:
            cb = ctk.CTkCheckBox(seasoning_frame, text=item)
            cb.pack(anchor="w", pady=5)
            seasoning_checkboxes.append(cb)
    else:
        empty_label = ctk.CTkLabel(
            seasoning_frame,
            text="seasonings 목록에 양념 이름을 추가하면 여기에 표시됩니다.",
            text_color="#B0BEC5",
            wraplength=180,
            justify="left",
        )
        empty_label.pack(anchor="w", pady=5)

    custom_label = ctk.CTkLabel(app, text="직접 입력하기 (쉼표로 구분)")
    custom_label.pack(pady=(8, 5))

    global custom_entry
    custom_entry = ctk.CTkEntry(app, width=360, placeholder_text="예: 소고기, 버섯, 치즈")
    custom_entry.pack(pady=5)

    confirm_button = ctk.CTkButton(app, text="AI 레시피 추천받기", command=show_recipe_cards)
    confirm_button.pack(pady=(12, 20))


def show_recipe_cards():
    selected = collect_selected_ingredients()
    if not selected:
        messagebox.showinfo("재료 선택", "체크박스나 직접 입력으로 식재료를 1개 이상 입력해주세요.")
        return

    servings = get_selected_servings()

    clear_frame()
    loading = ctk.CTkLabel(
        app,
        text=f"AI가 {servings}인분 레시피를 고르는 중입니다...",
        font=("Arial", 20, "bold"),
    )
    loading.pack(expand=True)
    app.update_idletasks()

    recipes = request_ai_recipes(selected, servings)

    render_recipe_cards(recipes, selected, servings)


def render_recipe_cards(recipes, selected, servings):
    clear_frame()

    header = ctk.CTkFrame(app, fg_color="transparent")
    header.pack(fill="x", padx=22, pady=(18, 8))

    back_button = ctk.CTkButton(header, text="다시 선택", width=90, command=show_input_page)
    back_button.pack(side="left")

    title = ctk.CTkLabel(header, text=f"추천 레시피 ({servings}인분)", font=("Arial", 22, "bold"))
    title.pack(side="left", padx=20)

    selected_label = ctk.CTkLabel(
        app,
        text="전송한 재료: " + ", ".join(selected),
        wraplength=460,
        justify="left",
        text_color="#B0BEC5",
    )
    selected_label.pack(fill="x", padx=26, pady=(0, 8))

    scroll = ctk.CTkScrollableFrame(app, width=470, height=640)
    scroll.pack(fill="both", expand=True, padx=20, pady=(0, 20))

    for recipe in recipes:
        card = ctk.CTkFrame(scroll, corner_radius=8)
        card.pack(fill="x", padx=4, pady=8)

        create_image_box(
            card,
            recipe["image_description"],
            height=112,
            image_url=recipe.get("image_url", ""),
        )

        name_text = recipe["name"]
        if recipe["extra_purchase"]:
            name_text += "  |  추가 구매 추천"

        name = ctk.CTkLabel(card, text=name_text, font=("Arial", 19, "bold"), anchor="w")
        name.pack(fill="x", padx=14, pady=(10, 4))

        servings_badge = ctk.CTkLabel(
            card,
            text=f"🍽️ {recipe.get('servings', servings)}인분 기준",
            font=("Arial", 12),
            text_color="#80CBC4",
            anchor="w",
        )
        servings_badge.pack(fill="x", padx=14, pady=(0, 12))

        card.bind("<Button-1>", lambda event, r=recipe: show_recipe_detail(r, recipes, selected, servings))
        for child in card.winfo_children():
            child.bind("<Button-1>", lambda event, r=recipe: show_recipe_detail(r, recipes, selected, servings))


def show_recipe_detail(recipe, recipes, selected, servings):
    clear_frame()

    header = ctk.CTkFrame(app, fg_color="transparent")
    header.pack(fill="x", padx=22, pady=(18, 8))

    back_button = ctk.CTkButton(
        header,
        text="목록",
        width=80,
        command=lambda: render_recipe_cards(recipes, selected, servings),
    )
    back_button.pack(side="left")

    title = ctk.CTkLabel(header, text="레시피 상세", font=("Arial", 24, "bold"))
    title.pack(side="left", padx=20)

    scroll = ctk.CTkScrollableFrame(app, width=470, height=660)
    scroll.pack(fill="both", expand=True, padx=20, pady=(0, 20))

    create_image_box(
        scroll,
        recipe["image_description"],
        height=170,
        image_url=recipe.get("image_url", ""),
    )

    name = ctk.CTkLabel(scroll, text=recipe["name"], font=("Arial", 26, "bold"), anchor="w")
    name.pack(fill="x", pady=(18, 6))

    servings_info = ctk.CTkLabel(
        scroll,
        text=f"🍽️ {recipe.get('servings', servings)}인분 기준",
        font=("Arial", 15, "bold"),
        text_color="#80CBC4",
        anchor="w",
    )
    servings_info.pack(fill="x", pady=(0, 12))

    if recipe["extra_purchase"]:
        missing_text = ", ".join(recipe.get("missing_ingredients", []))
        badge_text = "추가 재료 1~2가지 구매 시 추천"
        if missing_text:
            badge_text += f": {missing_text}"
        badge = ctk.CTkLabel(scroll, text=badge_text, text_color="#FFD54F", wraplength=430)
        badge.pack(anchor="w", pady=(0, 12))

    if recipe.get("source_url"):
        source = ctk.CTkLabel(
            scroll,
            text="출처: " + recipe["source_url"],
            text_color="#90CAF9",
            wraplength=430,
            justify="left",
        )
        source.pack(anchor="w", pady=(0, 12))

    ingredients_title = ctk.CTkLabel(
        scroll,
        text=f"필요 재료 및 분량 ({recipe.get('servings', servings)}인분)",
        font=("Arial", 19, "bold"),
        anchor="w",
    )
    ingredients_title.pack(fill="x", pady=(8, 6))

    ingredient_text = "\n".join(f"- {item}" for item in recipe["ingredients"])
    ingredient_label = ctk.CTkLabel(scroll, text=ingredient_text, justify="left", anchor="w", wraplength=430)
    ingredient_label.pack(fill="x", pady=(0, 16))

    steps_title = ctk.CTkLabel(scroll, text="상세 조리법", font=("Arial", 19, "bold"), anchor="w")
    steps_title.pack(fill="x", pady=(8, 6))

    steps_text = "\n\n".join(f"{idx}. {step}" for idx, step in enumerate(recipe["steps"], start=1))
    steps_label = ctk.CTkLabel(scroll, text=steps_text, justify="left", anchor="w", wraplength=430)
    steps_label.pack(fill="x", pady=(0, 20))


checkboxes = []
seasoning_checkboxes = []
custom_entry = None
servings_selector = None
app = None


def main():
    global app

    app = ctk.CTk()
    app.geometry(f"{APP_WIDTH}x{APP_HEIGHT}")
    app.title("AI 냉장고 레시피 추천")

    show_input_page()
    app.mainloop()


if __name__ == "__main__":
    main()