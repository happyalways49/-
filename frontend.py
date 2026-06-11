# powershell에서 pip install customtkinter pillow 입력하여 설치한 후 실행하세요.
# 환경 변수:
#   FOODSAFETY_API_KEY : 식품안전나라/공공데이터포털 인증키 (메인 레시피 소스)
#   OPENAI_API_KEY     : (선택) 있으면 AI가 결과를 정리·재순위
# 같은 폴더에 recipe_backend.py가 있어야 합니다.

import textwrap
import threading
from io import BytesIO
from tkinter import messagebox
from urllib import request, error

import customtkinter as ctk
from dotenv import load_dotenv
load_dotenv()

import recipe_backend as backend

try:
    from PIL import Image
except ImportError:
    Image = None


ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

APP_WIDTH, APP_HEIGHT = 560, 820

COLORS = {
    "bg": "#11151c", "surface": "#1b212b", "surface_2": "#232b38",
    "accent": "#4f9cf9", "accent_hover": "#3a82dc",
    "text": "#eef2f7", "text_muted": "#9aa7b8",
    "warn": "#ffce6b", "link": "#7db8ff", "image_bg": "#222b38",
    "source": "#7fd1a0",
}
FONTS = {
    "h1": ("Malgun Gothic", 26, "bold"), "h2": ("Malgun Gothic", 22, "bold"),
    "h3": ("Malgun Gothic", 18, "bold"), "card_title": ("Malgun Gothic", 18, "bold"),
    "body": ("Malgun Gothic", 14), "small": ("Malgun Gothic", 13),
    "tag": ("Malgun Gothic", 12, "bold"),
}
image_cache = []


# ---------------------------- 재사용 컴포넌트 ----------------------------

def make_header(parent, title, button_text=None, command=None):
    header = ctk.CTkFrame(parent, fg_color="transparent")
    header.pack(fill="x", padx=26, pady=(22, 14))
    if button_text and command:
        ctk.CTkButton(header, text=button_text, width=92, height=34,
                      font=FONTS["small"], corner_radius=10,
                      fg_color=COLORS["surface_2"], hover_color=COLORS["surface"],
                      command=command).pack(side="left")
    ctk.CTkLabel(header, text=title, font=FONTS["h2"], text_color=COLORS["text"]).pack(
        side="left", padx=(16 if button_text else 0, 0))
    return header


def make_scroll(parent):
    scroll = ctk.CTkScrollableFrame(parent, fg_color="transparent",
                                    scrollbar_button_color=COLORS["surface_2"])
    scroll.pack(fill="both", expand=True, padx=22, pady=(0, 22))
    return scroll


def make_tag(parent, text, color=None):
    return ctk.CTkLabel(parent, text=text, font=FONTS["tag"], text_color=COLORS["bg"],
                        fg_color=color or COLORS["warn"], corner_radius=8, padx=10, pady=3)


def create_image_box(parent, text, height=130, image_url="", radius=14):
    box = ctk.CTkFrame(parent, height=height, fg_color=COLORS["image_bg"], corner_radius=radius)
    box.pack(fill="x")
    box.pack_propagate(False)
    image = load_recipe_image(image_url, width=480, height=max(height - 16, 90))
    if image:
        label = ctk.CTkLabel(box, image=image, text="")
        label.pack(expand=True)
        label.image = image
        return box
    ctk.CTkLabel(box, text="🍳", font=("Arial", 30)).pack(pady=(22, 2))
    ctk.CTkLabel(box, text=textwrap.fill(text, width=24), font=FONTS["small"],
                 text_color=COLORS["text_muted"], wraplength=400).pack()
    return box


def load_recipe_image(image_url, width, height):
    if not image_url or Image is None:
        return None
    try:
        req = request.Request(image_url, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) RecipeDemo/1.0"})
        with request.urlopen(req, timeout=6) as response:
            image_data = response.read()
        pil_image = Image.open(BytesIO(image_data))
        pil_image.thumbnail((width, height))
        ctk_image = ctk.CTkImage(light_image=pil_image, dark_image=pil_image, size=pil_image.size)
        image_cache.append(ctk_image)
        return ctk_image
    except (error.URLError, TimeoutError, OSError):
        return None


# ---------------------------- 입력 페이지 ----------------------------

def clear_frame():
    for widget in app.winfo_children():
        widget.destroy()


