// Type-to-search box for farmers and buyers. Works with the keyboard alone:
// type → ↑/↓ to move → Enter to pick → Esc to close. The last option adds a new person.
(() => {
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));

  document.querySelectorAll('.lookup').forEach(box => {
    const text = box.querySelector('input[type=text]'), hidden = box.querySelector('input[type=hidden]');
    const list = box.querySelector('.lookup-list'), info = box.querySelector('.lookup-info');
    const kind = box.dataset.kind, newLabel = box.dataset.new;
    let items = [], active = -1, timer = null, chosenLabel = hidden.value ? text.value : null, seq = 0;

    const open = on => { list.hidden = !on; text.setAttribute('aria-expanded', on ? 'true' : 'false'); };
    const fire = (name, detail) => box.dispatchEvent(new CustomEvent(name, {detail, bubbles: true}));

    function render() {
      const q = text.value.trim();
      let html = items.map((it, i) =>
        `<li role="option" id="${text.id}_o${i}" data-i="${i}" aria-selected="${i === active}">
           <span class="lookup-name">${esc(it.label)}</span><span class="lookup-sub">${esc(it.sub)}</span></li>`).join('');
      if (newLabel && q.length >= 2) {
        const i = items.length;
        html += `<li role="option" class="lookup-new" id="${text.id}_o${i}" data-i="${i}" aria-selected="${i === active}">
                   + ${esc(newLabel)} “${esc(q)}”</li>`;
      }
      if (!html && q.length >= 2) html = '<li class="lookup-empty">No match. Check the spelling or try the phone number.</li>';
      list.innerHTML = html;
      open(!!html);
      text.setAttribute('aria-activedescendant', active >= 0 ? `${text.id}_o${active}` : '');
      list.querySelector('[aria-selected=true]')?.scrollIntoView({block: 'nearest'});
    }

    function choose(i) {
      if (i === items.length && newLabel) {          // "Add new …"
        hidden.value = ''; chosenLabel = null; open(false);
        info.innerHTML = `<span class="lookup-new-note">New: fill in the details below.</span>`;
        fire('lookup:new', {name: text.value.trim()});
        return;
      }
      const it = items[i]; if (!it) return;
      hidden.value = it.id; text.value = it.label; chosenLabel = it.label; open(false);
      info.innerHTML = `<span class="lookup-sub">${esc(it.sub)}</span>` + (it.warn ? `<span class="lookup-warn">${esc(it.warn)}</span>` : '');
      fire('lookup:select', it);
    }

    async function search() {
      const q = text.value.trim(), my = ++seq;
      if (q.length < 1) { items = []; open(false); return; }
      try {
        const r = await fetch(`/lookup/${kind}/?q=${encodeURIComponent(q)}`, {headers: {'Accept': 'application/json'}});
        if (!r.ok || my !== seq) return;
        items = (await r.json()).results; active = items.length ? 0 : -1; render();
      } catch (e) { /* offline blip: the server still accepts an exact name or phone */ }
    }

    text.addEventListener('input', () => {
      if (text.value !== chosenLabel) {              // typing again un-picks the previous choice
        if (hidden.value) { hidden.value = ''; info.innerHTML = ''; fire('lookup:clear'); }
        chosenLabel = null;
      }
      clearTimeout(timer); timer = setTimeout(search, 120);
    });
    text.addEventListener('focus', () => { if (!hidden.value && text.value.trim()) search(); });
    text.addEventListener('keydown', e => {
      const n = items.length + (newLabel && text.value.trim().length >= 2 ? 1 : 0);
      if (e.key === 'ArrowDown') { e.preventDefault(); if (list.hidden) { search(); return; } active = (active + 1) % n; render(); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); active = (active - 1 + n) % n; render(); }
      else if (e.key === 'Enter' && !list.hidden && active >= 0) { e.preventDefault(); choose(active); }
      else if (e.key === 'Escape') { open(false); }
    });
    list.addEventListener('mousedown', e => {        // mousedown so it fires before the input loses focus
      const li = e.target.closest('li[data-i]'); if (!li) return;
      e.preventDefault(); choose(+li.dataset.i);
    });
    text.addEventListener('blur', () => setTimeout(() => open(false), 120));
  });
})();
