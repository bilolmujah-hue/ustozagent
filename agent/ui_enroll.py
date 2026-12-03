"""Ro'yxatdan o'tish oynasi: faqat ism so'raladi; kod ixtiyoriy ("Ustoz kod bergan bo'lsa" ostida yashirin).

Server manzili .exe ichida bo'lsa (build_info.SERVER_URL) — so'ralmaydi.
"""
from __future__ import annotations

import threading
import tkinter as tk
from typing import Callable

from PIL import ImageTk

from . import ui_theme as th
from .ui_widgets import Field, RoundButton

INTRO = ("Bu dastur faqat dars vaqtida ishlaydi: ustoz ekraningizni ko'radi va kerak bo'lsa "
         "notebookni vaqtincha bloklaydi. Dars paytida soat yonidagi belgi qizil bo'ladi "
         "va dars boshlanganda bildirishnoma chiqadi.")


class EnrollWindow:
    def __init__(self, ui, server: str, ask_server: bool, submit: Callable[[str, str, str], dict],
                 on_success: Callable[[dict, str], None], on_close: Callable[[], None], message: str = "",
                 code: str = ""):
        self.ui, self.submit, self.on_success, self.on_close = ui, submit, on_success, on_close
        self.ask_server = ask_server
        root = ui.root
        s = self.s = th.ui_scale(root)
        self.p = p = th.LIGHT
        fam, disp = th.font_family(root)
        self.f_title = (disp, 17, "bold")
        self.f_body = (fam, 10)
        self.f_label = (fam, 10, "bold")
        self.f_input = (fam, 12)
        self.f_small = (fam, 9)
        self.width = round(440 * s)

        win = self.win = tk.Toplevel(root)
        win.title("Sinf nazorat — ro'yxatdan o'tish")
        win.configure(bg=p["surface"])
        win.resizable(False, False)
        win.attributes("-topmost", True)
        win.protocol("WM_DELETE_WINDOW", self._close)
        self._imgs: list = []
        self.body = tk.Frame(win, bg=p["surface"], padx=round(32 * s), pady=round(28 * s))
        self.body.pack(fill="both", expand=True)

        self.server_var, self.name_var, self.code_var = tk.StringVar(value=server), tk.StringVar(), tk.StringVar(value=code)
        self.prefilled = bool(code)  # sinf havolasidan yuklangan: kod ko'rinib turadi, so'rov darhol qabul qilinadi
        self._build_form(message)
        win.bind("<Return>", lambda e: self._go())
        win.update_idletasks()
        sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
        win.geometry(f"+{(sw - win.winfo_reqwidth()) // 2}+{max(0, (sh - win.winfo_reqheight()) // 3)}")
        win.lift()
        self.name_field.focus()

    # ------------------------------------------------------------------ qurilish
    def _img(self, pil) -> ImageTk.PhotoImage:
        img = ImageTk.PhotoImage(pil)
        self._imgs.append(img)  # GC o'chirib yubormasin
        return img

    def _label(self, parent, text: str, font, color: str, **pack) -> tk.Label:
        lbl = tk.Label(parent, text=text, font=font, fg=color, bg=self.p["surface"], justify="left",
                       anchor="w", wraplength=self.width - round(64 * self.s))
        lbl.pack(fill="x", **pack)
        return lbl

    def _header(self, title: str, subtitle: str) -> None:
        p, s = self.p, self.s
        head = tk.Frame(self.body, bg=p["surface"])
        head.pack(fill="x")
        tk.Label(head, image=self._img(th.logo(round(44 * s), p["surface"])), bg=p["surface"]).pack(side="left")
        txt = tk.Frame(head, bg=p["surface"])
        txt.pack(side="left", padx=(round(14 * s), 0))
        tk.Label(txt, text=title, font=self.f_title, fg=p["text"], bg=p["surface"]).pack(anchor="w")
        tk.Label(txt, text=subtitle, font=self.f_body, fg=p["muted"], bg=p["surface"]).pack(anchor="w")

    def _build_form(self, message: str) -> None:
        p, s = self.p, self.s
        self._header("Sinf nazorat", "Ro'yxatdan o'tish")
        self._label(self.body, INTRO, self.f_body, p["muted"], pady=(round(18 * s), round(18 * s)))
        if message:
            box = tk.Frame(self.body, bg="#FEF3F2", padx=round(12 * s), pady=round(10 * s))
            box.pack(fill="x", pady=(0, round(14 * s)))
            tk.Label(box, text=message, font=self.f_body, fg="#B42318", bg="#FEF3F2", justify="left",
                     wraplength=self.width - round(90 * s)).pack(anchor="w")
        if self.ask_server:
            self._label(self.body, "Server manzili", self.f_label, p["text"], pady=(0, round(6 * s)))
            self.server_field = Field(self.body, self.server_var, scale=s, font=self.f_input, palette=p)
            self.server_field.pack(fill="x", pady=(0, round(14 * s)))
        self._label(self.body, "Ism va familiyangiz", self.f_label, p["text"], pady=(0, round(6 * s)))
        self.name_field = Field(self.body, self.name_var, scale=s, font=self.f_input, palette=p)
        self.name_field.pack(fill="x")
        self._label(self.body, "Masalan: Aliyev Vali yoki 7-notebook", self.f_small, p["muted"],
                    pady=(round(6 * s), 0))

        # Kod — ixtiyoriy, odatda kerak emas (bo'sh bo'lsa ustoz tasdiqlaydi)
        self.code_box = tk.Frame(self.body, bg=p["surface"])
        self.code_box.pack(fill="x", pady=(round(12 * s), 0))
        self.code_link = tk.Label(self.code_box, text="Ustoz kod bergan bo'lsa", font=(self.f_small[0], 9, "underline"),
                                  fg=p["accent"], bg=p["surface"], cursor="hand2", takefocus=1)
        self.code_link.pack(anchor="w")
        self.code_link.bind("<Button-1>", lambda e: self._reveal_code())
        self.code_link.bind("<Return>", lambda e: self._reveal_code())
        if self.prefilled:
            self._reveal_code()

        self.status = self._label(self.body, "", self.f_body, p["danger"], pady=(round(12 * s), 0))
        self.button = RoundButton(self.body, "Ro'yxatdan o'tish", self._go, width=self.width - round(64 * s),
                                  height=round(44 * s), scale=s, font=(self.f_label[0], 11, "bold"), palette=p)
        self.button.pack(pady=(round(10 * s), 0))
        hint = ("Sinf kodi bor — noutbuk darhol sinfga qo'shiladi." if self.prefilled
                else "So'rov ustozga boradi. Ustoz tasdiqlagach dastur o'zi ishlaydi.")
        self._label(self.body, hint, self.f_small, p["muted"], pady=(round(10 * s), 0))

    def _reveal_code(self) -> None:
        p, s = self.p, self.s
        self.code_link.destroy()
        self._label(self.code_box, "Sinf kodi" if self.prefilled else "Sinf yoki ro'yxatdan o'tish kodi (ixtiyoriy)",
                    self.f_label, p["text"], pady=(0, round(6 * s)))
        self.code_field = Field(self.code_box, self.code_var, scale=s, font=self.f_input, palette=p,
                                show="" if self.prefilled else "•")
        self.code_field.pack(fill="x")
        self._label(self.code_box, "Kod to'g'ri bo'lsa, ustoz tasdig'ini kutmasdan darhol sinfga ulanadi.",
                    self.f_small, p["muted"], pady=(round(6 * s), 0))
        if not self.prefilled:
            self.code_field.focus()

    # ------------------------------------------------------------------ amallar
    def _go(self) -> None:
        if not self.button.enabled:
            return
        srv, name, code = self.server_var.get().strip(), self.name_var.get().strip(), self.code_var.get().strip()
        if self.ask_server and not srv:
            self._error("Server manzilini yozing")
            return
        if not name:
            self.name_field.set_error(True)
            self._error("Ism va familiyangizni yozing")
            self.name_field.focus()
            return
        self.name_field.set_error(False)
        self.button.set_enabled(False)
        self.button.set_text("Yuborilmoqda…")
        self.status.configure(text="", fg=self.p["danger"])

        def work():
            try:
                res = self.submit(srv, name, code)
                self.ui.call(self._done, res, srv)
            except Exception as e:  # EnrollError matni foydalanuvchiga
                self.ui.call(self._failed, str(e))

        threading.Thread(target=work, daemon=True).start()

    def _error(self, text: str) -> None:
        self.status.configure(text=text, fg=self.p["danger"])

    def _failed(self, text: str) -> None:
        self._error(text)
        self.button.set_enabled(True)
        self.button.set_text("Ro'yxatdan o'tish")

    def _done(self, result: dict, srv: str) -> None:
        self.on_success(result, srv)
        if result.get("status") != "pending":
            self._destroy()
            return
        # so'rov ustozga ketdi: tasdiq ekrani, oyna o'zi yopiladi
        p, s = self.p, self.s
        for w in self.body.winfo_children():
            w.destroy()
        ok = tk.Frame(self.body, bg=p["surface"])
        ok.pack(fill="x")
        badge = th.circle(round(52 * s), "#E7F6EC", p["surface"])
        badge.paste(th.icon("check", round(28 * s), p["success"], "#E7F6EC", 2.6), (round(12 * s), round(12 * s)))
        tk.Label(ok, image=self._img(badge), bg=p["surface"]).pack(anchor="w")
        self._label(self.body, "So'rov yuborildi", self.f_title, p["text"], pady=(round(16 * s), round(6 * s)))
        self._label(self.body, f"{result.get('name') or ''}, ustoz tasdiqlagach dastur o'zi ishga tushadi. "
                    "Boshqa hech narsa qilish shart emas — bu oynani yopishingiz mumkin.",
                    self.f_body, p["muted"])
        RoundButton(self.body, "Yopish", self._destroy, width=self.width - round(64 * s), height=round(44 * s),
                    scale=s, font=(self.f_label[0], 11, "bold"), palette=p, kind="secondary"
                    ).pack(pady=(round(22 * s), 0))
        self.win.protocol("WM_DELETE_WINDOW", self._destroy)
        self.win.unbind("<Return>")
        self.win.after(10000, self._destroy)

    def _destroy(self) -> None:
        try:
            if self.win.winfo_exists():
                self.win.destroy()
        except tk.TclError:
            pass
        self.ui.enroll_window = None

    def _close(self) -> None:
        self.on_close()
