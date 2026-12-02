import base64
import io
import json
import tempfile
import time
import unittest
import urllib.error
import wave
from pathlib import Path
from unittest import mock

from lmu_engineer.ai import router
from lmu_engineer.ai.backend import AiError, AnthropicBackend, GeminiBackend
from lmu_engineer.race import clair, voice
from lmu_engineer.race.state import RaceState, Resource
from lmu_engineer.race.voice import SAMPLE_RATE, VoiceLoop


class Falso:
    supports_audio = True

    def __init__(self, reply):
        self.reply, self.calls = reply, []

    def complete(self, system, payload, schema, audio=None):
        self.calls.append((system, payload, schema, audio))
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


def estado():
    return RaceState(time_left_s=3600, time_to_line_s=50, lap_times_s=[210, 212, 211],
                     fuel=Resource("combustível", "litros", 20, [3.0, 3.1, 3.0], capacity=90),
                     energy=Resource("energia virtual", "por cento", 60, [2.5, 2.5]))


class Escolha(unittest.TestCase):
    def test_so_aceita_opcoes_da_lista(self):
        ok = router.route(Falso({"transcricao": "  fala o combustível ", "intencao": "resumo_combustivel", "energia": False}), b"x")
        self.assertEqual((ok.transcript, ok.intent, ok.energy), ("fala o combustível", "resumo_combustivel", False))
        for ruim in ({"intencao": "apagar_tudo", "transcricao": "x", "energia": False},
                     {"intencao": "nenhuma", "transcricao": "x", "energia": False}, {}, "texto", None):
            self.assertIsNone(router.route(Falso(ruim), b"x").intent)

    def test_o_pedido_leva_so_as_opcoes_e_o_audio(self):
        fake = Falso({"intencao": "voltas", "transcricao": "", "energia": False})
        router.route(fake, b"AUDIO")
        system, payload, schema, audio = fake.calls[0]
        self.assertEqual(set(payload), {"opcoes"})
        self.assertEqual(audio, b"AUDIO")
        self.assertEqual(set(schema["properties"]["intencao"]["enum"]), set(clair.INTENT_DOCS) | {"nenhuma"})

    def test_provedor_sem_audio_avisa(self):
        with self.assertRaises(AiError):
            router.route(AnthropicBackend("k"), b"x")

    def test_wav_valido(self):
        wav = router.pcm_to_wav(b"\0\0" * 1600)
        with wave.open(io.BytesIO(wav)) as w:
            self.assertEqual((w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()), (1, 2, 16000, 1600))


class GeminiComAudio(unittest.TestCase):
    def test_audio_vai_em_base64_como_dado_embutido(self):
        got = []

        def fake(request, timeout):
            got.append(json.loads(request.data))
            ok = {"candidates": [{"content": {"parts": [{"text": json.dumps({"ok": 1})}]}}]}
            return io.BytesIO(json.dumps(ok).encode())

        with mock.patch("urllib.request.urlopen", fake):
            GeminiBackend("k").complete("s", {"a": 1}, {"type": "object"}, audio=b"RIFFxx")
        parts = got[0]["contents"][0]["parts"]
        self.assertEqual(parts[1]["inlineData"]["mimeType"], "audio/wav")
        self.assertEqual(base64.b64decode(parts[1]["inlineData"]["data"]), b"RIFFxx")

    def test_sem_audio_nao_manda_o_campo(self):
        got = []

        def fake(request, timeout):
            got.append(json.loads(request.data))
            ok = {"candidates": [{"content": {"parts": [{"text": "{}"}]}}]}
            return io.BytesIO(json.dumps(ok).encode())

        with mock.patch("urllib.request.urlopen", fake):
            GeminiBackend("k").complete("s", {}, {"type": "object"})
        self.assertEqual(len(got[0]["contents"][0]["parts"]), 1)


