"""Janela do Engenheiro de Setup LMU (customtkinter, tema escuro).

Toda a lógica está em ``controller.py``; aqui só há widgets.
"""
from __future__ import annotations

import ctypes
import os
import threading
import traceback
from datetime import datetime
import tkinter as tk
from tkinter import filedialog, messagebox

import customtkinter as ctk

from ..ai.backend import PROVIDERS
from ..core.catalog import ROOT
from ..core.config import data_dir
from .controller import Analysis, Controller, Report

APP_NAME = "Engenheiro de Setup LMU"
APP_ID = "EngenheiroSetupLMU.App"  # separa o app do Python na barra de tarefas
ICON = ROOT / "assets" / "icone.ico"

ACCENT, ACCENT_HOVER = "#7b3fe4", "#6a33c8"
CARD = "#1d1d27"
GOOD, WARN, BAD, MUTED = "#2ea043", "#d29922", "#cf5a5a", "#8b949e"
STATUS_STYLE = {"auto": ("Aplicável", GOOD), "manual": ("Manual", WARN), "unavailable": ("Indisponível", BAD)}
NO_SETUP = "—"
WRAP = 830


def log_exception() -> None:
    """Grava o erro em arquivo: sem janela de CMD, é a única forma de saber o que houve."""
    try:
        folder = data_dir()
        folder.mkdir(parents=True, exist_ok=True)
        with open(folder / "erro.log", "a", encoding="utf-8") as fh:
            fh.write(f"\n--- {datetime.now():%Y-%m-%d %H:%M:%S} ---\n{traceback.format_exc()}")
    except OSError:
        pass


