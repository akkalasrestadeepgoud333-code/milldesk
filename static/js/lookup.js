// Type-to-search box for farmers and buyers. Works with the keyboard alone:
// type → ↑/↓ to move → Enter to pick → Esc to close. The last option adds a new person.
(() => {
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));

  document.querySelectorAll('.lookup').forEach(box => {
    const text = box.querySelector('input[type=text]'), hidden = box.querySelector('[data-id]');
    const flag = box.querySelector('[data-flag]'), addBtn = box.querySelector('.lookup-add');
    const list = box.querySelector('.lookup-list'), info = box.querySelector('.lookup-info');
    const kind = box.dataset.kind; let newLabel = box.dataset.new;
    let items = [], active = -1, timer = null, stale = false, enter = false, chosenLabel = hidden.value ? text.value : null, seq = 0;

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

    function mode() { if (newLabel) addBtn.textContent = flag.value ? 'Pick from the list instead' : '+ ' + newLabel; }
    function startNew(named) {
      hidden.value = ''; flag.value = '1'; chosenLabel = null; items = []; open(false); seq++; clearTimeout(timer); stale = enter = false; mode();
      info.innerHTML = `<span class="lookup-new-note">${named ? 'New: fill in the details below.' : 'Type the new name here, then the details below.'}</span>`;
      fire('lookup:new', {name: text.value.trim(), named});
    }

    function choose(i) {
      if (i === items.length && newLabel) {          // "Add new …"
        startNew(true);
        return;
      }
      const it = items[i]; if (!it) return;
      hidden.value = it.id; flag.value = ''; mode(); text.value = it.label; chosenLabel = it.label; open(false);
      info.innerHTML = `<span class="lookup-sub">${esc(it.sub)}</span>` + (it.warn ? `<span class="lookup-warn">${esc(it.warn)}</span>` : '');
      fire('lookup:select', it);
    }

    async function search() {
      const q = text.value.trim(), my = ++seq;
      if (q.length < 1) { items = []; stale = enter = false; open(false); return; }
      try {
        const r = await fetch(`/lookup/${kind}/?q=${encodeURIComponent(q)}`, {headers: {'Accept': 'application/json'}});
        if (my !== seq) return;
        if (!r.ok) { stale = enter = false; return; }
        items = (await r.json()).results; 
        // Highlight a known person only if their name, code or phone starts with what was typed. Otherwise Enter must
        // not pick a stranger: with no match at all it adds the new person.
        const low = q.toLowerCase(), near = it => (it.label + '|' + it.sub.split(' · ').join('|')).toLowerCase().split('|').some(x => x.startsWith(low));
        active = items.findIndex(near); if (active < 0 && !items.length && newLabel && q.length >= 2) active = 0;
        stale = false; render();
        if (enter) { enter = false; if (active >= 0) choose(active); }
      } catch (e) { stale = enter = false; /* offline blip: the server still accepts an exact name or phone */ }
    }

    text.addEventListener('input', () => {
      if (flag.value) return;                        // naming a new person: no suggestions in the way
      if (text.value !== chosenLabel) {              // typing again un-picks the previous choice
        if (hidden.value) { hidden.value = ''; info.innerHTML = ''; fire('lookup:clear'); }
        chosenLabel = null;
      }
      stale = true; enter = false;                   // the list on screen belongs to the previous text
      clearTimeout(timer); timer = setTimeout(search, 120);
    });
    text.addEventListener('focus', () => { if (!hidden.value && !flag.value && text.value.trim()) search(); });
    text.addEventListener('keydown', e => {
      if (stale && ['Enter', 'ArrowDown', 'ArrowUp'].includes(e.key)) {   // wait for the right names first
        if (text.value.trim()) { e.preventDefault(); enter = e.key === 'Enter'; } return; }
      const n = items.length + (newLabel && text.value.trim().length >= 2 ? 1 : 0);
      if (e.key === 'ArrowDown') { e.preventDefault(); if (list.hidden) { search(); return; } if (n) { active = (active + 1) % n; render(); } }
      else if (e.key === 'ArrowUp') { e.preventDefault(); if (n) { active = (active <= 0 ? n : active) - 1; render(); } }
      else if (e.key === 'Enter' && !list.hidden) { e.preventDefault(); if (active >= 0) choose(active); }
      else if (e.key === 'Escape') { open(false); }
    });
    // Always-visible switch between picking someone known and adding someone new.
    if (!newLabel) addBtn.hidden = true;
    addBtn.addEventListener('click', () => {
      if (flag.value) { flag.value = ''; info.innerHTML = ''; mode(); fire('lookup:clear'); text.focus(); search(); return; }
      if (hidden.value) text.value = '';
      startNew(!!text.value.trim());
      if (!text.value.trim()) text.focus();
    });
    mode();
    box.addEventListener('lookup:label', e => { newLabel = e.detail; mode(); });  // the page can rename "Add as new …"
    list.addEventListener('mousedown', e => {        // mousedown so it fires before the input loses focus
      const li = e.target.closest('li[data-i]'); if (!li) return;
      e.preventDefault(); choose(+li.dataset.i);
    });
    text.addEventListener('blur', () => setTimeout(() => open(false), 120));
  });
})();