class ExecutaPelaIntencao(unittest.TestCase):
    def test_toda_intencao_canonica_e_entendida_e_respondida(self):
        s = estado()
        s.place, s.class_place, s.gap_ahead_s, s.gap_behind_s = 3, 2, 4.5, 2.0
        s.tire_temp_c = s.brake_temp_c = [90.0, 91.0, 92.0, 93.0]
        for intent in clair.INTENT_DOCS:
            self.assertEqual(clair.detect(clair.CANONICAL[intent]), intent, intent)
            said = clair.answer_intent(intent, s)
            self.assertFalse(said.startswith("Não entendi"), (intent, said))

    def test_energia_troca_o_recurso(self):
        s = estado()
        s.energy.now = 20.0  # não dá para 18 voltas a 2,5 por volta: precisa colocar
        self.assertIn("litros", clair.answer_intent("abastecer", s, energy=False))
        self.assertIn("por cento", clair.answer_intent("abastecer", s, energy=True))
        self.assertIsNone(clair.answer_intent("inexistente", s))


class Controlador(unittest.TestCase):
    def setUp(self):
        from lmu_engineer.engine.cars import CarStore
        from lmu_engineer.gui.controller import Controller
        from lmu_engineer.race.telemetry import LiveFeed, Tracker

        tmp = tempfile.mkdtemp()
        with mock.patch("lmu_engineer.core.config.config_path", lambda: Path(tmp) / "c.json"):
            self.c = Controller(CarStore(user=Path(tmp) / "u"))
        self.tracker = Tracker()
        self.tracker.state = estado()
        self.c.feed = LiveFeed(tracker=self.tracker, open_game=lambda: None)
        self.c.feed.start = lambda: None  # sem fio de fundo: o estado fica o que o teste pôs
        self.c._voice_log = lambda t: None
        from lmu_engineer.ai.memory import Memory
        self.c._memory = Memory(Path(tmp) / "aprendizado.json")
        self.mem_path = Path(tmp) / "aprendizado.json"

    def test_so_chama_a_ia_quando_o_local_nao_entende(self):
        self.assertIsNone(self.c.clair_ask_voice("blá blá"))
        self.assertIn("Combustível", self.c.clair_ask_voice("combustível"))

    def test_ia_escolhe_e_o_app_calcula(self):
        fake = Falso({"transcricao": "me diz a situação da gasolina", "intencao": "resumo_combustivel", "energia": False})
        said = self.c.clair_route_audio(b"\0\0" * 8000, backend=fake)
        self.assertIn("20,0 litros", said)

    def test_ia_nao_entendeu_devolve_none(self):
        fake = Falso({"transcricao": "?", "intencao": "nenhuma", "energia": False})
        self.assertIsNone(self.c.clair_route_audio(b"\0\0" * 8000, backend=fake))

    def test_sem_chave_ou_outro_provedor_nao_chama_a_ia(self):
        self.c.cfg.ai_provider = "gemini"
        self.c.cfg.ai_gemini_key = None
        with mock.patch.dict("os.environ", {}, clear=True):
            self.assertIsNone(self.c.clair_route_audio(b"\0\0" * 8000))
        self.c.cfg.ai_provider = "anthropic"
        self.c.cfg.ai_api_key = "k"
        self.assertIsNone(self.c.clair_route_audio(b"\0\0" * 8000))

    def test_espera_curta_na_corrida(self):
        self.c.cfg.ai_provider, self.c.cfg.ai_gemini_key = "gemini", "k"
        with mock.patch("lmu_engineer.gui.controller.make_backend") as mk:
            mk.return_value = Falso({"intencao": "nenhuma", "transcricao": "", "energia": False})
            self.c.clair_route_audio(b"\0\0" * 8000)
        kw = mk.call_args_list[0].kwargs
        self.assertEqual((kw["timeout"], kw["retry_waits"]), (6.0, ()))
        self.assertEqual(mk.call_args_list[1].kwargs["timeout"], self.c.ANALYSIS_TIMEOUT)


class Botao:
    def __init__(self, states):
        self.states, self.last = list(states), set()

    def pressed(self):
        if self.states:
            self.last = self.states.pop(0)
        return self.last


class Gravador:
    def start(self):
        pass

    def stop(self):
        return b"\0" * int(SAMPLE_RATE * 2 * 1.0)


