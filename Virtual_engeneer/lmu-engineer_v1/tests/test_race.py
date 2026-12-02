import unittest

from lmu_engineer.race import calc
from lmu_engineer.race.calc import NotEnoughData
from lmu_engineer.race import clair
from lmu_engineer.race.clair import answer, detect
from lmu_engineer.race.state import RaceState, Resource


def state(**kw):
    base = dict(time_left_s=3600, time_to_line_s=50, lap_times_s=[210, 212, 211],
                fuel=Resource("combustível", "litros", 20, [3.0, 3.1, 3.0], capacity=90))
    base.update(kw)
    return RaceState(**base)


class Voltas(unittest.TestCase):
    def test_conta_a_volta_da_bandeirada(self):
        # 3550 s depois da próxima passagem pela linha / 211 s = 16,8 -> 17 voltas + a da bandeirada
        self.assertEqual(calc.laps_remaining(state()), 18)

    def test_tempo_acaba_antes_da_linha_ainda_falta_uma(self):
        self.assertEqual(calc.laps_remaining(state(time_left_s=30, time_to_line_s=50)), 1)

    def test_tempo_exato_de_n_voltas(self):
        s = state(time_left_s=50 + 211 * 3, time_to_line_s=50, lap_times_s=[211, 211])
        self.assertEqual(calc.laps_remaining(s), 4)  # cruza 3 vezes dentro do tempo e mais uma após

    def test_sem_dados_nao_inventa(self):
        with self.assertRaises(NotEnoughData):
            calc.laps_remaining(state(lap_times_s=[]))
        with self.assertRaises(NotEnoughData):
            calc.laps_remaining(state(time_left_s=None))

    def test_ignora_volta_zerada(self):
        self.assertAlmostEqual(calc.lap_time(state(lap_times_s=[0, 200, 220])), 210)


class Combustivel(unittest.TestCase):
    def test_litros_para_chegar_ao_fim(self):
        r = calc.plan_refuel(state())
        # 18 voltas, mas 76% da atual já foi feita (o tanque já descontou): 17,24 + 0,5 de reserva, a 3,0333 l/volta
        feito = 1 - 50 / 211
        self.assertAlmostEqual(r.needed, (18 - feito + 0.5) * (3.0 + 3.1 + 3.0) / 3, places=4)
        self.assertAlmostEqual(r.to_add, r.needed - 20, places=4)
        self.assertEqual(r.stops_needed, 0)

    def test_nao_precisa_quando_sobra(self):
        s = state(fuel=Resource("combustível", "litros", 80, [3.0, 3.0], capacity=90))
        self.assertEqual(calc.plan_refuel(s).to_add, 0)

    def test_nao_cabe_no_tanque_pede_parada(self):
        s = state(time_left_s=3 * 3600, fuel=Resource("combustível", "litros", 10, [3.0, 3.0], capacity=60))
        r = calc.plan_refuel(s)
        self.assertGreaterEqual(r.stops_needed, 1)

    def test_poucas_voltas_limpas_recusa(self):
        s = state(fuel=Resource("combustível", "litros", 20, [3.0], capacity=90))
        with self.assertRaises(NotEnoughData):
            calc.plan_refuel(s)

    def test_energia_virtual_usa_a_mesma_conta(self):
        s = state(energy=Resource("energia virtual", "por cento", 30, [2.5, 2.5, 2.5]))
        r = calc.plan_refuel(s, s.energy)
        self.assertEqual(r.unit, "por cento")
        self.assertGreater(r.to_add, 0)


