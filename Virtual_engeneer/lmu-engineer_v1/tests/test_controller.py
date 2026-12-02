import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lmu_engineer.core.svm import SvmFile
from lmu_engineer.engine.cars import CarStore
from lmu_engineer.gui.controller import Controller

FIX = Path(__file__).parent / "fixtures"
READY = ["cadillac_v_series_r", "ferrari_499p", "ferrari_296_lmgt3_elms", "oreca_07_wec"]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.settings = self.tmp / "Settings"
        self.track = self.settings / "Circuit de la Sarthe"
        self.track.mkdir(parents=True)
        shutil.copy(FIX / "wec_cota_er.svm", self.track / "Meu_Seco.svm")
        shutil.copy(FIX / "ferrari_499p_bah_cr.svm", self.track / "499.svm")
        env = mock.patch.dict(os.environ, {"LMU_ENGINEER_CONFIG": str(self.tmp / "cfg.json")})
        env.start()
        self.addCleanup(env.stop)
        # semente e dados aprendidos do usuário ficam numa pasta de teste
        self.store = CarStore(user=self.tmp / "aprendido")
        self.c = Controller(self.store)

    def configure(self):
        self.assertTrue(self.c.save_settings(str(self.settings), self.c.name_template).ok)

    def names(self, folder=None):
        return sorted(p.name for p in (folder or self.track).iterdir())


class Configuracao(Base):
    def test_listas_dos_menus(self):
        self.assertEqual(self.c.categories()[:4], ["Hypercar", "LMP2", "LMP3", "LMGT3"])
        self.assertIn("lemans", [t for t, _ in self.c.tracks()])
        self.assertEqual(self.c.conditions("cadillac_v_series_r"), [("dry", "Seco"), ("wet", "Chuva")])
        self.assertEqual(self.c.conditions("ferrari_499p"), [("dry", "Seco")])
        self.assertEqual(self.c.conditions("porsche_963"), [])
        self.assertEqual(len(self.c.symptom_options()), 10)

    def test_lista_de_carros_tem_todas_as_categorias_e_marca_os_prontos(self):
        hyper = {c.id: c for c in self.c.cars_in("Hypercar")}
        self.assertTrue(hyper["ferrari_499p"].ready)
        self.assertFalse(hyper["porsche_963"].ready)
        self.assertIn("falta setup de exemplo", hyper["porsche_963"].menu_label)
        self.assertEqual(self.c.cars_in("Hypercar")[0].ready, True)  # prontos primeiro
        self.assertGreaterEqual(len(self.c.cars_in("LMGT3")), 10)

    def test_comeca_sem_configuracao(self):
        self.assertFalse(self.c.is_configured())
        self.assertEqual(self.c.setups("lemans")[0], [])

    def test_pasta_inexistente_ou_padrao_invalido_nao_salvam(self):
        self.assertFalse(self.c.save_settings(str(self.tmp / "nao_existe"), self.c.name_template).ok)
        self.assertFalse(self.c.save_settings(str(self.settings), "{carro}_{pista}").ok)
        self.assertFalse((self.tmp / "cfg.json").exists())

    def test_configuracao_persiste_entre_aberturas_do_app(self):
        self.configure()
        again = Controller(self.store)
        self.assertTrue(again.is_configured())
        self.assertIn("1 subpasta", again.folder_summary())

    def test_pasta_da_pista_e_achada_pelo_nome_e_a_que_falta_e_avisada(self):
        self.configure()
        self.assertEqual(self.c.folder_for("lemans"), "Circuit de la Sarthe")
        self.assertIn("será criada", self.c.folder_for("spa"))

    def test_lista_setups_de_qualquer_carro_dizendo_qual_e(self):
        self.configure()
        items, err = self.c.setups("lemans")
        self.assertIsNone(err)
        by_name = {i.name: i.car_name for i in items}
        self.assertEqual(by_name, {"Meu_Seco.svm": "Oreca 07 Gibson (WEC)", "499.svm": "Ferrari 499P"})

    def test_previa_dos_nomes_e_erro_de_padrao(self):
        prev, _ = self.c.preview_names("{pista}_{sessao}_{condicao}", "oreca_07_wec", "lemans", "wet")
        self.assertEqual(prev, {"Corrida": "LeMans_Race_Wet.svm", "Qualy": "LeMans_Quali_Wet.svm"})
        prev, err = self.c.preview_names("{pista}", "oreca_07_wec", "lemans", "wet")
        self.assertIsNone(prev)
        self.assertIn("{sessao}", err)


