import io
import json
import os
import shutil
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from lmu_engineer.ai.backend import GEMINI_FALLBACK_MODEL
from lmu_engineer.ai import advisor
from lmu_engineer.ai.backend import RETRY_WAITS, AiError, AnthropicBackend, GeminiBackend, make_backend
from lmu_engineer.core.svm import SvmFile
from lmu_engineer.engine.cars import CarStore
from lmu_engineer.gui.controller import Controller

FIX = Path(__file__).parent / "fixtures"


class FakeBackend:
    def __init__(self, reply=None, error=None):
        self.reply, self.error, self.calls = reply, error, []

    def complete(self, system, payload, schema):
        self.calls.append((system, payload, schema))
        if self.error:
            raise self.error
        return self.reply


def reply(**kw):
    base = {"sintoma": "subesterco_entrada", "fase": "entrada", "gravidade": "media",
            "pergunta": "", "explicacao": "O eixo dianteiro perde apoio na entrada.", "propostas": []}
    base.update(kw)
    return base


def proposal(group, want, steps=1, why="porque sim"):
    return {"grupo": group, "efeito": want, "passos": steps, "porque": why}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.track = self.tmp / "Settings" / "Circuit de la Sarthe"
        self.track.mkdir(parents=True)
        shutil.copy(FIX / "wec_cota_er.svm", self.track / "Meu_Seco.svm")
        env = mock.patch.dict(os.environ, {"LMU_ENGINEER_CONFIG": str(self.tmp / "cfg.json")})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("ANTHROPIC_API_KEY", None)
        self.store = CarStore(user=self.tmp / "aprendido")
        self.c = Controller(self.store)
        self.assertTrue(self.c.save_settings(str(self.tmp / "Settings"), self.c.name_template).ok)

    def ask(self, backend, text="o carro não vira na entrada", **kw):
        return self.c.analyze_ai(text, "lemans", "dry", "Meu_Seco.svm", backend=backend, **kw)


class Validacao(Base):
    def test_a_ia_so_entra_pelas_listas_fechadas(self):
        fake = FakeBackend(reply(propostas=[
            proposal("front_ride_height", "taller", 9),         # passos acima do limite: limitado a 3
            proposal("grupo_inventado", "stiffer"),             # grupo que não existe: descartado
            proposal("rear_arb", "efeito_inventado"),           # efeito que não existe: descartado
            proposal("front_ride_height", "taller", 1),         # repetido: descartado
            proposal("brake_bias", "more_front_bias"),
            proposal("rear_springs", "stiffer"),
            proposal("front_springs", "stiffer"),               # passou de 3 propostas: descartado
        ]))
        a = self.ask(fake)
        self.assertTrue(a.ok, a.message)
        self.assertEqual([(p.group, p.want, p.steps) for p in a.proposals],
                         [("front_ride_height", "taller", 3), ("brake_bias", "more_front_bias", 1),
                          ("rear_springs", "stiffer", 1)])

    def test_sintoma_desconhecido_vira_outro_e_so_tem_propostas_da_ia(self):
        a = self.ask(FakeBackend(reply(sintoma="coisa_que_nao_existe",
                                       propostas=[proposal("front_ride_height", "taller")])))
        self.assertEqual((a.symptom_id, a.symptom_name), ("outro", "Relato livre"))
        self.assertEqual(len(a.suggestions), 1)
        self.assertEqual(a.suggestions[0].rank, 1)

    def test_junta_regras_e_ia_com_fonte_marcada(self):
        a = self.ask(FakeBackend(reply(propostas=[proposal("front_ride_height", "taller")])))
        self.assertEqual(len(a.suggestions), 4)  # 3 das regras + 1 da IA
        self.assertEqual([s.rank for s in a.suggestions], [1, 2, 3, 4])
        self.assertTrue(a.suggestions[3].source.startswith("IA"))
        self.assertFalse(a.suggestions[0].source.startswith("IA"))
        self.assertTrue(a.ai_used)
        self.assertIn("perde apoio", a.ai_note)

    def test_sentido_nao_provado_na_proposta_da_ia_vira_manual(self):
        a = self.ask(FakeBackend(reply(propostas=[proposal("rear_wing", "more_downforce")])))
        ia = a.suggestions[-1]
        self.assertEqual(ia.status, "manual")
        self.assertIn("RWSetting", ia.reason)

    def test_pergunta_sem_proposta_e_mostrada(self):
        a = self.ask(FakeBackend(reply(pergunta="Isso acontece em curva lenta ou rápida?")))
        self.assertTrue(a.ok)
        self.assertIn("lenta ou rápida", a.ai_note)

    def test_contexto_enviado_e_enxuto_e_sem_caminhos(self):
        fake = FakeBackend(reply())
        self.ask(fake, "relato do piloto")
        system, payload, schema = fake.calls[0]
        self.assertEqual(payload["relato"], "relato do piloto")
        self.assertEqual(payload["carro"], "Oreca 07 Gibson (WEC)")
        self.assertIn("perfil_da_pista", payload)
        by_id = {a["id"]: a for a in payload["ajustes"]}
        self.assertTrue(by_id["front_ride_height"]["o_app_aplica_sozinho"])
        self.assertFalse(by_id["rear_wing"]["o_app_aplica_sozinho"])
        text = json.dumps(payload, ensure_ascii=False)
        self.assertNotIn(str(self.tmp), text)
        self.assertNotIn("Settings", text)
        props = schema["properties"]
        self.assertIn("outro", props["sintoma"]["enum"])
        self.assertIn("front_ride_height", props["propostas"]["items"]["properties"]["grupo"]["enum"])
        self.assertIn("nunca cite números de índice", system.lower())

    def test_erro_da_ia_vira_mensagem_e_nada_e_gravado(self):
        before = sorted(p.name for p in self.track.iterdir())
        a = self.ask(FakeBackend(error=AiError("não consegui falar com a IA")))
        self.assertFalse(a.ok)
        self.assertIn("falar com a IA", a.message)
        self.assertEqual(sorted(p.name for p in self.track.iterdir()), before)

    def test_sem_chave_explica_onde_configurar(self):
        a = self.c.analyze_ai("algo", "lemans", "dry", "Meu_Seco.svm")
        self.assertFalse(a.ok)
        self.assertIn("engrenagem", a.message)

    def test_texto_vazio_nao_chama_a_ia(self):
        fake = FakeBackend(reply())
        self.assertFalse(self.ask(fake, "  ").ok)
        self.assertEqual(fake.calls, [])


