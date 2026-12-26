// Text boxes that remember: a list of what was typed before opens under the box, and anything new can still be typed.
// ↑/↓ to move → Enter to pick → Esc to close. Nothing is picked unless the person chooses it.
(() => {
  document.querySelectorAll('input[data-suggest]').forEach((text, n) => {
    const box = document.createElement('div'), list = document.createElement('ul');
    box.className = 'suggest'; text.replaceWith(box); box.append(text, list);
    list.className = 'lookup-list'; list.id = (text.id || 'suggest' + n) + '_list'; list.hidden = true; list.setAttribute('role', 'listbox');
    for (const [k, v] of Object.entries({role: 'combobox', 'aria-autocomplete': 'list', 'aria-expanded': 'false', 'aria-controls': list.id})) text.setAttribute(k, v);
    let items = [], active = -1, timer = null, seq = 0;

    const close = () => { seq++; clearTimeout(timer); list.hidden = true; active = -1; text.setAttribute('aria-expanded', 'false'); text.removeAttribute('aria-activedescendant'); };
    function mark() {
      [...list.children].forEach((li, i) => li.setAttribute('aria-selected', i === active));
      if (active >= 0) { text.setAttribute('aria-activedescendant', list.children[active].id); list.children[active].scrollIntoView({block: 'nearest'}); }
      else text.removeAttribute('aria-activedescendant');
    }
    async function load(all) {
      const my = ++seq, farmer = text.form?.querySelector('input[type=hidden][name=farmer]')?.value || '';
      try {
        const r = await fetch(`/suggest/${text.dataset.suggest}/?` + new URLSearchParams({q: all ? '' : text.value.trim(), farmer}), {headers: {'Accept': 'application/json'}});
        if (my !== seq || !r.ok) return;
        const got = (await r.json()).results;
        if (my !== seq || document.activeElement !== text) return;
        items = got.filter(it => it.label !== text.value.trim()); active = -1;
        list.replaceChildren(...items.map((it, i) => {
          const li = document.createElement('li'); li.id = `${list.id}_${i}`; li.setAttribute('role', 'option');
          for (const [cls, s] of [['lookup-name', it.label], ['lookup-sub', it.sub]]) if (s) {
            const el = document.createElement('span'); el.className = cls; el.textContent = s; li.append(el); }
          return li;
        }));
        list.hidden = !items.length; text.setAttribute('aria-expanded', String(!!items.length)); mark();
      } catch (e) { /* offline blip: typing still works */ }
    }
    function choose(i) {
      text.value = items[i].label; close();
      for (const e of ['input', 'change']) { const ev = new Event(e, {bubbles: true}); ev.picked = true; text.dispatchEvent(ev); }
    }
    text.addEventListener('input', e => { if (e.picked) return; close(); timer = setTimeout(load, 120); });
    text.addEventListener('focus', () => { if (!text.value.trim()) load(true); });
    text.addEventListener('click', () => { if (list.hidden) load(true); });   // a click shows the whole list, even when filled in
    text.addEventListener('keydown', e => {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault(); if (list.hidden) { load(true); return; }
        const d = e.key === 'ArrowDown' ? 1 : -1; active = active < 0 ? (d > 0 ? 0 : items.length - 1) : (active + d + items.length) % items.length; mark();
      } else if (e.key === 'Enter' && !list.hidden && active >= 0) { e.preventDefault(); choose(active); }
      else if (e.key === 'Escape') close();
    });
    list.addEventListener('mousedown', e => {   // before the box loses focus
      e.preventDefault(); const li = e.target.closest('li'); if (li) choose([...list.children].indexOf(li)); });
    text.addEventListener('blur', close);
  });
})();
