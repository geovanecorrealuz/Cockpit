import unittest

from lmu_engineer.race import clair
from lmu_engineer.race.lmu_data import LMUObjectOut
from lmu_engineer.race.telemetry import LiveFeed, Tracker


def make_data():
    d = LMUObjectOut()
    d.telemetry.playerHasVehicle = True
    d.telemetry.playerVehicleIdx = 0
    d.scoring.scoringInfo.mNumVehicles = 1
    d.scoring.scoringInfo.mInRealtime = True
    d.scoring.scoringInfo.mGamePhase = 5
    d.scoring.scoringInfo.mSession = 10
    d.scoring.scoringInfo.mMaxLaps = 2147483647
    d.scoring.scoringInfo.mSessionTimeRemaining = 3600.0
    d.scoring.vehScoringInfo[0].mIsPlayer = True
    car = d.telemetry.telemInfo[0]
    car.mFuel = 80.0
    car.mFuelCapacity = 90.0
    return d


def drive(d, tracker, lap, fuel, last=0.0, et=0.0, **kw):
    d.telemetry.telemInfo[0].mLapNumber = lap
    d.telemetry.telemInfo[0].mFuel = fuel
    d.scoring.scoringInfo.mCurrentET = et
    d.scoring.vehScoringInfo[0].mLastLapTime = last
    d.scoring.vehScoringInfo[0].mTotalLaps = lap - 1
    for k, v in kw.items():
        if k == "pits":
            d.scoring.vehScoringInfo[0].mInPits = v
        elif k == "phase":
            d.scoring.scoringInfo.mGamePhase = v
        elif k == "energy":
            d.telemetry.telemInfo[0].mVirtualEnergy = v
    return tracker.update(d)


class Voltas(unittest.TestCase):
    def test_aprende_consumo_e_tempo_so_das_voltas_limpas(self):
        d, t = make_data(), Tracker()
        drive(d, t, 1, 80.0, et=10)            # primeira leitura: volta incompleta, não conta
        drive(d, t, 2, 77.0, last=210, et=220)  # fechou a volta 1 (suja por ser a primeira)
        drive(d, t, 3, 74.0, last=211, et=431)  # volta 2 limpa: 3 l, 211 s
        drive(d, t, 4, 70.5, last=212, et=643)  # volta 3 limpa: 3,5 l
        st = t.state
        self.assertEqual(st.lap_times_s, [211, 212])
        self.assertEqual(st.fuel.per_lap, [3.0, 3.5])
        self.assertEqual(st.fuel.capacity, 90.0)
        self.assertIsNone(st.max_laps)  # número enorme do jogo = prova por tempo

    def test_volta_com_box_ou_reabastecimento_nao_entra_na_media(self):
        d, t = make_data(), Tracker()
        drive(d, t, 1, 80.0)
        drive(d, t, 2, 77.0, last=210)
        drive(d, t, 3, 74.0, last=211)          # limpa
        drive(d, t, 3, 73.0, pits=True)          # entrou no box
        drive(d, t, 3, 90.0, pits=False)         # reabasteceu
        drive(d, t, 4, 88.0, last=300)           # volta suja
        drive(d, t, 5, 85.0, last=212)           # limpa de novo
        self.assertEqual(t.state.lap_times_s, [211, 212])
        self.assertEqual(t.state.fuel.per_lap, [3.0, 3.0])

    def test_tempo_de_volta_que_chega_atrasado_no_scoring(self):
        d, t = make_data(), Tracker()
        drive(d, t, 1, 80.0, et=0)
        drive(d, t, 2, 77.0, last=210, et=210)
        drive(d, t, 3, 74.0, last=210, et=421)   # a volta virou, mas o scoring ainda mostra o tempo antigo
        self.assertEqual(t.state.lap_times_s, [])
        drive(d, t, 3, 73.9, last=211, et=422)   # o scoring atualizou
        self.assertEqual(t.state.lap_times_s, [211])

    def test_scoring_que_nunca_atualiza_nao_grava_tempo_errado(self):
        d, t = make_data(), Tracker()
        drive(d, t, 1, 80.0, et=0)
        drive(d, t, 2, 77.0, last=210, et=210)
        drive(d, t, 3, 74.0, last=210, et=421)
        drive(d, t, 3, 73.0, last=210, et=430)   # passou o prazo de 3 s
        drive(d, t, 3, 72.0, last=211, et=440)   # chegou tarde demais: descartado
        self.assertEqual(t.state.lap_times_s, [])

    def test_volta_que_nasce_no_box_nao_conta(self):
        d, t = make_data(), Tracker()
        drive(d, t, 1, 80.0)
        drive(d, t, 2, 77.0, last=210)
        drive(d, t, 3, 74.0, last=211)            # limpa
        drive(d, t, 4, 71.0, last=212, pits=True)  # a volta 4 já começa na saída do box
        drive(d, t, 4, 70.0, pits=False)
        drive(d, t, 5, 67.0, last=250)
        self.assertEqual(t.state.lap_times_s, [211])

    def test_amarela_e_limitador_tambem_sujam_a_volta(self):
        d, t = make_data(), Tracker()
        drive(d, t, 1, 80.0)
        drive(d, t, 2, 77.0, last=210)
        drive(d, t, 2, 76.0, phase=6)            # amarela de pista inteira
        drive(d, t, 2, 75.0, phase=5)
        drive(d, t, 3, 74.0, last=260)
        self.assertEqual(t.state.lap_times_s, [])

    def test_nova_sessao_esquece_as_voltas(self):
        d, t = make_data(), Tracker()
        drive(d, t, 1, 80.0)
        drive(d, t, 2, 77.0, last=210)
        drive(d, t, 3, 74.0, last=211)
        self.assertEqual(len(t.state.lap_times_s), 1)
        d.scoring.scoringInfo.mSession = 5
        drive(d, t, 1, 60.0)
        self.assertEqual(t.state.lap_times_s, [])

    def test_energia_virtual_so_aparece_quando_o_carro_tem(self):
        d, t = make_data(), Tracker()
        drive(d, t, 1, 80.0)
        self.assertIsNone(t.state.energy)
        d, t = make_data(), Tracker()
        drive(d, t, 1, 80.0, energy=1.0)
        drive(d, t, 2, 77.0, last=210, energy=0.97)
        drive(d, t, 3, 74.0, last=211, energy=0.94)
        self.assertAlmostEqual(t.state.energy.now, 94.0, places=3)
        self.assertAlmostEqual(t.state.energy.per_lap[0], 3.0, places=3)

    def test_prova_por_voltas(self):
        d, t = make_data(), Tracker()
        d.scoring.scoringInfo.mMaxLaps = 30
        drive(d, t, 1, 80.0)
        drive(d, t, 2, 77.0, last=210)
        drive(d, t, 3, 74.0, last=211)
        d.scoring.scoringInfo.mSessionTimeRemaining = 0.0
        d.scoring.scoringInfo.mEndET = 0.0
        t.update(d)
        self.assertIsNone(t.state.time_left_s)
        self.assertEqual(t.state.max_laps, 30)
        self.assertEqual(clair.answer("quantas voltas faltam", t.state), "Faltam 28 voltas.")