class PistasDasPastas(Base):
    def test_pasta_desconhecida_vira_pista_e_gera(self):
        self.configure()
        (self.settings / "Long Beach").mkdir()
        ids = dict(self.c.tracks())
        self.assertEqual(ids.get("dir:Long Beach"), "Long Beach")
        self.assertIn("spa", ids)  # as conhecidas continuam
        r = self.c.generate("ferrari_499p", "dir:Long Beach", "dry")
        self.assertTrue(r.ok, r.text)
        self.assertNotIn("Pasta da pista criada", r.text)
        files = self.names(self.settings / "Long Beach")
        self.assertEqual(len(files), 2)
        self.assertTrue(all("LongBeach" in f for f in files), files)

    def test_pasta_de_pista_conhecida_nao_duplica(self):
        self.configure()
        (self.settings / "Circuit de Spa-Francorchamps").mkdir()
        self.assertFalse([t for t, _ in self.c.tracks() if t.startswith("dir:")
                          and "Spa" in t])


class Gerar(Base):
    def test_gerar_sem_setup_base_cria_pista_e_grava_o_par(self):
        self.configure()
        r = self.c.generate("ferrari_499p", "spa", "dry")
        self.assertTrue(r.ok, r.text)
        folder = self.settings / "Circuit de Spa-Francorchamps"
        self.assertEqual(
            self.names(folder),
            ["Ferrari_499P_Spa_Dry_Quali_claude.svm", "Ferrari_499P_Spa_Dry_Race_claude.svm"],
        )
        self.assertIn("Pasta da pista criada", r.text)
        race = SvmFile.load(folder / "Ferrari_499P_Spa_Dry_Race_claude.svm")
        self.assertEqual(race.vehicle_class, "Ferrari_499P Hypercar WEC2025")
        self.assertNotIn("HYMO", race.get("GENERAL", "Notes").value)

    def test_todo_carro_pronto_gera_sem_erro_em_toda_condicao(self):
        self.configure()
        for car in READY:
            for cond, _ in self.c.conditions(car):
                r = self.c.generate(car, "monza", cond)
                self.assertTrue(r.ok, f"{car}/{cond}: {r.text}")

    def test_usa_a_pasta_existente_da_pista(self):
        self.configure()
        r = self.c.generate("oreca_07_wec", "lemans", "wet")
        self.assertTrue(r.ok, r.text)
        self.assertIn("Oreca07_WEC_LeMans_Wet_Race_claude.svm", self.names())
        self.assertNotIn("Pasta da pista criada", r.text)

    def test_carro_sem_setup_de_exemplo_e_recusado_com_instrucao(self):
        self.configure()
        r = self.c.generate("porsche_963", "lemans", "dry")
        self.assertFalse(r.ok)
        self.assertIn("Ensinar", r.text)

    def test_sem_configurar_da_erro_legivel(self):
        r = self.c.generate("ferrari_499p", "lemans", "dry")
        self.assertFalse(r.ok)
        self.assertTrue(r.text.startswith("Erro:"))

    def test_nao_toca_nos_setups_existentes(self):
        self.configure()
        original = (self.track / "Meu_Seco.svm").read_bytes()
        self.c.generate("oreca_07_wec", "lemans", "dry")
        self.assertEqual((self.track / "Meu_Seco.svm").read_bytes(), original)

    def test_avisa_que_qualy_e_pista_nao_tem_regra_propria(self):
        self.configure()
        r = self.c.generate("ferrari_296_lmgt3_elms", "monza", "dry")
        self.assertIn("ajustes específicos para essa pista", r.text)

    def test_ensinar_libera_um_carro_novo(self):
        self.configure()
        r = self.c.teach("porsche_963", str(FIX / "ferrari_499p_bah_cr.svm"))
        self.assertFalse(r.ok)  # setup de outro carro: recusado
        self.assertFalse(self.c.cars_in("Hypercar") and next(
            c for c in self.c.cars_in("Hypercar") if c.id == "porsche_963").ready)
        r = self.c.teach("ferrari_499p", str(FIX / "ferrari_499p_bah_cr.svm"))
        self.assertTrue(r.ok, r.text)


