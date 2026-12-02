import io
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from lmu_engineer.race import clair, voice
from lmu_engineer.race.voice import SAMPLE_RATE, VoiceError, VoiceLoop


class Botao:
    """Botão do volante simulado: lista de estados lidos, um por consulta."""

    def __init__(self, states):
        self.states = list(states)
        self.last = set()

    def pressed(self):
        if self.states:
            self.last = self.states.pop(0)
        return self.last


class Gravador:
    def __init__(self, seconds=1.0):
        self.seconds, self.started, self.stopped = seconds, 0, 0

    def start(self):
        self.started += 1

    def stop(self):
        self.stopped += 1
        return b"\0" * int(SAMPLE_RATE * 2 * self.seconds)


class Entendedor:
    def __init__(self, text):
        self.text = text
        self.calls = 0

    def transcribe(self, pcm):
        self.calls += 1
        return self.text


class Fala:
    def __init__(self):
        self.said, self.beeps = [], []

    def say(self, t):
        self.said.append(t)

    def beep(self, k="start"):
        self.beeps.append(k)


def run_loop(states, text="quantas voltas faltam", seconds=1.0, hold=0.45):
    rec, spk, log = Gravador(seconds), Fala(), []
    loop = VoiceLoop(Botao(states), 3, rec, Entendedor(text), spk, lambda t: f"resposta para {t}", log.append)
    loop.start()
    time.sleep(hold)
    loop.stop()
    time.sleep(0.06)
    return loop, rec, spk, log


class Laco(unittest.TestCase):
    def test_segurar_falar_soltar_responde_em_voz(self):
        # segura o botão 3 por ~0,5 s e solta
        held = [{3}] * 14 + [set()] * 5
        with mock.patch.object(voice, "MIN_AUDIO_S", 0.0):
            loop, rec, spk, log = run_loop(held, hold=1.0)
        self.assertEqual((rec.started, rec.stopped), (1, 1))
        self.assertEqual(spk.beeps, ["start", "stop"])
        self.assertEqual(spk.said, ["resposta para quantas voltas faltam"])
        self.assertTrue(any("ouvi" in line for line in log))

    def test_outro_botao_nao_faz_nada(self):
        loop, rec, spk, _ = run_loop([{5}] * 10 + [set()] * 3)
        self.assertEqual((rec.started, spk.said), (0, []))

    def test_toque_curto_e_ignorado(self):
        loop, rec, spk, _ = run_loop([{3}, set()] + [set()] * 3, seconds=0.1)
        self.assertEqual(spk.said, [])

    def test_nada_reconhecido_pede_para_repetir(self):
        held = [{3}] * 14 + [set()] * 5
        with mock.patch.object(voice, "MIN_AUDIO_S", 0.0):
            loop, rec, spk, log = run_loop(held, text="", hold=1.0)
        self.assertEqual(spk.said, ["Não entendi. Repita."])

    def test_erro_do_microfone_avisa_por_voz_e_continua(self):
        class Quebrado(Gravador):
            def start(self):
                raise OSError("sem microfone")

        spk = Fala()
        loop = VoiceLoop(Botao([{3}] * 4 + [set()] * 6), 3, Quebrado(), Entendedor("x"), spk, lambda t: "r")
        loop.start()
        time.sleep(0.3)
        loop.stop()
        self.assertIn("microfone", spk.said[0])
        self.assertIn("sem microfone", loop.error)


class Desligar(unittest.TestCase):
    def test_desligar_com_botao_apertado_fecha_o_microfone(self):
        rec, spk = Gravador(), Fala()
        loop = VoiceLoop(Botao([{3}] * 1000), 3, rec, Entendedor("x"), spk, lambda t: "r")
        loop.start()
        time.sleep(0.2)
        self.assertEqual((rec.started, rec.stopped), (1, 0))
        loop.stop()
        time.sleep(0.2)
        self.assertEqual(rec.stopped, 1)