class Fala:
    def __init__(self):
        self.said, self.beeps = [], []

    def say(self, t):
        self.said.append(t)

    def beep(self, k="start"):
        self.beeps.append(k)


class Entendedor:
    def __init__(self, text):
        self.text = text

    def transcribe(self, pcm):
        return self.text


def rodar(text, ask, fallback):
    spk = Fala()
    loop = VoiceLoop(Botao([{3}] * 14 + [set()] * 6), 3, Gravador(), Entendedor(text), spk, ask, None, fallback)
    with mock.patch.object(voice, "MIN_AUDIO_S", 0.0):
        loop.start()
        time.sleep(1.0)
        loop.stop()
        time.sleep(0.06)
    return spk


class VozComIA(unittest.TestCase):
    def test_local_entendeu_nao_chama_a_ia(self):
        chamadas = []
        spk = rodar("voltas", lambda t: "local", lambda a, t="": chamadas.append(1) or "ia")
        self.assertEqual((spk.said, chamadas), (["local"], []))
        self.assertNotIn("think", spk.beeps)

    def test_local_nao_entendeu_ia_responde_com_bipe_diferente(self):
        spk = rodar("", lambda t: None, lambda a, t="": "resposta da ia")
        self.assertEqual(spk.said, ["resposta da ia"])
        self.assertIn("think", spk.beeps)

    def test_ia_fora_do_ar_cai_em_nao_entendi(self):
        def cai(audio):
            raise AiError("sem internet")

        spk = rodar("coisa estranha", lambda t: None, cai)
        self.assertEqual(spk.said, ["IA sem resposta. Repita."])

    def test_ia_nao_entendeu_tambem(self):
        spk = rodar("", lambda t: None, lambda a, t="": None)
        self.assertEqual(spk.said, ["Não entendi. Repita."])

    def test_sem_ia_configurada_continua_como_antes(self):
        spk = rodar("voltas", lambda t: "ok", None)
        self.assertEqual(spk.said, ["ok"])


if __name__ == "__main__":
    unittest.main()


class Analise(unittest.TestCase):
    def test_snapshot_so_tem_numeros_medidos(self):
        d = clair.snapshot(estado())
        self.assertEqual(d["combustivel"]["agora"], 20)
        self.assertNotIn("posicao_geral", d)
        self.assertIsNone(clair.snapshot(None))

    def test_sem_dados_o_pedido_nao_muda(self):
        fake = Falso({"intencao": "nenhuma", "transcricao": "x", "energia": False, "analise": "ignorada"})
        r = router.route(fake, b"x")
        self.assertEqual(r.analysis, "")
        self.assertNotIn("analise", fake.calls[0][2]["properties"])

    def test_com_dados_a_ia_analisa_quando_nao_ha_pergunta_pronta(self):
        fake = Falso({"intencao": "nenhuma", "transcricao": "por que o pneu esquenta", "energia": False,
                      "analise": " Traseiros 97 graus, acima do ideal. "})
        r = router.route(fake, b"x", data=clair.snapshot(estado()))
        self.assertIsNone(r.intent)
        self.assertEqual(r.analysis, "Traseiros 97 graus, acima do ideal.")
        system, payload, schema, _ = fake.calls[0]
        self.assertIn("dados", payload)
        self.assertIn("analise", schema["required"])
        self.assertIn("SOMENTE", system)


class Sequencia:
    supports_audio = True

    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def complete(self, system, payload, schema, audio=None):
        self.calls.append((system, payload, schema, audio))
        return self.replies.pop(0)


