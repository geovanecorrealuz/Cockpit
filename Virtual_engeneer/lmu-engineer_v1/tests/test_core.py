import tempfile
import unittest
from datetime import date
from pathlib import Path

from lmu_engineer.core.catalog import Catalog
from lmu_engineer.core.svm import SvmFile
from lmu_engineer.core.validate import errors, validate
from lmu_engineer.engine import naming
from lmu_engineer.engine.generator import GenerationError, generate, load_rules

FIX = Path(__file__).parent / "fixtures"
COTA = FIX / "wec_cota_er.svm"
ELMS = FIX / "elms_lm_wq.svm"
DELIVERED = FIX / "wec_lemans_wet_delivered.svm"


def indices(svm: SvmFile) -> dict:
    return {(ln.section, ln.key): ln.value for ln in svm.settings() if ln.section}


class RoundTrip(unittest.TestCase):
    def test_ler_e_gravar_sem_mudar_da_arquivo_identico(self):
        for path in (COTA, ELMS, DELIVERED):
            data = path.read_bytes()
            self.assertEqual(SvmFile.parse(data).to_bytes(), data, path.name)

    def test_alterar_um_ajuste_mexe_so_naquela_linha(self):
        data = COTA.read_bytes()
        svm = SvmFile.parse(data)
        svm.set_index("CONTROLS", "TractionControlMapSetting", 5, "5")
        before = data.split(b"\r\n")
        after = svm.to_bytes().split(b"\r\n")
        diff = [(a, b) for a, b in zip(before, after) if a != b]
        self.assertEqual(len(before), len(after))
        self.assertEqual(diff, [(b"TractionControlMapSetting=3//3", b"TractionControlMapSetting=5//5")])

    def test_notes_com_caractere_fora_do_ascii_sobrevive(self):
        svm = SvmFile.load(COTA)
        self.assertIn("ÿ".encode(), svm.to_bytes())


class Validacao(unittest.TestCase):
    def setUp(self):
        self.catalog = Catalog.load("oreca_07_wec")

    def test_setup_do_proprio_carro_nao_tem_erro_nem_aviso(self):
        issues = validate(SvmFile.load(COTA), self.catalog)
        self.assertEqual(issues, [])

    def test_setup_do_elms_e_bloqueado_pela_classe(self):
        issues = errors(validate(SvmFile.load(ELMS), self.catalog))
        self.assertTrue(any(i.where == "VehicleClassSetting" for i in issues))

    def test_chave_desconhecida_e_erro(self):
        svm = SvmFile.load(COTA)
        svm.lines.insert(-2, svm.lines[0].__class__("Inventada=1//x", "setting", "GENERAL", "Inventada", "1", "x"))
        issues = errors(validate(svm, self.catalog))
        self.assertTrue(any("Inventada" in i.where for i in issues))

    def test_indice_visto_so_em_carro_relacionado_vira_aviso(self):
        svm = SvmFile.load(COTA)
        svm.set_index("GENERAL", "FuelSetting", 16)
        issues = validate(svm, self.catalog)
        self.assertEqual([i.level for i in issues], ["warning"])
        self.assertIn("relacionado", issues[0].message)


class Geracao(unittest.TestCase):
    def setUp(self):
        self.catalog = Catalog.load("oreca_07_wec")
        self.rules = load_rules("oreca_07_wec")

    def run_gen(self, condition, template=naming.DEFAULT_TEMPLATE, out=None):
        out = out or tempfile.mkdtemp()
        res = generate(COTA, self.catalog, self.rules, "lemans", condition, out,
                       template, today=date(2026, 11, 14))
        return {r.session: r for r in res}, Path(out)

    def test_gera_sempre_duas_versoes_com_nome_do_padrao(self):
        res, out = self.run_gen("wet")
        self.assertEqual(set(res), {"race", "quali"})
        self.assertEqual(
            sorted(p.name for p in out.iterdir()),
            ["Oreca07_WEC_LeMans_Wet_Quali_claude.svm", "Oreca07_WEC_LeMans_Wet_Race_claude.svm"],
        )

    def test_corrida_de_chuva_bate_com_o_setup_ja_entregue(self):
        res, _ = self.run_gen("wet")
        got = indices(SvmFile.load(res["race"].path))
        want = indices(SvmFile.load(DELIVERED))
        got.pop(("GENERAL", "Notes")), want.pop(("GENERAL", "Notes"))
        self.assertEqual(got, want)

    def test_qualy_difere_da_corrida_so_no_combustivel(self):
        res, _ = self.run_gen("wet")
        race = indices(SvmFile.load(res["race"].path))
        quali = indices(SvmFile.load(res["quali"].path))
        race.pop(("GENERAL", "Notes")), quali.pop(("GENERAL", "Notes"))
        diff = {k for k in race if race[k] != quali[k]}
        self.assertEqual(diff, {("GENERAL", "FuelSetting")})

    def test_seco_muda_so_o_conjunto_de_marchas(self):
        res, _ = self.run_gen("dry")
        keys = {(c.section, c.key) for c in res["race"].changes}
        self.assertEqual(keys, {("DRIVELINE", k) for k in
                                ("RatioSetSetting", "Gear3Setting", "Gear4Setting", "Gear5Setting", "Gear6Setting")})

    def test_mudancas_vem_com_motivo_e_avisos_de_indices_de_outro_carro(self):
        res, _ = self.run_gen("wet")
        self.assertTrue(all(c.why for c in res["race"].changes))
        self.assertTrue(any("relacionado" in i.message for i in res["race"].issues))

    def test_nunca_sobrescreve_arquivo_existente(self):
        out = tempfile.mkdtemp()
        self.run_gen("wet", out=out)
        self.run_gen("wet", out=out)
        names = sorted(p.name for p in Path(out).iterdir())
        self.assertIn("Oreca07_WEC_LeMans_Wet_Race_claude_v2.svm", names)
        self.assertEqual(len(names), 4)

    def test_padrao_de_nome_do_usuario(self):
        res, out = self.run_gen("wet", template="LMP2WEC {pista} {sessao} {data} {condicao}")
        self.assertTrue((out / "LMP2WEC LeMans Race 2026-11-14 Wet.svm").exists())

    def test_padrao_sem_sessao_ou_com_variavel_errada_e_recusado(self):
        for bad in ("{carro}_{pista}", "{carro}_{sessao}_{cor}"):
            with self.assertRaises(naming.TemplateError):
                self.run_gen("wet", template=bad)

    def test_nome_invalido_no_windows_e_limpo(self):
        self.assertEqual(naming.sanitize('a<b>c:d"e/f\\g|h?i*j. '), "a_b_c_d_e_f_g_h_i_j")

    def test_condicao_e_pista_desconhecidas_dao_erro_claro(self):
        with self.assertRaises(GenerationError):
            generate(COTA, self.catalog, self.rules, "lemans", "snow", tempfile.mkdtemp())
        with self.assertRaises(GenerationError):
            generate(COTA, self.catalog, self.rules, "spa", "wet", tempfile.mkdtemp())

    def test_base_de_outro_carro_e_bloqueada(self):
        with self.assertRaises(GenerationError):
            generate(ELMS, self.catalog, self.rules, "lemans", "wet", tempfile.mkdtemp())


if __name__ == "__main__":
    unittest.main()
