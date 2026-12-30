import { useEffect, useState } from "react";
import type { Fact } from "../api";
import type { AttTab } from "../App";
import { dm } from "../format";
import { Icon } from "./Icon";


const TABS: [AttTab, string][] = [["overdue", "Просрочено"], ["open", "Открыто"], ["suggested", "Проверить"], ["stale", "Без движения"], ["priorities", "Приоритеты"]];
const EMPTY: Record<AttTab, string> = {
  suggested: "Нет предложений.", stale: "Нет записей без движения.", overdue: "Просроченного нет.", open: "Открытых задач нет.", priorities: "Приоритеты не заданы.",
};
const LIMIT = 4;

type AttentionRow = Fact & { groupTag?: string };

function Due({ fact }: { fact: Fact }) {
  if (!fact.due) return null;
  return fact.overdue_days
    ? <span className="pill bad">срок {dm(fact.due)}, на {fact.overdue_days} дн.</span>
    : <span className="pill">срок {dm(fact.due)}</span>;
}

export function AttentionCard({ attention, tab, onTab, onDone, onOpen }: {
  attention: Record<AttTab, AttentionRow[]>; tab: AttTab; onTab: (tab: AttTab) => void; onDone: (fact: Fact) => void; onOpen: (recordId: number) => void;
}) {
  const [extra, setExtra] = useState(0);
  useEffect(() => setExtra(0), [tab]);

  const list = attention[tab];
  const focused = tab === "open" ? list.filter((fact) => fact.focus).length : 0;
  const shown = list.slice(0, extra + Math.max(LIMIT, Math.min(focused, 8)));

  return (
    <div className="card glass" id="attention">
      <div className="card-head">
        <h3>Требует внимания</h3>
        <div className="chips" role="group" aria-label="Что показать">
          {TABS.map(([id, name]) => (
            <button type="button" key={id} aria-pressed={tab === id} onClick={() => onTab(id)}>
              {name} {attention[id].length}
            </button>
          ))}
        </div>
      </div>
      <div id="att-list">
        {shown.length === 0 && <p className="empty">{EMPTY[tab]}</p>}
        {shown.map((fact) => (
          <div className="item" key={`${fact.source ?? "fact"}:${fact.id}`}>
            <div>
              <p>{fact.source === "notion" ? <button className="link" type="button" onClick={() => onOpen(fact.id)}>{fact.text}</button> : fact.text}</p>
              <div className="meta">
                {fact.topic !== "Notion" && <span className="topic">{fact.topic}</span>}
                {fact.groupTag && <span className="pill">{fact.groupTag}</span>}
                <Due fact={fact} />
                {fact.source === "notion" ? <span>Notion{fact.focus ? " · фокус недели" : ""}</span>
                  : tab !== "priorities" && <span>висит {fact.age_days} дн.</span>}
              </div>
            </div>
            {tab !== "priorities" && fact.source !== "notion" && (
              <button className="check" type="button" data-done={fact.id} aria-label="Готово" title="Готово" onClick={() => onDone(fact)}>
                <Icon name="check" />
              </button>
            )}
          </div>
        ))}
        {list.length > shown.length && (
          <button className="more" type="button" onClick={() => setExtra(extra + 10)}>Показать еще {Math.min(10,list.length - shown.length)}</button>
        )}
      </div>
    </div>
  );
}
