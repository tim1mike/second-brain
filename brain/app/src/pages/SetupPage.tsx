// «Настройка»: первый запуск (пять шагов и «Готово — забрать данные») и «Настройки» потом (сохраняется сразу).
// Спека: docs/superpowers/specs/2026-12-03-setup-in-panel-design.md, макет data/mockups/setup-v1.html.
import { useCallback, useEffect, useState } from "react";
import { Switch } from "glisse";
import { api, type Check, type SetupSource, type SetupState } from "../api";
import type { ToastState } from "../components/Toast";
import { ModelStep, modelReady } from "../components/ModelStep";
import { CheckResult, CopyButton, SetupStep, type StepMark } from "../components/SetupParts";
import { SourcesStep, ready } from "../components/SourcesStep";
import { plural } from "../format";

const MCP_TABS = [["claude_code", "Claude Code"], ["codex", "Codex"], ["claude_desktop", "Claude Desktop"]] as const;
type McpTab = (typeof MCP_TABS)[number][0];

export function SetupPage({ notify, onStep, onDone }: {
  notify: (toast: ToastState) => void; onStep: (step: number) => void; onDone: () => void;
}) {
  const [state, setState] = useState<SetupState | null>(null);
  const [error, setError] = useState("");
  const [on, setOn] = useState<Record<string, boolean>>({});
  const [savingAuto, setSavingAuto] = useState(false);
  const [auto, setAuto] = useState(true);
  const [autoCheck, setAutoCheck] = useState<Check | null>(null);
  const [tab, setTab] = useState<McpTab>("claude_code");
  const [owner, setOwner] = useState("");
  const [modelCheck, setModelCheck] = useState<Check | null>(null);
  const [section, setSection] = useState(() => sessionStorage.getItem("settingsPage") || "src");
  const [finishing, setFinishing] = useState(false);

  const load = useCallback(() => {
    setError("");
    api.setup().then((s) => {
      setState(s);
      setOn(Object.fromEntries(s.sources.map((x) => [x.source, x.enabled])));
      setAuto(s.needed ? true : s.autostart.on); // на первом запуске автозапуск предложен включённым
      setOwner(s.knowledge.owner);
    }).catch((e: Error) => setError(e.message));
  }, []);
  useEffect(() => { load(); }, [load]);

  const first = state?.needed ?? false;
  const count = state ? state.sources.filter((s) => on[s.source] && ready(s)).length : 0;
  const modelOk = !!state && modelReady(state.model) && modelCheck?.ok !== false;
  const marks: StepMark[] = state ? [
    modelOk ? "done" : "need",
    count > 0 ? "done" : "need",
    "opt",
    auto ? "done" : "skip",
    state.knowledge.enabled ? "done" : "opt",
  ] : [];
  const step = marks.indexOf("need") + 1;
  useEffect(() => { onStep(step); }, [step, onStep]);

  if (!state) {
    return (
      <div className="setup">
        {error ? (
          <div className="su-error glass" role="alert">
            <p>Сервер панели не отвечает: {error}</p>
            <button className="btn" type="button" onClick={load}>Повторить</button>
          </div>
        ) : <p className="hint">Загружаю настройки…</p>}
      </div>
    );
  }

  const saveSource = (source: SetupSource) => {
    setState((cur) => cur && { ...cur, sources: cur.sources.map((s) => (s.source === source.source ? source : s)) });
    setOn((prev) => ({ ...prev, [source.source]: source.enabled }));
  };
  const toggleAuto = async (next: boolean) => {
    setAuto(next);
    setAutoCheck(null);
    if (first) return; // на первом запуске — по «Готово»
    try {
      setSavingAuto(true);
      const result = await api.setupAutostart(next);
      setState((cur) => cur && { ...cur, autostart: { on: result.on, status: result.status } });
      setAuto(result.on);
      setAutoCheck({ ok: true, text: "Сохранено" });
    } catch (e) {
      setAuto(!next);
      setAutoCheck({ ok: false, text: "Не сохранено. " + (e as Error).message });
    } finally {
      setSavingAuto(false);
    }
  };
  const saveKnowledge = (enabled: boolean, name: string) => {
    api.setupKnowledge({ enabled, owner: name })
      .then((knowledge) => setState((s) => (s ? { ...s, knowledge } : s)))
      .catch((e: Error) => notify({ text: e.message }));
  };
  const finish = async () => {
    setFinishing(true);
    try {
      const result = await api.setupFinish({
        sources: Object.fromEntries(state.sources.map((s) => [s.source, !!on[s.source] && ready(s)])),
        autostart: auto,
      });
      notify({ text: result.autostart ? `Автозапуск не включился: ${result.autostart}` : result.message });
      onDone();
    } catch (e) {
      notify({ text: (e as Error).message });
      setFinishing(false);
    }
  };

  return (
    <div className="setup">
      <header className="phead rise">
        <p className="crumbs">{first ? "Первый запуск" : "Настройки"}</p>
        <h1>{first ? "Настроим второй мозг" : "Настройки"}</h1>
        <p className="lede">
          {first
            ? "Пять шагов, каждый можно пропустить и вернуться позже. Ключи и пароли вводятся только здесь: страница открыта на твоём компьютере, секреты сразу уходят в связку ключей macOS — в файлы и чаты они не попадают."
            : "Ключи хранятся в связке ключей macOS. Для замены ключа введи новый."}
        </p>
      </header>

      {!first && <nav className="prefs" aria-label="Разделы настроек">
        {[["src", "Источники"], ["model", "Модель"], ["know", "Знания"], ["auto", "Автозапуск"], ["mcp", "Подключения"], ["brief", "Подсказки"]].map(([key,label]) =>
          <button type="button" key={key} aria-pressed={section===key} onClick={() => {
            sessionStorage.setItem("settingsPage",key); setSection(key);
          }}>{label}</button>)}
      </nav>}
      <div className="su-steps" data-section={first ? undefined : section}>
        {!first && section==="brief" && <section className="su-step glass" id="s-brief">
          <h2>Подсказки</h2><p>Выбери дни, время по Москве и темы. Изменения вступят в силу после сохранения.</p>
          {"secondBrainAccess" in window ? <a className="btn primary" href="secondbrain://briefing">Настроить подсказки</a> : <p>Открой «Подсказки» в приложении Second Brain на Mac.</p>}
        </section>}
        <ModelStep model={state.model} mark={marks[0]} onSaved={(model, check) => {
          setState((cur) => cur && { ...cur, model });
          setModelCheck(check);
        }} />
        <SourcesStep sources={state.sources} on={on} first={first} onSaved={saveSource}
          onToggle={(name, next) => setOn((prev) => ({ ...prev, [name]: next }))} />

        <SetupStep n={3} id="s-mcp" title="Подключения к ИИ" mark="opt"
          lead="Чтобы Claude и Codex искали по твоей истории и знали, что верно сейчас. Скопируй команду в терминал или настройки программы и перезапусти её.">
          <div className="seg su-seg" role="group" aria-label="Программа">
            {MCP_TABS.map(([id, label]) => (
              <button key={id} type="button" aria-pressed={tab === id} onClick={() => setTab(id)}>{label}</button>
            ))}
          </div>
          <div className="su-code" id="mcpcode"><pre>{state.mcp[tab]}</pre><CopyButton text={state.mcp[tab]} /></div>
          <p className="hint su-note">
            {tab === "claude_desktop"
              ? "Вставь в ~/Library/Application Support/Claude/claude_desktop_config.json и перезапусти Claude Desktop."
              : "Выполни в терминале и перезапусти программу: инструменты читаются при запуске."}
          </p>
        </SetupStep>

        <SetupStep n={4} id="s-auto" title="Автозапуск" mark={marks[3]}>
          <label className="su-row su-switch">
            <Switch disabled={savingAuto} aria-label="Автозапуск" checked={auto} onCheckedChange={(next) => { void toggleAuto(next); }} />
            <span>Синхронизировать каждые 15 минут в фоне</span>
          </label>
          <p className="hint su-note" id="autostate" role="status">
            {first ? "Выбор применится после «Готово»." : savingAuto ? "Сохраняю…" : state.autostart.status}
          </p>
          <CheckResult check={autoCheck} />
        </SetupStep>

        <SetupStep n={5} id="s-know" title={<>Слой знаний <span className="pill soft">бета</span></>} mark={marks[4]}
          lead="Модель вытаскивает из записей факты — решения, задачи, договорённости — и сводит их по темам. Из них строятся «Проекты» и темы на графе, а нейронки узнают, что верно сейчас.">
          <label className="su-row su-switch">
            <Switch aria-label="Слой знаний" checked={state.knowledge.enabled}
              onCheckedChange={(next) => saveKnowledge(next, owner)} />
            <span>Включить слой знаний</span>
          </label>
          <div className="su-field su-indent">
            <label htmlFor="owner">Как тебя зовут в записях</label>
            <input id="owner" className="su-inp" value={owner} disabled={!state.knowledge.enabled} placeholder="Например, Иван Петров"
              onChange={(e) => setOwner(e.target.value)}
              onBlur={() => { if (owner !== state.knowledge.owner) saveKnowledge(true, owner); }} />
            <small>Факты о тебе пойдут в тему «я», а не в тему-человека.</small>
          </div>
          <div className="su-warn su-indent">
            Бета: одна тема иногда дробится на несколько, а факты могут устаревать. Пересказ фактов расходует ключ модели
            примерно вдвое больше.
          </div>
        </SetupStep>
      </div>

      {first && (
        <div className="su-finish">
          <div className="in glass">
            <div className="sum">
              {count > 0 ? (
                <>
                  <b>{count} {plural(count, ["источник", "источника", "источников"])}</b>
                  {" · "}{modelOk ? "модель готова" : "без модели"}
                  {" · "}{auto ? "автозапуск включится" : "без автозапуска"}
                  <span className="long"><br />Первый прогон почты и GitHub за 2 года долгий — пользоваться панелью можно сразу.</span>
                </>
              ) : "Включи хотя бы один источник, чтобы забрать данные."}
            </div>
            <button className="btn primary" type="button" id="finish" disabled={!count || finishing} onClick={finish}>
              {finishing ? "Забираю…" : "Готово — забрать данные"}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