class Aplicar(Base):
    def test_aplica_proposta_da_ia_sem_chamar_a_ia_de_novo(self):
        fake = FakeBackend(reply(propostas=[proposal("front_ride_height", "taller", 2)]))
        a = self.ask(fake)
        rank = a.suggestions[-1].rank
        before = SvmFile.load(self.track / "Meu_Seco.svm").index("FRONTLEFT", "RideHeightSetting")
        r = self.c.apply(a, rank)
        self.assertTrue(r.ok, r.text)
        self.assertEqual(len(fake.calls), 1)
        race = SvmFile.load(next(p for p in self.track.iterdir() if "Race" in p.name))
        self.assertEqual(race.index("FRONTLEFT", "RideHeightSetting"), before + 2)
        self.assertEqual(race.index("FRONTRIGHT", "RideHeightSetting"), before + 2)

    def test_nao_aplica_proposta_manual(self):
        a = self.ask(FakeBackend(reply(propostas=[proposal("rear_wing", "more_downforce")])))
        r = self.c.apply(a, a.suggestions[-1].rank)
        self.assertFalse(r.ok)

    def test_setup_mudou_depois_da_resposta_da_ia_nao_grava(self):
        a = self.ask(FakeBackend(reply(propostas=[proposal("front_ride_height", "taller")])))
        svm = SvmFile.load(self.track / "Meu_Seco.svm")
        svm.set_index("FRONTLEFT", "RideHeightSetting", 12)
        svm.save(self.track / "Meu_Seco.svm")
        r = self.c.apply(a, a.suggestions[-1].rank)
        self.assertFalse(r.ok)
        self.assertIn("Analise de novo", r.text)


class Chave(Base):
    def test_chave_salva_e_variavel_de_ambiente(self):
        self.assertFalse(self.c.ai_available())
        self.assertTrue(self.c.save_ai("  sk-teste  ", "", "anthropic").ok)
        self.assertEqual(Controller(self.store).cfg.ai_key(), "sk-teste")
        self.c.save_ai("", "")
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "da-env"}):
            self.assertEqual(Controller(self.store).cfg.ai_key(), "da-env")