class Fala(unittest.TestCase):
    def test_reconhece_as_perguntas(self):
        cases = {
            "Quantas voltas faltam?": "voltas",
            "quantos litros eu preciso abastecer": "abastecer",
            "quanto de combustível preciso pra ir até o final": "abastecer",
            "dá pra chegar com esse combustível": "autonomia",
            "quanto tempo falta de prova": "tempo",
            "qual meu consumo": "consumo",
            "bom dia": None,
        }
        for text, intent in cases.items():
            self.assertEqual(detect(text), intent, text)

    def test_respostas_faladas(self):
        s = state()
        self.assertEqual(answer("quantas voltas faltam", s), "Faltam 18 voltas.")
        self.assertIn("Coloque", answer("quantos litros abastecer", s))
        self.assertIn("litros", answer("quantos litros abastecer", s))
        self.assertEqual(answer("quanto tempo falta", s), "Faltam 1 hora.")
        self.assertTrue(answer("dá pra chegar?", s).startswith("Não dá."))
        self.assertTrue(answer("bom dia", s).startswith("Não entendi."))

    def test_sem_dados_o_clair_diz_que_nao_sabe(self):
        r = answer("quantas voltas faltam", RaceState())
        self.assertTrue(r.startswith("Ainda não consigo"), r)

    def test_energia_so_quando_pedida_e_disponivel(self):
        s = state(energy=Resource("energia virtual", "por cento", 30, [2.5, 2.5]))
        self.assertIn("por cento", answer("quanta energia preciso abastecer", s))
        self.assertIn("litros", answer("quantos litros abastecer", s))
        self.assertIn("litros", answer("quanta energia preciso", state()))  # sem energia, cai no combustível


if __name__ == "__main__":
    unittest.main()


class PalavraSolta(unittest.TestCase):
    def test_palavra_sozinha_ou_com_enfeite(self):
        casos = {
            "combustível": "resumo_combustivel", "Combustivel": "resumo_combustivel",
            "como está o combustível": "resumo_combustivel", "clair combustível": "resumo_combustivel",
            "me fala o combustível": "resumo_combustivel", "energia": "resumo_energia",
            "voltas": "voltas", "tempo": "tempo", "posição": "posicao", "pneus": "pneus",
            "freios": "freios", "consumo": "consumo", "diferença": "gap", "ritmo": "volta",
        }
        for texto, intencao in casos.items():
            self.assertEqual(clair.detect(texto), intencao, texto)

    def test_frase_especifica_continua_ganhando_da_palavra_solta(self):
        self.assertEqual(clair.detect("quanto combustível preciso"), "abastecer")
        self.assertEqual(clair.detect("dá pra chegar com o combustível"), "autonomia")
        self.assertEqual(clair.detect("tempo de volta"), "volta")
        self.assertEqual(clair.detect("quanto tempo falta"), "tempo")

    def test_conversa_sem_assunto_nao_vira_comando(self):
        self.assertIsNone(clair.detect("bom dia"))
        self.assertIsNone(clair.detect("o dia está bom hoje"))

    def test_resumo_do_combustivel(self):
        s = state(fuel=Resource("combustível", "litros", 20, [3.0, 3.0], capacity=90))
        said = answer("combustível", s)
        self.assertIn("20,0 litros", said)
        self.assertIn("3,0 por volta", said)
        self.assertIn("6,7 voltas", said)
        self.assertIn("coloque", said)

    def test_resumo_sem_consumo_medido_diz_o_que_falta(self):
        s = state(fuel=Resource("combustível", "litros", 20, [], capacity=90))
        self.assertEqual(answer("combustível", s),
                         "Combustível: 20,0 litros. Consumo ainda não medido.")

    def test_resumo_da_energia_e_sem_energia(self):
        s = state(energy=Resource("energia virtual", "por cento", 60, [2.5, 2.5]))
        self.assertIn("Energia virtual: 60 por cento", answer("como está a energia", s))
        self.assertTrue(answer("energia", state()).startswith("Ainda não consigo"))