class Aprendizado(Controlador):
    PEDE = {"transcricao": "por que o pneu traseiro esquenta tanto", "intencao": "nenhuma", "energia": False,
            "analise": "", "precisa_dados": ["pneus", "freios", "grupo_inventado"]}

    def setUp(self):
        super().setUp()
        self.tracker.state.tire_temp_c = [60, 62, 95, 97]
        self.tracker.state.tire_optimal_c = 89
        self.tracker.state.brake_temp_c = [400, 410, 300, 305]
        self.c._speaker = mock.Mock()

    def test_ia_pede_dados_clair_avisa_e_a_segunda_chamada_recebe_tudo(self):
        fake = Sequencia(self.PEDE, {"analise": "Traseiros 9 graus acima do ideal."})
        said = self.c.clair_route_audio(b"\0\0" * 8000, text="pneu esquenta", backend=fake)
        self.assertEqual(said, "Traseiros 9 graus acima do ideal.")
        self.c._speaker.say.assert_called_with("Analisando.")
        (_, p1, _, a1), (_, p2, _, a2) = fake.calls
        self.assertIsNotNone(a1)
        self.assertIsNone(a2)  # a 2ª etapa trabalha só com os dados, sem reenviar o áudio
        self.assertEqual(set(p2["dados"]) >= {"pneus", "freios"}, True)
        self.assertEqual(p2["dados"]["pneus"]["distancia_do_ideal"]["TD"], 8)
        self.assertEqual(p2["dados"]["pneus"]["traseiros_menos_dianteiros"], 35.0)
        self.assertNotIn("pneus", p1["dados"])  # na 1ª só o resumo

    def test_aprende_e_na_proxima_ja_manda_completo_numa_chamada_so(self):
        self.c.clair_route_audio(b"\0\0" * 8000, text="pneu esquenta",
                                backend=Sequencia(self.PEDE, {"analise": "ok"}))
        self.assertTrue(self.mem_path.exists())
        fake = Sequencia({"transcricao": "x", "intencao": "nenhuma", "energia": False,
                          "analise": "Traseiros quentes.", "precisa_dados": []})
        said = self.c.clair_route_audio(b"\0\0" * 8000, text="por que o pneu esquenta tanto", backend=fake)
        self.assertEqual(said, "Traseiros quentes.")
        self.assertEqual(len(fake.calls), 1)
        self.assertIn("pneus", fake.calls[0][1]["dados"])
        self.assertIn("freios", fake.calls[0][1]["dados"])

    def test_pergunta_diferente_nao_usa_o_que_foi_aprendido(self):
        self.c.clair_route_audio(b"\0\0" * 8000, text="pneu esquenta", backend=Sequencia(self.PEDE, {"analise": "ok"}))
        fake = Sequencia({"transcricao": "", "intencao": "nenhuma", "energia": False, "analise": "", "precisa_dados": []})
        self.c.clair_route_audio(b"\0\0" * 8000, text="qual o clima da pista", backend=fake)
        self.assertNotIn("pneus", fake.calls[0][1]["dados"])

    def test_analise_vazia_nao_aprende(self):
        self.c.clair_route_audio(b"\0\0" * 8000, text="pneu esquenta", backend=Sequencia(self.PEDE, {"analise": ""}))
        self.assertFalse(self.mem_path.exists())

    def test_sem_telemetria_nao_analisa(self):
        self.tracker.state = None
        fake = Sequencia(dict(self.PEDE))
        self.assertIsNone(self.c.clair_route_audio(b"\0\0" * 8000, text="x", backend=fake))


class MemoriaDoClair(unittest.TestCase):
    def test_arquivo_ruim_ou_inexistente_nao_quebra_e_apagar_zera(self):
        from lmu_engineer.ai.memory import Memory
        tmp = Path(tempfile.mkdtemp())
        bad = tmp / "m.json"
        bad.write_text("{lixo", encoding="utf-8")
        m = Memory(bad)
        self.assertEqual(m.lookup("pneu"), [])
        m.learn("pneu esquenta", ["pneus"])
        self.assertEqual(Memory(bad).lookup("pneu esquenta"), ["pneus"])
        m.learn("pneu esquenta", ["freios"])
        self.assertEqual(Memory(bad).lookup("pneu esquenta"), ["freios", "pneus"])


