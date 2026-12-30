import { useState } from "react";
import type { Change, Home } from "../api";
import { words } from "../format";

const KIND: Record<Change["kind"], [string, string]> = {
  decision: ["решение", "soft"], done: ["выполнено", "ok"], cancelled: ["отменено", ""], replaced: ["уточнение", ""],
};
const LIMIT = 4;

export function ChangesCard({ changes }: { changes: Home["changes"] }) {
  const [limit, setLimit] = useState(LIMIT);
  const shown = changes.items.slice(0, limit);
  const hidden = changes.total - changes.items.length;

  return (
    <div className="card glass" id="changes">
      <div className="card-head">
        <h3>Что изменилось за неделю</h3>
        <span className="hint">{words(changes.total, ["изменение", "изменения", "изменений"])} в фактах</span>
      </div>
      <div id="ch-list">
        {shown.length === 0 && <p className="empty">За неделю факты не менялись.</p>}
        {shown.map((c) => (
          <div className="item" key={`${c.kind}-${c.id}`}>
            <div>
              <p>{c.text}</p>
              <div className="meta">
                <span className={`pill ${KIND[c.kind][1]}`.trim()}>{KIND[c.kind][0]}</span>
                <a className="topic" href={"#topic/"+encodeURIComponent(c.topic)}>{c.topic}</a>
                {c.old_text && <span>было: {c.old_text}</span>}
              </div>
            </div>
          </div>
        ))}
        {changes.items.length > limit && (
          <button className="more" type="button" onClick={() => setLimit(limit + 10)}>Показать еще {Math.min(10,changes.items.length - limit)}</button>
        )}
        {limit >= changes.items.length && hidden > 0 && <p className="empty">И ещё {hidden} — на страницах тем.</p>}
      </div>
    </div>
  );
}