class Cliente(unittest.TestCase):
    def test_pede_ferramenta_forcada_e_le_o_resultado(self):
        captured = {}

        def fake_urlopen(request, timeout):
            captured["headers"] = {k.lower(): v for k, v in request.header_items()}
            captured["body"] = json.loads(request.data)
            body = {"content": [{"type": "text", "text": "..."},
                                {"type": "tool_use", "name": "responder", "input": {"ok": 1}}]}
            return io.BytesIO(json.dumps(body).encode())

        with mock.patch("urllib.request.urlopen", fake_urlopen):
            out = AnthropicBackend("sk-x", "modelo-y").complete("sistema", {"a": 1}, {"type": "object"})
        self.assertEqual(out, {"ok": 1})
        self.assertEqual(captured["headers"]["x-api-key"], "sk-x")
        self.assertEqual(captured["body"]["model"], "modelo-y")
        self.assertEqual(captured["body"]["tool_choice"], {"type": "tool", "name": "responder"})
        self.assertEqual(captured["body"]["system"], "sistema")

    def test_erros_http_viram_mensagem_clara(self):
        def raiser(code):
            def fake(request, timeout):
                raise urllib.error.HTTPError("u", code, "x", {}, io.BytesIO(b'{"error": {"message": "m"}}'))
            return fake

        for code, text in ((401, "chave"), (429, "limite"), (404, "modelo")):
            with mock.patch("urllib.request.urlopen", raiser(code)):
                with self.assertRaises(AiError) as ctx:
                    AnthropicBackend("k").complete("s", {}, {})
            self.assertIn(text, str(ctx.exception))

    def test_sem_internet_e_sem_chave(self):
        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError("sem rede")):
            with self.assertRaises(AiError) as ctx:
                AnthropicBackend("k").complete("s", {}, {})
        self.assertIn("internet", str(ctx.exception))
        with self.assertRaises(AiError):
            AnthropicBackend("")

    def test_resposta_sem_ferramenta_e_erro(self):
        with mock.patch("urllib.request.urlopen", lambda r, timeout: io.BytesIO(b'{"content": []}')):
            with self.assertRaises(AiError):
                AnthropicBackend("k").complete("s", {}, {})


if __name__ == "__main__":
    unittest.main()