class Aprender(unittest.TestCase):
    def test_devolve_o_primeiro_botao_novo(self):
        states = [set(), set(), {7}, {7}]
        self.assertEqual(voice.learn_button(Botao(states), timeout=2, sleep=lambda s: None), 7)

    def test_ignora_botao_ja_apertado_no_inicio(self):
        self.assertEqual(voice.learn_button(Botao([{2}, {2}, {2, 9}]), timeout=2, sleep=lambda s: None), 9)

    def test_sem_aperto_devolve_none(self):
        t = iter(range(100))
        self.assertIsNone(voice.learn_button(Botao([set()] * 50), timeout=3, sleep=lambda s: None, clock=lambda: next(t)))


class AprenderEmVariosDispositivos(unittest.TestCase):
    def test_acha_o_volante_que_nao_e_o_zero(self):
        sources = {0: Botao([set()] * 20), 1: Botao([set(), set(), {11}])}
        self.assertEqual(voice.learn_any(sources, timeout=2, sleep=lambda s: None), (1, 11))

    def test_ignora_botao_ja_apertado_em_outro_dispositivo(self):
        sources = {0: Botao([{4}] * 20), 1: Botao([set(), {6}])}
        self.assertEqual(voice.learn_any(sources, timeout=2, sleep=lambda s: None), (1, 6))


class FilaDeFala(unittest.TestCase):
    def test_clear_descarta_o_que_ainda_nao_foi_falado(self):
        spk = voice.Speaker()
        spk._q.put(("say", "velho"))
        spk._q.put(("beep", "stop"))
        spk.clear()
        self.assertTrue(spk._q.empty())