class VoltaEmAndamento(unittest.TestCase):
    def test_nao_cobra_de_novo_a_parte_da_volta_ja_feita(self):
        # tempo zerado, falta 1 volta e 90% dela já foi feita: só 10% do consumo ainda é necessário
        s = state(time_left_s=0, time_to_line_s=21.1, lap_times_s=[211, 211],
                  fuel=Resource("combustível", "litros", 1.0, [3.0, 3.0], capacity=90))
        self.assertEqual(calc.laps_remaining(s), 1)
        self.assertAlmostEqual(calc.laps_of_work(s), 0.1, places=3)
        r = calc.plan_refuel(s)
        self.assertAlmostEqual(r.needed, 3.0 * 0.6, places=3)  # 0,1 + 0,5 de reserva
        self.assertAlmostEqual(r.to_add, 0.8, places=3)

    def test_prova_por_voltas_responde_sem_tempos_de_volta(self):
        s = RaceState(time_left_s=500, max_laps=30, laps_done=10)
        self.assertEqual(calc.laps_remaining(s), 20)
        with self.assertRaises(NotEnoughData):
            calc.laps_remaining(RaceState(time_left_s=500))


class Arredondamento(unittest.TestCase):
    def test_abastecer_arredonda_para_cima(self):
        s = state(energy=Resource("energia virtual", "por cento", 0.0, [2.4, 2.4], capacity=100.0))
        r = calc.plan_refuel(s, s.energy)
        said = answer("quanta energia preciso abastecer", s)
        import math
        self.assertIn(f"Coloque {math.ceil(r.to_add)} por cento", said)

    def test_consumo_de_energia_mostra_decimal(self):
        s = state(energy=Resource("energia virtual", "por cento", 50.0, [2.4, 2.4]))
        self.assertIn("2,4 por cento", answer("qual o meu consumo de energia", s))


class Lider(unittest.TestCase):
    def base(self, **kw):
        s = RaceState(time_left_s=1000, time_to_line_s=60, lap_times_s=[200, 200], leader_lap_s=200)
        for k, v in kw.items():
            setattr(s, k, v)
        return s

    def test_sem_dados_do_lider_usa_o_proprio_carro(self):
        # cruzo a linha em 60, 260, 460, 660, 860 e 1060: a primeira depois de 1000 é a sexta
        self.assertEqual(calc.laps_remaining(self.base()), 6)

    def test_lider_termina_depois_e_soma_uma_volta(self):
        # líder cruza em 150, 350, 550, 750, 950 e 1150: bandeira em 1150; eu só termino em 1260 (7ª)
        s = self.base(leader_time_to_line_s=150, leader_is_other=True)
        self.assertEqual(calc.laps_remaining(s), 7)
        self.assertNotIn("Estimado", answer("quantas voltas faltam", s))

    def test_lider_ja_recebeu_a_bandeira(self):
        s = self.base(time_left_s=0, leader_finished=True, leader_is_other=True)
        self.assertEqual(calc.laps_remaining(s), 1)

    def test_sou_o_lider_igual_a_conta_simples(self):
        s = self.base(leader_time_to_line_s=60, leader_is_other=False)
        self.assertEqual(calc.laps_remaining(s), 6)

    def test_combustivel_acompanha_a_volta_a_mais(self):
        a = self.base(fuel=Resource("combustível", "litros", 10, [3.0, 3.0], capacity=90))
        b = self.base(leader_time_to_line_s=150, leader_is_other=True,
                      fuel=Resource("combustível", "litros", 10, [3.0, 3.0], capacity=90))
        self.assertAlmostEqual(calc.plan_refuel(b).to_add - calc.plan_refuel(a).to_add, 3.0)


class TesteDeRadio(unittest.TestCase):
    def test_reconhece_varias_formas(self):
        for texto in ("Clair você está aí?", "você está aí", "teste de rádio", "Teste de radio", "radio check",
                      "alô", "alô Clair", "Clair", "me ouve?", "tá me ouvindo", "clair você tá aí", "o clair está aí"):
            self.assertEqual(clair.detect(texto), "radio", texto)

    def test_responde_sem_o_jogo_e_sem_dados(self):
        self.assertEqual(answer("clair você está aí", None, "o jogo não está aberto"),
                         "Na escuta. Rádio ok, sem telemetria: o jogo não está aberto.")
        self.assertEqual(answer("teste de rádio", None), "Na escuta. Rádio ok, sem telemetria.")

    def test_com_telemetria_diz_que_esta_recebendo(self):
        self.assertIn("telemetria ok", answer("teste de rádio", state()))

    def test_outras_perguntas_sem_jogo_dizem_o_motivo(self):
        self.assertEqual(answer("quantas voltas faltam", None, "você não está num carro"),
                         "Não estou recebendo dados do jogo: você não está num carro.")

    def test_a_ia_tambem_pode_escolher_radio(self):
        self.assertIn("radio", clair.INTENT_DOCS)
        self.assertIn("Rádio ok", clair.answer_intent("radio", None, False, "x"))