class TempoAcabou(unittest.TestCase):
    def test_prova_por_tempo_com_tempo_zerado_falta_a_volta_final(self):
        d, t = make_data(), Tracker()
        d.scoring.scoringInfo.mEndET = 3600.0
        drive(d, t, 1, 80.0)
        drive(d, t, 2, 77.0, last=210)
        drive(d, t, 3, 74.0, last=211)
        d.scoring.scoringInfo.mSessionTimeRemaining = 0.0
        d.scoring.scoringInfo.mCurrentET = 3600.0
        t.update(d)
        self.assertEqual(t.state.time_left_s, 0.0)
        self.assertEqual(clair.answer("quantas voltas faltam", t.state), "Falta 1 volta.")


class LiderNaTelemetria(unittest.TestCase):
    def test_acha_o_lider_geral_e_estima_quando_ele_cruza(self):
        d, t = make_data(), Tracker()
        d.scoring.scoringInfo.mNumVehicles = 2
        me, lead = d.scoring.vehScoringInfo[0], d.scoring.vehScoringInfo[1]
        me.mPlace = 2
        lead.mPlace = 1
        lead.mIsPlayer = False
        lead.mLastLapTime = 200.0
        lead.mBestLapTime = 199.0
        lead.mTimeIntoLap = 150.0
        drive(d, t, 1, 80.0)
        st = t.state
        self.assertTrue(st.leader_is_other)
        self.assertAlmostEqual(st.leader_lap_s, 200.0)
        self.assertAlmostEqual(st.leader_time_to_line_s, 50.0)

    def test_volta_de_box_do_lider_nao_vira_ritmo(self):
        d, t = make_data(), Tracker()
        d.scoring.scoringInfo.mNumVehicles = 2
        lead = d.scoring.vehScoringInfo[1]
        d.scoring.vehScoringInfo[0].mPlace = 2
        lead.mPlace = 1
        lead.mIsPlayer = False
        lead.mLastLapTime = 290.0  # volta com box
        lead.mBestLapTime = 200.0
        drive(d, t, 1, 80.0)
        self.assertAlmostEqual(t.state.leader_lap_s, 202.0)

    def test_lider_com_bandeirada_dada(self):
        d, t = make_data(), Tracker()
        d.scoring.scoringInfo.mNumVehicles = 2
        d.scoring.vehScoringInfo[0].mPlace = 2
        lead = d.scoring.vehScoringInfo[1]
        lead.mPlace, lead.mIsPlayer, lead.mFinishStatus = 1, False, 1
        drive(d, t, 1, 80.0)
        self.assertTrue(t.state.leader_finished)