class ClienteGemini(unittest.TestCase):
    def _ok(self, captured):
        def fake(request, timeout):
            captured.append((request.full_url, {k.lower(): v for k, v in request.header_items()},
                             json.loads(request.data)))
            body = {"candidates": [{"content": {"parts": [{"text": json.dumps({"ok": 2})}]}}]}
            return io.BytesIO(json.dumps(body).encode())
        return fake

    def test_monta_pedido_e_le_o_json(self):
        got = []
        with mock.patch("urllib.request.urlopen", self._ok(got)):
            out = GeminiBackend("g-x", "modelo-z").complete("sistema", {"a": 1}, {"type": "object"})
        self.assertEqual(out, {"ok": 2})
        url, headers, body = got[0]
        self.assertTrue(url.endswith("/models/modelo-z:generateContent"))
        self.assertEqual(headers["x-goog-api-key"], "g-x")
        self.assertNotIn("g-x", url)
        self.assertEqual(body["systemInstruction"]["parts"][0]["text"], "sistema")
        self.assertEqual(body["generationConfig"]["responseFormat"]["text"]["schema"], {"type": "object"})

    def test_erro_400_tenta_o_nome_antigo_do_campo(self):
        calls = []

        def fake(request, timeout):
            body = json.loads(request.data)
            calls.append(body["generationConfig"])
            if "responseFormat" in body["generationConfig"]:
                raise urllib.error.HTTPError("u", 400, "x", {}, io.BytesIO(b'{"error": {"message": "campo"}}'))
            ok = {"candidates": [{"content": {"parts": [{"text": "{\"ok\": 3}"}]}}]}
            return io.BytesIO(json.dumps(ok).encode())

        with mock.patch("urllib.request.urlopen", fake):
            out = GeminiBackend("k").complete("s", {}, {"type": "object"})
        self.assertEqual(out, {"ok": 3})
        self.assertIn("responseJsonSchema", calls[1])
        self.assertEqual(calls[0]["thinkingConfig"], {"thinkingLevel": "low"})

    def test_modelo_que_recusa_raciocinio_cai_para_pedido_simples(self):
        seen = []

        def fake(request, timeout):
            cfg = json.loads(request.data)["generationConfig"]
            seen.append(cfg)
            if "thinkingConfig" in cfg or "responseFormat" in cfg:
                raise urllib.error.HTTPError("u", 400, "x", {}, io.BytesIO(b'{"error": {"message": "n"}}'))
            ok = {"candidates": [{"content": {"parts": [{"text": "{\"ok\": 4}"}]}}]}
            return io.BytesIO(json.dumps(ok).encode())

        with mock.patch("urllib.request.urlopen", fake):
            self.assertEqual(GeminiBackend("k").complete("s", {}, {"type": "object"}), {"ok": 4})
        self.assertEqual(len(seen), 3)

    def test_erros_e_resposta_ruim(self):
        def raiser(code):
            def fake(request, timeout):
                raise urllib.error.HTTPError("u", code, "x", {}, io.BytesIO(b'{"error": {"message": "m"}}'))
            return fake

        for code, text in ((403, "chave"), (429, "limite"), (404, "modelo")):
            with mock.patch("urllib.request.urlopen", raiser(code)):
                with self.assertRaises(AiError) as ctx:
                    GeminiBackend("k").complete("s", {}, {})
            self.assertIn(text, str(ctx.exception))
        with mock.patch("urllib.request.urlopen", lambda r, timeout: io.BytesIO(b'{"candidates": []}')):
            with self.assertRaises(AiError):
                GeminiBackend("k").complete("s", {}, {})
        with self.assertRaises(AiError):
            GeminiBackend("")

    def test_fabrica_e_config_por_provedor(self):
        self.assertIsInstance(make_backend("gemini", "k"), GeminiBackend)
        self.assertIsInstance(make_backend("anthropic", "k"), AnthropicBackend)


class ProvedorNaConfig(Base):
    def test_chave_e_modelo_separados_por_provedor(self):
        self.assertTrue(self.c.save_ai("g-1", "gem-x", "gemini").ok)
        self.assertTrue(self.c.save_ai("a-1", "cla-y", "anthropic").ok)
        cfg = Controller(self.store).cfg
        self.assertEqual((cfg.ai_gemini_key, cfg.ai_gemini_model), ("g-1", "gem-x"))
        self.assertEqual((cfg.ai_api_key, cfg.ai_model), ("a-1", "cla-y"))
        self.assertEqual(cfg.ai_key(), "a-1")
        self.c.save_ai("g-1", "gem-x", "gemini")
        self.assertEqual(Controller(self.store).cfg.ai_key(), "g-1")
        self.assertEqual(Controller(self.store).cfg.ai_model_name(), "gem-x")

    def test_gemini_le_variavel_de_ambiente(self):
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "do-env"}):
            self.assertEqual(Controller(self.store).cfg.ai_key(), "do-env")


class Demora(unittest.TestCase):
    def test_timeout_tem_mensagem_propria(self):
        def slow(request, timeout):
            raise TimeoutError("The read operation timed out")
        for backend in (GeminiBackend("k"), AnthropicBackend("k")):
            with mock.patch("urllib.request.urlopen", slow):
                with self.assertRaises(AiError) as ctx:
                    backend.complete("s", {}, {})
            self.assertIn("demorou", str(ctx.exception))
            self.assertGreaterEqual(backend.timeout, 60)


