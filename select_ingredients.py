#select ingredients

#powershell에서 pip install customtkinter 입력하여 설치한 후 실행하세요.

import customtkinter as ctk

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

app = ctk.CTk()
app.geometry("400x500")

title = ctk.CTkLabel(
    app,
    text="냉장고 재료 선택",
    font=("Arial", 24)
)
title.pack(pady=20)

ingredients = [
    "계란",
    "양파",
    "김치",
    "감자",
    "치즈"
]

checkboxes = []

for item in ingredients:
    cb = ctk.CTkCheckBox(app, text=item)
    cb.pack(anchor="w", padx=30, pady=5)
    checkboxes.append(cb)

app.mainloop()