"""Kichik Tk vidjetlari: yumaloq tugma, chegarali kiritish maydoni (agent oynalari uchun)."""
from __future__ import annotations

import tkinter as tk
from typing import Callable

from PIL import ImageTk

from . import ui_theme as th


class RoundButton(tk.Canvas):
    """Yumaloq burchakli tugma (Pillow rasm + matn). Klaviatura: Tab bilan fokus, Enter/Space bosish."""

    def __init__(self, parent, text: str, command: Callable[[], None], *, width: int, height: int,
                 scale: float, font: tuple, palette: dict, kind: str = "primary"):
        bg = parent.cget("bg")
        super().__init__(parent, width=width, height=height, bg=bg, highlightthickness=0, bd=0,
                         takefocus=1, cursor="hand2")
        self.command, self.kind, self.p = command, kind, palette
        self.enabled = True
        r = round(8 * scale)
        if kind == "primary":
            fills = {"normal": palette["accent"], "hover": palette.get("accent_hover", palette["accent"]),
                     "disabled": palette.get("border_strong", palette["border"])}
            outline, self.fg = None, palette["accent_text"]
        else:
            fills = {"normal": palette["surface"], "hover": palette["bg"], "disabled": palette["surface"]}
            outline, self.fg = palette["border"], palette["text"]
        self._imgs = {state: ImageTk.PhotoImage(th.rounded(width, height, r, fill, bg, outline, 1 if outline else 0))
                      for state, fill in fills.items()}
        ring = th.rounded(width, height, r, fills["normal"], bg, palette["accent"], max(2, round(2 * scale)))
        self._imgs["focus"] = ImageTk.PhotoImage(ring) if kind != "primary" else self._imgs["hover"]
        self._bg = self.create_image(0, 0, anchor="nw", image=self._imgs["normal"])
        self._text = self.create_text(width // 2, height // 2, text=text, fill=self.fg, font=font)
        self._hover = self._focus = False
        self.bind("<Enter>", lambda e: self._set(hover=True))
        self.bind("<Leave>", lambda e: self._set(hover=False))
        self.bind("<FocusIn>", lambda e: self._set(focus=True))
        self.bind("<FocusOut>", lambda e: self._set(focus=False))
        self.bind("<ButtonRelease-1>", self._click)
        self.bind("<Return>", self._click)
        self.bind("<space>", self._click)

    def _set(self, hover: bool | None = None, focus: bool | None = None) -> None:
        if hover is not None:
            self._hover = hover
        if focus is not None:
            self._focus = focus
        if not self.enabled:
            state = "disabled"
        elif self._hover:
            state = "hover"
        elif self._focus:
            state = "focus"
        else:
            state = "normal"
        self.itemconfigure(self._bg, image=self._imgs[state])
        self.itemconfigure(self._text, fill=self.fg if self.enabled else self.p["muted"])

    def _click(self, _e=None):
        if self.enabled:
            self.command()
        return "break"

    def set_text(self, text: str) -> None:
        self.itemconfigure(self._text, text=text)

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = enabled
        self.configure(cursor="hand2" if enabled else "arrow")
        self._set()


class Field(tk.Frame):
    """Chegarali kiritish maydoni: fokusda urg'u rangli 2px ramka."""

    def __init__(self, parent, var: tk.StringVar, *, scale: float, font: tuple, palette: dict, show: str = ""):
        super().__init__(parent, bg=palette["border_strong"], padx=1, pady=1)
        self.p = palette
        inner = tk.Frame(self, bg=palette["surface"])
        inner.pack(fill="both", expand=True)
        pad = round(10 * scale)
        self.entry = tk.Entry(inner, textvariable=var, font=font, relief="flat", bd=0, show=show,
                              bg=palette["surface"], fg=palette["text"], insertbackground=palette["text"],
                              selectbackground=palette["accent"], selectforeground="#FFFFFF",
                              highlightthickness=0)
        self.entry.pack(fill="x", padx=pad, pady=round(9 * scale))
        self.entry.bind("<FocusIn>", lambda e: self.configure(bg=palette["accent"], padx=2, pady=2))
        self.entry.bind("<FocusOut>", lambda e: self.configure(bg=palette["border_strong"], padx=1, pady=1))

    def focus(self) -> None:
        self.entry.focus_force()

    def set_error(self, error: bool) -> None:
        self.configure(bg=self.p["danger"] if error else self.p["border_strong"])