class Diagnostico(Base):
    def analyze(self, text="sai de frente na entrada", base="Meu_Seco.svm", **kw):
        return self.c.analyze(text, "lemans", "wet", base, **kw)

    def test_o_carro_vem_do_proprio_setup(self):
        self.configure()
        a = self.analyze()
        self.assertTrue(a.ok, a.message)
        self.assertEqual((a.car_id, a.car_name), ("oreca_07_wec", "Oreca 07 Gibson (WEC)"))
        b = self.analyze(base="499.svm")
        self.assertEqual((b.car_id, b.car_name), ("ferrari_499p", "Ferrari 499P"))

    def test_setup_de_carro_desconhecido_explica(self):
        self.configure()
        shutil.copy(FIX / "elms_lm_wq.svm", self.track / "elms.svm")
        a = self.analyze(base="elms.svm")
        self.assertFalse(a.ok)
        self.assertIn("não conhece", a.message)

    def test_analisa_por_frase_e_freio_ja_vem_com_sentido(self):
        self.configure()
        a = self.analyze()
        self.assertEqual(a.symptom_id, "subesterco_entrada")
        self.assertEqual([s.status for s in a.suggestions], ["auto", "auto", "auto"])
        self.assertEqual(self.analyze("Sai de frente na entrada da curva").symptom_id, "subesterco_entrada")

    def test_sintoma_vazio_ou_desconhecido_nao_quebra(self):
        self.configure()
        self.assertFalse(self.analyze("").ok)
        a = self.analyze("banana")
        self.assertFalse(a.ok)
        self.assertEqual(len(a.candidates), 10)

    def test_sem_pasta_configurada_a_mensagem_diz_o_que_fazer(self):
        a = self.analyze()
        self.assertFalse(a.ok)
        self.assertIn("pasta", a.message)

    def test_aplicar_o_freio_move_para_tras_no_hypercar_e_gera_o_par(self):
        self.configure()
        a = self.analyze(base="499.svm")
        self.assertIn("freio", a.suggestions[0].intent.lower())
        before = SvmFile.load(self.track / "499.svm").index("CONTROLS", "RearBrakeSetting")
        r = self.c.apply(a, 1)
        self.assertTrue(r.ok, r.text)
        race = SvmFile.load(self.track / "Ferrari_499P_LeMans_Wet_Race_claude.svm")
        self.assertEqual(race.index("CONTROLS", "RearBrakeSetting"), before + 1)  # índice maior = mais atrás

    def test_aplicar_gera_o_par_com_so_a_mudanca_escolhida(self):
        self.configure()
        r = self.c.apply(self.analyze(), 2)
        self.assertTrue(r.ok, r.text)
        race = SvmFile.load(self.track / "Oreca07_WEC_LeMans_Wet_Race_claude.svm")
        self.assertEqual(race.index("SUSPENSION", "FrontAntiSwaySetting"), 0)
        self.assertEqual(race.index("CONTROLS", "TractionControlMapSetting"), 3)

    def test_permitir_suposicoes_libera_sentido_inferido(self):
        self.configure()
        a = self.analyze("subesterco_saida")
        self.assertEqual(a.suggestions[0].status, "manual")
        a = self.analyze("subesterco_saida", allow_inferred=True)
        self.assertEqual(a.suggestions[0].status, "auto")

    def test_se_o_setup_base_mudou_depois_da_analise_nao_grava(self):
        self.configure()
        a = self.analyze()
        svm = SvmFile.load(self.track / "Meu_Seco.svm")
        svm.set_index("SUSPENSION", "FrontAntiSwaySetting", 3)
        svm.save(self.track / "Meu_Seco.svm")
        r = self.c.apply(a, 2)
        self.assertFalse(r.ok)
        self.assertIn("Analise de novo", r.text)


