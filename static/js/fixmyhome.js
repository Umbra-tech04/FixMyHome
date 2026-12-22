/* FixMyHome – a Django-oldalak kliensoldali része (kamu adatok nélkül).
   defer-rel töltődik.
   Hookok a markupban:
     .sb-toggle                         mobilon nyitja/zárja az oldalsáv menüjét (Esc is bezárja)
     [data-geolocate]                   gomb egy formban, benne [name=latitude] / [name=longitude] rejtett mezőkkel;
                                        alapból beküldi a formot, data-geolocate="fill" esetén csak kitölti
     #map[data-lat][data-lng][data-radius]  Leaflet-térkép a középponttal és a körzettel
     [data-map-item][data-lat][data-lng][data-title][data-pin]  a lista eleme jelölőként; kattintásra a másolata a felcsúszó lapon
     .view-switch button[value=list|map]  mobilon a .split[data-view] lista vagy térkép nézete
     select, input[list]                saját V2 lenyíló (combobox + listbox); a natív mező marad, az küldi az értéket
     input[type=file][data-preview]     nagy, lapozható képelőnézet (a .preview a mező után jön létre); a label.dropzone-ra húzható
     [data-gallery] a[data-gallery-item]  képnézegető: nagyítás, lapozás nyilakkal, billentyűvel és húzással
     form[data-confirm="Kérdés?"]       megerősítő modal; opcionális: data-confirm-body, data-confirm-ok
     .messages li                       Django messages → toast (li class = message.tags)
     .card-list > *                     lépcsőzetes megjelenés */