class Modelo(unittest.TestCase):
    def test_baixa_e_instala_sem_deixar_lixo(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("vosk-model-small-pt-0.3/am/final.mdl", "x")
            zf.writestr("vosk-model-small-pt-0.3/conf/model.conf", "x")
        opener = lambda url, timeout: io.BytesIO(buf.getvalue())
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "vosk-pt"
            msgs = []
            voice.download_model(dest, msgs.append, opener)
            self.assertTrue((dest / "am" / "final.mdl").exists())
            self.assertTrue(voice.VoskRecognizer(dest).available())
            self.assertFalse((Path(tmp) / "vosk-pt.tmp").exists())
            voice.download_model(dest, None, opener)  # de novo: substitui sem erro
        self.assertTrue(msgs)

    def test_download_cortado_ou_corrompido_nao_estraga_o_modelo_antigo(self):
        import http.client

        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "vosk-pt"
            (dest / "am").mkdir(parents=True)
            (dest / "am" / "antigo.mdl").write_text("ok")

            def cortado(url, timeout):
                raise http.client.IncompleteRead(b"x")

            with self.assertRaises(VoiceError):
                voice.download_model(dest, None, cortado)
            with self.assertRaises(VoiceError) as ctx:
                voice.download_model(dest, None, lambda url, timeout: io.BytesIO(b"isto nao e zip"))
            self.assertIn("corrompido", str(ctx.exception))
            self.assertTrue((dest / "am" / "antigo.mdl").exists())
            self.assertFalse((Path(tmp) / "vosk-pt.tmp").exists())

    def test_sem_internet_da_erro_claro(self):
        def fail(url, timeout):
            raise OSError("sem rede")

        with self.assertRaises(VoiceError) as ctx:
            voice.download_model(Path(tempfile.mkdtemp()) / "m", None, fail)
        self.assertIn("internet", str(ctx.exception))

    def test_sem_modelo_nao_reconhece(self):
        rec = voice.VoskRecognizer(Path(tempfile.mkdtemp()) / "nada")
        self.assertFalse(rec.available())
        with self.assertRaises(VoiceError):
            rec._load()


class Frases(unittest.TestCase):
    def test_todas_as_frases_da_gramatica_sao_entendidas(self):
        for intent, group in clair.PHRASES.items():
            for phrase in group:
                self.assertEqual(clair.detect(phrase), intent, phrase)
                self.assertEqual(clair.detect("clair " + phrase), intent, phrase)

    def test_erro_de_uma_palavra_do_reconhecimento_ainda_acha(self):
        self.assertEqual(clair.detect("quantas voltas faltão"), "voltas")
        self.assertEqual(clair.detect("quanto devo abastece"), "abastecer")

    def test_conversa_fiada_nao_vira_comando(self):
        self.assertIsNone(clair.detect("bom dia tudo bem"))
        self.assertIsNone(clair.detect("oi"))

    def test_gramatica_inclui_prefixo_clair(self):
        ph = clair.phrases()
        self.assertIn("quantas voltas faltam", ph)
        self.assertIn("clair quantas voltas faltam", ph)


class ControladorVoz(unittest.TestCase):
    def setUp(self):
        from lmu_engineer.engine.cars import CarStore
        from lmu_engineer.gui.controller import Controller

        tmp = tempfile.mkdtemp()
        with mock.patch("lmu_engineer.core.config.config_path", lambda: Path(tmp) / "c.json"):
            self.c = Controller(CarStore(user=Path(tmp) / "u"))
        self.c.voice_model_dir = lambda: Path(tmp) / "vosk-pt"
        patcher = mock.patch.object(voice, "missing_packages", lambda: [])
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_status_guia_o_passo_a_passo(self):
        self.assertEqual(self.c.voice_status(), "Voz desligada.")
        self.c.cfg.voice_enabled = True
        self.assertIn("botão", self.c.voice_status())
        self.c.cfg.voice_button = 4
        self.assertIn("modelo", self.c.voice_status())

    def test_ligar_sem_botao_ou_sem_modelo_explica(self):
        r = self.c.voice_start()
        self.assertFalse(r.ok)
        self.assertIn("botão", r.text)
        self.c.cfg.voice_button = 2
        self.assertIn("modelo", self.c.voice_start().text)

    def test_fora_do_windows_diz_que_nao_funciona(self):
        self.c.cfg.voice_button = 2
        (self.c.voice_model_dir() / "am").mkdir(parents=True)
        r = self.c.voice_start()
        self.assertFalse(r.ok)
        self.assertIn("Windows", r.text)
        self.assertFalse(self.c.voice_learn().ok)

    def test_pacote_de_voz_faltando_explica_o_que_fazer(self):
        with mock.patch.object(voice, "missing_packages", lambda: ["vosk"]):
            r = self.c.voice_start()
            self.assertFalse(r.ok)
            self.assertIn("vosk", r.text)
            self.assertIn("INSTALAR", r.text)
            self.c.cfg.voice_enabled = True
            self.assertIn("pacotes", self.c.voice_status())

    def test_guardar_a_escolha_de_ligar(self):
        self.c.voice_save(False)
        self.assertFalse(self.c.cfg.voice_enabled)


if __name__ == "__main__":
    unittest.main()


class AcharModelo(unittest.TestCase):
    def test_acha_o_modelo_mesmo_com_pasta_a_mais(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "vosk-pt"
            (root / "vosk-model-small-pt-0.3" / "am").mkdir(parents=True)
            self.assertEqual(voice.find_model_dir(root), root / "vosk-model-small-pt-0.3")
            self.assertTrue(voice.VoskRecognizer(root).available())

    def test_pasta_sem_modelo_nao_conta_e_descreve_o_conteudo(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "vosk-pt"
            (root / "outra").mkdir(parents=True)
            (root / "README").write_text("x")
            self.assertIsNone(voice.find_model_dir(root))
            self.assertFalse(voice.VoskRecognizer(root).available())
            self.assertIn("outra/", voice.describe_dir(root))
            self.assertEqual(voice.describe_dir(Path(tmp) / "vazia_inexistente").startswith("não consegui"), True)


class FalaComDiagnostico(unittest.TestCase):
    def _fake_pyttsx3(self, fail=None, voices=("Microsoft Maria Desktop - Portuguese(Brazil)",)):
        said = []

        class Voice:
            def __init__(self, name):
                self.id, self.name = name, name

        class Engine:
            def getProperty(self, k):
                return [Voice(v) for v in voices]

            def setProperty(self, k, v):
                pass

            def say(self, t):
                said.append(t)

            def runAndWait(self):
                if fail:
                    raise fail

            def stop(self):
                pass

        mod = mock.MagicMock()
        mod.init = lambda: Engine()
        return mod, said

    def test_fala_com_voz_em_portugues_e_diz_qual(self):
        mod, said = self._fake_pyttsx3()
        with mock.patch.dict("sys.modules", {"pyttsx3": mod}):
            spk = voice.Speaker()
            self.assertEqual(spk.say("oi", wait=True), "")
        self.assertEqual(said, ["oi"])
        self.assertIn("Maria", spk.voice_name)

    def test_sem_voz_em_portugues_fica_vazio(self):
        mod, _ = self._fake_pyttsx3(voices=("Microsoft David Desktop - English (United States)",))
        with mock.patch.dict("sys.modules", {"pyttsx3": mod}):
            spk = voice.Speaker()
            spk.say("oi", wait=True)
        self.assertEqual(spk.voice_name, "")

    def test_erro_do_windows_volta_para_quem_chamou(self):
        mod, _ = self._fake_pyttsx3(fail=RuntimeError("sem dispositivo de áudio"))
        with mock.patch.dict("sys.modules", {"pyttsx3": mod}):
            err = voice.Speaker().say("oi", wait=True)
        self.assertIn("sem dispositivo de áudio", err)

    def test_pacote_ausente_volta_como_erro_e_nao_trava(self):
        with mock.patch.dict("sys.modules", {"pyttsx3": None}):
            err = voice.Speaker().say("oi", wait=True, timeout=5)
        self.assertIn("pyttsx3", err)


class TesteDaVozNoControlador(ControladorVoz):
    def test_teste_mostra_a_voz_usada(self):
        mod, _ = FalaComDiagnostico()._fake_pyttsx3()
        with mock.patch.dict("sys.modules", {"pyttsx3": mod}):
            r = self.c.voice_test()
        self.assertTrue(r.ok)
        self.assertIn("Maria", r.text)

    def test_teste_mostra_o_erro_em_vez_de_ficar_mudo(self):
        mod, _ = FalaComDiagnostico()._fake_pyttsx3(fail=RuntimeError("falhou"))
        with mock.patch.dict("sys.modules", {"pyttsx3": mod}):
            r = self.c.voice_test()
        self.assertFalse(r.ok)
        self.assertIn("falhou", r.text)

    def test_teste_sem_o_pacote_explica(self):
        with mock.patch.object(voice, "missing_packages", lambda: ["pyttsx3"]):
            r = self.c.voice_test()
        self.assertFalse(r.ok)
        self.assertIn("INSTALAR", r.text)

    def test_status_descreve_pasta_do_modelo_que_nao_reconhece(self):
        self.c.cfg.voice_enabled, self.c.cfg.voice_button = True, 2
        (self.c.voice_model_dir() / "estranha").mkdir(parents=True)
        self.assertIn("estranha/", self.c.voice_status())


class DiagnosticoDaVoz(unittest.TestCase):
    class Mic:
        def __init__(self, pcm): self.pcm = pcm
        def start(self): pass
        def stop(self): return self.pcm

    class Rec:
        def available(self): return True
        def transcribe(self, pcm, restricted=True): return "quantas voltas faltam" if restricted else "quantas voltas"

    def test_nivel_de_volume(self):
        self.assertEqual(voice.audio_level(b""), 0.0)
        self.assertEqual(voice.audio_level(bytes(3200)), 0.0)
        import array
        loud = array.array("h", [16000, -16000] * 800).tobytes()
        self.assertGreater(voice.audio_level(loud), 0.4)

    def test_microfone_mudo_vira_falha(self):
        out = voice.diagnose(Path("x"), [], 0, 0, seconds=0, recorder=self.Mic(bytes(32000)),
                             recognizer=self.Rec(), buttons_factory=lambda j: mock.Mock(pressed=lambda: None),
                             sleep=lambda s: None)
        self.assertTrue(any("MUDO" in l and l.startswith("FALHA") for l in out))
        self.assertTrue(any("nenhum volante" in l for l in out))

    def test_com_som_reconhece_dos_dois_modos(self):
        import array
        pcm = array.array("h", [8000, -8000] * 8000).tobytes()
        out = voice.diagnose(Path("x"), [], 0, 2, seconds=0, recorder=self.Mic(pcm), recognizer=self.Rec(),
                             buttons_factory=lambda j: mock.Mock(pressed=lambda: {2} if j == 0 else None),
                             sleep=lambda s: None)
        self.assertTrue(any("com a lista" in l and "quantas voltas faltam" in l for l in out))
        self.assertTrue(any("livre" in l for l in out))
        self.assertTrue(any("botão salvo" in l for l in out))


class DiagnosticoNoControlador(ControladorVoz):
    def test_resultado_vai_para_o_log_e_o_relatorio(self):
        logged = []
        self.c._voice_log = logged.append
        fake_speaker = mock.Mock()
        self.c._speaker = fake_speaker
        with mock.patch.object(voice, "diagnose", return_value=["OK: a", "FALHA: b"]) as d:
            r = self.c.voice_diagnose()
        self.assertFalse(r.ok)
        self.assertIn("FALHA: b", logged)
        self.assertIs(d.call_args.kwargs["beep"], fake_speaker.beep)


class GanhoEVozDoWindows(unittest.TestCase):
    def test_ganho_sobe_audio_baixo_e_nao_amplifica_silencio(self):
        import array
        quiet = array.array("h", [150, -150] * 1600).tobytes()  # ~0,0046
        loud = voice.boost(quiet)
        self.assertGreater(voice.audio_level(loud), 0.15)
        self.assertLess(voice.audio_level(loud), 0.8)
        silence = bytes(6400)
        self.assertEqual(voice.boost(silence), silence)
        normal = array.array("h", [12000, -12000] * 1600).tobytes()
        self.assertLessEqual(max(array.array("h", voice.boost(normal))), 32767)
        peak70 = array.array("h", [22900, -22900] * 1600).tobytes()  # já no alvo: não mexe
        self.assertEqual(voice.boost(peak70), peak70)

    def _proc(self, rc=0, out=b"Microsoft Maria\r\n", err=b""):
        p = mock.Mock()
        p.communicate.return_value = (out, err)
        p.returncode = rc
        return p

    def test_fala_pelo_powershell_quando_funciona(self):
        spk = voice.Speaker()
        spk._ps_ok = True
        with mock.patch("subprocess.Popen", return_value=self._proc()) as popen:
            err = spk.say("oi", wait=True, timeout=5)
        self.assertEqual(err, "")
        self.assertEqual(spk.voice_name, "Microsoft Maria")
        self.assertEqual(spk.engine_used, "powershell")
        self.assertIn("-EncodedCommand", popen.call_args.args[0])

    def test_powershell_com_erro_cai_para_o_pyttsx3_e_registra(self):
        logged = []
        spk = voice.Speaker(logged.append)
        spk._ps_ok = True
        mod, said = FalaComDiagnostico()._fake_pyttsx3()
        with mock.patch("subprocess.Popen", return_value=self._proc(rc=1, err=b"boom")), \
                mock.patch.dict("sys.modules", {"pyttsx3": mod}):
            err = spk.say("oi", wait=True, timeout=5)
        self.assertEqual(err, "")
        self.assertEqual(spk.engine_used, "pyttsx3")
        self.assertTrue(any("PowerShell falhou" in l and "boom" in l for l in logged))
        self.assertFalse(spk._ps_ok)
