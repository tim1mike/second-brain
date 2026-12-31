import { useEffect } from "react";

export type ToastState = { text: string; action?: { label: string; run: () => void } };

// Keep corrective actions available until explicitly resolved.
export function Toast({ text, action, onClose }: ToastState & { onClose: () => void }) {
  useEffect(() => {
    if (action) return;
    const id = setTimeout(onClose, 4000);
    return () => clearTimeout(id);
  }, [text, action, onClose]);

  return (
    <div className="toast" role="status">
      <span>{text}</span>
      {action && <button type="button" onClick={() => { onClose(); action.run(); }}>{action.label}</button>}
      {action && <button type="button" onClick={onClose}>Закрыть</button>}
    </div>
  );
}