class Sobrecarga(unittest.TestCase):
    def setUp(self):
        GeminiBackend._unhealthy.clear()

    def _fake(self, fail_times, calls):
        def fake(request, timeout):
            calls.append(1)
            if len(calls) <= fail_times:
                raise urllib.error.HTTPError("u", 503, "x", {}, io.BytesIO(b'{"error": {"message": "alta demanda"}}'))
            ok = {"candidates": [{"content": {"parts": [{"text": "{\"ok\": 5}"}]}}]}
            return io.BytesIO(json.dumps(ok).encode())
        return fake

    def test_503_tenta_de_novo_e_passa(self):
        calls = []
        with mock.patch("urllib.request.urlopen", self._fake(2, calls)), mock.patch("time.sleep") as nap:
            out = GeminiBackend("k").complete("s", {}, {"type": "object"})
        self.assertEqual(out, {"ok": 5})
        self.assertEqual(len(calls), 3)
        self.assertEqual(nap.call_count, 2)

    def test_503_persistente_vira_mensagem_clara(self):
        calls = []
        with mock.patch("urllib.request.urlopen", self._fake(99, calls)), mock.patch("time.sleep"):
            with self.assertRaises(AiError) as ctx:
                GeminiBackend("k").complete("s", {}, {"type": "object"})
        self.assertEqual(len(calls), len(RETRY_WAITS) + 1 + 2)  # + 2 tentativas no modelo de reserva (espera curta)
        self.assertIn("sobrecarregada", str(ctx.exception))


class ChaveInvalidaNoGemini(unittest.TestCase):
    def test_400_de_chave_invalida_nao_repete_o_pedido(self):
        calls = []

        def fake(request, timeout):
            calls.append(1)
            raise urllib.error.HTTPError("u", 400, "x", {}, io.BytesIO(b'{"error": {"message": "API key not valid."}}'))

        with mock.patch("urllib.request.urlopen", fake):
            with self.assertRaises(AiError) as ctx:
                GeminiBackend("errada").complete("s", {}, {"type": "object"})
        self.assertEqual(len(calls), 1)
        self.assertIn("API key not valid", str(ctx.exception))


class PacienciaConfiguravel(unittest.TestCase):
    def test_padrao_espera_bastante_e_voz_pode_pedir_curto(self):
        self.assertGreaterEqual(GeminiBackend("k").timeout, 60)
        self.assertGreaterEqual(AnthropicBackend("k").timeout, 60)
        quick = GeminiBackend("k", timeout=4, retry_waits=())
        calls = []

        def fake(request, timeout):
            calls.append(timeout)
            raise urllib.error.HTTPError("u", 503, "x", {}, io.BytesIO(b"{}"))

        with mock.patch("urllib.request.urlopen", fake):
            with self.assertRaises(AiError):
                quick.complete("s", {}, {"type": "object"})
        self.assertEqual(calls, [4, 4])  # uma tentativa no modelo escolhido + uma no de reserva, ambas com 4 s


class GeradorComIA(Base):
    def setUp(self):
        super().setUp()
        self.c.teach("ferrari_499p", str(FIX / "ferrari_499p_bah_cr.svm"))
        self.track_label = "lemans"

    def test_sem_chave_avisa(self):
        r = self.c.generate_ai("ferrari_499p", "lemans", "dry", "mais estável")
        self.assertFalse(r.ok)
        self.assertIn("chave", r.text)

    def test_grava_corrida_e_qualy_e_chama_a_ia_uma_vez(self):
        fake = FakeBackend({"explicacao": "Mais apoio na frenagem.", "propostas": [proposal("brake_bias", "more_front_bias")]})
        r = self.c.generate_ai("ferrari_499p", "lemans", "dry", "mais estável na frenagem", backend=fake)
        self.assertTrue(r.ok, r.text)
        self.assertEqual(len(fake.calls), 1)
        self.assertIn("Mais apoio", r.text)
        self.assertEqual(len(r.files), 2)

    def test_erro_da_ia_nao_grava_nada(self):
        fake = FakeBackend(error=advisor.AiError("sem rede"))
        r = self.c.generate_ai("ferrari_499p", "lemans", "dry", "x", backend=fake)
        self.assertFalse(r.ok)
        self.assertEqual(r.files, [])