class PerfilDePista(Base):
    def test_toda_pista_tem_perfil_com_grau_de_certeza(self):
        from lmu_engineer.engine.tracks import load_profiles, load_tracks

        profiles = load_profiles()
        for t in load_tracks():
            p = profiles.get(t.id)
            self.assertTrue(p, t.id)
            self.assertTrue(p["hints"], t.id)
            for h in p["hints"]:
                self.assertIn(h["confidence"], ("geral", "guia"), t.id)
                if h["confidence"] == "guia":
                    self.assertTrue(p["sources"], f"{t.id}: dica 'guia' sem fonte")

    def test_relatorio_traz_dicas_e_dica_nao_altera_o_setup(self):
        self.configure()
        r = self.c.generate("oreca_07_wec", "monza", "dry")
        self.assertIn("Dicas da pista", r.text)
        self.assertIn("muito baixa", r.text)
        base = SvmFile.load(self.store.seed_for("oreca_07_wec", "dry"))
        race = SvmFile.load(r.files[0])
        for sec, key in (("REARWING", "RWSetting"), ("FRONTWING", "FWSetting")):
            self.assertEqual(race.index(sec, key), base.index(sec, key))
        self.assertEqual(self.c.track_tips("lemans").count("\n") >= 1, True)


class EfeitosDePista(Base):
    def gen(self, car, track, cond="dry"):
        self.configure()
        r = self.c.generate(car, track, cond)
        self.assertTrue(r.ok, r.text)
        folder = self.settings / self.c.folder_for(track).split("  ")[0]
        seed = SvmFile.load(self.store.seed_for(car, cond))
        race = SvmFile.load(next(p for p in folder.iterdir() if "Race" in p.name and p.name.endswith("claude.svm")))
        return r, seed, race

    def test_sebring_sobe_a_altura_nas_quatro_rodas_em_relacao_a_referencia(self):
        r, seed, race = self.gen("oreca_07_wec", "sebring")
        for sec in ("FRONTLEFT", "FRONTRIGHT", "REARLEFT", "REARRIGHT"):
            self.assertEqual(race.index(sec, "RideHeightSetting"), seed.index(sec, "RideHeightSetting") + 3)
            self.assertEqual(race.index(sec, "FastBumpSetting"), seed.index(sec, "FastBumpSetting") - 1)
        self.assertIn("pista:", r.text)

    def test_efeito_e_relativo_ao_carro_e_vale_para_os_dois_arquivos(self):
        _, seed, race = self.gen("ferrari_499p", "sebring")
        self.assertEqual(race.index("FRONTLEFT", "RideHeightSetting"), seed.index("FRONTLEFT", "RideHeightSetting") + 3)
        quali = next(p for p in (self.settings / "Sebring International Raceway").iterdir() if "Quali" in p.name)
        self.assertEqual(SvmFile.load(quali).index("REARLEFT", "RideHeightSetting"),
                         seed.index("REARLEFT", "RideHeightSetting") + 3)

    def test_sentido_nao_provado_vira_dica_e_nao_muda_a_asa(self):
        r, seed, race = self.gen("ferrari_499p", "monza")
        self.assertEqual(race.index("REARWING", "RWSetting"), seed.index("REARWING", "RWSetting"))
        self.assertIn("Não apliquei", r.text)
        self.assertIn("suposição", r.text)

    def test_pista_sem_efeito_sai_igual_a_referencia(self):
        _, seed, race = self.gen("cadillac_v_series_r", "imola")
        self.assertEqual(race.index("FRONTLEFT", "RideHeightSetting"), seed.index("FRONTLEFT", "RideHeightSetting"))

    def test_diagnostico_nao_reaplica_efeito_de_pista(self):
        self.configure()
        a = self.c.analyze("subesterco_saida", "lemans", "dry", "Meu_Seco.svm", allow_inferred=True)
        r = self.c.apply(a, 1)
        self.assertTrue(r.ok, r.text)
        self.assertNotIn("pista:", r.text)