class SessaoDoClair(Controlador):
    def test_zerar_pede_confirmacao_e_so_zera_com_confirmar(self):
        self.tracker.diary.add_qa("a", "b")
        self.assertIn("confirmar", self.c.clair_ask("Clair, nova corrida").lower())
        self.assertTrue(self.tracker.diary.qa)             # ainda não zerou
        self.assertIn("zerada", self.c.clair_ask("confirmar"))
        self.assertFalse(self.tracker.diary.qa)
        self.assertIsNone(self.tracker.state)

    def test_confirmar_sozinho_ou_fora_do_prazo_nao_faz_nada(self):
        self.assertNotIn("zerada", self.c.clair_ask("confirmar"))
        self.c.clair_ask("zerar a sessão")
        with mock.patch("lmu_engineer.gui.controller.time.monotonic", return_value=time.monotonic() + 60):
            self.assertNotIn("zerada", self.c.clair_ask("confirmar"))
        self.assertIsNotNone(self.tracker.state)

    def test_outra_pergunta_cancela_o_pedido(self):
        self.c.clair_ask("nova corrida")
        self.c.clair_ask("quantas voltas faltam")
        self.assertNotIn("zerada", self.c.clair_ask("confirmar"))

    def test_por_voz_o_comando_vai_direto_sem_ia(self):
        self.assertIn("confirmar", self.c.clair_ask_voice("nova corrida").lower())
        self.assertIn("zerada", self.c.clair_ask_voice("confirmar"))

    def test_a_ia_nunca_pode_zerar(self):
        self.assertNotIn("reiniciar", clair.INTENT_DOCS)
        self.assertTrue(all("zer" not in k and "reinic" not in k for k in clair.INTENT_DOCS))
        self.assertIn("nova corrida", clair.phrases())

    def test_respostas_viram_historico_e_vao_para_a_ia(self):
        self.c.clair_ask("combustível")
        fake = Sequencia({"transcricao": "x", "intencao": "nenhuma", "energia": False, "analise": "ok", "precisa_dados": []})
        self.c.clair_route_audio(b"\0\0" * 8000, text="y", backend=fake)
        hist = fake.calls[0][1]["historico_da_corrida"]
        self.assertEqual(hist["ultimas_perguntas_e_respostas"][0]["pergunta"], "combustível")


class RepetirEVozes(Controlador):
    def test_repete_a_ultima_informacao_sem_recalcular_e_sem_sobrescrever(self):
        self.assertIn("Ainda não falei", self.c.clair_ask("repete"))
        first = self.c.clair_ask("quanto tempo falta")
        self.assertEqual(self.c.clair_ask("repete por favor"), first)
        self.assertEqual(self.c.clair_ask_voice("não ouvi"), first)
        self.assertEqual(self.c.clair_ask("pode repetir"), first)   # repetir não troca a "última"
        other = self.c.clair_ask("combustível")
        self.assertEqual(self.c.clair_ask("de novo"), other)

    def test_repetir_vai_direto_sem_ia_e_a_ia_nao_pode_pedir(self):
        self.assertNotIn("repetir", clair.INTENT_DOCS)
        self.assertTrue(all("repet" not in k for k in clair.INTENT_DOCS))
        for p in ("repete", "pode repetir"):
            self.assertIn(p, clair.phrases())
        self.assertIsNotNone(self.c.clair_ask_voice("repita"))

    def test_a_ia_tambem_alimenta_o_repete(self):
        fake = Sequencia({"transcricao": "x", "intencao": "nenhuma", "energia": False, "analise": "Traseiros quentes.",
                          "precisa_dados": []})
        self.c.clair_route_audio(b"\0\0" * 8000, text="y", backend=fake)
        self.assertEqual(self.c.clair_ask("repete"), "Traseiros quentes.")

    def test_escolher_voz_guarda_na_configuracao_e_manda_ao_speaker(self):
        spk = mock.Mock(voice_name="Microsoft Maria Desktop", engine_used="powershell")
        spk.say.return_value = ""
        self.c._speaker = spk
        self.c.cfg.save = lambda *a, **k: None
        r = self.c.voice_choose("Microsoft Maria Desktop|pt-BR")
        self.assertTrue(r.ok)
        self.assertEqual(self.c.cfg.voice_tts, "Microsoft Maria Desktop")
        self.assertEqual(spk.preferred, "Microsoft Maria Desktop")
        self.c.voice_choose("Automática (português)")
        self.assertEqual(self.c.cfg.voice_tts, "")

    def test_lista_de_vozes_poe_portugues_primeiro(self):
        with mock.patch("lmu_engineer.race.voice.list_voices",
                        return_value=["David|en-US", "Maria|pt-BR", "Zira|en-US", "Helia|pt-PT"]):
            self.assertEqual(self.c.voice_list(), ["Maria|pt-BR", "Helia|pt-PT", "David|en-US", "Zira|en-US"])

    def test_a_voz_escolhida_vai_na_primeira_linha_do_texto_enviado_ao_powershell(self):
        from lmu_engineer.race import voice
        spk = voice.Speaker()
        spk._ps_ok = True
        spk.preferred = "Microsoft Daniel"
        proc = mock.Mock(returncode=0)
        proc.communicate.return_value = (b"Microsoft Daniel\r\n", b"")
        with mock.patch("subprocess.Popen", return_value=proc):
            spk.say("oi", wait=True, timeout=5)
        self.assertEqual(proc.communicate.call_args.args[0], "Microsoft Daniel\noi".encode("utf-8"))