class ModeloDeReserva(unittest.TestCase):
    def test_caminho_real_503_usa_reserva_e_a_reserva_falhando_mantem_o_aviso_original(self):
        b = GeminiBackend("k", "principal", retry_waits=())
        calls = []

        def fake_complete(system, payload, schema, audio=None):
            calls.append(b.model)
            raise AiError("a IA está sobrecarregada no momento (tentei várias vezes).")

        with mock.patch.object(b, "_complete", side_effect=fake_complete):
            with self.assertRaises(AiError) as ctx:
                b.complete("s", {}, {})
        self.assertEqual(calls, ["principal", "gemini-3.5-flash-lite"])
        self.assertIn("sobrecarregada", str(ctx.exception))
        self.assertEqual(b.model, "principal")  # voltou ao modelo escolhido

        ok = iter([AiError("a IA está sobrecarregada no momento (x)"), {"ok": 2}])

        def second_works(system, payload, schema, audio=None):
            r = next(ok)
            if isinstance(r, Exception):
                raise r
            return r

        with mock.patch.object(b, "_complete", side_effect=second_works):
            self.assertEqual(b.complete("s", {}, {}), {"ok": 2})
        self.assertEqual(b.model, "principal")

    def test_outros_erros_nao_trocam_de_modelo(self):
        b = GeminiBackend("k", "principal")
        with mock.patch.object(b, "_complete", side_effect=AiError("a chave de IA foi recusada (400).")) as m:
            with self.assertRaises(AiError):
                b.complete("s", {}, {})
        self.assertEqual(m.call_count, 1)

    def test_sem_reserva_quando_o_modelo_ja_e_o_leve(self):
        self.assertIsNone(GeminiBackend("k", "gemini-3.5-flash-lite").fallback_model)


class ReservaEMemoria(unittest.TestCase):
    def setUp(self):
        GeminiBackend._unhealthy.clear()

    def _fake(self, bad_models, calls):
        def fake(request, timeout):
            model = request.full_url.split("/models/")[1].split(":")[0]
            calls.append(model)
            if model in bad_models:
                raise TimeoutError("timed out")
            ok = {"candidates": [{"content": {"parts": [{"text": "{\"ok\": 1}"}]}}]}
            return io.BytesIO(json.dumps(ok).encode())
        return fake

    def test_timeout_tambem_aciona_a_reserva(self):
        calls = []
        with mock.patch("urllib.request.urlopen", self._fake({"gemini-x"}, calls)):
            out = GeminiBackend("k", model="gemini-x", retry_waits=()).complete("s", {}, {"type": "object"})
        self.assertEqual(out, {"ok": 1})
        self.assertEqual(calls, ["gemini-x", GEMINI_FALLBACK_MODEL])

    def test_depois_da_falha_vai_direto_para_a_reserva(self):
        calls = []
        with mock.patch("urllib.request.urlopen", self._fake({"gemini-x"}, calls)):
            GeminiBackend("k", model="gemini-x", retry_waits=()).complete("s", {}, {"type": "object"})
            calls.clear()
            GeminiBackend("k", model="gemini-x", retry_waits=()).complete("s", {}, {"type": "object"})
        self.assertEqual(calls, [GEMINI_FALLBACK_MODEL])

    def test_falhas_vao_para_o_log(self):
        from lmu_engineer.ai import backend as b
        lines = []
        b.log_hook = lines.append
        try:
            with mock.patch("urllib.request.urlopen", self._fake({"gemini-x", GEMINI_FALLBACK_MODEL}, [])):
                with self.assertRaises(AiError):
                    GeminiBackend("k", model="gemini-x", retry_waits=()).complete("s", {}, {"type": "object"})
        finally:
            b.log_hook = None
        self.assertTrue(any("gemini-x" in l for l in lines))


class TesteDaIa(unittest.TestCase):
    def _controller(self):
        import tempfile
        from pathlib import Path
        from lmu_engineer.engine.cars import CarStore
        from lmu_engineer.gui.controller import Controller
        tmp = Path(tempfile.mkdtemp())
        with mock.patch("lmu_engineer.core.config.config_path", lambda: tmp / "c.json"):
            c = Controller(CarStore(user=tmp / "u"))
        c._voice_log = lambda t: None
        return c

    def test_sem_chave_avisa(self):
        c = self._controller()
        c.cfg.ai_gemini_key = None
        self.assertFalse(c.test_ai().ok)

    def test_mostra_ok_e_o_motivo_da_falha(self):
        c = self._controller()

        class Bom:
            def complete(self, s, p, schema):
                return {"ok": True}

        class Ruim:
            def complete(self, s, p, schema):
                raise AiError("modelo de IA não encontrado")

        self.assertTrue(c.test_ai(backend=Bom()).ok)
        r = c.test_ai(backend=Ruim())
        self.assertFalse(r.ok)
        self.assertIn("não encontrado", r.text)
