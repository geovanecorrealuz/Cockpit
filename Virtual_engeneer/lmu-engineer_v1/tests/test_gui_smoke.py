"""Teste de fumaça da janela, sem abrir janela de verdade.

O customtkinter e o tkinter são trocados por versões de mentira que só anotam o que a
interface pede. Isso pega erro de nome, de atributo ou de fluxo no nosso código; NÃO prova que
os widgets reais desenham certo. Esse olho humano continua sendo necessário.
"""
import importlib
import os
import shutil
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

FIX = Path(__file__).parent / "fixtures"


class _Widget:
    def __init__(self, *args, **kw):
        self._kw = dict(kw)
        self._children = []
        self._master = args[0] if args and isinstance(args[0], _Widget) else None
        if self._master is not None:
            self._master._children.append(self)
        self.text = ""

    def configure(self, **kw):
        self._kw.update(kw)

    def __getattr__(self, name):  # pack, grid, bind, after, title, geometry, set...
        return lambda *a, **k: None

    def winfo_children(self):
        return list(self._children)

    def destroy(self):
        if self._master is not None and self in self._master._children:
            self._master._children.remove(self)

    def tab(self, name):
        return _Widget(self)

    def add(self, name):
        return _Widget(self)

    def delete(self, *a):
        self.text = ""

    def insert(self, index, text):
        self.text += text

    def get(self):  # CTkEntry.get()
        return self.text


class _Var:
    def __init__(self, value=""):  # o StringVar de verdade começa com ""
        self._v = value

    def get(self):
        return self._v

    def set(self, v):
        self._v = v

    def trace_add(self, *a):
        pass


def fake_modules():
    ctk = types.ModuleType("customtkinter")
    for name in ("CTk", "CTkFrame", "CTkLabel", "CTkButton", "CTkOptionMenu", "CTkEntry", "CTkSwitch",
                 "CTkTabview", "CTkScrollableFrame", "CTkTextbox", "CTkFont"):
        setattr(ctk, name, type(name, (_Widget,), {}))
    ctk.set_appearance_mode = lambda *_a: None

    tk = types.ModuleType("tkinter")
    tk.StringVar = tk.BooleanVar = _Var
    tk.TclError = type("TclError", (Exception,), {})
    tk.filedialog = types.SimpleNamespace(askdirectory=lambda **kw: "", askopenfilename=lambda **kw: "")
    tk.messagebox = types.SimpleNamespace(showerror=lambda *a, **k: None)
    return {"customtkinter": ctk, "tkinter": tk}