class Marcacoes(Controlador):
    def setUp(self):
        super().setUp()
        self.tmp = Path(tempfile.mkdtemp())
        from lmu_engineer.race.marks import CornerMap
        self.tracker.corners = CornerMap(self.tmp / "curvas.json")
        self.at(dist=1230.0, laps=4)

    def at(self, dist, laps=None):
        st = self.tracker.state
        st.lap_dist_m, st.track_length_m, st.track_name = dist, 13626.0, "Circuit de la Sarthe"
        if laps is not None:
            st.laps_done = laps

    def test_marca_numera_e_consulta(self):
        self.assertEqual(self.c.clair_ask("Clair, marque esse ponto"), "Evento 1 marcado.")
        self.at(5000.0, 5)
        self.assertEqual(self.c.clair_ask("agora"), "Evento 2 marcado.")
        self.assertEqual(self.c.clair_ask("quantos eventos você marcou"), "2 eventos.")
        self.assertEqual(self.c.clair_ask("qual o evento um"),
                         "Evento 1: volta 5, a 1230 metros da linha.")
        self.assertIn("volta 6", self.c.clair_ask("qual o evento 2"))
        self.assertEqual(self.c.clair_ask("Clair, qual o evento três"), "Não tenho o evento 3. Há 2.")

    def test_ensinar_curvas_e_ver_o_numero_no_evento(self):
        self.at(1250.0)
        self.assertEqual(self.c.clair_ask("esta é a curva dois"), "Curva 2 aprendida nesta pista.")
        self.at(8400.0)
        self.c.clair_ask("esta é a curva quinze")
        self.at(1190.0)
        self.assertEqual(self.c.clair_ask("marque"), "Evento 1 marcado, curva 2.")
        self.at(8500.0)
        self.c.clair_ask("agora")
        self.at(4000.0)
        self.c.clair_ask("marca aí")  # longe de qualquer curva ensinada
        self.assertEqual(self.c.clair_ask("qual o evento 2"), "Evento 2: curva 15, volta 5.")
        self.assertIn("metros da linha", self.c.clair_ask("qual o evento 3"))
        listed = self.c.clair_ask("lista os eventos")
        self.assertTrue(listed.startswith("Evento 1: curva 2, volta 5. Evento 2: curva 15, volta 5."), listed)
        from lmu_engineer.race.marks import CornerMap
        self.assertEqual(CornerMap(self.tmp / "curvas.json").corner_at("Circuit de la Sarthe", 1240.0), 2)  # ficou salvo

    def test_curva_vale_na_virada_da_volta(self):
        self.tracker.corners.learn("Circuit de la Sarthe", 1, 20.0)
        self.at(13600.0)  # 46 m antes da linha = perto do ápice em 20 m (a pista é circular)
        self.assertEqual(self.c.clair_ask("marque"), "Evento 1 marcado, curva 1.")

    def test_sem_telemetria_nao_marca_mas_consulta(self):
        self.c.clair_ask("marque")
        self.tracker.state = None   # saiu para o menu: a lista continua
        self.assertEqual(self.c.clair_ask("marque"), "Não consigo marcar agora: o jogo não está em tempo real.")
        self.assertEqual(self.c.clair_ask("quantos eventos"), "1 evento.")
        self.assertIn("Evento 1", self.c.clair_ask_voice("qual o evento um"))

    def test_nova_sessao_zera_as_marcacoes_mas_nao_o_mapa_de_curvas(self):
        self.c.clair_ask("marque")
        self.tracker.corners.learn("Circuit de la Sarthe", 3, 500.0)
        self.tracker.reset()
        self.assertEqual(self.c.clair_ask("quantos eventos"), "Nenhum evento marcado.")
        self.assertEqual(self.tracker.corners.known("Circuit de la Sarthe"), 1)

    def test_pelo_microfone_vai_direto_sem_ia_e_o_repete_funciona(self):
        for frase in ("agora", "marque esse ponto", "qual o evento um", "quantos eventos"):
            self.assertIsNotNone(self.c.clair_ask_voice(frase), frase)
        self.assertEqual(self.c.clair_ask("repete"), self.c.clair_ask("quantos eventos"))
        self.assertNotIn("marcar", clair.INTENT_DOCS)
        for p in ("agora", "qual o evento um", "esta é a curva vinte e três", "quantos eventos"):
            self.assertIn(p, clair.phrases())

    def test_conversas_comuns_nao_viram_marcacao(self):
        for frase in ("quanto tempo falta", "combustível agora", "pneus", "como estão os pneus agora", "qual a minha posição"):
            self.assertIsNone(clair.mark_command(frase), frase)
        self.assertEqual(clair.parse_number("vinte e três"), 23)
        self.assertEqual(clair.parse_number("evento 12"), 12)
        self.assertIsNone(clair.parse_number("sem numero"))


