"""Lógica da interface, sem nenhum widget: tudo que a janela faz passa por aqui.

Assim dá para testar o comportamento do app sem abrir janela. A interface só pede coisas
ao ``Controller`` e mostra o que volta.
"""
from __future__ import annotations

import json
import time
import zipfile
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from ..core.config import Config, ConfigError, data_dir
from ..engine import naming
from ..engine.diagnosis import (
    effective_semantics,
    TRUSTED, TRUSTED_WITH_INFERRED, DiagnosisError, Suggestion, diagnose, find_symptoms,
    load_symptoms, to_changes,
)
from ..engine.generator import GenerationError, build_one, generate
from ..core.svm import SvmFile
from ..ai.advisor import AiAdvice, ask, ask_plan, load_groups, to_suggestions
from ..ai import knowledge as knowledge_mod
from ..ai import memory as memory_mod
from ..ai import memory as memory_mod
from ..ai import router as router_mod
from ..ai import backend as backend_mod
from ..ai.backend import AiError, make_backend
from ..engine.cars import CarError, CarInfo, CarStore
from ..engine.learn import LearnError, learn, learn_folder
from ..engine.library import LibraryError, resolve_base
from ..race import clair as clair_mod
from ..race import voice as voice_mod
from ..race.telemetry import LiveFeed, Tracker
from ..engine.tracks import folder_tracks, load_profiles, load_tracks, profile_lines

SESSION_LABEL = {"race": "Corrida", "quali": "Qualy"}
MAX_WARNING_LINES = 6
CONDITION_LABEL = {"dry": "Seco", "wet": "Chuva"}

_ERRORS = (AiError, ConfigError, GenerationError, LibraryError, DiagnosisError, CarError, LearnError,
           naming.TemplateError, OSError)


@dataclass
class Report:
    ok: bool
    lines: list[str]
    files: list[Path] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(self.lines)


@dataclass
class SetupItem:
    name: str
    car_name: str | None  # None: carro que o app ainda não conhece
    vehicle_class: str | None

    @property
    def label(self) -> str:
        return f"{self.name}   [{self.car_name or 'carro desconhecido'}]"


@dataclass
class Analysis:
    ok: bool
    message: str = ""
    symptom_id: str = ""
    symptom_name: str = ""
    track: str = ""
    condition: str = ""
    base_name: str = ""
    car_id: str = ""
    car_name: str = ""
    allow_inferred: bool = False
    suggestions: list[Suggestion] = field(default_factory=list)
    candidates: list[tuple[str, str]] = field(default_factory=list)
    ai_used: bool = False
    ai_note: str = ""  # pergunta ou explicação da IA
    proposals: list = field(default_factory=list)


def _fail(exc: Exception) -> Report:
    return Report(False, [f"Erro: {exc}"])