(() => {
  window.FMH_CONFIRM = true; // a base.html natív confirm() fallbackja így nem kérdez másodszor

  // A szövegeket a Django JavaScriptCatalog (/jsi18n/) fordítja; nélküle a magyar marad.
  const gettext = window.gettext || (s => s);
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const initials = n => String(n).split(/\s+/).map(w => w[0] || '').join('').slice(0, 2);

  function toast(msg, level = 'success') {
    let root = $('#toasts');
    if (!root) { root = document.createElement('div'); root.id = 'toasts'; root.setAttribute('aria-live', 'polite'); document.body.append(root); }
    const t = document.createElement('div');
    t.className = `toast toast-${level}`;
    t.innerHTML = `<span>${esc(msg)}</span>`;
    root.append(t);
    setTimeout(() => { t.classList.add('out'); setTimeout(() => t.remove(), 300); }, level === 'error' ? 6000 : 3600);
  }

  function modal({ title, body = '', ok = gettext('Rendben'), okClass = 'btn-primary', cancel = gettext('Mégse') }) {
    return new Promise(resolve => {
      const d = document.createElement('dialog');
      d.className = 'modal';
      d.innerHTML = `<form method="dialog"><div class="modal-body"><h2>${esc(title)}</h2>${body ? `<p>${esc(body)}</p>` : ''}</div>
        <div class="modal-actions"><button class="btn btn-secondary" value="cancel" formnovalidate>${esc(cancel)}</button><button class="btn ${okClass}" value="ok">${esc(ok)}</button></div></form>`;
      document.body.append(d);
      d.addEventListener('close', () => { resolve(d.returnValue === 'ok'); setTimeout(() => d.remove(), 0); });
      d.showModal();
    });
  }

  const stagger = () => $$('.card-list').forEach(l => $$(':scope > *', l).forEach((c, i) => c.style.setProperty('--i', i)));

  function initMessages() {
    $$('.messages').forEach(ul => {
      $$('li', ul).forEach((li, i) => setTimeout(() => toast(li.textContent.trim(), /error|warning/.test(li.className) ? 'error' : 'success'), 250 + i * 150));
      ul.remove();
    });
  }

  function initGeolocate() {
    $$('[data-geolocate]').forEach(btn => {
      const form = btn.closest('form');
      if (!form) return;
      const lat = form.elements.latitude, lng = form.elements.longitude;
      const text = $('input[list=cities]', form) || $('input:not([type=hidden]):not([type=submit])', form);
      // Kézzel beírt településnél a korábbi GPS-koordináta ne nyerjen.
      text?.addEventListener('input', () => { if (lat) lat.value = ''; if (lng) lng.value = ''; });
      btn.addEventListener('click', e => {
        e.preventDefault();
        const fail = msg => { toast(msg, 'error'); text?.focus(); };
        if (!navigator.geolocation || !lat || !lng) return fail(gettext('A helymeghatározás nem elérhető – írd be a települést.'));
        btn.disabled = true;
        navigator.geolocation.getCurrentPosition(
          p => {
            lat.value = p.coords.latitude.toFixed(6); lng.value = p.coords.longitude.toFixed(6);
            if (btn.dataset.geolocate === 'fill') { btn.disabled = false; toast(gettext('Megvan a helyed – ne felejtsd el menteni.')); }
            else form.submit();
          },
          () => { btn.disabled = false; fail(gettext('Nem kaptunk helyengedélyt – írd be a települést vagy irányítószámot.')); },
          { timeout: 10000, maximumAge: 300000 });
      });
    });
  }

  // Térkép a lista mellett. A középpont és a körzet a #map data-lat/-lng/-radius attribútumaiból jön, a jelölők a lista
  // [data-map-item] elemeiből (data-lat, data-lng, data-title, data-pin). Jelölőre kattintva a felcsúszó lapon a lista
  // elemének másolata látszik: ugyanaz a kártya, ugyanazok a linkek és gombok.
  let leafletMap; // az initMap tölti ki; a nézetváltó ezzel számoltatja újra a térkép méretét
  function initMap() {
    const el = $('#map');
    const wrap = el?.closest('.map-wrap');
    if (!wrap || !window.L || !wrap.offsetParent) return; // rejtett panelben a Leaflet nem tud méretet számolni
    wrap.insertAdjacentHTML('beforeend', `<div class="sheet"><button type="button" class="sheet-close" aria-label="${esc(gettext('Bezárás'))}">✕</button><div class="sheet-body"></div></div>`);
    const sheet = $('.sheet', wrap), body = $('.sheet-body', sheet);
    $('.sheet-close', sheet).onclick = () => sheet.classList.remove('open');
    const show = item => {
      const copy = item.cloneNode(true);
      copy.removeAttribute('data-map-item');
      [copy, ...$$('[id]', copy)].forEach(e => e.removeAttribute('id')); // ne legyen kétszer ugyanaz az id az oldalon
      const list = document.createElement('ul');
      list.append(copy);
      body.replaceChildren(list);
      sheet.classList.add('open');
    };

    const center = [parseFloat(el.dataset.lat), parseFloat(el.dataset.lng)];
    const hasCenter = center.every(Number.isFinite);
    const map = leafletMap = L.map(el).setView(hasCenter ? center : [46.1003, 19.6656], 12);
    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 18, attribution: '&copy; OpenStreetMap' }).addTo(map);
    map.on('click', () => sheet.classList.remove('open'));
    if (hasCenter) {
      const color = getComputedStyle(document.body).getPropertyValue('--ink').trim();
      L.marker(center, { title: gettext('Itt vagy'), icon: L.divIcon({ className: '', html: '<div class="map-me"></div>', iconSize: [18, 18] }) }).addTo(map);
      const circle = L.circle(center, { radius: parseFloat(el.dataset.radius) * 1000, color, weight: 2, fillOpacity: .06 }).addTo(map);
      map.fitBounds(circle.getBounds());
    }
    $$('[data-map-item]').forEach(item => {
      const pos = [parseFloat(item.dataset.lat), parseFloat(item.dataset.lng)];
      if (!pos.every(Number.isFinite)) return;
      const pin = document.createElement('div'), text = document.createElement('span');
      pin.className = 'map-pin';
      text.textContent = initials(item.dataset.pin || '');
      pin.append(text);
      const mk = L.marker(pos, { title: item.dataset.title, icon: L.divIcon({ className: '', html: pin, iconSize: [38, 38], iconAnchor: [19, 38] }) }).addTo(map);
      mk.on('click', ev => {
        L.DomEvent.stopPropagation(ev);
        $$('.map-pin.active', el).forEach(p => p.classList.remove('active'));
        pin.classList.add('active');
        show(item);
      });
    });
  }

  // Saját lenyíló minden select-re és input[list]-re (APG combobox minta). A natív mező a formban marad és az
  // küldi az értéket. Felépítés: egy közös listbox-mag (listbox) és két vékony adapter (selectCombo, inputCombo).
  const openCombos = new Set(); // a nyitott lenyílók: egyetlen közös pointerdown zárja be őket, ha mellé kattintanak

  // A mag: lista, aktív sor, nyitás/zárás, nyilak/Enter/Esc/Tab, választás egérrel. Az adapter adja a vezérlőt (ctrl),
  // a csomagolót (wrap) és a függvényeket: options() → [{ label, disabled }], selected(o) → aria-selected,
  // start(items) → nyitáskor az aktív sor indexe, choose(o) → a választás beírása a natív mezőbe.
  function listbox({ ctrl, wrap, id, label, options, selected, start, choose }) {
    const pop = document.createElement('ul');
    Object.assign(pop, { className: 'cb-pop', id: `${id}-list`, hidden: true });
    pop.setAttribute('role', 'listbox');
    if (label) pop.setAttribute('aria-labelledby', label.id);
    wrap.append(pop);
    ctrl.setAttribute('role', 'combobox');
    ctrl.setAttribute('aria-controls', pop.id);
    ctrl.setAttribute('aria-expanded', 'false');

    let items = [], active = -1;
    const cb = {
      wrap,
      get active() { return active; },
      get last() { return items.length - 1; },
      isOpen: () => !pop.hidden,
      setActive(i) {
        active = i;
        $$('li', pop).forEach((li, j) => li.classList.toggle('active', j === i));
        const li = pop.children[i];
        if (li) { ctrl.setAttribute('aria-activedescendant', li.id); li.scrollIntoView({ block: 'nearest' }); }
        else ctrl.removeAttribute('aria-activedescendant');
      },
      close() { pop.hidden = true; ctrl.setAttribute('aria-expanded', 'false'); cb.setActive(-1); openCombos.delete(cb); },
      open() {
        items = options();
        if (!items.length) return cb.close();
        pop.innerHTML = items.map((o, i) => `<li role="option" id="${id}-o${i}" aria-selected="${selected(o)}"${o.disabled ? ' aria-disabled="true"' : ''}>${esc(o.label)}</li>`).join('');
        pop.hidden = false;
        ctrl.setAttribute('aria-expanded', 'true');
        openCombos.add(cb);
        cb.setActive(start(items));
      },
      pick(i) {
        const o = items[i];
        if (!o || o.disabled) return;
        cb.close();
        choose(o);
        cb.close(); // a választás input eseménye újranyitná a szűrt listát
        ctrl.focus();
      },
    };
    ctrl.addEventListener('keydown', e => {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        if (e.altKey && e.key === 'ArrowUp') return cb.close();
        if (!cb.isOpen()) return cb.open();
        const d = e.key === 'ArrowDown' ? 1 : -1, last = cb.last;
        cb.setActive(active < 0 ? (d > 0 ? 0 : last) : Math.min(last, Math.max(0, active + d)));
      } else if (e.key === 'Enter' && cb.isOpen() && active >= 0) {
        e.preventDefault(); cb.pick(active);
      } else if (e.key === 'Escape' && cb.isOpen()) {
        e.preventDefault(); e.stopPropagation(); cb.close();
      } else if (e.key === 'Tab') cb.close();
    });
    pop.addEventListener('mousedown', e => e.preventDefault()); // a fókusz a mezőn marad
    pop.addEventListener('click', e => { const li = e.target.closest('li'); if (li) cb.pick([...pop.children].indexOf(li)); });
    return cb;
  }

  const comboLabel = (el, id) => { const label = el.labels?.[0]; if (label) label.id ||= `${id}-label`; return label; };

  // select → gomb + lista. A select rejtve marad a formban; a gomb felirata a kiválasztott opció.
  function selectCombo(el, id) {
    const label = comboLabel(el, id), wrap = document.createElement('span'), ctrl = document.createElement('button');
    const all = [...el.options].map((o, i) => ({ label: o.text, index: i, disabled: o.disabled }));
    wrap.className = 'cb';
    Object.assign(ctrl, { type: 'button', className: 'cb-btn', disabled: el.disabled });
    if (label) { ctrl.setAttribute('aria-labelledby', label.id); label.addEventListener('click', e => { e.preventDefault(); ctrl.focus(); }); }
    ['aria-invalid', 'aria-describedby'].forEach(a => el.hasAttribute(a) && ctrl.setAttribute(a, el.getAttribute(a)));
    el.after(wrap); wrap.append(ctrl);
    el.hidden = true; el.tabIndex = -1;
    const sync = () => { ctrl.textContent = el.selectedOptions[0]?.text || ''; ctrl.disabled = el.disabled; };
    sync();
    el.addEventListener('change', sync);
    new MutationObserver(sync).observe(el, { attributes: true, attributeFilter: ['disabled'] }); // register.html tiltja/engedi
    const isChosen = o => o.index === el.selectedIndex;
    const cb = listbox({
      ctrl, wrap, id, label, options: () => all, selected: isChosen, start: items => items.findIndex(isChosen),
      choose: o => { el.selectedIndex = o.index; el.dispatchEvent(new Event('change', { bubbles: true })); },
    });
    ctrl.addEventListener('click', () => (cb.isOpen() ? cb.close() : cb.open()));
    ctrl.addEventListener('keydown', e => { // a gombon a Home/End és a szóköz is működik
      if (!cb.isOpen()) return;
      if (e.key === 'Home' || e.key === 'End') { e.preventDefault(); cb.setActive(e.key === 'Home' ? 0 : cb.last); }
      else if (e.key === ' ' && cb.active >= 0) { e.preventDefault(); cb.pick(cb.active); }
    });
  }

  // input[list] → szövegmező automatikus kiegészítéssel: a beírt szöveggel kezdődők elöl, a tartalmazók utánuk.
  // A list attribútum lekerül, így nincs natív lista; a mező maga a combobox.
  function inputCombo(el, id) {
    const label = comboLabel(el, id), wrap = document.createElement('span');
    const all = [...(el.list?.options || [])].map(o => ({ label: o.value }));
    const norm = s => s.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();
    wrap.className = 'cb';
    el.removeAttribute('list');
    el.setAttribute('aria-autocomplete', 'list');
    el.before(wrap); wrap.append(el);
    const cb = listbox({
      ctrl: el, wrap, id, label,
      options: () => {
        const q = norm(el.value.trim());
        return q ? [...all.filter(o => norm(o.label).startsWith(q)), ...all.filter(o => !norm(o.label).startsWith(q) && norm(o.label).includes(q))] : all;
      },
      selected: o => o.label === el.value,
      start: () => -1, // nincs előre kijelölt sor: az Enter a formot küldi, amíg nyíllal nem választ
      choose: o => { el.value = o.label; el.dispatchEvent(new Event('input', { bubbles: true })); },
    });
    el.addEventListener('click', () => cb.open());
    el.addEventListener('input', () => { if (document.activeElement === el) cb.open(); });
  }

  function initCombos() {
    const els = $$('select:not([multiple]), input[list]');
    els.forEach((el, n) => (el.tagName === 'SELECT' ? selectCombo : inputCombo)(el, `cb${n}`));
    if (els.length) document.addEventListener('pointerdown', e => openCombos.forEach(cb => { if (!cb.wrap.contains(e.target)) cb.close(); }));
  }

  // Nagy, lapozható előnézet a kiválasztott képekről; × eltávolítja a képet a mezőből. A dropzone-ra húzott képek is ide kerülnek.
  function initPreview() {
    $$('input[type=file][data-preview]').forEach(input => {
      const box = document.createElement('div');
      box.className = 'preview';
      input.after(box);
      let urls = [], cur = 0;
      const render = () => {
        const files = [...input.files], n = files.length;
        if (!n) { box.innerHTML = ''; return; }
        cur = Math.min(cur, n - 1);
        const nav = n > 1 ? `<button type="button" class="preview-nav" data-step="-1" aria-label="${esc(gettext('Előző kép'))}">←</button><button type="button" class="preview-nav" data-step="1" aria-label="${esc(gettext('Következő kép'))}">→</button>` : '';
        box.innerHTML = `<figure class="preview-stage"><img src="${urls[cur]}" alt="${esc(files[cur].name)}">${nav}
          <button type="button" class="preview-del" data-del aria-label="${esc(gettext('Kép eltávolítása'))}: ${esc(files[cur].name)}">×</button>
          <figcaption><span>${cur + 1} / ${n}</span>${esc(files[cur].name)}</figcaption></figure>
          ${n > 1 ? `<div class="thumbs">${urls.map((u, i) => `<button type="button" data-go="${i}"${i === cur ? ' aria-current="true"' : ''} aria-label="${esc(gettext('%s. kép').replace('%s', i + 1))}"><img src="${u}" alt=""></button>`).join('')}</div>` : ''}`;
      };
      const load = () => { urls.forEach(URL.revokeObjectURL); urls = [...input.files].map(f => URL.createObjectURL(f)); render(); };
      const step = d => { const n = input.files.length; if (n > 1) { cur = (cur + d + n) % n; render(); } };
      input.addEventListener('change', () => { cur = 0; load(); });
      box.addEventListener('click', e => {
        const b = e.target.closest('button');
        if (!b) return;
        if (b.dataset.step) { step(+b.dataset.step); $(`[data-step="${b.dataset.step}"]`, box)?.focus(); }
        else if (b.dataset.go) { cur = +b.dataset.go; render(); $(`[data-go="${cur}"]`, box)?.focus(); }
        else if ('del' in b.dataset) {
          const dt = new DataTransfer();
          [...input.files].forEach((f, i) => { if (i !== cur) dt.items.add(f); });
          input.files = dt.files;
          load();
          $('.preview-del', box)?.focus();
        }
      });
      box.addEventListener('keydown', e => { if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') step(e.key === 'ArrowLeft' ? -1 : 1); });
      const zone = input.labels?.[0]?.classList.contains('dropzone') && input.labels[0];
      if (!zone) return;
      zone.addEventListener('dragover', e => { e.preventDefault(); zone.classList.add('drag'); });
      zone.addEventListener('dragleave', () => zone.classList.remove('drag'));
      zone.addEventListener('drop', e => {
        e.preventDefault(); zone.classList.remove('drag');
        const dt = new DataTransfer();
        [...input.files, ...e.dataTransfer.files].filter(f => f.type.startsWith('image/')).forEach(f => dt.items.add(f));
        input.files = dt.files;
        input.dispatchEvent(new Event('change'));
      });
    });
  }

  // A hirdetés galériája (_gallery.html): <dialog>-ban nagyít; Esc zár, ←/→ és húzás lapoz.
  function initGallery() {
    $$('[data-gallery]').forEach(gallery => {
      const links = $$('a[data-gallery-item]', gallery);
      if (!links.length || !window.HTMLDialogElement) return; // JS/dialog nélkül a link a teljes képet nyitja meg
      const many = links.length > 1;
      const d = document.createElement('dialog');
      d.className = 'lightbox';
      d.setAttribute('aria-label', gettext('Képnézegető'));
      d.innerHTML = `<figure class="lightbox-figure"><img alt=""><figcaption class="lightbox-count" aria-live="polite"></figcaption></figure>
        <button type="button" class="lightbox-btn lightbox-close" aria-label="${esc(gettext('Bezárás'))}">✕</button>
        ${many ? `<button type="button" class="lightbox-btn lightbox-prev" aria-label="${esc(gettext('Előző kép'))}">‹</button>
        <button type="button" class="lightbox-btn lightbox-next" aria-label="${esc(gettext('Következő kép'))}">›</button>` : ''}`;
      document.body.append(d);
      const img = $('img', d), count = $('.lightbox-count', d);
      let current = 0;
      const show = n => {
        current = (n + links.length) % links.length; // körbe lapoz: az utolsó után az első jön
        img.src = links[current].href;
        img.alt = $('img', links[current])?.alt || '';
        count.textContent = `${current + 1} / ${links.length}`;
        // a szomszédos képek előre betöltődnek, így lapozáskor nem kell várni
        [current - 1, current + 1].forEach(i => { new Image().src = links[(i + links.length) % links.length].href; });
      };
      const step = delta => { if (many) show(current + delta); };

      links.forEach((a, i) => a.addEventListener('click', e => {
        if (e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return; // új lapon megnyitás maradjon
        e.preventDefault();
        show(i);
        d.showModal();
      }));
      $('.lightbox-close', d).addEventListener('click', () => d.close());
      $('.lightbox-prev', d)?.addEventListener('click', () => step(-1));
      $('.lightbox-next', d)?.addEventListener('click', () => step(1));
      d.addEventListener('click', e => { if (e.target === d || e.target.classList.contains('lightbox-figure')) d.close(); });
      d.addEventListener('keydown', e => { // az Escape-et a <dialog> magától kezeli
        if (e.key === 'ArrowLeft') { e.preventDefault(); step(-1); }
        else if (e.key === 'ArrowRight') { e.preventDefault(); step(1); }
      });

      // Húzás (telefonon ujjal, gépen egérrel): balra a következő, jobbra az előző kép.
      let startX = null, startY = null;
      img.addEventListener('pointerdown', e => { if (e.isPrimary) { startX = e.clientX; startY = e.clientY; } });
      img.addEventListener('pointerup', e => {
        if (startX === null) return;
        const dx = e.clientX - startX, dy = e.clientY - startY;
        startX = null;
        if (Math.abs(dx) > 40 && Math.abs(dx) > Math.abs(dy)) step(dx < 0 ? 1 : -1);
      });
      img.addEventListener('pointercancel', () => { startX = null; });
      img.addEventListener('dragstart', e => e.preventDefault()); // egérrel húzva ne a képet fogja meg a böngésző
    });
  }

  function initConfirm() {
    $$('form[data-confirm]').forEach(form => form.addEventListener('submit', async e => {
      if (form.dataset.confirmed) { delete form.dataset.confirmed; return; }
      e.preventDefault();
      const sub = e.submitter;
      const ok = await modal({
        title: form.dataset.confirm,
        body: form.dataset.confirmBody,
        ok: form.dataset.confirmOk || sub?.textContent.trim() || gettext('Rendben'),
        okClass: sub?.classList.contains('btn-danger') || form.querySelector('.btn-danger') ? 'btn-danger' : 'btn-primary',
      });
      if (!ok) return;
      form.dataset.confirmed = '1';
      form.requestSubmit(sub && sub.form === form ? sub : undefined); // a submitter name/value-ja is megy
    }));
  }

  // Egy cím egyetlen hosszú szó is lehet (pl. MESTERREGISZTRÁCIÓ, JELENTKEZÉSEKRŐL), ami telefonon nem fér ki;
  // ilyenkor csak annak a címnek a betűmérete csökken, amíg elfér. A többi cím mérete nem változik.
  function fitTitles() {
    $$('.page-title').forEach(h => {
      // a cím szülője flex-elem, ami a hosszú szóval együtt nő, ezért a kártya belső szélességéhez (.page-head) mérünk
      const room = h.closest('.page-head')?.clientWidth || h.clientWidth;
      h.style.fontSize = '';
      if (h.scrollWidth <= room) return;
      let size = Math.floor(parseFloat(getComputedStyle(h).fontSize) * room / h.scrollWidth);
      h.style.fontSize = `${size}px`;
      while (h.scrollWidth > room && size > 12) h.style.fontSize = `${--size}px`;
    });
  }

  // Karakterszámláló: a szerver írja ki a kezdőértéket, ez csak a számot frissíti gépelés közben.
  function initCounters() {
    $$('output[data-counter-for]').forEach(out => {
      const field = document.getElementById(out.dataset.counterFor);
      field?.addEventListener('input', () => { out.textContent = field.value.length; });
    });
  }

  function initViewSwitch() { // 900px alatt a lista és a térkép között vált; a rejtett térkép csak megjelenéskor jön létre
    const split = $('.split'), buttons = $$('.view-switch button');
    if (!split || !buttons.length) return;
    const ensureMap = () => leafletMap ? leafletMap.invalidateSize() : initMap(); // rejtett térképnél az initMap nem csinál semmit
    buttons.forEach(b => b.addEventListener('click', () => {
      split.dataset.view = b.value;
      buttons.forEach(x => x.setAttribute('aria-pressed', x === b));
      ensureMap();
    }));
    matchMedia('(max-width: 900px)').addEventListener('change', ensureMap); // forgatáskor a gépi nézetben is meg kell jelennie
  }

  function initMenu() { // 900px alatt a „Menü” gomb nyitja az oldalsáv menüjét
    const btn = $('.sb-toggle');
    if (!btn) return;
    const sb = btn.closest('.sb'), open = on => btn.setAttribute('aria-expanded', sb.classList.toggle('open', on));
    btn.addEventListener('click', () => open(!sb.classList.contains('open')));
    document.addEventListener('keydown', e => { if (e.key === 'Escape' && sb.classList.contains('open')) { open(false); btn.focus(); } });
  }

  document.addEventListener('DOMContentLoaded', () => {
    // initCombos az initGeolocate után: az még az input[list=cities]-t keresi, amit a combobox átalakít.
    initMenu(); initMessages(); initGeolocate(); initCombos(); initMap(); initViewSwitch(); initPreview(); initGallery(); initConfirm(); initCounters(); stagger();
    navigator.serviceWorker?.register('/sw.js'); // PWA: csak a „Nincs internet” oldalt tárolja (templates/pwa/sw.js)
    if ($('.page-title')) { fitTitles(); document.fonts?.ready.then(fitTitles); addEventListener('resize', fitTitles); }
  });
  window.FixMyHome = { toast, modal };
})();