class EnsinarPasta(Base):
    def make_folder(self):
        pasta = self.tmp / "meus_setups"
        (pasta / "sub").mkdir(parents=True)
        base = SvmFile.load(FIX / "ferrari_499p_bah_cr.svm")
        a = base.copy()
        for sec, label in (("FRONTLEFT", "13.00mm"), ("FRONTRIGHT", "13.00mm"),
                           ("REARLEFT", "14.00mm"), ("REARRIGHT", "14.00mm")):
            a.set_index(sec, "SpringSetting", 1, label)
        a.save(pasta / "sub" / "mola_mais_dura.svm")
        shutil.copy(FIX / "elms_lm_wq.svm", pasta / "elms.svm")
        (pasta / "lixo.svm").write_text("não é setup")
        return pasta

    def test_aprende_valores_novos_e_ignora_o_que_nao_conhece(self):
        pasta = self.make_folder()
        before = self.store.observed_count("ferrari_499p")
        r = self.c.teach_folder(str(pasta))
        self.assertTrue(r.ok, r.text)
        self.assertIn("Ferrari 499P: 1 setup(s) lido(s), 1 novo(s)", r.text)
        self.assertIn("ELMS2025", r.text)
        self.assertIn("1 arquivo(s) que não parecem", r.text)
        self.assertGreater(self.store.observed_count("ferrari_499p"), before)
        self.assertEqual((self.tmp / "meus_setups" / "elms.svm").exists(), True)  # original intacto

    def test_ensinar_de_novo_nao_duplica(self):
        pasta = self.make_folder()
        self.c.teach_folder(str(pasta))
        r = self.c.teach_folder(str(pasta))
        self.assertIn("0 novo(s)", r.text)
        self.assertIn("0 valor(es)", r.text)

    def test_pasta_inexistente_ou_sem_setup_da_erro(self):
        self.assertFalse(self.c.teach_folder(str(self.tmp / "nada")).ok)
        (self.tmp / "vazia").mkdir()
        self.assertFalse(self.c.teach_folder(str(self.tmp / "vazia")).ok)

    def test_prova_pelos_rotulos_promove_a_mola_dianteira(self):
        import copy
        from lmu_engineer.engine.diagnosis import diagnose, load_symptoms

        rules = load_symptoms("ferrari_499p")
        rules["semantics"] = copy.deepcopy(rules["semantics"])
        rules["semantics"]["SpringSetting"]["confidence"] = "inferred"
        svm = SvmFile.load(FIX / "ferrari_499p_bah_cr.svm")
        antes = diagnose("toca_no_chao", svm, self.store.catalog("ferrari_499p"), rules)
        self.assertEqual(antes[1].status, "manual")
        self.c.teach_folder(str(self.make_folder()))
        depois = diagnose("toca_no_chao", svm, self.store.catalog("ferrari_499p"), rules)
        self.assertEqual(depois[1].status, "auto")


if __name__ == "__main__":
    unittest.main()