def show_input_page():
    clear_frame()
    ctk.CTkLabel(app, text="🥗  냉장고 재료 선택", font=FONTS["h1"],
                 text_color=COLORS["text"]).pack(pady=(28, 6))
    ctk.CTkLabel(app, text="가진 재료를 고르고, 없는 항목은 직접 입력하세요.",
                 font=FONTS["body"], text_color=COLORS["text_muted"]).pack(pady=(0, 14))

    if Image is None:
        ctk.CTkLabel(app, text="음식 이미지를 보려면 pillow를 설치하세요.",
                     font=FONTS["small"], text_color=COLORS["warn"]).pack(pady=(0, 8))

    selection = ctk.CTkFrame(app, fg_color="transparent")
    selection.pack(fill="x", padx=26, pady=(0, 6))
    selection.grid_columnconfigure((0, 1), weight=1, uniform="col")

    global checkboxes, seasoning_checkboxes
    checkboxes = _build_checkbox_panel(selection, 0, "🧺  식재료", backend.INGREDIENTS, (0, 8))
    seasoning_checkboxes = _build_checkbox_panel(selection, 1, "🧂  양념", backend.SEASONINGS, (8, 0))

    ctk.CTkLabel(app, text="직접 입력하기 (쉼표로 구분)",
                 font=FONTS["body"], text_color=COLORS["text"]).pack(pady=(16, 6))
    global custom_entry
    custom_entry = ctk.CTkEntry(app, width=400, height=42, corner_radius=12,
                                font=FONTS["body"], placeholder_text="예: 소고기, 버섯, 치즈",
                                fg_color=COLORS["surface"], border_color=COLORS["surface_2"])
    custom_entry.pack(pady=4)

    ctk.CTkButton(app, text="✨  레시피 추천받기", height=48, width=400,
                  font=FONTS["h3"], corner_radius=14,
                  fg_color=COLORS["accent"], hover_color=COLORS["accent_hover"],
                  command=show_recipe_cards).pack(pady=(20, 24))


def _build_checkbox_panel(parent, column, title, items, padx):
    panel = ctk.CTkFrame(parent, fg_color="transparent")
    panel.grid(row=0, column=column, sticky="nsew", padx=padx)
    ctk.CTkLabel(panel, text=title, font=FONTS["h3"], text_color=COLORS["text"],
                 anchor="w").pack(fill="x", pady=(4, 8))
    frame = ctk.CTkScrollableFrame(panel, height=350, fg_color=COLORS["surface"], corner_radius=12)
    frame.pack(fill="both", expand=True)
    boxes = []
    for item in items or []:
        cb = ctk.CTkCheckBox(frame, text=item, font=FONTS["body"], corner_radius=6,
                             fg_color=COLORS["accent"], hover_color=COLORS["accent_hover"])
        cb.pack(anchor="w", padx=12, pady=7)
        boxes.append(cb)
    return boxes


def collect_selected_ingredients():
    selected = [cb.cget("text") for cb in checkboxes + seasoning_checkboxes if cb.get() == 1]
    if custom_entry.get().strip():
        selected.extend(i.strip() for i in custom_entry.get().split(",") if i.strip())
    return list(dict.fromkeys(selected))


# ---------------------------- 카드 페이지 ----------------------------

def show_recipe_cards():
    selected = collect_selected_ingredients()
    if not selected:
        messagebox.showinfo("재료 선택", "체크박스나 직접 입력으로 식재료를 1개 이상 입력해주세요.")
        return

    clear_frame()
    wrap = ctk.CTkFrame(app, fg_color="transparent")
    wrap.pack(expand=True)
    ctk.CTkLabel(wrap, text="🍲", font=("Arial", 46)).pack(pady=(0, 12))
    ctk.CTkLabel(wrap, text="레시피를 찾는 중입니다...", font=FONTS["h3"],
                 text_color=COLORS["text"]).pack()
    progress = ctk.CTkProgressBar(wrap, width=240, mode="indeterminate",
                                  progress_color=COLORS["accent"])
    progress.pack(pady=18)
    progress.start()
    app.update_idletasks()

    def worker():
        recipes, warn = backend.get_recommended_recipes(selected)
        app.after(0, lambda: _render_cards(recipes, selected, warn))

    threading.Thread(target=worker, daemon=True).start()


def _render_cards(recipes, selected, warn=None):
    if warn:
        messagebox.showwarning(
            "AI 정리 생략",
            f"AI 정리 단계를 건너뛰고 수집한 실제 레시피를 그대로 보여줍니다.\n\n{warn}")
    render_recipe_cards(recipes, selected)


def render_recipe_cards(recipes, selected):
    clear_frame()
    make_header(app, "🍽  추천 레시피", "다시 선택", show_input_page)
    ctk.CTkLabel(app, text="전송한 재료:  " + ", ".join(selected),
                 font=FONTS["small"], text_color=COLORS["text_muted"],
                 wraplength=480, justify="left").pack(fill="x", padx=30, pady=(0, 10))
    scroll = make_scroll(app)
    for recipe in recipes:
        _build_recipe_card(scroll, recipe, recipes, selected)