class ListaSalvaEFeedback(Marcacoes):
    def setUp(self):
        super().setUp()
        from lmu_engineer.race.marks import Marks
        self.tracker.marks = Marks(self.tmp / "marcacoes.json")

    def test_nova_sessao_zera_as_marcacoes_mas_nao_o_mapa_de_curvas(self):
        self.c.clair_ask("marque")
        self.tracker.corners.learn("Circuit de la Sarthe", 3, 500.0)
        self.tracker.reset()
        self.assertEqual(len(self.tracker.marks), 0)  # em memória zera; o arquivo guarda a última lista
        self.assertEqual(self.tracker.corners.known("Circuit de la Sarthe"), 1)

    def test_lista_continua_consultavel_depois_de_zerar_a_sessao(self):
        self.c.clair_ask("marque")
        self.tracker.reset()  # sessão mudou
        self.assertEqual(self.c.clair_ask("quantos eventos"), "Da sessão anterior: 1 evento.")
        self.assertIn("Da sessão anterior", self.c.clair_ask("qual o evento um"))
        self.assertIn("Evento;Curva", (self.tmp / "marcacoes.txt").read_text(encoding="utf-8"))

    def test_nova_marcacao_comeca_lista_nova(self):
        self.c.clair_ask("marque")
        self.c.clair_ask("marque")
        self.tracker.reset()
        self.tracker.state = estado()  # a próxima leitura do jogo traz o estado de volta
        self.at(900.0, 1)
        self.c.clair_ask("marque")
        self.assertEqual(self.c.clair_ask("quantos eventos"), "1 evento.")

    def test_pergunta_o_que_falta_ler(self):
        said = self.c.clair_ask("o que está faltando")
        self.assertTrue(said.startswith("Não estou lendo"), said)
        self.assertIsNotNone(self.c.clair_ask_voice("o que você não está lendo"))

    def test_relatorio_de_dados_lista_lido_e_nao_lido(self):
        report = self.c.clair_data_report()
        self.assertTrue(report.ok)
        self.assertTrue(any(l.startswith("NÃO LIDO") for l in report.lines))
