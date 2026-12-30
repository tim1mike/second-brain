// Keep keyboard interaction inside the topmost dialog, including during loading.
(() => {
  const modal = '[role="dialog"][aria-modal="true"]';
  const selector = 'button:not(:disabled),a[href],input:not(:disabled),select:not(:disabled),textarea:not(:disabled),summary,[tabindex]';
  let current, last, opener;
  const previous = new WeakMap();
  const hidden = new Set();
  function focusables() {
    return [...current.querySelectorAll(selector)].filter(el =>
      el.tabIndex >= 0 && el.getClientRects().length && !el.closest('[inert]') &&
      getComputedStyle(el).visibility !== 'hidden');
  }
  function enter() {
    if (!current.contains(document.activeElement)) (focusables()[0] || current).focus();
  }
  document.addEventListener('focusin', e => {
    if (current?.isConnected && !current.contains(e.target)) return enter();
    last = e.target;
  }, true);
  document.addEventListener('pointerdown', e => {
    opener = e.target.closest(selector);
  }, true);
  document.addEventListener('keydown', e => {
    opener = document.activeElement;
    if (!current || e.key !== 'Tab') return;
    e.preventDefault();
    const controls = focusables();
    const i = controls.indexOf(document.activeElement);
    const next = i < 0 ? (e.shiftKey ? controls.length - 1 : 0)
      : (i + (e.shiftKey ? -1 : 1) + controls.length) % controls.length;
    (controls[next] || current).focus();
  }, true);
  function update() {
    const top = [...document.querySelectorAll(modal)].pop();
    if (top === current) {
      if (top && !top.contains(document.activeElement)) enter();
      return;
    }
    const old = current;
    const back = previous.get(old);
    current = top;
    hidden.forEach(el => { el.inert = false; });
    hidden.clear();
    if (top) {
      if (!previous.has(top)) previous.set(top, opener || last);
      top.tabIndex = -1;
      for (let node = top; node.parentElement && node !== document.body; node = node.parentElement) {
        for (const sibling of node.parentElement.children) {
          if (sibling !== node && !sibling.inert && !sibling.matches('.scrim,.toast,script')) {
            sibling.inert = true;
            hidden.add(sibling);
          }
        }
      }
      if (back?.isConnected && top.contains(back)) back.focus();
      enter();
    } else if (old) {
      const target = back?.isConnected ? back : document.querySelector('#q,main input,main button,button');
      target?.focus({preventScroll:true});
    }
  }
  new MutationObserver(update).observe(document.body, {childList:true, subtree:true});
  update();
})();
