// Линейные значки 1,5px со скруглёнными концами (правило дизайн-системы до появления своего набора).
const PATHS = {
  sidebarClose: <><rect x="3" y="5" width="18" height="14" rx="2" /><path d="M9 5v14m7-10-3 3 3 3" /></>,
  sidebarOpen: <><rect x="3" y="5" width="18" height="14" rx="2" /><path d="M9 5v14m4-10 3 3-3 3" /></>,
  sun: <><circle cx="12" cy="12" r="4" /><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5" /></>,
  moon: <path d="M20.5 15.5A9 9 0 0 1 8.5 3.5a9 9 0 1 0 12 12Z" />,
  search: <><circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" /></>,
  check: <path d="m5 12.5 4.5 4.5L19 7.5" />,
  chev: <path d="m9 6 6 6-6 6" />,
  out: <><path d="M7 17 17 7" /><path d="M9 7h8v8" /></>,
  x: <path d="M6 6l12 12M18 6 6 18" />,
};

export function Icon({ name, className = "" }: { name: keyof typeof PATHS; className?: string }) {
  return <svg className={`icon ${className}`.trim()} viewBox="0 0 24 24" aria-hidden="true">{PATHS[name]}</svg>;
}
