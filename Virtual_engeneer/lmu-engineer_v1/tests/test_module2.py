import contextlib
import copy
import io
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lmu_engineer.__main__ import main
from lmu_engineer.core.catalog import Catalog
from lmu_engineer.core.config import Config, ConfigError
from lmu_engineer.core.svm import SvmFile
from lmu_engineer.engine.diagnosis import (
    OPPOSITE, TRUSTED_WITH_INFERRED, DiagnosisError, diagnose, effective_semantics,
    find_symptoms, load_symptoms, to_changes,
)
from lmu_engineer.engine.library import LibraryError, list_setups, resolve_base

FIX = Path(__file__).parent / "fixtures"
COTA = FIX / "wec_cota_er.svm"
ELMS = FIX / "elms_lm_wq.svm"


def indices(svm: SvmFile) -> dict:
    return {(ln.section, ln.key): ln.value for ln in svm.settings() if ln.section}


class Ambiente(unittest.TestCase):
    """Pasta de setups do LMU falsa, com config isolada."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.settings = self.tmp / "Settings"
        self.track = self.settings / "Le Mans"
        self.track.mkdir(parents=True)
        shutil.copy(COTA, self.track / "Meu_Seco.svm")
        shutil.copy(ELMS, self.track / "outro_carro.svm")
        (self.track / "leiame.txt").write_text("não é setup")
        self.cfg_path = self.tmp / "config.json"
        env = mock.patch.dict(os.environ, {"LMU_ENGINEER_CONFIG": str(self.cfg_path)})
        env.start()
        self.addCleanup(env.stop)
        self.catalog = Catalog.load("oreca_07_wec")

    def cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def configure(self):
        code, _, err = self.cli(
            "config", "--settings-dir", str(self.settings), "--track-folder", "lemans=Le Mans"
        )
        self.assertEqual(code, 0, err)

    def names(self):
        return sorted(p.name for p in self.track.iterdir())


class PastaDoLMU(Ambiente):
    def test_sem_configuracao_o_erro_diz_o_que_fazer(self):
        code, _, err = self.cli("list", "--track", "lemans")
        self.assertEqual(code, 1)
        self.assertIn("--settings-dir", err)

    def test_pasta_da_pista_e_descoberta_pelo_nome_sem_mapeamento(self):
        self.cli("config", "--settings-dir", str(self.settings))
        self.assertEqual(Config.load().track_dir("lemans"), self.track)
        code, out, _ = self.cli("list", "--track", "lemans")
        self.assertEqual(code, 0)
        self.assertIn("Meu_Seco.svm", out)

    def test_pista_sem_pasta_ainda_da_erro_claro_e_pode_ser_criada(self):
        self.cli("config", "--settings-dir", str(self.settings))
        cfg = Config.load()
        with self.assertRaises(ConfigError):
            cfg.track_dir("spa")
        self.assertEqual(cfg.track_dir("spa", must_exist=False).name, "Circuit de Spa-Francorchamps")

    def test_subpasta_inexistente_e_recusada(self):
        self.cli("config", "--settings-dir", str(self.settings), "--track-folder", "lemans=Nao Existe")
        code, _, err = self.cli("list", "--track", "lemans")
        self.assertEqual(code, 1)
        self.assertIn("Nao Existe", err)

    def test_config_persiste_e_e_relida(self):
        self.configure()
        cfg = Config.load()
        self.assertEqual(cfg.track_dir("lemans"), self.track)

    def test_list_mostra_so_svm_e_marca_o_carro(self):
        self.configure()
        code, out, _ = self.cli("list", "--track", "lemans")
        self.assertEqual(code, 0)
        self.assertIn("Meu_Seco.svm  [este carro]", out)
        self.assertIn("outro_carro.svm  [outro carro", out)
        self.assertNotIn("leiame", out)

    def test_resolve_base_sem_diferenciar_maiusculas_e_extensao(self):
        for name in ("meu_seco", "MEU_SECO.SVM"):
            self.assertEqual(resolve_base(self.track, name, self.catalog), self.track / "Meu_Seco.svm")

    def test_base_de_outro_carro_ou_inexistente_e_recusada(self):
        with self.assertRaises(LibraryError):
            resolve_base(self.track, "outro_carro", self.catalog)
        with self.assertRaises(LibraryError):
            resolve_base(self.track, "nao_existe", self.catalog)

    def test_generate_le_e_grava_direto_na_pasta_do_lmu(self):
        self.configure()
        original = (self.track / "Meu_Seco.svm").read_bytes()
        code, out, err = self.cli(
            "generate", "--track", "lemans", "--condition", "wet", "--base-name", "Meu_Seco"
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(
            self.names(),
            ["Meu_Seco.svm", "Oreca07_WEC_LeMans_Wet_Quali_claude.svm",
             "Oreca07_WEC_LeMans_Wet_Race_claude.svm", "leiame.txt", "outro_carro.svm"],
        )
        self.assertEqual((self.track / "Meu_Seco.svm").read_bytes(), original)

    def test_nao_cria_pasta_do_lmu_que_nao_existe(self):
        self.configure()
        shutil.rmtree(self.track)
        code, _, err = self.cli(
            "generate", "--track", "lemans", "--condition", "wet", "--base", str(COTA)
        )
        self.assertEqual(code, 1)
        self.assertFalse(self.track.exists())

    def test_out_explicito_continua_funcionando_sem_config(self):
        out = self.tmp / "saida"
        code, _, err = self.cli(
            "generate", "--track", "lemans", "--condition", "dry", "--base", str(COTA), "--out", str(out)
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(len(list(out.iterdir())), 2)

    def test_padrao_de_nome_do_config_vale_para_a_pasta(self):
        self.configure()
        self.cli("config", "--name-template", "{pista}_{sessao}_{condicao}")
        code, _, err = self.cli(
            "generate", "--track", "lemans", "--condition", "wet", "--base-name", "Meu_Seco"
        )
        self.assertEqual(code, 0, err)
        self.assertIn("LeMans_Race_Wet.svm", self.names())
        self.assertIn("LeMans_Quali_Wet.svm", self.names())

    def test_padrao_invalido_nao_e_salvo(self):
        code, _, err = self.cli("config", "--name-template", "{carro}_{pista}")
        self.assertEqual(code, 1)
        self.assertFalse(self.cfg_path.exists())


class Sintomas(unittest.TestCase):
    def setUp(self):
        self.rules = load_symptoms("oreca_07_wec")
        self.catalog = Catalog.load("oreca_07_wec")
        self.svm = SvmFile.load(COTA)

    def test_acha_sintoma_por_id_e_por_frase_livre(self):
        self.assertEqual(find_symptoms(self.rules, "subesterco_entrada"), ["subesterco_entrada"])
        self.assertEqual(find_symptoms(self.rules, "Sai de frente na entrada da curva"), ["subesterco_entrada"])
        self.assertEqual(find_symptoms(self.rules, "TRAVA muito os freios"), ["trava_freio_dianteiro"])
        self.assertEqual(find_symptoms(self.rules, "sai de traseira na saída"), ["sobresterco_saida"])
        self.assertEqual(find_symptoms(self.rules, "o carro está lindo"), [])

    def test_dados_das_regras_estao_consistentes(self):
        keys_in_catalog = {k for _, k in self.catalog.keys()}
        sections = {(s, k) for s, k in self.catalog.keys()}
        for sid, item in self.rules["symptoms"].items():
            self.assertTrue(item["aliases"], sid)
            for remedy in item["remedies"]:
                self.assertIn(remedy["want"], OPPOSITE, sid)
                for piece in remedy["param"].split(","):
                    secs, key = piece.strip().rsplit(".", 1)
                    for sec in secs.split("|"):
                        self.assertIn((sec, key), sections, f"{sid}: {sec}.{key}")
                    self.assertIn(key, self.rules["semantics"], f"{sid}: sem semântica para {key}")
                    self.assertIn(key, keys_in_catalog)
                for field in ("intent", "why", "source", "confirm_with"):
                    self.assertTrue(remedy[field], f"{sid}: {field} vazio")
        for key, sem in self.rules["semantics"].items():
            self.assertIn(sem["confidence"], ("label", "documented", "inferred", "unknown"), key)
            if sem["increase"] is not None:
                self.assertIn(sem["increase"], OPPOSITE, key)

    def test_subesterco_na_entrada_propoe_em_ordem_e_so_aplica_o_que_tem_sentido_provado(self):
        s = diagnose("subesterco_entrada", self.svm, self.catalog, self.rules)
        self.assertEqual([x.rank for x in s], [1, 2, 3])
        self.assertEqual([x.status for x in s], ["auto", "auto", "auto"])
        # freio: o rótulo é frente:trás e a frente cai com o índice; mais atrás = índice maior (17 -> 18)
        self.assertEqual((s[0].targets[0].key, s[0].targets[0].old, s[0].targets[0].new), ("RearBrakeSetting", 17, 18))
        # barra dianteira mais mole: índice 1 -> 0 (índice maior = mais dura)
        self.assertEqual((s[1].targets[0].key, s[1].targets[0].old, s[1].targets[0].new), ("FrontAntiSwaySetting", 1, 0))
        # mais cambagem negativa: índice maior = mais negativa; nas duas rodas
        self.assertEqual([(t.section, t.old, t.new) for t in s[2].targets],
                         [("FRONTLEFT", 11, 12), ("FRONTRIGHT", 11, 12)])
        self.assertTrue(s[1].warnings)  # índice 0 nunca foi visto neste carro

    def test_confirmar_o_sentido_do_freio_libera_a_sugestao_nos_dois_sentidos(self):
        over = {"RearBrakeSetting": "more_rear_bias"}
        s = diagnose("subesterco_entrada", self.svm, self.catalog, self.rules, overrides=over)
        self.assertEqual((s[0].status, s[0].targets[0].new), ("auto", 18))
        s = diagnose("sobresterco_entrada", self.svm, self.catalog, self.rules, overrides=over)
        self.assertEqual((s[0].status, s[0].targets[0].new), ("auto", 16))

    def test_sentido_so_suposto_exige_permissao(self):
        s = diagnose("subesterco_saida", self.svm, self.catalog, self.rules)
        self.assertEqual(s[0].status, "manual")
        self.assertIn("inferred", s[0].reason)
        s = diagnose("subesterco_saida", self.svm, self.catalog, self.rules, trust=TRUSTED_WITH_INFERRED)
        self.assertEqual(s[0].status, "auto")

    def test_mola_e_barra_traseira_documentadas_sao_aplicadas(self):
        s = diagnose("toca_no_chao", self.svm, self.catalog, self.rules)
        self.assertEqual(s[1].status, "auto")
        self.assertEqual(len(s[1].targets), 4)

    def test_motivo_nao_repete_a_mesma_frase_por_roda(self):
        rules = copy.deepcopy(self.rules)
        rules["semantics"]["SpringSetting"]["confidence"] = "inferred"
        s = diagnose("toca_no_chao", self.svm, self.catalog, rules)
        self.assertEqual(s[1].status, "manual")
        self.assertEqual(s[1].reason.count("SpringSetting"), 1)

    def test_varias_chaves_na_mesma_mudanca_so_aplicam_se_todas_forem_confiaveis(self):
        s = diagnose("sobresterco_saida", self.svm, self.catalog, self.rules)
        self.assertEqual((s[0].status, len(s[0].targets)), ("manual", 3))  # o TC Slip Angle não tem prova
        self.assertIn("TCSlipAngleMapSetting", s[0].reason)
        self.assertNotIn("TractionControlMapSetting", s[0].reason)

    def test_no_limite_minimo_fica_indisponivel(self):
        svm = self.svm.copy()
        svm.set_index("SUSPENSION", "FrontAntiSwaySetting", 0)
        s = diagnose("subesterco_entrada", svm, self.catalog, self.rules)
        self.assertEqual(s[1].status, "unavailable")
        self.assertIn("mínimo", s[1].reason)

    def test_limite_maximo_do_catalogo_e_respeitado(self):
        cat = Catalog(copy.deepcopy(self.catalog.data))
        cat.data["parameters"]["FRONTLEFT"]["CamberSetting"]["range"] = {"min": 0, "max": 11}
        s = diagnose("subesterco_entrada", self.svm, cat, self.rules)
        self.assertEqual(s[2].status, "unavailable")
        self.assertIn("máximo", s[2].reason)

    def test_remedio_com_condicao_so_aparece_na_condicao(self):
        rules = copy.deepcopy(self.rules)
        rules["symptoms"]["subesterco_entrada"]["remedies"].append({
            "param": "SUSPENSION.FrontAntiSwaySetting", "want": "softer", "intent": "só na chuva",
            "why": "x", "source": "teste", "confirm_with": "x", "when": {"condition": ["wet"]}})
        dry = diagnose("subesterco_entrada", self.svm, self.catalog, rules, condition="dry")
        wet = diagnose("subesterco_entrada", self.svm, self.catalog, rules, condition="wet")
        self.assertEqual((len(dry), len(wet)), (3, 4))

    def test_efeito_confirmado_invalido_e_recusado(self):
        with self.assertRaises(DiagnosisError):
            effective_semantics(self.rules, {"RearBrakeSetting": "mais_ou_menos"})

    def test_so_sugestao_aplicavel_vira_mudanca(self):
        s = diagnose("subesterco_entrada", self.svm, self.catalog, self.rules)
        s[0].status = "manual"
        s[0].reason = "teste"
        with self.assertRaises(DiagnosisError):
            to_changes(s[0])
        self.assertEqual(to_changes(s[1]),
                         [{"param": "SUSPENSION.FrontAntiSwaySetting", "value": 0, "why": s[1].intent}])


class AplicarSugestao(Ambiente):
    def apply(self, *extra):
        return self.cli("diagnose", "--symptom", "sai de frente na entrada", "--track", "lemans",
                        "--condition", "wet", "--base-name", "Meu_Seco", *extra)

    def test_sem_apply_so_mostra_as_sugestoes_e_nao_grava(self):
        self.configure()
        code, out, err = self.apply()
        self.assertEqual(code, 0, err)
        self.assertIn("1. [aplicável]", out)
        self.assertIn("2. [aplicável]", out)
        self.assertEqual(self.names(), ["Meu_Seco.svm", "leiame.txt", "outro_carro.svm"])

    def test_apply_gera_corrida_e_qualy_so_com_a_mudanca_escolhida(self):
        self.configure()
        code, out, err = self.apply("--apply", "2")
        self.assertEqual(code, 0, err)
        race = SvmFile.load(self.track / "Oreca07_WEC_LeMans_Wet_Race_claude.svm")
        quali = SvmFile.load(self.track / "Oreca07_WEC_LeMans_Wet_Quali_claude.svm")
        base = SvmFile.load(COTA)
        notes = ("GENERAL", "Notes")
        b, r, q = indices(base), indices(race), indices(quali)
        for d in (b, r, q):
            d.pop(notes)
        self.assertEqual({k for k in b if b[k] != r[k]}, {("SUSPENSION", "FrontAntiSwaySetting")})
        self.assertEqual({k for k in r if r[k] != q[k]}, {("GENERAL", "FuelSetting")})
        self.assertIn("subesterco_entrada", race.get("GENERAL", "Notes").value)

    def test_apply_nao_reaplica_condicao_nem_pista_por_cima_do_setup(self):
        # o setup base é um setup seco com TC 3; diagnosticar "em chuva" não pode virar TC 5
        self.configure()
        self.apply("--apply", "2")
        race = SvmFile.load(self.track / "Oreca07_WEC_LeMans_Wet_Race_claude.svm")
        self.assertEqual(race.index("CONTROLS", "TractionControlMapSetting"), 3)
        self.assertEqual(race.index("FRONTLEFT", "CompoundSetting"), 0)

    def test_apply_de_sugestao_manual_e_recusado_sem_gravar(self):
        self.configure()
        self.cli("config", "--confirm-direction", "FrontAntiSwaySetting=less_lock")
        code, _, err = self.apply("--apply", "2")
        self.assertEqual(code, 1)
        self.assertIn("FrontAntiSwaySetting", err)
        self.assertEqual(self.names(), ["Meu_Seco.svm", "leiame.txt", "outro_carro.svm"])

    def test_confirmar_sentido_no_config_libera_a_sugestao_do_freio(self):
        self.configure()
        self.cli("config", "--confirm-direction", "RearBrakeSetting=more_rear_bias")
        code, out, err = self.apply("--apply", "1")
        self.assertEqual(code, 0, err)
        race = SvmFile.load(self.track / "Oreca07_WEC_LeMans_Wet_Race_claude.svm")
        self.assertEqual(race.index("CONTROLS", "RearBrakeSetting"), 18)

    def test_sintoma_nao_entendido_lista_as_opcoes(self):
        self.configure()
        code, _, err = self.cli("diagnose", "--symptom", "banana", "--track", "lemans",
                                "--condition", "wet", "--base-name", "Meu_Seco")
        self.assertEqual(code, 1)
        self.assertIn("subesterco_entrada", err)

    def test_apply_fora_da_lista_e_recusado(self):
        self.configure()
        code, _, err = self.apply("--apply", "9")
        self.assertEqual(code, 1)

    def test_list_de_sintomas(self):
        code, out, _ = self.cli("diagnose", "--list")
        self.assertEqual(code, 0)
        self.assertEqual(len(out.strip().splitlines()), 10)


if __name__ == "__main__":
    unittest.main()