class Controller:
    def __init__(self, store: CarStore | None = None) -> None:
        self.store = store or CarStore()
        self.cfg = Config.load()
        backend_mod.log_hook = self._voice_log  # falhas da IA (modelo, código) vão para o voz.log
        self.voice: voice_mod.VoiceLoop | None = None
        self._speaker: voice_mod.Speaker | None = None
        self._memory: memory_mod.Memory | None = None
        self._reset_until = 0.0
        self._last_answer = ""
        self.feed: LiveFeed | None = None  # telemetria da Clair: só liga quando for usada
        self._known_tracks = load_tracks()
        self.store.extra_tracks = self._extra_tracks
        self.symptoms = load_symptoms()

    # ---- listas para os menus ------------------------------------------------
    def categories(self) -> list[str]:
        return self.store.categories()

    def cars_in(self, category: str) -> list[CarInfo]:
        return self.store.in_category(category)

    def _extra_tracks(self):
        """Pistas achadas nas subpastas reais que o app não conhece pelo nome."""
        try:
            return folder_tracks(self.cfg.settings_dir(), self._known_tracks)
        except ConfigError:
            return []

    def tracks(self) -> list[tuple[str, str]]:
        """Pistas conhecidas mais as subpastas reais da pasta de setups (pistas novas do jogo)."""
        return [(t.id, t.label) for t in [*self._known_tracks, *self._extra_tracks()]]

    def conditions(self, car_id: str) -> list[tuple[str, str]]:
        return [(c, CONDITION_LABEL.get(c, c)) for c in self.store.conditions(car_id)]

    def symptom_options(self) -> list[tuple[str, str]]:
        return [(k, v["name"]) for k, v in self.symptoms["symptoms"].items()]

    # ---- configuração --------------------------------------------------------
    @property
    def settings_dir(self) -> str:
        return self.cfg.lmu_settings_dir or ""

    @property
    def name_template(self) -> str:
        return self.cfg.name_template

    def is_configured(self) -> bool:
        try:
            self.cfg.settings_dir()
        except ConfigError:
            return False
        return True

    def save_settings(self, settings_dir: str, name_template: str) -> Report:
        try:
            naming.check_template(name_template)
            folder = settings_dir.strip()
            if folder and not Path(folder).is_dir():
                raise ConfigError(f"essa pasta não existe: {folder}")
            self.cfg.lmu_settings_dir = folder or None
            self.cfg.name_template = name_template
            self.cfg.save()
        except _ERRORS as exc:
            return _fail(exc)
        return Report(True, ["Configuração salva."])

    def folder_summary(self) -> str:
        """Frase para a tela de configuração: o que o app achou na pasta informada."""
        try:
            subs = self.cfg.subfolders()
        except ConfigError as exc:
            return str(exc)
        return f"{len(subs)} subpasta(s) de pista encontrada(s)." if subs else "A pasta existe, mas não tem subpastas de pista ainda."

    def track_tips(self, track: str) -> str:
        return "\n".join(profile_lines(track))

    def folder_for(self, track: str) -> str:
        """Subpasta que o app vai usar para a pista (existente ou a que será criada)."""
        try:
            path = self.cfg.track_dir(track, must_exist=False)
        except ConfigError:
            return ""
        return path.name + ("" if path.is_dir() else "  (será criada)")

    # ---- setups da pasta da pista -------------------------------------------
    def setups(self, track: str) -> tuple[list[SetupItem], str | None]:
        """Todos os setups da pasta da pista, de qualquer carro, mais novos primeiro."""
        try:
            folder = self.cfg.track_dir(track)
        except _ERRORS as exc:
            return [], str(exc)
        items: list[tuple[float, SetupItem]] = []
        for path in folder.iterdir():
            if not path.is_file() or path.suffix.lower() != ".svm":
                continue
            try:
                svm = SvmFile.load(path)
            except OSError:
                continue
            car = self.store.by_class(svm.vehicle_class)
            items.append((path.stat().st_mtime, SetupItem(path.name, car.name if car else None, svm.vehicle_class)))
        if not items:
            return [], "Nenhum setup (.svm) nessa pasta."
        return [i for _, i in sorted(items, key=lambda t: t[0], reverse=True)], None

    # ---- gerar ---------------------------------------------------------------
    def preview_names(self, template: str, car_id: str, track: str, condition: str) -> tuple[dict | None, str | None]:
        try:
            car = self.store.catalog(car_id)
            rules = self.store.rules(car_id)
            out = {}
            for session, label in SESSION_LABEL.items():
                values = {
                    "carro": car.file_name,
                    "pista": rules["tracks"][track]["name"],
                    "condicao": rules["conditions"][condition]["name"],
                    "sessao": rules["sessions"][session]["name"],
                    "data": date.today().isoformat(),
                    "versao": "v1",
                }
                out[label] = naming.render(template, values) + ".svm"
            return out, None
        except (naming.TemplateError, KeyError, CarError) as exc:
            return None, str(exc)

    def _format(self, results, folder: Path, extra: list[str] | None = None) -> Report:
        lines: list[str] = []
        files: list[Path] = []
        for r in results:
            files.append(r.path)
            lines.append(f"{SESSION_LABEL[r.session]}: {r.path.name}")
            for c in r.changes:
                lines.append(f"    {c.section}.{c.key}: {c.old} -> {c.new}   ({c.why})")
            warns = [i for i in r.issues if i.level == "warning"]
            for w in warns[:MAX_WARNING_LINES]:
                lines.append(f"    aviso: {w.where}: {w.message}")
            if len(warns) > MAX_WARNING_LINES:
                lines.append(f"    aviso: mais {len(warns) - MAX_WARNING_LINES} (confira no jogo)")
            lines.append("")
        lines += extra or []
        lines.append(f"Gravado em: {folder}")
        return Report(True, lines, files)

    def generate(self, car_id: str, track: str, condition: str) -> Report:
        """Gera corrida + qualy do zero: parte do setup de referência do carro/condição."""
        try:
            car = self.store.get(car_id)
            if not car.ready:
                raise CarError(f"o app ainda não tem um setup de referência do {car.name}. Use 'Ensinar com um setup meu'.")
            seed = self.store.seed_for(car_id, condition)
            catalog = self.store.catalog(car_id)
            rules = self.store.rules(car_id)
            folder = self.cfg.track_dir(track, must_exist=False)
            if not self.cfg.settings_dir().is_dir():
                raise ConfigError("pasta de setups do LMU não configurada (engrenagem no canto superior).")
            created = not folder.is_dir()
            results = generate(
                seed, catalog, rules, track, condition, folder, self.cfg.name_template, create_dir=True,
            )
        except _ERRORS as exc:
            return _fail(exc)
        notes = []
        if results and results[0].notes:
            notes += results[0].notes
        if created:
            notes.append(f"Pasta da pista criada: {folder.name}")
        known = rules["tracks"][track].get("changes")
        if not known:
            notes.append("Este carro ainda não tem ajustes específicos para essa pista: parti do setup de referência dele.")
        if not rules["sessions"]["quali"].get("changes"):
            notes.append("Qualy sai igual à corrida: ainda não há regra de qualy para este carro.")
        tips = profile_lines(track)
        if tips:
            notes += ["", "Dicas da pista (não alteram o setup sozinhas):", *tips]
        return self._format(results, folder, notes)

    def generate_ai(self, car_id: str, track: str, condition: str, brief: str, backend=None) -> Report:
        """Gera corrida + qualy e deixa a IA refinar o ponto de partida conforme o pedido do piloto.

        O app monta o setup (referência + regras de pista e condição), a IA propõe refinamentos, o
        avaliador das regras separa o que dá para gravar do que fica como dica, e só então grava.
        """
        try:
            car = self.store.get(car_id)
            if not car.ready:
                raise CarError(f"o app ainda não tem um setup de referência do {car.name}. Use 'Ensinar com um setup meu'.")
            if not self.cfg.settings_dir().is_dir():
                raise ConfigError("pasta de setups do LMU não configurada (engrenagem no canto superior).")
            if backend is None:
                key = self.cfg.ai_key()
                if not key:
                    raise AiError("configure a chave da IA na engrenagem (seção IA).")
                backend = make_backend(self.cfg.ai_provider, key, self.cfg.ai_model_name())
            seed = self.store.seed_for(car_id, condition)
            catalog = self.store.catalog(car_id)
            rules = self.store.rules(car_id)
            built, applied = build_one(SvmFile.load(seed), catalog, rules, track, condition, "race")
            symptoms = self._semantics(car_id)
            plan = ask_plan(
                backend, brief.strip(), car.name, dict(self.tracks())[track],
                CONDITION_LABEL.get(condition, condition), load_profiles().get(track),
                [c.why for c in applied], built, catalog, symptoms["semantics"],
            )
            suggestions = to_suggestions(plan.proposals, 1, "gerador", built, catalog, symptoms["semantics"])
            ai_changes = [
                {"param": f"{t.section}.{t.key}", "value": t.new,
                 "why": f"IA: {s.intent}. {s.why}"}
                for s in suggestions if s.status == "auto" for t in s.targets
            ]
            folder = self.cfg.track_dir(track, must_exist=False)
            created = not folder.is_dir()
            results = generate(
                seed, catalog, rules, track, condition, folder, self.cfg.name_template,
                create_dir=True, extra_changes=ai_changes,
            )
        except _ERRORS as exc:
            self._voice_log(f"Gerar com IA falhou: {exc}")
            return _fail(exc)
        notes = []
        if plan.explanation:
            notes += [f"IA: {plan.explanation}", ""]
        done = [s for s in suggestions if s.status == "auto"]
        left = [s for s in suggestions if s.status != "auto"]
        notes.append(f"Refinamentos da IA gravados: {len(done)}" + ("" if done else " (a IA não propôs mudança aplicável)"))
        if left:
            notes.append("Sugestões da IA que o app NÃO gravou sozinho (faça no jogo se concordar):")
            notes += [f"  - {s.intent}: {s.reason or 'indisponível'}" for s in left]
        notes.append("")
        if created:
            notes.append(f"Pasta da pista criada: {folder.name}")
        if results and results[0].notes:
            notes += results[0].notes
        return self._format(results, folder, notes)

    def teach(self, car_id: str, path: str, condition: str = "dry") -> Report:
        try:
            lines = learn(self.store, path, car_id, condition)
        except _ERRORS as exc:
            return _fail(exc)
        return Report(True, lines)

    def teach_folder(self, folder: str) -> Report:
        try:
            lines = learn_folder(self.store, folder)
        except _ERRORS as exc:
            return _fail(exc)
        return Report(True, lines)

    # ---- diagnóstico ---------------------------------------------------------
    def _open(self, track: str, base_name: str):
        folder = self.cfg.track_dir(track)
        path = folder / base_name
        if not path.is_file():
            raise LibraryError(f"não achei '{base_name}' em {folder}")
        svm = SvmFile.load(path)
        car = self.store.by_class(svm.vehicle_class)
        if car is None or not car.ready:
            raise CarError(
                f"esse setup é de '{svm.vehicle_class}', um carro que o app ainda não conhece. "
                "Gere ou ensine um setup desse carro na aba Gerar setup."
            )
        return folder, path, svm, car

    def _semantics(self, car_id: str) -> dict:
        symptoms = load_symptoms(car_id, car_root=self.store.root_for(car_id))
        symptoms["semantics"] = effective_semantics(symptoms, self.cfg.semantics_overrides)
        return symptoms

    def _suggestions(self, symptom_id, svm, car, condition, allow_inferred, proposals) -> list[Suggestion]:
        symptoms = self._semantics(car.id)
        trust = TRUSTED_WITH_INFERRED if allow_inferred else TRUSTED
        catalog = self.store.catalog(car.id)
        sugs: list[Suggestion] = []
        if symptom_id in symptoms["symptoms"]:
            sugs = diagnose(symptom_id, svm, catalog, symptoms, condition=condition, trust=trust)
        if proposals:
            sugs += to_suggestions(
                proposals, len(sugs) + 1, symptom_id, svm, catalog, symptoms["semantics"], trust,
            )
        return sugs

    def analyze(
        self, symptom: str, track: str, condition: str, base_name: str, allow_inferred: bool = False
    ) -> Analysis:
        symptom = symptom.strip()
        if not symptom:
            return Analysis(False, "Escolha ou descreva o sintoma.")
        found = find_symptoms(self.symptoms, symptom)
        if not found:
            return Analysis(False, "Não entendi o sintoma. Escolha um da lista.", candidates=self.symptom_options())
        if len(found) > 1:
            names = [(s, self.symptoms["symptoms"][s]["name"]) for s in found]
            return Analysis(False, "Pode ser mais de um sintoma. Escolha um:", candidates=names)
        sid = found[0]
        try:
            _, path, svm, car = self._open(track, base_name)
            sugs = self._suggestions(sid, svm, car, condition, allow_inferred, [])
        except _ERRORS as exc:
            return Analysis(False, str(exc))
        return Analysis(
            True, symptom_id=sid, symptom_name=self.symptoms["symptoms"][sid]["name"],
            track=track, condition=condition, base_name=path.name, car_id=car.id, car_name=car.name,
            allow_inferred=allow_inferred, suggestions=sugs,
        )

    # ---- Clair (engenheiro de corrida, sem IA) --------------------------------
    def clair_start(self) -> None:
        if self.feed is None:
            self.feed = LiveFeed(tracker=Tracker(diary_path=data_dir() / "corrida_atual.json", corners_path=data_dir() / "curvas.json",
                                                   marks_path=data_dir() / "marcacoes.json"))
        self.feed.start()

    RESET_CONFIRM_S = 20.0

    def clair_reset(self) -> str:
        """Zera a sessão da Clair: voltas, consumo, diário e tendência do clima (o aprendizado de perguntas fica)."""
        self.clair_start()
        self.feed.tracker.reset()
        self._reset_until = 0.0
        return "Sessão zerada. O Clair recomeça do zero."

    def _clair_control(self, text: str) -> str | None:
        """Comandos que mexem no app (zerar sessão). Pedem confirmação e nunca vêm da IA."""
        if clair_mod.is_repeat(text):
            return self._last_answer or "Ainda não falei nada para repetir."
        if clair_mod.is_data_check(text):
            self.clair_start()
            tr = self.feed.tracker
            self._last_answer = clair_mod.answer_data_check(tr.state, tr.reason)
            return self._last_answer
        marked = self._clair_marks(text)
        if marked:
            return marked
        if clair_mod.is_reset(text):
            self._reset_until = time.monotonic() + self.RESET_CONFIRM_S
            return "Quer zerar a sessão? Diga confirmar."
        if self._reset_until and time.monotonic() <= self._reset_until and clair_mod.is_confirm(text):
            return self.clair_reset()
        self._reset_until = 0.0
        return None

    def _clair_marks(self, text: str) -> str | None:
        """Marcar pontos da corrida e consultar depois. Local, instantâneo e nunca vem da IA."""
        cmd = clair_mod.mark_command(text)
        if cmd is None:
            return None
        self.clair_start()
        tracker = self.feed.tracker
        marks, corners, st = tracker.marks, tracker.corners, tracker.state
        kind = cmd[0]

        def corner_of(ev: dict) -> int | None:
            return corners.corner_at(ev["pista"], ev["dist_m"], ev["len"])

        if kind == "mark":
            if st is None or st.lap_dist_m is None:
                return "Não consigo marcar agora: o jogo não está em tempo real."
            ev = marks.add(st.laps_done + 1, st.lap_dist_m, st.track_name, st.track_length_m)
            corner = corner_of(ev)
            marks.save(corner_of)
            answer = f"Evento {ev['n']} marcado" + (f", curva {corner}." if corner else ".")
        elif kind in ("count", "get", "list"):
            events, old = marks.events, ""
            if not events:  # sessão zerada: ainda dá para consultar a última lista salva
                events, old = marks.previous(), "Da sessão anterior: "
            n = len(events)
            if kind == "count":
                answer = "Nenhum evento marcado." if n == 0 else f"{old}{n} evento{'s' if n > 1 else ''}."
            elif kind == "get":
                ev = next((e for e in events if e["n"] == cmd[1]), None)
                if ev is None:
                    answer = f"Não tenho o evento {cmd[1]}. " + ("Nenhum marcado." if n == 0 else f"Há {n}.")
                else:
                    answer = old + self._describe_mark(ev, corner_of(ev))
            elif n == 0:
                answer = "Nenhum evento marcado."
            else:
                answer = old + " ".join(self._describe_mark(e, corner_of(e)) for e in events[:10])
                if n > 10:
                    answer += f" E mais {n - 10}."
        else:  # learn
            if st is None or st.lap_dist_m is None:
                return "Não consigo aprender a curva agora: o jogo não está em tempo real."
            corners.learn(st.track_name, cmd[1], st.lap_dist_m)
            answer = f"Curva {cmd[1]} aprendida nesta pista."
        self._last_answer = answer
        return answer

    @staticmethod
    def _describe_mark(ev: dict, corner: int | None, short: bool = False) -> str:
        if corner:
            return f"Evento {ev['n']}: curva {corner}, volta {ev['volta']}."
        return f"Evento {ev['n']}: volta {ev['volta']}, a {int(ev['dist_m'])} metros da linha."

    def _remember(self, question: str, answer: str | None) -> None:
        if answer:
            self._last_answer = answer  # para "repete"
        tracker = self.feed.tracker if self.feed else None
        if tracker is not None and tracker.state is not None and answer:
            tracker.diary.add_qa(question, answer)

    def clair_ask(self, text: str) -> str:
        text = text.strip()
        if not text:
            return "Pergunte algo, por exemplo: quantas voltas faltam?"
        control = self._clair_control(text)
        if control:
            return control
        self.clair_start()
        tracker = self.feed.tracker
        answer = clair_mod.answer(text, tracker.state, tracker.reason)
        if answer.startswith("Ainda não consigo"):
            self._log_missing(tracker.state)  # base para saber se o dado existe no jogo e o app não captura
        self._remember(text, answer)
        return answer

    def _log_missing(self, state) -> None:
        lost = clair_mod.missing(state)
        self._voice_log("dados que o app não leu agora: " + (", ".join(lost) if lost else "nenhum (faltou histórico, não dado)"))

    VOICE_AI_TIMEOUT = 6.0  # na corrida a IA tem pouco tempo: sem ela a Clair diz "não entendi"

    def clair_ask_voice(self, text: str) -> str | None:
        """Como clair_ask, mas devolve None quando não entendeu (aí a voz chama a IA)."""
        if clair_mod.detect(text) is None and not (clair_mod.is_reset(text) or clair_mod.is_confirm(text) or clair_mod.is_repeat(text) or clair_mod.is_data_check(text) or clair_mod.mark_command(text) is not None):
            return None
        return self.clair_ask(text)

    ANALYSIS_TIMEOUT = 30.0  # a Clair já avisou "analisando": aqui dá para esperar mais

    def _clair_memory(self) -> memory_mod.Memory:
        if self._memory is None:
            self._memory = memory_mod.Memory(data_dir() / "clair_aprendizado.json")
        return self._memory

    def _log_usage(self, label: str, backend) -> None:
        u = getattr(backend, "last_usage", None)
        if isinstance(u, dict) and u:
            self._voice_log(f"IA {label}: {u.get('segundos')} s | tokens entrada {u.get('entrada')}, saída {u.get('saida')}, "
                            f"raciocínio {u.get('raciocinio')}, cache {u.get('cache')}"
                            + (f" | usei o modelo de reserva {u['modelo_reserva']} (o principal estava sobrecarregado)"
                               if u.get("modelo_reserva") else ""))

    def clair_route_audio(self, pcm: bytes, text: str = "", backend=None) -> str | None:
        """Segunda chance pela IA (áudio). Escolhe uma pergunta pronta (o app calcula) ou analisa os dados.

        Fluxo de análise: 1ª chamada com um resumo; se faltar dado a IA pede grupos, a Clair avisa "Analisando" e a
        2ª chamada recebe os dados completos. O app lembra quais dados cada pergunta precisou e, na próxima
        parecida, já manda tudo na 1ª chamada.
        """
        deep = backend
        if backend is None:
            key = self.cfg.ai_key()
            if self.cfg.ai_provider != "gemini" or not key:
                return None
            backend = make_backend("gemini", key, self.cfg.ai_model_name(),
                                   timeout=self.VOICE_AI_TIMEOUT, retry_waits=())
            deep = make_backend("gemini", key, self.cfg.ai_model_name(), timeout=self.ANALYSIS_TIMEOUT, retry_waits=())
        self.clair_start()
        tracker = self.feed.tracker
        state = tracker.state
        data = clair_mod.snapshot(state)
        memory = self._clair_memory()
        known = memory.lookup(text) if (data and text) else []
        if known:
            data = {**data, **clair_mod.detail(state, known)}
            self._voice_log(f"já conheço esse tipo de pergunta: mandei {', '.join(known)} completos")
        routed = router_mod.route(backend, router_mod.pcm_to_wav(pcm), data=data,
                                  manual=knowledge_mod.select(known, text) if data else "",
                                  history=tracker.diary.summary())
        self._log_usage("1ª chamada", backend)
        self._voice_log(f"IA ouviu: {routed.transcript!r} -> {routed.intent}"
                        + (f" | análise: {routed.analysis}" if routed.analysis else "")
                        + (f" | pediu dados: {', '.join(routed.need)}" if routed.need else ""))
        if routed.intent is not None:
            answer = clair_mod.answer_intent(routed.intent, state, routed.energy, tracker.reason)
            self._remember(routed.transcript or text, answer)
            return answer
        if routed.analysis:
            self._remember(routed.transcript or text, routed.analysis)
            return routed.analysis
        if not routed.need or state is None:
            self._log_missing(state)
            return None
        question = routed.transcript or text
        if self._speaker is not None:
            self._speaker.say("Analisando.")
        full = clair_mod.detail(state, list(routed.need))
        analysis = router_mod.analyze(deep, question, {**(clair_mod.snapshot(state) or {}), **full},
                                      knowledge_mod.select(list(routed.need) + known, question), tracker.diary.summary())
        self._log_usage("2ª chamada", deep)
        self._voice_log(f"análise completa ({', '.join(routed.need)}): {analysis}")
        if analysis:
            memory.learn(question, list(routed.need))
            self._remember(question, analysis)
        return analysis or None

    def clair_data_report(self) -> Report:
        """Lista cada dado que o app tenta ler do jogo e se veio. Também salva ``dados_jogo.json`` (o retrato completo)."""
        self.clair_start()
        tr = self.feed.tracker
        st = tr.state
        if st is None:
            return Report(False, [f"Sem dados do jogo agora: {tr.reason}.",
                                  "Entre numa pista (no carro, em tempo real) e tente de novo."])
        lines = [("LIDO     " if ok else "NÃO LIDO ") + name for name, ok in clair_mod.coverage(st)]
        try:
            import dataclasses
            path = data_dir() / "dados_jogo.json"
            path.write_text(json.dumps(dataclasses.asdict(st), ensure_ascii=False, indent=1, default=str), encoding="utf-8")
            lines += ["", f"Retrato completo salvo em: {path}"]
        except OSError:
            pass
        lost = clair_mod.missing(st)
        head = "O app está lendo tudo." if not lost else f"O app NÃO está lendo {len(lost)} item(ns):"
        return Report(True, [head, *lines])

    def clair_status(self) -> str:
        if self.feed is None:
            return "Telemetria desligada. Faça uma pergunta para ligar."
        tr = self.feed.tracker
        if self.feed.error:
            return f"Erro lendo o jogo: {self.feed.error}"
        st = tr.state
        if st is None:
            return f"Sem dados: {tr.reason}."
        left = "sem limite de tempo" if st.time_left_s is None else f"{int(st.time_left_s // 60)} min restantes"
        return (f"Jogo conectado · {left} · {len(st.lap_times_s)} volta(s) limpa(s) medida(s)"
                f" · combustível {st.fuel.now:.1f} L" + (f" · energia {st.energy.now:.0f}%" if st.energy else ""))

    # ---- voz da Clair -----------------------------------------------------------
    def voice_model_dir(self) -> Path:
        return data_dir() / "vosk-pt"

    def _voice_log(self, text: str) -> None:
        path = data_dir() / "voz.log"
        try:
            if path.exists() and path.stat().st_size > 200_000:
                path.write_text("", encoding="utf-8")
            with open(path, "a", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S  ") + text + "\n")
        except OSError:
            pass

    def voice_status(self) -> str:
        cfg = self.cfg
        if not cfg.voice_enabled:
            return "Voz desligada."
        if voice_mod.missing_packages():
            return "Faltam pacotes da voz. Rode o INSTALAR.bat de novo com internet."
        if cfg.voice_button is None:
            return "Falta aprender o botão do volante."
        if not voice_mod.VoskRecognizer(self.voice_model_dir()).available():
            folder = self.voice_model_dir()
            if folder.is_dir():
                return f"A pasta do modelo existe, mas não reconheci o conteúdo: {voice_mod.describe_dir(folder)}"
            return "Falta baixar o modelo de voz."
        if self.voice is None:
            return "Ligada, aguardando iniciar."
        if self.voice.error:
            return f"Erro: {self.voice.error}"
        heard = f" · última: {self.voice.last_heard!r}" if self.voice.last_heard else ""
        return f"Ouvindo o botão {cfg.voice_button + 1} (segure e fale){heard}"

    def voice_save(self, enabled: bool) -> Report:
        try:
            self.cfg.voice_enabled = bool(enabled)
            self.cfg.save()
        except OSError as exc:
            return _fail(exc)
        if enabled:
            return self.voice_start()
        self.voice_stop()
        return Report(True, ["Voz desligada."])

    def voice_start(self) -> Report:
        """Liga o laço do botão. Só grava e reconhece quando o botão está apertado."""
        cfg = self.cfg
        missing = voice_mod.missing_packages()
        if missing:
            return Report(False, [f"Faltam pacotes da voz ({', '.join(missing)}). Rode o INSTALAR.bat de novo com internet."])
        if cfg.voice_button is None:
            return Report(False, ["Aprenda o botão do volante primeiro."])
        recognizer = voice_mod.VoskRecognizer(self.voice_model_dir(), clair_mod.phrases())
        if not recognizer.available():
            return Report(False, ["Baixe o modelo de voz primeiro."])
        try:
            buttons = voice_mod.JoystickButtons(cfg.voice_joy_id)
        except voice_mod.VoiceError as exc:
            return Report(False, [str(exc)])
        self.voice_stop()
        self._speaker = self._speaker or self._new_speaker()
        self._voice_log(f"voz ligada: botão {cfg.voice_button + 1} do dispositivo {cfg.voice_joy_id + 1}, "
                        f"modelo em {voice_mod.find_model_dir(self.voice_model_dir())}")
        self.voice = voice_mod.VoiceLoop(
            buttons, cfg.voice_button, voice_mod.Recorder(), recognizer, self._speaker,
            self.clair_ask_voice, self._voice_log, self.clair_route_audio,
        )
        self.clair_start()
        self.voice.start()
        return Report(True, ["Voz ligada: segure o botão e fale."])

    def voice_stop(self) -> None:
        if self.voice is not None:
            self.voice.stop()
            self.voice = None

    def voice_learn(self, timeout: float = 10.0) -> Report:
        """Espera o piloto apertar o botão do volante que será o 'falar' (olha todos os controles ligados)."""
        sources = {}
        for joy_id in range(16):
            try:
                src = voice_mod.JoystickButtons(joy_id)
            except voice_mod.VoiceError as exc:
                return Report(False, [str(exc)])
            if src.pressed() is not None:
                sources[joy_id] = src
        if not sources:
            return Report(False, ["Não encontrei nenhum volante ou controle ligado no Windows."])
        found = voice_mod.learn_any(sources, timeout)
        if found is None:
            return Report(False, ["Nenhum botão foi apertado. Tente de novo."])
        joy_id, button = found
        try:
            self.cfg.voice_joy_id = joy_id
            self.cfg.voice_button = button
            self.cfg.save()
        except OSError as exc:
            return _fail(exc)
        return Report(True, [f"Botão {button + 1} gravado (dispositivo {joy_id + 1})."])

    def voice_diagnose(self, progress=None) -> Report:
        """Testa pacotes, volante, microfone, modelo e reconhecimento; grava tudo no voz.log."""
        was_running = self.voice is not None
        self.voice_stop()  # o microfone não pode estar em uso pelo laço durante o teste
        self._speaker = self._speaker or self._new_speaker()
        try:
            lines = voice_mod.diagnose(
                self.voice_model_dir(), clair_mod.phrases(), self.cfg.voice_joy_id, self.cfg.voice_button,
                progress=progress, beep=self._speaker.beep,
            )
        finally:
            if was_running:
                self.voice_start()
        self._voice_log("--- diagnóstico da voz ---")
        for line in lines:
            self._voice_log(line)
        return Report(not any(line.startswith("FALHA") for line in lines), lines)

    def voice_download(self, progress=None) -> Report:
        try:
            voice_mod.download_model(self.voice_model_dir(), progress)
        except (voice_mod.VoiceError, OSError, zipfile.BadZipFile) as exc:
            return Report(False, [str(exc)])
        return Report(True, ["Modelo de voz instalado."])

    def _new_speaker(self):
        speaker = voice_mod.Speaker(self._voice_log)
        speaker.preferred = self.cfg.voice_tts
        return speaker

    def voice_list(self) -> list[str]:
        """Vozes instaladas, como 'Nome | idioma' (português primeiro)."""
        voices = voice_mod.list_voices()
        return sorted(voices, key=lambda v: (not v.lower().endswith("|pt-br"), not v.lower().split("|")[-1].startswith("pt"), v))

    def voice_choose(self, label: str) -> Report:
        """Guarda a voz escolhida ('Nome | idioma'; vazio = automática) e fala uma frase com ela."""
        name = label.split("|")[0].strip() if label and not label.startswith("Automática") else ""
        self.cfg.voice_tts = name
        self.cfg.save()
        if self._speaker is not None:
            self._speaker.preferred = name
        return self.voice_test()

    def voice_test(self) -> Report:
        """Fala uma frase de teste no fone e diz o que aconteceu (voz usada ou o erro)."""
        self._speaker = self._speaker or self._new_speaker()
        error = self._speaker.say("Clair pronto. Segure o botão e pergunte quantas voltas faltam.", wait=True)
        self._voice_log(f"teste da voz: erro={error or 'nenhum'}, voz={self._speaker.voice_name or '(padrão)'}, "
                        f"motor={self._speaker.engine_used or '?'}")
        if error:
            hint = " Rode o INSTALAR.bat de novo com internet." if "pyttsx3" in error else ""
            return Report(False, [f"Não consegui falar: {error}.{hint}"])
        name = self._speaker.voice_name
        if not name:
            return Report(True, ["Falei, mas o Windows não tem voz em português instalada: usei a voz padrão. "
                                 "Instale uma em Configurações > Hora e idioma > Fala."])
        return Report(True, [f"Falei com a voz: {name} (motor: {self._speaker.engine_used}). "
                             "Se não ouviu nada, confira a saída de áudio padrão do Windows."])

    # ---- diagnóstico com IA --------------------------------------------------
    def ai_available(self) -> bool:
        return self.cfg.ai_key() is not None

    def test_ai(self, backend=None) -> Report:
        """Pergunta mínima ao modelo escolhido e ao de reserva: mostra qual responde e, se não, o motivo exato."""
        import time as _t

        from ..ai.backend import GEMINI_FALLBACK_MODEL, GeminiBackend

        key = self.cfg.ai_key()
        if backend is None and not key:
            return Report(False, ["Falta a chave da IA: engrenagem > IA."])
        provider, name = self.cfg.ai_provider, self.cfg.ai_model_name()
        lines = [f"Provedor: {provider}. Modelo escolhido: {name or '(padrão)'}."]
        schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}
        tries = []
        if backend is not None:
            tries.append((name or "teste", backend))
        else:
            tries.append((name or "padrão", make_backend(provider, key, name, timeout=40.0, retry_waits=())))
            if provider != "anthropic":
                tries.append((GEMINI_FALLBACK_MODEL, GeminiBackend(key, GEMINI_FALLBACK_MODEL, timeout=40.0,
                                                                   retry_waits=(), fallback_model=None)))
        worked = False
        for label, b in tries:
            started = _t.monotonic()
            try:
                if hasattr(b, "fallback_model"):
                    b.fallback_model = None  # aqui interessa o modelo puro, sem reserva escondendo o problema
                b.complete("Responda com ok=true.", {"teste": "ping"}, schema)
                lines.append(f"OK  {label}: respondeu em {_t.monotonic() - started:.1f} s.")
                worked = True
            except _ERRORS as exc:
                lines.append(f"FALHOU  {label}: {exc}")
        for line in lines:
            self._voice_log("teste da IA: " + line)
        if worked:
            lines.append("A conexão e a chave estão boas. Se 'Gerar com IA' ainda falhar, a mensagem de erro dele diz o motivo.")
        else:
            lines.append("Nenhum modelo respondeu. Confira a chave (engrenagem > IA), a internet, ou tente em alguns minutos.")
        return Report(worked, lines)

    def save_ai(self, api_key: str, model: str, provider: str | None = None) -> Report:
        """Guarda a chave e o modelo do provedor escolhido (a chave do outro provedor fica como está)."""
        try:
            if provider in ("gemini", "anthropic"):
                self.cfg.ai_provider = provider
            if self.cfg.ai_provider == "anthropic":
                self.cfg.ai_api_key = api_key.strip() or None
                self.cfg.ai_model = model.strip() or None
            else:
                self.cfg.ai_gemini_key = api_key.strip() or None
                self.cfg.ai_gemini_model = model.strip() or None
            self.cfg.save()
        except OSError as exc:
            return _fail(exc)
        return Report(True, ["Configuração da IA salva."])

    def analyze_ai(
        self, text: str, track: str, condition: str, base_name: str, allow_inferred: bool = False,
        backend=None,
    ) -> Analysis:
        """O piloto descreve o problema com as próprias palavras; a IA entende e propõe, o código valida."""
        text = text.strip()
        if not text:
            return Analysis(False, "Descreva o que você sente no campo de texto.")
        try:
            _, path, svm, car = self._open(track, base_name)
            if backend is None:
                key = self.cfg.ai_key()
                if not key:
                    raise AiError("configure a chave da IA na engrenagem (seção IA).")
                backend = make_backend(self.cfg.ai_provider, key, self.cfg.ai_model_name())
            symptoms = self._semantics(car.id)
            advice: AiAdvice = ask(
                backend, text, car.name, dict(self.tracks())[track], CONDITION_LABEL.get(condition, condition),
                load_profiles().get(track), symptoms, svm, self.store.catalog(car.id), symptoms["semantics"],
            )
            sugs = self._suggestions(advice.symptom_id, svm, car, condition, allow_inferred, advice.proposals)
        except _ERRORS as exc:
            self._voice_log(f"Diagnóstico com IA falhou: {exc}")
            return Analysis(False, str(exc))
        known = symptoms["symptoms"].get(advice.symptom_id)
        note = advice.question or advice.explanation
        if advice.question and advice.explanation:
            note = f"{advice.question}\n{advice.explanation}"
        return Analysis(
            True, symptom_id=advice.symptom_id, symptom_name=known["name"] if known else "Relato livre",
            track=track, condition=condition, base_name=path.name, car_id=car.id, car_name=car.name,
            allow_inferred=allow_inferred, suggestions=sugs, ai_used=True, ai_note=note,
            proposals=advice.proposals,
        )

    def _rebuild(self, a: Analysis) -> Analysis:
        """Refaz a lista de sugestões SEM chamar a IA de novo: mesmas propostas, setup atual."""
        try:
            _, path, svm, car = self._open(a.track, a.base_name)
            sugs = self._suggestions(a.symptom_id, svm, car, a.condition, a.allow_inferred, a.proposals)
        except _ERRORS as exc:
            return Analysis(False, str(exc))
        return Analysis(
            True, symptom_id=a.symptom_id, symptom_name=a.symptom_name, track=a.track, condition=a.condition,
            base_name=path.name, car_id=car.id, car_name=car.name, allow_inferred=a.allow_inferred,
            suggestions=sugs, ai_used=a.ai_used, ai_note=a.ai_note, proposals=a.proposals,
        )

    def apply(self, analysis: Analysis, rank: int) -> Report:
        """Aplica uma sugestão. Reanalisa antes, para não gravar em cima de um setup que mudou."""
        fresh = self._rebuild(analysis)
        if not fresh.ok:
            return Report(False, [fresh.message])
        old = next((s for s in analysis.suggestions if s.rank == rank), None)
        new = next((s for s in fresh.suggestions if s.rank == rank), None)
        if old is None or new is None or old.intent != new.intent:
            return Report(False, ["A lista mudou. Analise de novo antes de aplicar."])
        if [(t.key, t.old, t.new) for t in old.targets] != [(t.key, t.old, t.new) for t in new.targets]:
            return Report(False, ["O setup base mudou na pasta. Analise de novo antes de aplicar."])
        try:
            changes = to_changes(new)
            folder = self.cfg.track_dir(analysis.track)
            base = resolve_base(folder, analysis.base_name, self.store.catalog(fresh.car_id))
            results = generate(
                base, self.store.catalog(fresh.car_id), self.store.rules(fresh.car_id), analysis.track,
                analysis.condition, folder, self.cfg.name_template, create_dir=False,
                extra_changes=changes, apply_context=False,
                note=f"Claude | {analysis.symptom_id} | {new.intent}",
            )
        except _ERRORS as exc:
            return _fail(exc)
        return self._format(results, folder)