class SemDados(unittest.TestCase):
    def test_garagem_ou_menu_nao_inventa(self):
        d, t = make_data(), Tracker()
        d.scoring.scoringInfo.mInRealtime = False
        self.assertIsNone(t.update(d))
        self.assertIn("garagem", t.reason)
        d.telemetry.playerHasVehicle = False
        self.assertIsNone(t.update(d))

    def test_do_jogo_ao_clair_de_ponta_a_ponta(self):
        d, t = make_data(), Tracker()
        drive(d, t, 1, 80.0)
        drive(d, t, 2, 77.0, last=210)
        drive(d, t, 3, 74.0, last=211)
        drive(d, t, 4, 30.0, last=211)
        self.assertIn("Coloque", clair.answer("quanto abastecer", t.state))
        self.assertTrue(clair.answer("quantas voltas faltam", t.state).startswith("Faltam"))


class Fio(unittest.TestCase):
    def test_jogo_fechado_nao_abre_nada_e_nao_quebra(self):
        feed = LiveFeed(open_game=lambda: None)
        feed.start()
        import time
        time.sleep(0.1)
        feed.stop()
        self.assertIn("não está aberto", feed.tracker.reason)

    def test_erro_ao_abrir_fica_registrado_sem_derrubar(self):
        def boom():
            raise OSError("sem acesso")

        feed = LiveFeed(open_game=boom)
        feed.start()
        import time
        time.sleep(0.1)
        feed.stop()
        self.assertIn("sem acesso", feed.error)


if __name__ == "__main__":
    unittest.main()