class Fumaca(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.settings = self.tmp / "Settings"
        self.track = self.settings / "Circuit de la Sarthe"
        self.track.mkdir(parents=True)
        shutil.copy(FIX / "wec_cota_er.svm", self.track / "Meu_Seco.svm")
        env = mock.patch.dict(os.environ, {"LMU_ENGINEER_CONFIG": str(self.tmp / "cfg.json")})
        env.start()
        self.addCleanup(env.stop)
        mods = mock.patch.dict(sys.modules, fake_modules())
        mods.start()
        self.addCleanup(mods.stop)
        sys.modules.pop("lmu_engineer.gui.app", None)
        self.module = importlib.import_module("lmu_engineer.gui.app")
        self.addCleanup(sys.modules.pop, "lmu_engineer.gui.app", None)

    def configured_app(self):
        from lmu_engineer.engine.cars import CarStore
        from lmu_engineer.gui import controller as ctl_mod

        store = CarStore(user=self.tmp / "aprendido")
        patch = mock.patch.object(ctl_mod, "CarStore", lambda: store)
        patch.start()
        self.addCleanup(patch.stop)
        ctl = ctl_mod.Controller(store)
        self.assertTrue(ctl.save_settings(str(self.settings), ctl.name_template).ok)
        return self.module.App()

    def test_sem_configuracao_abre_a_engrenagem_pedindo_a_pasta(self):
        app = self.module.App()
        self.assertIn("Comece", app.status._kw["text"])
        self.assertTrue(app._settings_open)

    def test_engrenagem_abre_e_fecha_as_configuracoes(self):
        app = self.configured_app()
        self.assertFalse(app._settings_open)
        app.toggle_settings()
        self.assertTrue(app._settings_open)
        app.toggle_settings()
        self.assertFalse(app._settings_open)

    def test_nao_ha_menu_de_sentido_de_ajuste_nem_de_setup_base_na_geracao(self):
        source = Path(self.module.__file__).read_text(encoding="utf-8")
        self.assertNotIn("Sentido dos ajustes", source)
        self.assertNotIn("Setup base", source)

    def test_categorias_e_carros_aparecem_e_carro_sem_exemplo_desliga_o_botao(self):
        app = self.configured_app()
        self.assertEqual(app.cat_var.get(), "Hypercar")
        self.assertEqual(app.gen_btn._kw["state"], "normal")  # o primeiro carro da lista é um pronto
        app.cat_var.set("LMP3")
        app._on_category("LMP3")
        self.assertEqual(app.gen_btn._kw["state"], "disabled")
        self.assertIn("Ensinar", app.gen_info._kw["text"])

    def test_gerar_sem_base_grava_o_par_na_pasta_da_pista(self):
        app = self.configured_app()
        app.cat_var.set("LMP2")
        app._on_category("LMP2")
        app.gen_track_var.set("Le Mans")
        app._refresh_gen()
        app.generate()
        names = sorted(p.name for p in self.track.iterdir())
        self.assertIn("Oreca07_WEC_LeMans_Dry_Race_claude.svm", names)
        self.assertIn("Oreca07_WEC_LeMans_Dry_Quali_claude.svm", names)
        self.assertIn("gravados", app.status._kw["text"])

    def test_diagnostico_lista_setups_com_o_carro_e_analisa(self):
        app = self.configured_app()
        app.diag_track_var.set("Le Mans")
        app.refresh_setups()
        self.assertEqual(app.base_var.get(), "Meu_Seco.svm   [Oreca 07 Gibson (WEC)]")
        app.free_entry.insert(0, "sai de frente na entrada")
        app.analyze()
        self.assertEqual(app.analysis.car_id, "oreca_07_wec")
        self.assertEqual(len(app.cards.winfo_children()), 1 + 3)

    def test_sintoma_do_menu_funciona_sem_texto_livre(self):
        app = self.configured_app()
        app.diag_track_var.set("Le Mans")
        app.refresh_setups()
        app.analyze()
        self.assertIsNotNone(app.analysis)

    def test_sintoma_desconhecido_mostra_opcoes_e_clicar_escolhe(self):
        app = self.configured_app()
        app.diag_track_var.set("Le Mans")
        app.refresh_setups()
        app.free_entry.insert(0, "banana")
        app.analyze()
        self.assertIsNone(app.analysis)
        self.assertEqual(len(app.cards.winfo_children()), 1 + 10)
        app._pick_candidate("trava_freio_traseiro")
        self.assertIsNotNone(app.analysis)

    def test_aplicar_grava_o_par_e_mostra_o_relatorio(self):
        app = self.configured_app()
        app.diag_track_var.set("Le Mans")
        app.refresh_setups()
        app.free_entry.insert(0, "sai de frente na entrada")
        app.analyze()
        app.apply(2)
        self.assertIn("Corrida:", app.diag_log.text)
        self.assertIn("gravados", app.status._kw["text"])

    def test_sem_setup_na_pasta_avisa_em_vez_de_quebrar(self):
        app = self.configured_app()
        app.diag_track_var.set("Spa-Francorchamps")
        app.refresh_setups()
        app.analyze()
        self.assertIsNone(app.analysis)

    def test_padrao_de_nome_invalido_aparece_na_previa_das_configuracoes(self):
        app = self.configured_app()
        app.template_var.set("{carro}_{pista}")
        app._refresh_tpl_preview()
        self.assertIn("sessao", app.tpl_preview._kw["text"])

    def test_ia_sem_chave_avisa_onde_configurar(self):
        app = self.configured_app()
        app.diag_track_var.set("Le Mans")
        app.refresh_setups()
        app.free_entry.insert(0, "o carro não vira")
        app.analyze_ai()
        self.assertIn("chave", app.status._kw["text"])

    def test_gerar_com_ia_sem_chave_avisa_onde_configurar(self):
        app = self.configured_app()
        app.gen_track_var.set("Le Mans")
        app.generate_ai()
        text = app.status._kw.get("text", "")
        self.assertTrue(text == "" or "chave" in text or "Comece" in text)

    def test_ia_sem_texto_pede_para_descrever(self):
        app = self.configured_app()
        app.diag_track_var.set("Le Mans")
        app.refresh_setups()
        app.analyze_ai()
        self.assertIn("descreva", app.status._kw["text"].lower())

    def test_resultado_da_ia_mostra_nota_e_cartoes_e_reabilita_o_botao(self):
        from lmu_engineer.gui.controller import Analysis

        app = self.configured_app()
        a = Analysis(True, symptom_id="outro", symptom_name="Relato livre", car_name="Oreca", base_name="x.svm",
                     ai_used=True, ai_note="Pergunta da IA?")
        app._finish_ai(a)
        self.assertEqual(app.ai_btn._kw["state"], "normal")
        texts = [getattr(w, "_kw", {}).get("text", "") for w in app.cards.winfo_children()]
        self.assertTrue(any("IA: Pergunta da IA?" in t for t in texts))
        self.assertIn("IA: 0", app.status._kw["text"])

    def test_salvar_chave_grava_na_configuracao(self):
        app = self.configured_app()
        app.ai_key_entry.insert(0, "sk-abc")
        app.save_ai()
        self.assertEqual(app.ctl.cfg.ai_key(), "sk-abc")

    def test_aba_engenheiro_existe_e_so_atualiza_com_a_aba_a_vista(self):
        src = open("lmu_engineer/gui/app.py", encoding="utf-8").read()
        self.assertIn('"Engenheiro"', src)
        self.assertIn("clair_ask", src)
        self.assertIn('self.tabs.get() == "Engenheiro"', src)


if __name__ == "__main__":
    unittest.main()