class App(ctk.CTk):
    def __init__(self) -> None:
        ctk.set_appearance_mode("dark")
        super().__init__()
        self.ctl = Controller()
        self.analysis: Analysis | None = None
        self.title(APP_NAME)
        self.geometry("1040x780")
        self.minsize(920, 660)
        self.after(250, self._set_icon)  # o CTk põe o ícone dele aos 200 ms; este vem depois

        self._track_ids = {label: tid for tid, label in self.ctl.tracks()}
        self._symptom_ids = {name: sid for sid, name in self.ctl.symptom_options()}
        self._car_ids: dict[str, str] = {}
        self._cond_ids: dict[str, str] = {}
        self._diag_cond_ids = {"Seco": "dry", "Chuva": "wet"}

        first_track = list(self._track_ids)[0]
        self.cat_var = tk.StringVar(value=self.ctl.categories()[0])
        self.car_var = tk.StringVar(value=NO_SETUP)
        self.gen_track_var = tk.StringVar(value=first_track)
        self.gen_cond_var = tk.StringVar(value=NO_SETUP)
        self.diag_track_var = tk.StringVar(value=first_track)
        self.diag_cond_var = tk.StringVar(value="Seco")
        self.base_var = tk.StringVar(value=NO_SETUP)
        self.symptom_var = tk.StringVar(value=self.ctl.symptom_options()[0][1])
        self.allow_inferred = tk.BooleanVar(value=False)
        self.dir_var = tk.StringVar(value=self.ctl.settings_dir)
        self.template_var = tk.StringVar(value=self.ctl.name_template)
        self._setup_names: dict[str, str] = {}

        self._build_header()
        self.body = ctk.CTkFrame(self, fg_color="transparent")
        self.body.pack(fill="both", expand=True)
        self.tabs = ctk.CTkTabview(
            self.body, segmented_button_selected_color=ACCENT,
            segmented_button_selected_hover_color=ACCENT_HOVER, command=self._on_tab,
        )
        for name in ("Gerar setup", "Diagnóstico", "Engenheiro"):
            self.tabs.add(name)
        self._build_generate(self.tabs.tab("Gerar setup"))
        self._build_diagnosis(self.tabs.tab("Diagnóstico"))
        self._build_clair(self.tabs.tab("Engenheiro"))
        self.settings_page = ctk.CTkScrollableFrame(self.body, fg_color="transparent")
        self._build_settings(self.settings_page)
        self.status = ctk.CTkLabel(self, text="", anchor="w", text_color=MUTED)
        self.status.pack(fill="x", padx=20, pady=(0, 10))

        self._settings_open = False
        self.tabs.pack(fill="both", expand=True, padx=16, pady=(4, 8))
        self._on_category(self.cat_var.get())
        self.refresh_setups()
        if self.ctl.cfg.voice_enabled:
            self.ctl.voice_start()
        if not self.ctl.is_configured():
            self.toggle_settings()
            self._say("Comece informando a pasta de setups do LMU.")

    # ---- ajudantes -----------------------------------------------------------
    def _set_icon(self) -> None:
        if os.name == "nt" and ICON.exists():
            try:
                self.iconbitmap(str(ICON))
            except tk.TclError:
                pass

    def report_callback_exception(self, exc, val, tb) -> None:  # noqa: N802 (nome do Tk)
        log_exception()
        messagebox.showerror(APP_NAME, f"Algo deu errado: {val}\n\nDetalhes em {data_dir() / 'erro.log'}")

    def _say(self, text: str, color: str = MUTED) -> None:
        self.status.configure(text=text, text_color=color)

    def _set_text(self, box: ctk.CTkTextbox, text: str) -> None:
        box.configure(state="normal")
        box.delete("1.0", "end")
        box.insert("end", text)
        box.configure(state="disabled")

    def _menu(self, parent, var, values, width=130, command=None) -> ctk.CTkOptionMenu:
        return ctk.CTkOptionMenu(
            parent, values=values, variable=var, width=width, fg_color=ACCENT,
            button_color=ACCENT_HOVER, command=command,
        )

    def _refresh_tracks(self) -> None:
        """Relê as pistas (inclui pastas novas criadas no jogo depois que o app abriu)."""
        ids = {label: tid for tid, label in self.ctl.tracks()}
        if ids == self._track_ids:
            return
        self._track_ids = ids
        values = list(ids)
        for menu, var in ((self.gen_track_menu, self.gen_track_var), (self.diag_track_menu, self.diag_track_var)):
            menu.configure(values=values)
            if var.get() not in ids:
                var.set(values[0])

    def _on_tab(self) -> None:
        try:
            self._refresh_tracks()
        except Exception:
            pass  # atualizar a lista nunca pode atrapalhar a troca de aba

    # ---- cabeçalho (com a engrenagem) ----------------------------------------
    def _build_header(self) -> None:
        head = ctk.CTkFrame(self, fg_color="transparent")
        head.pack(fill="x", padx=20, pady=(16, 4))
        self.gear = ctk.CTkButton(
            head, text="\u2699", width=40, height=36, font=ctk.CTkFont(size=22),
            fg_color=CARD, hover_color=ACCENT_HOVER, command=self.toggle_settings,
        )
        self.gear.pack(side="right")
        ctk.CTkLabel(head, text=APP_NAME, font=ctk.CTkFont(size=24, weight="bold")).pack(anchor="w")
        ctk.CTkLabel(
            head, text="Qualquer carro do jogo  \u00b7  gera sempre corrida e qualy", text_color=MUTED,
        ).pack(anchor="w")

    def toggle_settings(self) -> None:
        self._settings_open = not self._settings_open
        if self._settings_open:
            self.tabs.pack_forget()
            self.settings_page.pack(fill="both", expand=True, padx=16, pady=(4, 8))
            self.gear.configure(text="\u2715  Voltar", width=96, fg_color=ACCENT)
            self._refresh_folder_info()
        else:
            self.settings_page.pack_forget()
            self.tabs.pack(fill="both", expand=True, padx=16, pady=(4, 8))
            self.gear.configure(text="\u2699", width=40, fg_color=CARD)

    # ---- aba Engenheiro (Clair) -----------------------------------------------
    def _build_clair(self, tab: ctk.CTkFrame) -> None:
        ctk.CTkLabel(
            tab, anchor="w", justify="left", text_color=MUTED, wraplength=WRAP,
            text="Pergunte durante a prova: quantas voltas faltam, quanto abastecer, se o combustível dá "
                 "até o fim, quanto tempo falta, consumo. As respostas são calculadas com a telemetria do "
                 "jogo, sem IA e sem internet. A média vem das voltas limpas (sem box, amarela ou "
                 "reabastecimento), então ele precisa de 2 voltas limpas para responder sobre combustível.",
        ).pack(fill="x", padx=4, pady=(8, 6))
        self.clair_status_label = ctk.CTkLabel(tab, anchor="w", text_color=MUTED, text="")
        self.clair_status_label.pack(fill="x", padx=4, pady=(0, 6))
        row = ctk.CTkFrame(tab, fg_color="transparent")
        row.pack(fill="x", padx=2, pady=4)
        self.clair_entry = ctk.CTkEntry(row, width=520, placeholder_text="ex.: quantos litros preciso abastecer?")
        self.clair_entry.pack(side="left")
        self.clair_entry.bind("<Return>", lambda _e: self.clair_ask())
        ctk.CTkButton(row, text="Perguntar", fg_color=ACCENT, hover_color=ACCENT_HOVER,
                      command=self.clair_ask).pack(side="left", padx=8)
        quick = ctk.CTkFrame(tab, fg_color="transparent")
        quick.pack(fill="x", padx=2, pady=4)
        ctk.CTkButton(quick, text="Ver dados lidos", width=130, fg_color=CARD, hover_color=ACCENT_HOVER,
                      command=self.clair_data).pack(side="right", padx=(0, 8))
        ctk.CTkButton(quick, text="Nova corrida (zerar)", width=150, fg_color="#5a2a2a", hover_color="#7a3a3a",
                      command=self.clair_reset).pack(side="right")
        for label, text in (("Voltas", "quantas voltas faltam"), ("Abastecer", "quanto devo abastecer"),
                            ("Dá pra chegar?", "dá pra chegar com o combustível"), ("Tempo", "quanto tempo falta")):
            ctk.CTkButton(quick, text=label, width=110, fg_color=CARD, hover_color=ACCENT_HOVER,
                          command=lambda t=text: self.clair_ask(t)).pack(side="left", padx=(0, 8))
        self.clair_answer = ctk.CTkLabel(tab, anchor="w", justify="left", wraplength=WRAP, text="",
                                        font=ctk.CTkFont(size=18))
        self.clair_answer.pack(fill="x", padx=4, pady=14)
        self.after(2000, self._tick_clair)

    def clair_data(self) -> None:
        report = self.ctl.clair_data_report()
        self.clair_answer.configure(text=report.text)
        self._say("Dados do jogo" if report.ok else report.lines[0], GOOD if report.ok else BAD)

    def clair_reset(self) -> None:
        self._say(self.ctl.clair_reset(), GOOD)

    def clair_ask(self, text: str | None = None) -> None:
        question = text if text is not None else self.clair_entry.get()
        self.clair_answer.configure(text=self.ctl.clair_ask(question))
        self._refresh_clair_status()

    def _refresh_clair_status(self) -> None:
        self.clair_status_label.configure(text=self.ctl.clair_status())

    def _tick_clair(self) -> None:
        # só atualiza a linha de status quando a aba está à vista (custo desprezível)
        try:
            if self.tabs.get() == "Engenheiro" and not self._settings_open:
                self._refresh_clair_status()
        except Exception:
            pass
        self.after(2000, self._tick_clair)

    # ---- aba Gerar setup -----------------------------------------------------
    def _build_generate(self, tab: ctk.CTkFrame) -> None:
        bar = ctk.CTkFrame(tab, fg_color=CARD, corner_radius=10)
        bar.pack(fill="x", padx=2, pady=(6, 4))
        row1 = ctk.CTkFrame(bar, fg_color="transparent")
        row1.pack(fill="x", padx=14, pady=(10, 4))
        ctk.CTkLabel(row1, text="Categoria", width=70, anchor="w").pack(side="left")
        self._menu(row1, self.cat_var, self.ctl.categories(), 120, self._on_category).pack(side="left")
        ctk.CTkLabel(row1, text="Carro").pack(side="left", padx=(18, 6))
        self.car_menu = self._menu(row1, self.car_var, [NO_SETUP], 380, self._on_car)
        self.car_menu.pack(side="left")
        row2 = ctk.CTkFrame(bar, fg_color="transparent")
        row2.pack(fill="x", padx=14, pady=(4, 10))
        ctk.CTkLabel(row2, text="Pista", width=70, anchor="w").pack(side="left")
        self.gen_track_menu = self._menu(row2, self.gen_track_var, list(self._track_ids), 190,
                                         lambda _v: self._refresh_gen())
        self.gen_track_menu.pack(side="left")
        ctk.CTkLabel(row2, text="Condição").pack(side="left", padx=(18, 6))
        self.gen_cond_menu = self._menu(row2, self.gen_cond_var, [NO_SETUP], 120,
                                        lambda _v: self._refresh_gen())
        self.gen_cond_menu.pack(side="left")
        self.folder_label = ctk.CTkLabel(row2, text="", text_color=MUTED)
        self.folder_label.pack(side="left", padx=18)

        self.gen_info = ctk.CTkLabel(tab, anchor="w", justify="left", text_color=MUTED, wraplength=WRAP, text="")
        self.gen_info.pack(fill="x", padx=4, pady=(6, 2))
        self.preview = ctk.CTkLabel(tab, anchor="w", justify="left", text="")
        self.preview.pack(fill="x", padx=4, pady=4)
        self.tips = ctk.CTkLabel(tab, anchor="w", justify="left", text_color=MUTED, wraplength=WRAP, text="")
        self.tips.pack(fill="x", padx=4, pady=(0, 4))
        btns = ctk.CTkFrame(tab, fg_color="transparent")
        btns.pack(fill="x", padx=4, pady=6)
        self.gen_btn = ctk.CTkButton(
            btns, text="Gerar corrida + qualy", fg_color=ACCENT, hover_color=ACCENT_HOVER,
            height=38, command=self.generate,
        )
        self.gen_btn.pack(side="left")
        self.teach_btn = ctk.CTkButton(
            btns, text="Ensinar com um setup meu\u2026", height=38, fg_color="transparent", border_width=1,
            command=self.teach,
        )
        self.teach_btn.pack(side="left", padx=10)
        ai_row = ctk.CTkFrame(tab, fg_color="transparent")
        ai_row.pack(fill="x", padx=4, pady=(0, 6))
        self.brief_entry = ctk.CTkEntry(
            ai_row, placeholder_text="Opcional: peça à IA (ex.: mais estável na frenagem, pista com muito zebra)")
        self.brief_entry.pack(side="left", fill="x", expand=True)
        self.gen_ai_btn = ctk.CTkButton(ai_row, text="Gerar com IA", width=130, fg_color="#33334a",
                                        hover_color=ACCENT_HOVER, command=self.generate_ai)
        self.gen_ai_btn.pack(side="left", padx=(8, 0))
        self.test_ai_btn = ctk.CTkButton(ai_row, text="Testar IA", width=90, fg_color="transparent", border_width=1,
                                         command=self.test_ai)
        self.test_ai_btn.pack(side="left", padx=(8, 0))
        self.gen_log = ctk.CTkTextbox(tab, wrap="word", font=ctk.CTkFont(family="Consolas", size=12))
        self.gen_log.pack(fill="both", expand=True, pady=(4, 0))
        self.gen_log.configure(state="disabled")

    def _car_id(self) -> str | None:
        return self._car_ids.get(self.car_var.get())

    def _on_category(self, category: str) -> None:
        cars = self.ctl.cars_in(category)
        self._car_ids = {c.menu_label: c.id for c in cars}
        labels = list(self._car_ids) or [NO_SETUP]
        self.car_menu.configure(values=labels)
        self.car_var.set(labels[0])
        self._on_car(labels[0])

    def _on_car(self, _value: str) -> None:
        car = self._car_id()
        conds = self.ctl.conditions(car) if car else []
        self._cond_ids = {label: cid for cid, label in conds}
        labels = list(self._cond_ids) or [NO_SETUP]
        self.gen_cond_menu.configure(values=labels)
        if self.gen_cond_var.get() not in labels:
            self.gen_cond_var.set(labels[0])
        self._refresh_gen()

    def _refresh_gen(self) -> None:
        car, cond = self._car_id(), self._cond_ids.get(self.gen_cond_var.get())
        track = self._track_ids[self.gen_track_var.get()]
        self.folder_label.configure(text=f"pasta: {self.ctl.folder_for(track)}" if self.ctl.is_configured() else "")
        ready = car is not None and cond is not None
        self.tips.configure(text=self.ctl.track_tips(track))
        self.gen_btn.configure(state="normal" if ready else "disabled")
        if hasattr(self, "tpl_preview"):
            self._refresh_tpl_preview()
        if not ready:
            self.gen_info.configure(
                text="O app ainda não tem um setup de referência deste carro. Use 'Ensinar com um setup meu' "
                     "e escolha um setup de corrida dele; a partir daí o carro fica liberado.",
                text_color=WARN,
            )
            self.preview.configure(text="")
            return
        self.gen_info.configure(
            text="Não precisa de setup base: o app parte do setup de referência do carro, aplica as regras da "
                 "pista e da condição e grava dois arquivos na pasta do LMU, um de corrida e um de qualy.",
            text_color=MUTED,
        )
        names, err = self.ctl.preview_names(self.ctl.name_template, car, track, cond)
        if names:
            self.preview.configure(
                text="Nomes que serão gravados:\n" + "\n".join(f"   {k}: {v}" for k, v in names.items()),
                text_color="white",
            )
        else:
            self.preview.configure(text=f"Padrão de nome inválido: {err}", text_color=BAD)

    def generate(self) -> None:
        car, cond = self._car_id(), self._cond_ids.get(self.gen_cond_var.get())
        if car is None or cond is None:
            return
        report = self.ctl.generate(car, self._track_ids[self.gen_track_var.get()], cond)
        self._set_text(self.gen_log, report.text)
        if report.ok:
            self.refresh_setups()
        self._say("Setups gravados na pasta do LMU." if report.ok else "Não gravei nada.",
                  GOOD if report.ok else BAD)

    def test_ai(self) -> None:
        self.test_ai_btn.configure(state="disabled", text="Testando\u2026")
        self._say("Testando a IA (até 80 s)\u2026")

        def work() -> None:
            try:
                report = self.ctl.test_ai()
            except Exception as exc:
                log_exception()
                report = Report(False, [f"Erro inesperado: {exc}"])
            self.after(0, lambda: self._finish_test_ai(report))

        threading.Thread(target=work, daemon=True).start()

    def _finish_test_ai(self, report) -> None:
        self.test_ai_btn.configure(state="normal", text="Testar IA")
        self._set_text(self.gen_log, report.text)
        self._say("IA respondeu." if report.ok else "A IA não respondeu: veja o motivo abaixo.", GOOD if report.ok else BAD)

    def generate_ai(self) -> None:
        car, cond = self._car_id(), self._cond_ids.get(self.gen_cond_var.get())
        if car is None or cond is None:
            self._say("Escolha o carro e a condição antes de gerar.", WARN)
            return
        if not self.ctl.ai_available():
            self._say("Falta a chave da IA: engrenagem > IA.", WARN)
            return
        brief = self.brief_entry.get().strip()
        track = self._track_ids[self.gen_track_var.get()]
        self.gen_ai_btn.configure(state="disabled", text="Pensando\u2026")
        self._say("A IA está refinando o setup (pode levar um minuto)\u2026")

        def work() -> None:
            try:
                report = self.ctl.generate_ai(car, track, cond, brief)
            except Exception as exc:  # a thread não pode derrubar o app em silêncio
                log_exception()
                report = Report(False, [f"Erro inesperado: {exc}"])
            self.after(0, lambda: self._finish_generate_ai(report))

        threading.Thread(target=work, daemon=True).start()

    def _finish_generate_ai(self, report) -> None:
        self.gen_ai_btn.configure(state="normal", text="Gerar com IA")
        self._set_text(self.gen_log, report.text)
        if report.ok:
            self.refresh_setups()
        self._say("Setups com IA gravados na pasta do LMU." if report.ok else "Não gravei nada.",
                  GOOD if report.ok else BAD)

    def teach(self) -> None:
        car = self._car_id()
        if car is None:
            return
        picked = filedialog.askopenfilename(
            title="Escolha um setup de corrida deste carro", filetypes=[("Setup do LMU", "*.svm")],
        )
        if not picked:
            return
        report = self.ctl.teach(car, picked, "dry")
        self._set_text(self.gen_log, report.text)
        if report.ok:
            self._on_category(self.cat_var.get())
        self._say("Carro liberado." if report.ok else "Não consegui usar esse arquivo.",
                  GOOD if report.ok else BAD)

    # ---- aba Diagnóstico -----------------------------------------------------
    def _build_diagnosis(self, tab: ctk.CTkFrame) -> None:
        bar = ctk.CTkFrame(tab, fg_color=CARD, corner_radius=10)
        bar.pack(fill="x", padx=2, pady=(6, 4))
        ctk.CTkLabel(bar, text="Pista").pack(side="left", padx=(14, 6), pady=10)
        self.diag_track_menu = self._menu(bar, self.diag_track_var, list(self._track_ids), 150,
                                          lambda _v: self.refresh_setups())
        self.diag_track_menu.pack(side="left")
        ctk.CTkLabel(bar, text="Condição").pack(side="left", padx=(14, 6))
        self._menu(bar, self.diag_cond_var, list(self._diag_cond_ids), 100).pack(side="left")
        ctk.CTkLabel(bar, text="Setup").pack(side="left", padx=(14, 6))
        self.base_menu = self._menu(bar, self.base_var, [NO_SETUP], 360)
        self.base_menu.pack(side="left")
        ctk.CTkButton(
            bar, text="Atualizar", width=80, fg_color="transparent", border_width=1,
            command=self.refresh_setups,
        ).pack(side="left", padx=10)
        ctk.CTkLabel(
            tab, anchor="w", text_color=MUTED,
            text="O carro é reconhecido pelo próprio setup escolhido: não precisa informar.",
        ).pack(fill="x", padx=4, pady=(2, 0))
        top = ctk.CTkFrame(tab, fg_color="transparent")
        top.pack(fill="x", pady=(4, 2))
        ctk.CTkLabel(top, text="O que você sente?").pack(side="left", padx=(4, 8))
        ctk.CTkOptionMenu(
            top, values=list(self._symptom_ids), variable=self.symptom_var, width=380,
            fg_color=ACCENT, button_color=ACCENT_HOVER,
        ).pack(side="left")
        ctk.CTkButton(
            top, text="Analisar", width=110, fg_color=ACCENT, hover_color=ACCENT_HOVER,
            command=self.analyze,
        ).pack(side="right", padx=4)
        self.ai_btn = ctk.CTkButton(
            top, text="Analisar com IA", width=140, fg_color="transparent", border_width=1,
            command=self.analyze_ai,
        )
        self.ai_btn.pack(side="right", padx=4)
        free = ctk.CTkFrame(tab, fg_color="transparent")
        free.pack(fill="x", pady=2)
        ctk.CTkLabel(free, text="ou descreva").pack(side="left", padx=(4, 8))
        # Sem textvariable: o customtkinter não mostra o placeholder quando há uma.
        self.free_entry = ctk.CTkEntry(
            free, width=560,
            placeholder_text='ex.: "sai de frente na entrada" ou "trava muito os freios"',
        )
        self.free_entry.pack(side="left")
        self.free_entry.bind("<Return>", lambda _e: self.analyze())
        ctk.CTkSwitch(
            free, text="Permitir suposições", variable=self.allow_inferred, progress_color=ACCENT,
        ).pack(side="right", padx=8)
        ctk.CTkLabel(
            tab, anchor="w", text_color=MUTED,
            text="Mude uma coisa por vez, teste no jogo e analise de novo. As sugestões vêm em ordem de prioridade.",
        ).pack(fill="x", padx=4, pady=(6, 2))
        self.cards = ctk.CTkScrollableFrame(tab, fg_color="transparent")
        self.cards.pack(fill="both", expand=True)
        self.diag_log = ctk.CTkTextbox(tab, height=120, wrap="word", font=ctk.CTkFont(family="Consolas", size=12))
        self.diag_log.pack(fill="x", pady=(6, 0))
        self.diag_log.configure(state="disabled")

    def analyze_ai(self) -> None:
        """Chama a IA em segundo plano para a janela não travar; o resultado volta pela fila do Tk."""
        base = self._base()
        if base is None:
            self._say("Escolha um setup da pasta da pista.", WARN)
            return
        text = self.free_entry.get().strip()
        if not text:
            self._say("Para usar a IA, descreva o problema com suas palavras no campo de texto.", WARN)
            return
        if not self.ctl.ai_available():
            self._say("Falta a chave da IA: engrenagem > IA.", WARN)
            return
        track = self._track_ids[self.diag_track_var.get()]
        cond = self._diag_cond_ids[self.diag_cond_var.get()]
        allow = self.allow_inferred.get()
        self.ai_btn.configure(state="disabled", text="Pensando\u2026")
        self._say("A IA está analisando\u2026")

        def work() -> None:
            try:
                result = self.ctl.analyze_ai(text, track, cond, base, allow)
            except Exception as exc:  # a thread não pode derrubar o app em silêncio
                log_exception()
                result = Analysis(False, f"Erro inesperado: {exc}")
            self.after(0, lambda: self._finish_ai(result))

        threading.Thread(target=work, daemon=True).start()

    def _finish_ai(self, a: Analysis) -> None:
        self.ai_btn.configure(state="normal", text="Analisar com IA")
        self.analysis = a if a.ok else None
        self._render_analysis(a)
        self._set_text(self.diag_log, "")
        if a.ok:
            self._say(f"IA: {len(a.suggestions)} sugestão(ões).", GOOD)
        else:
            self._say(a.message, WARN)

    def refresh_setups(self) -> None:
        items, err = self.ctl.setups(self._track_ids[self.diag_track_var.get()])
        self._setup_names = {i.label: i.name for i in items}
        labels = list(self._setup_names) or [NO_SETUP]
        self.base_menu.configure(values=labels)
        if self.base_var.get() not in labels:
            self.base_var.set(labels[0])
        if hasattr(self, "gen_btn"):
            self._refresh_gen()

    def _base(self) -> str | None:
        return self._setup_names.get(self.base_var.get())

    def analyze(self) -> None:
        base = self._base()
        if base is None:
            self._say("Escolha um setup da pasta da pista (configure a pasta na engrenagem se a lista estiver vazia).", WARN)
            return
        text = self.free_entry.get().strip() or self._symptom_ids[self.symptom_var.get()]
        track = self._track_ids[self.diag_track_var.get()]
        a = self.ctl.analyze(text, track, self._diag_cond_ids[self.diag_cond_var.get()], base, self.allow_inferred.get())
        self.analysis = a if a.ok else None
        self._render_analysis(a)
        self._set_text(self.diag_log, "")
        self._say(f"{len(a.suggestions)} sugestão(ões)." if a.ok else a.message, GOOD if a.ok else WARN)

    def _clear_cards(self) -> None:
        for child in list(self.cards.winfo_children()):
            child.destroy()

    def _render_analysis(self, a: Analysis) -> None:
        self._clear_cards()
        if not a.ok:
            ctk.CTkLabel(self.cards, text=a.message, text_color=WARN, anchor="w").pack(fill="x", pady=4)
            for sid, name in a.candidates:
                ctk.CTkButton(
                    self.cards, text=name, anchor="w", fg_color=CARD, hover_color=ACCENT_HOVER,
                    command=lambda s=sid: self._pick_candidate(s),
                ).pack(fill="x", pady=2)
            return
        ctk.CTkLabel(
            self.cards, text=f"{a.symptom_name}   ·   {a.car_name}   ·   base: {a.base_name}",
            font=ctk.CTkFont(size=15, weight="bold"), anchor="w",
        ).pack(fill="x", pady=(2, 6))
        if a.ai_note:
            ctk.CTkLabel(
                self.cards, text=f"IA: {a.ai_note}", anchor="w", justify="left", wraplength=WRAP,
            ).pack(fill="x", pady=(0, 6))
        if a.ai_used and not a.suggestions:
            ctk.CTkLabel(self.cards, text="A IA não propôs mudança de setup.", text_color=MUTED, anchor="w").pack(fill="x")
        for s in a.suggestions:
            self._card(s)

    def _pick_candidate(self, symptom_id: str) -> None:
        self.free_entry.delete(0, "end")
        self.free_entry.insert(0, symptom_id)
        self.analyze()

    def _card(self, s) -> None:
        card = ctk.CTkFrame(self.cards, fg_color=CARD, corner_radius=10)
        card.pack(fill="x", pady=5, padx=2)
        head = ctk.CTkFrame(card, fg_color="transparent")
        head.pack(fill="x", padx=12, pady=(10, 2))
        ctk.CTkLabel(
            head, text=f"{s.rank}. {s.intent}", font=ctk.CTkFont(size=14, weight="bold"), anchor="w",
        ).pack(side="left")
        label, color = STATUS_STYLE[s.status]
        ctk.CTkLabel(
            head, text=f" {label} ", fg_color=color, text_color="white", corner_radius=6,
        ).pack(side="right")
        lines = [(f"Por quê: {s.why}  (fonte: {s.source})", None)]
        for t in s.targets:
            if t.new is not None:
                extra = f"  ({t.label})" if t.label else ""
                lines.append((f"Mudança: {t.section}.{t.key}: {t.old} → {t.new}{extra}", ACCENT))
        if s.reason:
            lines.append((f"Motivo: {s.reason}", WARN))
        for w in s.warnings:
            lines.append((f"Aviso: {w}", MUTED))
        lines.append((f"Confirme com: {s.confirm_with}", MUTED))
        for text, color in lines:
            kw = {"text_color": color} if color else {}
            ctk.CTkLabel(card, text=text, anchor="w", justify="left", wraplength=WRAP, **kw).pack(
                fill="x", padx=12, pady=1
            )
        if s.status == "auto":
            ctk.CTkButton(
                card, text="Aplicar esta mudança (gera corrida e qualy)", fg_color=ACCENT,
                hover_color=ACCENT_HOVER, command=lambda r=s.rank: self.apply(r),
            ).pack(anchor="e", padx=12, pady=(6, 10))
        else:
            ctk.CTkFrame(card, height=6, fg_color="transparent").pack()

    def apply(self, rank: int) -> None:
        if self.analysis is None:
            return
        report = self.ctl.apply(self.analysis, rank)
        self._set_text(self.diag_log, report.text)
        if report.ok:
            self.refresh_setups()  # os arquivos novos entram na lista; depois o aviso de sucesso
        self._say("Setups gravados na pasta do LMU." if report.ok else "Não gravei nada.",
                  GOOD if report.ok else BAD)

    # ---- configurações (engrenagem) ------------------------------------------
    def _section(self, parent: ctk.CTkFrame, title: str) -> ctk.CTkFrame:
        frame = ctk.CTkFrame(parent, fg_color=CARD, corner_radius=10)
        frame.pack(fill="x", padx=4, pady=6)
        ctk.CTkLabel(frame, text=title, font=ctk.CTkFont(size=14, weight="bold"), anchor="w").pack(
            fill="x", padx=12, pady=(10, 4)
        )
        return frame

    def _build_settings(self, page: ctk.CTkFrame) -> None:
        box = self._section(page, "Pasta de setups do LMU")
        ctk.CTkLabel(
            box, anchor="w", justify="left", text_color=MUTED, wraplength=WRAP,
            text="Informe só a pasta que contém as pastas das pistas (em geral Le Mans Ultimate > UserData > "
                 "player > Settings). O app descobre sozinho a pasta de cada pista pelo nome dela e cria a "
                 "pasta se ela ainda não existir.",
        ).pack(fill="x", padx=12)
        row = ctk.CTkFrame(box, fg_color="transparent")
        row.pack(fill="x", padx=12, pady=6)
        ctk.CTkEntry(row, textvariable=self.dir_var, width=640).pack(side="left")
        ctk.CTkButton(row, text="Procurar\u2026", width=90, command=self.browse).pack(side="left", padx=8)
        ctk.CTkButton(
            row, text="Salvar", width=90, fg_color=ACCENT, hover_color=ACCENT_HOVER, command=self.save_settings,
        ).pack(side="left")
        self.folder_info = ctk.CTkLabel(box, text="", anchor="w", text_color=MUTED)
        self.folder_info.pack(fill="x", padx=12, pady=(0, 10))

        box = self._section(page, "Nome dos arquivos gerados")
        ctk.CTkLabel(
            box, anchor="w", justify="left", text_color=MUTED, wraplength=WRAP,
            text="Variáveis: {carro} {pista} {condicao} {sessao} {data} {versao}. O padrão precisa ter {sessao}, "
                 "senão corrida e qualy teriam o mesmo nome. Nunca sobrescreve: se o nome existir, grava _v2.",
        ).pack(fill="x", padx=12)
        row = ctk.CTkFrame(box, fg_color="transparent")
        row.pack(fill="x", padx=12, pady=6)
        ctk.CTkEntry(row, textvariable=self.template_var, width=640).pack(side="left")
        ctk.CTkButton(
            row, text="Salvar", width=90, fg_color=ACCENT, hover_color=ACCENT_HOVER, command=self.save_settings,
        ).pack(side="left", padx=8)
        self.tpl_preview = ctk.CTkLabel(box, text="", anchor="w", justify="left", text_color=MUTED)
        self.tpl_preview.pack(fill="x", padx=12, pady=(0, 10))
        self.template_var.trace_add("write", lambda *_a: self._refresh_tpl_preview())
        self._refresh_tpl_preview()

        box = self._section(page, "IA (opcional)")
        ctk.CTkLabel(
            box, anchor="w", justify="left", text_color=MUTED, wraplength=WRAP,
            text="Com a chave de API, o botão 'Analisar com IA' entende o seu relato com palavras livres e "
                 "propõe ajustes. A IA só escolhe entre opções que o app conhece e o app confere cada uma "
                 "antes de gravar. Vai para a internet apenas: o seu relato, o nome do carro e da pista, e "
                 "os valores do setup escolhido. A chave fica salva em texto simples na pasta de dados do "
                 "app. Sem chave, o app funciona normalmente. Gemini: crie a chave grátis em "
                 "aistudio.google.com (menu 'Get API key').",
        ).pack(fill="x", padx=12)
        row = ctk.CTkFrame(box, fg_color="transparent")
        row.pack(fill="x", padx=12, pady=(6, 2))
        ctk.CTkLabel(row, text="Provedor", width=60, anchor="w").pack(side="left")
        self._providers = {label: pid for pid, label in PROVIDERS.items()}
        self.ai_provider_menu = ctk.CTkOptionMenu(
            row, values=list(self._providers), width=220, command=self._provider_changed,
        )
        self.ai_provider_menu.pack(side="left")
        self.ai_provider_menu.set(PROVIDERS[self.ctl.cfg.ai_provider])
        row = ctk.CTkFrame(box, fg_color="transparent")
        row.pack(fill="x", padx=12, pady=(2, 2))
        ctk.CTkLabel(row, text="Chave", width=60, anchor="w").pack(side="left")
        self.ai_key_entry = ctk.CTkEntry(row, width=520, show="*")
        self.ai_key_entry.pack(side="left")
        row = ctk.CTkFrame(box, fg_color="transparent")
        row.pack(fill="x", padx=12, pady=(2, 8))
        ctk.CTkLabel(row, text="Modelo", width=60, anchor="w").pack(side="left")
        self.ai_model_entry = ctk.CTkEntry(row, width=260, placeholder_text="deixe vazio para o padrão")
        self.ai_model_entry.pack(side="left")
        ctk.CTkButton(
            row, text="Salvar", width=90, fg_color=ACCENT, hover_color=ACCENT_HOVER, command=self.save_ai,
        ).pack(side="left", padx=8)
        self._fill_ai_fields(self.ctl.cfg.ai_provider)

        box = self._section(page, "Voz da Clair (segure um botão do volante e fale)")
        ctk.CTkLabel(
            box, anchor="w", justify="left", text_color=MUTED, wraplength=WRAP,
            text="Funciona offline, depois de baixar o modelo de voz (31 MB, uma vez). Fora do botão o app "
                 "não grava nem reconhece nada, então quase não usa CPU. Durante a prova o retorno é por "
                 "som: um bipe ao começar a ouvir, outro ao soltar e a resposta falada no fone. O que ela "
                 "entendeu fica no arquivo voz.log, na pasta de dados do app. Fale perto do microfone do "
                 "headset, frases curtas: \"quantas voltas faltam\", \"quanto devo abastecer\", "
                 "\"dá pra chegar\", \"quanto tempo falta\".",
        ).pack(fill="x", padx=12)
        row = ctk.CTkFrame(box, fg_color="transparent")
        row.pack(fill="x", padx=12, pady=6)
        ctk.CTkButton(row, text="1. Baixar modelo de voz", fg_color=ACCENT, hover_color=ACCENT_HOVER,
                      command=self.voice_download).pack(side="left")
        ctk.CTkButton(row, text="2. Aprender botão do volante", fg_color=ACCENT, hover_color=ACCENT_HOVER,
                      command=self.voice_learn).pack(side="left", padx=8)
        ctk.CTkButton(row, text="3. Testar a voz no fone", fg_color="#33334a", hover_color=ACCENT_HOVER,
                      command=self.voice_test).pack(side="left")
        ctk.CTkButton(row, text="4. Diagnóstico completo", fg_color="#33334a", hover_color=ACCENT_HOVER,
                      command=self.voice_diagnose).pack(side="left", padx=8)
        row = ctk.CTkFrame(box, fg_color="transparent")
        row.pack(fill="x", padx=12, pady=(0, 6))
        ctk.CTkLabel(row, text="Voz da Clair:", text_color=MUTED).pack(side="left")
        self.tts_auto = "Automática (português)"
        self.tts_var = tk.StringVar(value=self.ctl.cfg.voice_tts or self.tts_auto)
        self.tts_menu = self._menu(row, self.tts_var, [self.tts_var.get()], 300, command=self.voice_choose)
        self.tts_menu.pack(side="left", padx=8)
        ctk.CTkButton(row, text="Atualizar vozes", width=130, fg_color="#33334a", hover_color=ACCENT_HOVER,
                      command=self.voice_refresh_list).pack(side="left")
        row = ctk.CTkFrame(box, fg_color="transparent")
        row.pack(fill="x", padx=12, pady=(0, 6))
        self.voice_on = tk.BooleanVar(value=self.ctl.cfg.voice_enabled)
        ctk.CTkSwitch(row, text="Ligar a voz da Clair", variable=self.voice_on,
                      command=self.voice_toggle).pack(side="left")
        self.voice_label = ctk.CTkLabel(box, text=self.ctl.voice_status(), anchor="w", justify="left",
                                        text_color=MUTED, wraplength=WRAP)
        self.voice_label.pack(fill="x", padx=12, pady=(0, 10))

        box = self._section(page, "Ensinar o app com os seus setups")
        ctk.CTkLabel(
            box, anchor="w", justify="left", text_color=MUTED, wraplength=WRAP,
            text="Aponte uma pasta com vários setups (pode ter subpastas). O app lê todos os de carros que "
                 "ele conhece e aprende quais valores cada índice de ajuste representa. Quanto mais setups, "
                 "menos ele precisa supor no diagnóstico. Os arquivos originais não são alterados.",
        ).pack(fill="x", padx=12)
        row = ctk.CTkFrame(box, fg_color="transparent")
        row.pack(fill="x", padx=12, pady=6)
        ctk.CTkButton(
            row, text="Escolher pasta de setups\u2026", fg_color=ACCENT, hover_color=ACCENT_HOVER,
            command=self.teach_folder,
        ).pack(side="left")
        self.teach_result = ctk.CTkLabel(box, text="", anchor="w", justify="left", text_color=MUTED, wraplength=WRAP)
        self.teach_result.pack(fill="x", padx=12, pady=(0, 10))

    def _fill_ai_fields(self, provider: str) -> None:
        cfg = self.ctl.cfg
        key, model = (cfg.ai_api_key, cfg.ai_model) if provider == "anthropic" else (cfg.ai_gemini_key, cfg.ai_gemini_model)
        for entry, value in ((self.ai_key_entry, key), (self.ai_model_entry, model)):
            entry.delete(0, "end")
            if value:
                entry.insert(0, value)

    def _provider_changed(self, label: str) -> None:
        # trocar de provedor mostra a chave e o modelo guardados desse provedor
        self.ctl.cfg.ai_provider = self._providers[label]
        self._fill_ai_fields(self.ctl.cfg.ai_provider)

    # ---- voz (ações demoradas rodam em thread para a janela não travar) ---------------------------
    def _voice_async(self, work, working: str) -> None:
        self.voice_label.configure(text=working, text_color=MUTED)

        def run():
            try:
                report = work()
            except Exception as exc:  # a thread não pode morrer em silêncio e deixar a tela "trabalhando"
                log_exception()
                report = Report(False, [f"Erro inesperado: {type(exc).__name__}: {exc}"])
            self.after(0, lambda: self._voice_done(report))

        threading.Thread(target=run, daemon=True).start()

    def _voice_done(self, report) -> None:
        self.voice_label.configure(text=f"{report.text}\n{self.ctl.voice_status()}",
                                   text_color=GOOD if report.ok else BAD)

    def voice_download(self) -> None:
        self._voice_async(
            lambda: self.ctl.voice_download(
                lambda t: self.after(0, lambda: self.voice_label.configure(text=t, text_color=MUTED))
            ),
            "Baixando o modelo de voz…",
        )

    def voice_learn(self) -> None:
        self._voice_async(self.ctl.voice_learn, "Aperte agora o botão do volante que será o 'falar' (10 s)…")

    def voice_refresh_list(self) -> None:
        self.voice_label.configure(text="Procurando as vozes instaladas no Windows…", text_color=MUTED)

        def work() -> None:
            try:
                voices = self.ctl.voice_list()
            except Exception:
                log_exception()
                voices = []
            self.after(0, lambda: self._voice_list_done(voices))

        threading.Thread(target=work, daemon=True).start()

    def _voice_list_done(self, voices: list[str]) -> None:
        values = [self.tts_auto, *voices]
        self.tts_menu.configure(values=values)
        if voices:
            self.voice_label.configure(
                text=f"{len(voices)} voz(es) encontrada(s). Escolha na lista: a Clair fala uma frase com a voz escolhida. "
                     "Para mais vozes: Configurações do Windows > Hora e idioma > Fala > Adicionar vozes.",
                text_color=GOOD)
        else:
            self.voice_label.configure(text="Não consegui listar as vozes do Windows (só funciona no Windows).", text_color=BAD)

    def voice_choose(self, label: str) -> None:
        self._voice_async(lambda: self.ctl.voice_choose(label), "Trocando a voz e testando…")

    def voice_diagnose(self) -> None:
        self._voice_async(
            lambda: self.ctl.voice_diagnose(
                lambda t: self.after(0, lambda: self.voice_label.configure(text=t, text_color=WARN))
            ),
            "Diagnóstico da voz: siga a instrução que aparecer…",
        )

    def voice_test(self) -> None:
        self._voice_async(self.ctl.voice_test, "Falando no fone…")

    def voice_toggle(self) -> None:
        self._voice_done(self.ctl.voice_save(self.voice_on.get()))

    def save_ai(self) -> None:
        r = self.ctl.save_ai(
            self.ai_key_entry.get(), self.ai_model_entry.get(), self._providers.get(self.ai_provider_menu.get(), self.ctl.cfg.ai_provider),
        )
        self._say(r.text, GOOD if r.ok else BAD)

    def teach_folder(self) -> None:
        picked = filedialog.askdirectory(title="Pasta com setups para o app aprender")
        if not picked:
            return
        report = self.ctl.teach_folder(picked)
        self.teach_result.configure(text=report.text, text_color=GOOD if report.ok else BAD)
        self._say("Aprendizado concluído." if report.ok else "Não consegui ler essa pasta.", GOOD if report.ok else BAD)

    def _refresh_folder_info(self) -> None:
        self.folder_info.configure(text=self.ctl.folder_summary() if self.ctl.is_configured() else "Pasta ainda não configurada.")

    def _refresh_tpl_preview(self) -> None:
        car = self._car_id()
        cond = self._cond_ids.get(self.gen_cond_var.get())
        if not car or not cond:
            self.tpl_preview.configure(text="", text_color=MUTED)
            return
        typed, err = self.ctl.preview_names(
            self.template_var.get(), car, self._track_ids[self.gen_track_var.get()], cond
        )
        if typed:
            self.tpl_preview.configure(text="   " + "\n   ".join(typed.values()), text_color=MUTED)
        else:
            self.tpl_preview.configure(text=f"   {err}", text_color=BAD)

    def browse(self) -> None:
        options = {"title": "Pasta de setups do LMU"}
        if self.dir_var.get():
            options["initialdir"] = self.dir_var.get()
        picked = filedialog.askdirectory(**options)
        if picked:
            self.dir_var.set(picked)

    def save_settings(self) -> None:
        r = self.ctl.save_settings(self.dir_var.get(), self.template_var.get())
        if r.ok:
            self._refresh_tracks()
            self._refresh_folder_info()
            self.refresh_setups()
        self._say(r.text, GOOD if r.ok else BAD)


def run() -> None:
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except (AttributeError, OSError):
        pass  # fora do Windows
    app = App()
    app.mainloop()