def _build_recipe_card(parent, recipe, recipes, selected):
    card = ctk.CTkFrame(parent, corner_radius=16, fg_color=COLORS["surface"])
    card.pack(fill="x", padx=2, pady=8)
    create_image_box(card, recipe.image_description, height=120,
                     image_url=recipe.image_url, radius=14)
    info = ctk.CTkFrame(card, fg_color="transparent")
    info.pack(fill="x", padx=16, pady=(12, 6))
    ctk.CTkLabel(info, text=recipe.name, font=FONTS["card_title"],
                 text_color=COLORS["text"], anchor="w").pack(side="left")
    if recipe.extra_purchase:
        make_tag(info, "추가 구매 추천").pack(side="right")

    meta = ctk.CTkFrame(card, fg_color="transparent")
    meta.pack(fill="x", padx=16, pady=(0, 12))
    if recipe.source:
        ctk.CTkLabel(meta, text="· " + recipe.source, font=FONTS["small"],
                     text_color=COLORS["source"]).pack(side="left")
    if recipe.nutrition:
        ctk.CTkLabel(meta, text="  " + recipe.nutrition, font=FONTS["small"],
                     text_color=COLORS["text_muted"]).pack(side="left")

    def open_detail(event=None, r=recipe):
        show_recipe_detail(r, recipes, selected)
    card.bind("<Button-1>", open_detail)
    for child in card.winfo_children():
        child.bind("<Button-1>", open_detail)
        for sub in child.winfo_children():
            sub.bind("<Button-1>", open_detail)


def restore_recipe_cards(recipes, selected):
    render_recipe_cards(recipes, selected)


# ---------------------------- 상세 페이지 ----------------------------

def show_recipe_detail(recipe, recipes, selected):
    clear_frame()
    make_header(app, "📖  레시피 상세", "목록",
                lambda: restore_recipe_cards(recipes, selected))
    scroll = make_scroll(app)
    create_image_box(scroll, recipe.image_description, height=185,
                     image_url=recipe.image_url, radius=16)
    ctk.CTkLabel(scroll, text=recipe.name, font=FONTS["h1"], text_color=COLORS["text"],
                 anchor="w", justify="left", wraplength=460).pack(fill="x", pady=(18, 8))

    meta_bits = []
    if recipe.source:
        meta_bits.append("출처: " + recipe.source)
    if recipe.category:
        meta_bits.append("분류: " + recipe.category)
    if recipe.nutrition:
        meta_bits.append(recipe.nutrition)
    if meta_bits:
        ctk.CTkLabel(scroll, text="   |   ".join(meta_bits), font=FONTS["small"],
                     text_color=COLORS["source"], anchor="w", justify="left",
                     wraplength=460).pack(fill="x", pady=(0, 10))

    if recipe.extra_purchase:
        missing = ", ".join(recipe.missing_ingredients)
        text = "추가 재료 1~2가지 구매 시 추천"
        if missing:
            text += f": {missing}"
        ctk.CTkLabel(scroll, text=text, font=FONTS["small"], text_color=COLORS["warn"],
                     wraplength=460, justify="left", anchor="w").pack(fill="x", pady=(0, 10))

    if recipe.source_url:
        ctk.CTkLabel(scroll, text="원문: " + recipe.source_url, font=FONTS["small"],
                     text_color=COLORS["link"], wraplength=460, justify="left",
                     anchor="w").pack(fill="x", pady=(0, 12))

    _build_section(scroll, "🧂  필요 재료 및 분량",
                   "\n".join(f"•  {item}" for item in recipe.ingredients))
    _build_section(scroll, "👩‍🍳  상세 조리법",
                   "\n\n".join(f"{i}.  {step}" for i, step in enumerate(recipe.steps, 1)))


def _build_section(parent, title, body_text):
    card = ctk.CTkFrame(parent, fg_color=COLORS["surface"], corner_radius=14)
    card.pack(fill="x", pady=8)
    ctk.CTkLabel(card, text=title, font=FONTS["h3"], text_color=COLORS["text"],
                 anchor="w").pack(fill="x", padx=16, pady=(14, 8))
    ctk.CTkLabel(card, text=body_text, font=FONTS["body"], text_color=COLORS["text"],
                 justify="left", anchor="w", wraplength=460).pack(fill="x", padx=16, pady=(0, 16))


# ---------------------------- 진입점 ----------------------------

checkboxes, seasoning_checkboxes = [], []
custom_entry = None
app = None


def main():
    global app
    app = ctk.CTk()
    app.geometry(f"{APP_WIDTH}x{APP_HEIGHT}")
    app.title("냉장고 레시피 추천")
    app.configure(fg_color=COLORS["bg"])
    show_input_page()
    app.mainloop()


if __name__ == "__main__":
    main()