class DiagnosticoLocal(unittest.TestCase):
    def estado(self, tires=None, brakes=None, ideal=90.0):
        from lmu_engineer.race.state import RaceState
        st = RaceState()
        st.tire_temp_c = tires if tires is not None else []
        st.tire_optimal_c = ideal
        st.brake_temp_c = brakes if brakes is not None else []
        return st

    def test_pneus_na_faixa_quentes_e_frios(self):
        from lmu_engineer.race import diagnosis
        self.assertIn("na faixa", diagnosis.tires(self.estado([88, 92, 90, 91])))
        hot = diagnosis.tires(self.estado([85, 86, 103, 105]))
        self.assertIn("Traseiros quentes", hot)
        self.assertIn("Alivie o acelerador", hot)
        front = diagnosis.tires(self.estado([105, 104, 88, 90]))
        self.assertIn("Entre mais devagar", front)
        self.assertIn("frio", diagnosis.tires(self.estado([60, 62, 88, 90])))
        todos = diagnosis.tires(self.estado([60, 59, 58, 61]))
        self.assertTrue(todos.startswith("Todos frios."), todos)
        self.assertNotIn("dianteiro esquerdo, dianteiro direito", todos)
        self.assertNotIn("mais quentes", todos)  # pneu frio: sem sermão de eixo
        self.assertIn("Aqueça", todos)
        self.assertTrue(diagnosis.tires(self.estado([60, 62, 88, 90])).startswith("Dianteiros frios"))
        self.assertEqual(diagnosis.tires(self.estado([])), "")
        self.assertEqual(diagnosis.tires(self.estado([90] * 4, ideal=0)), "")

    def test_freios(self):
        from lmu_engineer.race import diagnosis
        self.assertIn("muito para trás", diagnosis.brakes(self.estado(brakes=[300, 300, 400, 400])))
        self.assertIn("balanço na frente", diagnosis.brakes(self.estado(brakes=[900, 900, 200, 200])))
        self.assertIn("normal", diagnosis.brakes(self.estado(brakes=[500, 500, 350, 350])))
        self.assertEqual(diagnosis.brakes(self.estado(brakes=[0, 0, 0, 0])), "")

    def test_perguntas_de_por_que_resolvem_local_sem_ia(self):
        for q in ("por que meu pneu está esquentando", "o pneu está quente", "como está o freio", "por que o freio esquenta"):
            self.assertIn(clair.detect(q), ("pneus", "freios"), q)
        for q in ("devo trocar o pneu para chuva", "pneu de chuva agora", "qual a pressão do pneu"):
            self.assertIsNone(clair.detect(q), q)
        self.assertEqual(clair.detect("como está o desgaste"), "desgaste")
        self.assertIn("desgaste", clair.INTENT_DOCS)


class AjustesDoLogReal(unittest.TestCase):
    """Frases que o reconhecimento de voz entregou nos testes reais."""

    def test_sessao_nao_vira_posicao(self):
        for t in ("qual a minha sessão", "sessão é", "que tipo de sessão é essa"):
            self.assertEqual(clair.detect(t), "sessao", t)
        self.assertEqual(clair.detect("qual a minha posição"), "posicao")

    def test_evento_sem_numero_le_a_lista(self):
        for t in ("qual o evento", "qual os eventos", "qual o evento marca"):
            self.assertEqual(clair.mark_command(t), ("list",), t)
        self.assertEqual(clair.mark_command("qual o evento dois"), ("get", 2))