class ControladorDoClair(unittest.TestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path
        from unittest import mock
        from lmu_engineer.engine.cars import CarStore
        from lmu_engineer.gui.controller import Controller

        tmp = tempfile.mkdtemp()
        with mock.patch("lmu_engineer.core.config.config_path", lambda: Path(tmp) / "c.json"):
            self.c = Controller(CarStore(user=Path(tmp) / "u"))

    def test_sem_jogo_responde_com_o_motivo_e_sem_inventar(self):
        from lmu_engineer.race.telemetry import LiveFeed
        self.c.feed = LiveFeed(open_game=lambda: None)
        self.c.clair_start()
        import time
        time.sleep(0.05)
        self.c.feed.stop()
        r = self.c.clair_ask("quantas voltas faltam")
        self.assertTrue(r.startswith("Não estou recebendo dados do jogo"), r)
        self.assertIn("Sem dados", self.c.clair_status())

    def test_pergunta_vazia_e_status_desligado(self):
        self.assertIn("desligada", self.c.clair_status())
        self.assertIn("Pergunte", self.c.clair_ask("  "))

    def test_com_dados_do_jogo_responde(self):
        d, t = make_data(), Tracker()
        drive(d, t, 1, 80.0)
        drive(d, t, 2, 77.0, last=210)
        drive(d, t, 3, 74.0, last=211)
        drive(d, t, 4, 30.0, last=211)

        class Info:  # o "jogo": devolve sempre a mesma leitura
            LMUData = d

        from lmu_engineer.race.telemetry import LiveFeed
        self.c.feed = LiveFeed(tracker=t, open_game=lambda: Info())
        self.c.clair_start()
        import time
        time.sleep(0.15)
        self.c.feed.stop()
        self.assertIn("Coloque", self.c.clair_ask("quanto abastecer"))
        self.assertIn("volta(s) limpa(s)", self.c.clair_status())


class Classificacao(unittest.TestCase):
    def grid(self):
        d, t = make_data(), Tracker()
        d.scoring.scoringInfo.mNumVehicles = 4
        rows = d.scoring.vehScoringInfo
        for i, (place, cls) in enumerate(((3, b"HYPERCAR"), (1, b"HYPERCAR"), (2, b"LMP2"), (4, b"HYPERCAR"))):
            rows[i].mPlace = place
            rows[i].mVehicleClass = cls
            rows[i].mIsPlayer = (i == 0)
        rows[0].mTimeBehindNext = 4.5  # eu estou 4,5 s atrás do 2º
        rows[3].mTimeBehindNext = 2.0  # o 4º está 2,0 s atrás de mim
        w = d.telemetry.telemInfo[0].mWheels
        for i in range(4):
            for k in range(3):
                w[i].mTemperature[k] = 273.15 + 90 + i
            w[i].mBrakeTemp = 400 + 10 * i
            w[i].mOptimalTemp = 92.0
        return d, t

    def test_posicao_geral_e_na_classe(self):
        d, t = self.grid()
        drive(d, t, 1, 80.0)
        self.assertEqual((t.state.place, t.state.class_place), (3, 2))  # o LMP2 na frente não conta na classe
        self.assertEqual(clair.answer("qual a minha posição", t.state), "3º na geral, 2º na classe.")

    def test_diferenca_para_frente_e_tras(self):
        d, t = self.grid()
        drive(d, t, 1, 80.0)
        self.assertAlmostEqual(t.state.gap_ahead_s, 4.5)
        self.assertAlmostEqual(t.state.gap_behind_s, 2.0)
        self.assertEqual(clair.answer("diferença para o carro da frente", t.state), "Frente 4,5 segundos.")
        self.assertEqual(clair.answer("qual a diferença para o carro de trás", t.state), "Trás 2,0 segundos.")
        self.assertEqual(clair.answer("quanto está o carro de trás", t.state), "Trás 2,0 segundos.")
        self.assertEqual(clair.answer("diferença", t.state),
                         "Frente 4,5 segundos, trás 2,0 segundos.")
        self.assertEqual(clair.answer("a diferença para o carro da frente e de trás", t.state),
                         "Frente 4,5 segundos, trás 2,0 segundos.")

    def test_lider_nao_tem_carro_a_frente(self):
        d, t = self.grid()
        d.scoring.vehScoringInfo[0].mPlace = 1
        d.scoring.vehScoringInfo[1].mPlace = 3
        drive(d, t, 1, 80.0)
        self.assertIsNone(t.state.gap_ahead_s)

    def test_temperatura_de_pneus_e_freios_em_celsius(self):
        d, t = self.grid()
        drive(d, t, 1, 80.0)
        self.assertEqual([round(x) for x in t.state.tire_temp_c], [90, 91, 92, 93])
        self.assertEqual(clair.answer("como estão os pneus", t.state),
                         "Pneus: dianteiros 90 e 91, traseiros 92 e 93. Ideal 92. Todos na faixa.")
        self.assertIn("400", clair.answer("temperatura dos freios", t.state))

    def test_sem_dados_nao_inventa(self):
        from lmu_engineer.race.state import RaceState
        for q in ("qual a minha posição", "como estão os pneus", "diferença para o carro da frente"):
            self.assertTrue(clair.answer(q, RaceState()).startswith("Ainda não consigo"), q)


class RadioComJogoFechado(ControladorDoClair):
    def test_radio_responde_com_jogo_fechado(self):
        from lmu_engineer.race.telemetry import LiveFeed
        self.c.feed = LiveFeed(open_game=lambda: None)
        self.c.clair_start()
        import time
        time.sleep(0.05)
        self.c.feed.stop()
        said = self.c.clair_ask("Clair, você está aí?")
        self.assertTrue(said.startswith("Na escuta. Rádio ok"), said)
        self.assertIn("não está aberto", said)
        self.assertIsNotNone(self.c.clair_ask_voice("teste de rádio"))


class Contexto(unittest.TestCase):
    def test_le_pista_carro_sessao_e_clima(self):
        d, t = make_data(), Tracker()
        d.scoring.scoringInfo.mTrackName = b"Circuit de la Sarthe"
        d.scoring.vehScoringInfo[0].mVehicleName = b"Oreca 07 #22"
        d.scoring.vehScoringInfo[0].mVehicleClass = b"LMP2"
        d.scoring.scoringInfo.mEndET = 21600.0
        d.scoring.scoringInfo.mRaining = 0.25
        d.scoring.scoringInfo.mAmbientTemp = 21.5
        d.scoring.scoringInfo.mTrackTemp = 33.0
        drive(d, t, 1, 80.0, et=100)
        st = t.state
        self.assertEqual((st.track_name, st.car_name, st.car_class), ("Circuit de la Sarthe", "Oreca 07 #22", "LMP2"))
        self.assertEqual(st.session_kind, "corrida")
        self.assertEqual(st.session_total_s, 21600.0)
        ctx = clair.snapshot(st)["contexto"]
        self.assertEqual(ctx["classe"], "LMP2")
        self.assertEqual(ctx["duracao_total_s"], 21600)
        self.assertEqual(ctx["chuva_0_a_1"], 0.25)

    def test_o_pedido_da_ia_leva_o_contexto_fixo(self):
        from lmu_engineer.ai import router
        self.assertIn("Le Mans Ultimate", router.SYSTEM_ANALYST)
        self.assertIn("LMP2", router.SYSTEM_ANALYST)
        self.assertIn("dados.contexto", router.ANALYSIS_RULE)


class PneusEClima(unittest.TestCase):
    def setWear(self, d, values, pressure=165.0):
        for i, v in enumerate(values):
            d.telemetry.telemInfo[0].mWheels[i].mWear = v
            d.telemetry.telemInfo[0].mWheels[i].mPressure = pressure

    def test_desgaste_deduz_o_sentido_pela_variacao(self):
        d, t = make_data(), Tracker()
        self.setWear(d, [1.0, 1.0, 1.0, 1.0])
        drive(d, t, 1, 80.0, et=10)
        self.setWear(d, [0.97, 0.98, 0.96, 0.96])
        drive(d, t, 3, 74.0, last=210, et=430)
        w = clair.detail(t.state, ["desgaste"])["desgaste"]
        self.assertEqual(w["voltas_no_stint"], 2)
        self.assertIn("cai", w["sentido"])
        self.assertEqual(w["restante_pct_estimado"][0], 97)
        self.assertLess(w["mudanca_por_volta"][2], 0)

    def test_desgaste_subindo_e_pneu_novo_apos_o_box(self):
        d, t = make_data(), Tracker()
        self.setWear(d, [0.0, 0.0, 0.0, 0.0])
        drive(d, t, 1, 80.0, et=10)
        self.setWear(d, [0.04, 0.04, 0.05, 0.05])
        drive(d, t, 3, 74.0, last=210, et=430)
        w = clair.detail(t.state, ["desgaste"])["desgaste"]
        self.assertIn("sobe", w["sentido"])
        self.assertEqual(w["restante_pct_estimado"][2], 95)
        d.scoring.vehScoringInfo[0].mNumPitstops = 1  # parou: pneu novo
        self.setWear(d, [0.0, 0.0, 0.0, 0.0])
        drive(d, t, 4, 90.0, et=500)
        self.assertEqual(t.state.tire_wear_laps, 0)
        self.assertEqual(t.state.tire_wear_start, [0.0] * 4)

    def test_sem_voltas_suficientes_nao_chuta_o_sentido(self):
        d, t = make_data(), Tracker()
        self.setWear(d, [0.5] * 4)
        drive(d, t, 1, 80.0, et=10)
        self.assertIn("ainda não", clair.detail(t.state, ["desgaste"])["desgaste"]["sentido"])

    def test_pressao_e_composto_no_grupo_pneus(self):
        d, t = make_data(), Tracker()
        for i in range(4):
            d.telemetry.telemInfo[0].mWheels[i].mTemperature[0] = 360.0
            d.telemetry.telemInfo[0].mWheels[i].mTemperature[1] = 360.0
            d.telemetry.telemInfo[0].mWheels[i].mTemperature[2] = 360.0
            d.telemetry.telemInfo[0].mWheels[i].mPressure = 160.0 + i
        d.telemetry.telemInfo[0].mFrontTireCompoundName = b"Medium"
        d.telemetry.telemInfo[0].mRearTireCompoundName = b"Medium"
        drive(d, t, 1, 80.0, et=10)
        p = clair.detail(t.state, ["pneus"])["pneus"]
        self.assertEqual(p["composto"], "Medium")
        self.assertEqual(p["pressao_kpa"]["TD"], 163.0)

    def test_clima_com_tendencia_e_sem_previsao(self):
        d, t = make_data(), Tracker()
        d.scoring.scoringInfo.mCloudCoverage = 8
        d.scoring.scoringInfo.mTrackGripLevel = 2
        for i, (rain, wet) in enumerate([(0.0, 0.0), (0.1, 0.05), (0.3, 0.2), (0.5, 0.4)]):
            d.scoring.scoringInfo.mRaining = rain
            d.scoring.scoringInfo.mAvgPathWetness = wet
            drive(d, t, 1, 80.0, et=100 + i * 60)
        c = clair.detail(t.state, ["clima"])["clima"]
        self.assertEqual(c["ceu"], "encoberto com chuva")
        self.assertEqual(c["aderencia_da_borracha"], "média")
        self.assertEqual(c["tendencia"]["chuva"], 0.5)
        self.assertEqual(c["tendencia"]["janela_min"], 3.0)
        self.assertIn("não informa previsão", c["previsao"])

    def test_clima_sem_historico_avisa(self):
        d, t = make_data(), Tracker()
        drive(d, t, 1, 80.0, et=100)
        self.assertIn("sem histórico", clair.detail(t.state, ["clima"])["clima"]["tendencia"])


class ManualDeEngenharia(unittest.TestCase):
    def test_base_sempre_e_temas_pelos_dados_e_pela_pergunta(self):
        from lmu_engineer.ai import knowledge
        base_only = knowledge.select()
        self.assertIn("engenheiro de corrida", base_only)
        self.assertNotIn("Freios", base_only)
        txt = knowledge.select(["pneus"], "o freio está esquentando")
        self.assertIn("Pneus: temperatura", txt)   # pelo grupo
        self.assertIn("# Freios", txt)             # pela palavra da pergunta
        self.assertNotIn("# Clima", txt)
        self.assertLessEqual(len(txt), knowledge.MAX_CHARS)

    def test_pasta_ruim_nao_quebra_e_texto_editado_vale(self):
        import tempfile
        from pathlib import Path
        from lmu_engineer.ai import knowledge
        tmp = Path(tempfile.mkdtemp())
        self.assertEqual(knowledge.select(["pneus"], "x", tmp), "")
        (tmp / "pneus.md").write_text("palavras: pneu\n# Meu texto\nregra minha", encoding="utf-8")
        self.assertIn("regra minha", knowledge.select(["pneus"], "", tmp))

    def test_manual_vai_nas_duas_chamadas_da_ia(self):
        from lmu_engineer.ai import router
        calls = []

        class B:
            supports_audio = True

            def complete(self, system, payload, schema, audio=None):
                calls.append(payload)
                return {"analise": "ok", "transcricao": "", "intencao": "nenhuma", "energia": False, "precisa_dados": []}

        router.route(B(), b"x", data={"a": 1}, manual="MANUAL")
        router.analyze(B(), "pq?", {"a": 1}, "MANUAL")
        self.assertTrue(all(p.get("manual_de_engenharia") == "MANUAL" for p in calls))


class DiarioDaCorrida(unittest.TestCase):
    def stint(self, d, t, laps=3, et0=100):
        for i in range(laps):
            drive(d, t, i + 1, 80.0 - 3 * i, last=210 + i if i else 0.0, et=et0 + 210 * i)

    def test_anota_paradas_chuva_amarela_posicao_e_melhor_volta(self):
        d, t = make_data(), Tracker()
        d.scoring.scoringInfo.mTrackName = b"Sarthe"
        d.scoring.vehScoringInfo[0].mVehicleName = b"Oreca"
        self.stint(d, t, 4)
        d.scoring.scoringInfo.mRaining = 0.3
        drive(d, t, 4, 70.0, et=800)
        d.scoring.vehScoringInfo[0].mUnderYellow = True
        drive(d, t, 4, 69.0, et=810)
        d.scoring.vehScoringInfo[0].mUnderYellow = False
        d.scoring.vehScoringInfo[0].mNumPitstops = 1
        drive(d, t, 5, 90.0, et=900)
        s = t.diary.summary()
        facts = " | ".join(e["fato"] for e in s["eventos"])
        for piece in ("começou a chover", "bandeira amarela", "fim da amarela", "parada no box nº 1"):
            self.assertIn(piece, facts)
        self.assertEqual(s["inicio"]["pista"], "Sarthe")
        self.assertEqual(len(s["stints_concluidos"]), 1)
        self.assertEqual(s["stints_concluidos"][0]["stint"], 1)
        self.assertLessEqual(s["melhor_volta_s"], 212)

    def test_perguntas_e_respostas_ficam_limitadas(self):
        d, t = make_data(), Tracker()
        drive(d, t, 1, 80.0, et=10)
        for i in range(12):
            t.diary.add_qa(f"pergunta {i}", "x" * 500, et=100)
        s = t.diary.summary()["ultimas_perguntas_e_respostas"]
        self.assertEqual(len(s), 8)
        self.assertEqual(s[-1]["pergunta"], "pergunta 11")
        self.assertEqual(len(s[0]["resposta"]), 220)

    def test_sessao_nova_zera_o_diario(self):
        d, t = make_data(), Tracker()
        self.stint(d, t, 3)
        t.diary.add_qa("a", "b")
        self.assertTrue(t.diary.summary())
        d.scoring.scoringInfo.mCurrentET = 5.0   # o relógio voltou: outra corrida
        drive(d, t, 1, 90.0, et=5)
        s = t.diary.summary()
        self.assertNotIn("ultimas_perguntas_e_respostas", s)
        self.assertEqual(t.state.lap_times_s, [])

    def test_trocar_pista_ou_carro_tambem_zera(self):
        d, t = make_data(), Tracker()
        d.scoring.scoringInfo.mTrackName = b"Sarthe"
        self.stint(d, t, 3)
        t.diary.add_qa("a", "b")
        d.scoring.scoringInfo.mTrackName = b"Spa"
        drive(d, t, 4, 60.0, et=700)
        self.assertNotIn("ultimas_perguntas_e_respostas", t.diary.summary())

    def test_reabrir_o_app_na_mesma_prova_retoma_e_em_outra_descarta(self):
        import tempfile
        from pathlib import Path
        path = Path(tempfile.mkdtemp()) / "corrida.json"
        d, t = make_data(), Tracker(diary_path=path)
        d.scoring.scoringInfo.mTrackName = b"Sarthe"
        d.scoring.vehScoringInfo[0].mVehicleName = b"Oreca"
        self.stint(d, t, 3)
        t.diary.add_qa("quanto abasteço", "30 litros")
        t.diary.save(1000, force=True)
        t2 = Tracker(diary_path=path)               # app reaberto
        drive(d, t2, 5, 50.0, et=1100)
        self.assertEqual(t2.diary.summary()["ultimas_perguntas_e_respostas"][0]["resposta"], "30 litros")
        self.assertTrue(t2.diary.restored)
        t.diary.save(1000, force=True)
        d.scoring.scoringInfo.mTrackName = b"Spa"   # outra pista: não retoma
        t3 = Tracker(diary_path=path)
        drive(d, t3, 1, 80.0, et=10)
        self.assertFalse(t3.diary.restored)
        self.assertNotIn("ultimas_perguntas_e_respostas", t3.diary.summary())

    def test_arquivo_corrompido_nao_quebra(self):
        import tempfile
        from pathlib import Path
        path = Path(tempfile.mkdtemp()) / "corrida.json"
        path.write_text("{lixo", encoding="utf-8")
        d, t = make_data(), Tracker(diary_path=path)
        drive(d, t, 1, 80.0, et=10)
        self.assertFalse(t.diary.restored)


class HoraDoDia(unittest.TestCase):
    def test_aceita_horas_ou_segundos(self):
        from lmu_engineer.race.telemetry import _hours
        self.assertEqual(_hours(14.5), 14.5)
        self.assertEqual(_hours(52200.0), 14.5)
        self.assertIsNone(_hours(0))


class AjustesDoPrimeiroTeste(unittest.TestCase):
    def grid(self):
        return Classificacao().grid()

    def test_posicao_sem_repetir_quando_so_ha_uma_classe(self):
        d, t = self.grid()
        drive(d, t, 1, 80.0)
        self.assertEqual(t.state.n_classes, 2)
        self.assertIn("na classe", clair.answer("minha posição", t.state))
        for i in range(int(d.scoring.scoringInfo.mNumVehicles)):
            d.scoring.vehScoringInfo[i].mVehicleClass = b"Hypercar"
        drive(d, t, 1, 80.0, et=200)
        self.assertEqual(t.state.n_classes, 1)
        self.assertEqual(clair.answer("minha posição", t.state), "3º.")

    def test_previsao_do_tempo_e_clima_nao_e_o_cronometro(self):
        for q in ("qual a previsão do tempo", "weather forecast", "vai chover", "está chovendo", "clima"):
            self.assertEqual(clair.detect(q), "clima", q)
        for q in ("quanto tempo falta", "tempo restante"):
            self.assertEqual(clair.detect(q), "tempo", q)

    def test_clima_fala_o_medido_e_avisa_que_nao_ha_previsao(self):
        from lmu_engineer.race.state import RaceState
        st = RaceState()
        st.rain, st.wetness_avg, st.sky, st.air_temp_c, st.track_temp_c = 0.3, 0.4, "encoberto com chuva", 20.0, 27.0
        st.weather_trend, st.weather_trend_min = {"chuva": 0.3, "umidade_da_pista": 0.3}, 6.0
        txt = clair.answer("previsão do tempo", st)
        self.assertIn("chuva moderada", txt)
        self.assertIn("pista molhada", txt)
        self.assertIn("aumentando", txt)
        self.assertIn("Sem previsão", txt)

    def test_desgaste_sem_siglas(self):
        from lmu_engineer.race import diagnosis
        from lmu_engineer.race.state import RaceState
        st = RaceState()
        st.tire_wear_start, st.tire_wear, st.tire_wear_laps = [1.0] * 4, [0.97, 0.98, 0.9, 0.96], 3
        txt = diagnosis.wear(st)
        self.assertIn("traseiros 90 e 96", txt)
        self.assertNotRegex(txt, r"\b(FE|FD|TE|TD|RL)\b")


class PrimeirasVoltas(unittest.TestCase):
    def test_sem_voltas_limpas_usa_o_ritmo_do_lider_e_avisa(self):
        from lmu_engineer.race import calc
        from lmu_engineer.race.state import RaceState
        st = RaceState()
        st.time_left_s, st.time_to_line_s, st.leader_lap_s, st.leader_time_to_line_s = 600.0, 40.0, 100.0, 30.0
        self.assertGreater(calc.laps_remaining(st), 0)
        self.assertNotIn("Estimado", clair.answer("quantas voltas faltam", st))
        st.leader_lap_s = None
        with self.assertRaises(calc.NotEnoughData):
            calc.laps_remaining(st)

    def test_carro_de_tras_com_reconhecimento_falho(self):
        for q in ("qual o carro está trás", "quantos qual o carro está trás", "qual para o carro de trás"):
            self.assertEqual(clair.detect(q), "gap_tras", q)
        self.assertEqual(clair.detect("diferença para o carro da frente"), "gap_frente")
        self.assertEqual(clair.detect("pneus de trás"), "pneus")


class SairDoJogoZera(unittest.TestCase):
    def feed(self, running):
        from lmu_engineer.race.telemetry import LiveFeed
        d = make_data()
        t = Tracker()
        clock = {"t": 0.0}
        closed = []

        class Info:
            LMUData = d

            def close(self):
                closed.append(1)

        f = LiveFeed(tracker=t, open_game=lambda: Info(), process_running=lambda: running, clock=lambda: clock["t"])
        f._info = Info()
        return d, t, f, clock, closed

    def test_relogio_parado_e_processo_sumiu_zera_tudo(self):
        d, t, f, clock, closed = self.feed(running=False)
        drive(d, t, 1, 80.0, et=100)
        t.marks.add(2, 100.0)
        f._check_game_closed()                 # 1ª leitura: ET novo
        clock["t"] = 10
        f._check_game_closed()                 # começa a contar parado
        clock["t"] = 20
        f._check_game_closed()
        self.assertEqual(len(t.marks), 1)      # ainda não deu 30 s
        clock["t"] = 45
        f._check_game_closed()
        self.assertEqual(len(t.marks), 0)
        self.assertIsNone(f._info)
        self.assertEqual(closed, [1])
        self.assertIn("não está aberto", t.reason)

    def test_processo_existe_ou_desconhecido_nao_zera(self):
        for running in (True, None):
            d, t, f, clock, closed = self.feed(running=running)
            drive(d, t, 1, 80.0, et=100)
            t.marks.add(2, 100.0)
            for now in (0, 10, 50, 500):
                clock["t"] = now
                f._check_game_closed()
            self.assertEqual(len(t.marks), 1, running)

    def test_relogio_andando_nunca_zera(self):
        d, t, f, clock, closed = self.feed(running=False)
        t.marks.add(1, 5.0)
        for i in range(10):
            drive(d, t, 1, 80.0, et=100 + i)
            clock["t"] = i * 20
            f._check_game_closed()
        self.assertEqual(len(t.marks), 1)

    def test_o_tracker_le_a_distancia_na_volta(self):
        d, t = make_data(), Tracker()
        d.scoring.vehScoringInfo[0].mLapDist = 1234.5
        d.scoring.scoringInfo.mLapDist = 13626.0
        drive(d, t, 1, 80.0, et=100)
        self.assertEqual((t.state.lap_dist_m, t.state.track_length_m), (1234.5, 13626.0))


class RevisaoDeDeteccao(unittest.TestCase):
    def test_freio_e_pneu_de_tras_nao_viram_gap(self):
        self.assertEqual(clair.detect("como está o freio de trás"), "freios")
        self.assertNotIn(clair.detect("pneu da frente"), ("gap_frente", "gap_tras"))
        self.assertEqual(clair.detect("diferença para o carro de trás"), "gap_tras")

    def test_gastando_pneu_e_desgaste_mas_gastando_combustivel_nao(self):
        self.assertEqual(clair.detect("está gastando muito pneu"), "desgaste")
        self.assertNotEqual(clair.detect("quanto combustível estou gastando"), "desgaste")


class TreinoSemLimite(unittest.TestCase):
    def _state(self, kind):
        from lmu_engineer.race.state import RaceState, Resource
        return RaceState(time_left_s=1800, lap_times_s=[90, 91, 90], session_kind=kind,
                         fuel=Resource("combustível", "litros", 40, [3.0, 3.0, 3.0], capacity=90))

    def test_treino_e_classificacao_nao_tem_limite_de_voltas(self):
        self.assertEqual(clair.answer("quantas voltas faltam", self._state("treino")), "Treino: sem limite de voltas.")
        self.assertEqual(clair.answer("quantas voltas faltam", self._state("classificação")), "Classificação: sem limite de voltas.")

    def test_corrida_continua_calculando(self):
        self.assertIn("Faltam", clair.answer("quantas voltas faltam", self._state("corrida")))

    def test_abastecer_e_autonomia_no_treino_nao_inventam_fim(self):
        s = self._state("treino")
        self.assertIn("sem fim de prova", clair.answer("quanto devo abastecer", s))
        self.assertIn("sem fim de prova", clair.answer("dá pra chegar", s))
        self.assertNotIn("Faltam", clair.answer("combustível", s))
