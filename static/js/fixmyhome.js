/* FixMyHome – a Django-oldalak kliensoldali része (a design/app.js-ből átemelve, kamu adatok nélkül).
   defer-rel töltődik.
   Hookok a markupban:
     .sb-toggle                         mobilon nyitja/zárja az oldalsáv menüjét (Esc is bezárja)
     [data-geolocate]                   gomb egy formban, benne [name=latitude] / [name=longitude] rejtett mezőkkel;
                                        alapból beküldi a formot, data-geolocate="fill" esetén csak kitölti
     #map[data-api][data-lat][data-lng][data-radius]  Leaflet-térkép a /api/ JSON-ból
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
  const PIN = '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 21s-7-6.2-7-11.5a7 7 0 0 1 14 0C19 14.8 12 21 12 21z"/><circle cx="12" cy="9.5" r="2.5"/></svg>';
  const fmtKm = d => `${Number(d).toFixed(1).replace('.', ',')} km`;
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

   function masterCard(m) {
    const services = m.services.map(s =>
      `<p><strong>${esc(s.title)}</strong> · ${esc(s.category)} · ${esc(s.area)} · <span class="price">${esc(s.price)}</span></p>`).join('');
    return `<div class="card">
      <div class="card-top">
        <div><h3>${esc(m.name)}</h3><span class="chip chip-trade">${esc((m.professions || [m.profession]).join(' · '))}</span></div>
        <span class="pill-distance">${Number(m.distance_km).toFixed(1).replace('.', ',')}<small>km</small></span>
      </div>
      ${services}
      <div class="card-facts"><span>${PIN}${esc(m.city)}</span></div>
      <p class="rating-none">${esc(gettext('Még nincs értékelés'))}</p>
      ${m.request_url ? `<div class="card-actions"><a class="btn btn-secondary btn-sm" href="${esc(m.request_url)}">${esc(gettext('Ajánlatot kérek'))}</a></div>` : ''}
    </div>`;
  }

  const slug = s => String(s).normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
  function adCard(a) { // a mester térképén (/api/hirdetesek/) a hirdetés kártyája
    return `<div class="card cat-${esc(slug(a.category_key))}">
      <div class="card-top">
        <div><h3>${esc(a.title)}</h3><span class="trade-label">${esc(a.category)}</span></div>
        <span class="pill-distance">${fmtKm(a.distance_km).replace(' km', '')}<small>km</small></span>
      </div>
      <p class="card-desc">${esc(a.description)}</p>
      <div class="card-facts"><span>${PIN}${esc(a.city)}</span></div>
      <div class="card-actions">${a.applied ? `<span class="badge badge-pending">${esc(gettext('Jelentkeztél'))}</span>` : ''}<a class="btn btn-secondary btn-sm" href="${esc(a.url)}">${esc(a.applied ? gettext('Megnézem') : gettext('Jelentkezem'))}</a></div>
    </div>`;
  }

  function initMap() {
    const el = $('#map[data-api]');
    if (!el || !window.L) return;
    let wrap = el.closest('.map-wrap');
    if (!wrap) { wrap = document.createElement('div'); wrap.className = 'map-wrap'; el.before(wrap); wrap.append(el); }
    wrap.insertAdjacentHTML('beforeend', `<div class="sheet"><button type="button" class="btn btn-ghost btn-sm sheet-close" aria-label="${esc(gettext('Bezárás'))}">✕</button><div class="sheet-body"></div></div>`);
    const sheet = $('.sheet', wrap);
    $('.sheet-close', sheet).onclick = () => sheet.classList.remove('open');

    const api = new URL(el.dataset.api, location.href);
    // A data-lat/lng/radius az irányadó; ha a data-api-ban már benne vannak, azokat felülírjuk ugyanazzal.
    if (el.dataset.lat) api.searchParams.set('lat', el.dataset.lat);
    if (el.dataset.lng) api.searchParams.set('lng', el.dataset.lng);
    if (el.dataset.radius) api.searchParams.set('r', el.dataset.radius);
    const center = [parseFloat(api.searchParams.get('lat')), parseFloat(api.searchParams.get('lng'))];
    let map = null;
    const draw = () => {
      if (map) return map.invalidateSize();
      if (!wrap.offsetParent) return; // rejtett panelben a Leaflet nem tud méretet számolni
      map = L.map(el).setView(Number.isFinite(center[0]) ? center : [46.1003, 19.6656], 12);
      L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 18, attribution: '&copy; OpenStreetMap' }).addTo(map);
      map.on('click', () => sheet.classList.remove('open'));
      fetch(api, { headers: { Accept: 'application/json' }, credentials: 'same-origin' })
        .then(r => r.ok ? r.json() : Promise.reject(r.status))
        .then(data => {
          const color = getComputedStyle(document.body).getPropertyValue('--ink').trim();
          // A mester térképén a középpont az API-ból jön (a profilja helye), ha a sablon nem adta meg.
          if (!Number.isFinite(center[0]) && data.center) { center[0] = data.center.lat; center[1] = data.center.lng; }
          if (Number.isFinite(center[0])) {
            L.marker(center, { title: gettext('Itt vagy'), icon: L.divIcon({ className: '', html: '<div class="map-me"></div>', iconSize: [18, 18] }) }).addTo(map);
            const circle = L.circle(center, { radius: data.radius_km * 1000, color, weight: 2, fillOpacity: .06 }).addTo(map);
            map.fitBounds(circle.getBounds());
          }
          const isAds = 'ads' in data, items = isAds ? data.ads : data.masters;
          items.forEach(m => {
            if (m.lat == null || m.lng == null) return;
            const name = isAds ? m.title : m.name, pin = initials(isAds ? m.category : m.name);
            const mk = L.marker([m.lat, m.lng], { title: name, icon: L.divIcon({ className: '', html: `<div class="map-pin"><span>${esc(pin)}</span></div>`, iconSize: [38, 38], iconAnchor: [19, 38] }) }).addTo(map);
            mk.on('click', ev => {
              L.DomEvent.stopPropagation(ev);
              $$('.map-pin.active', el).forEach(p => p.classList.remove('active'));
              mk.getElement().firstChild.classList.add('active');
              $('.sheet-body', sheet).innerHTML = isAds ? adCard(m) : masterCard(m);
              sheet.classList.add('open');
            });
          });
          if (!items.length && data.suggest_radius) toast(gettext('Ebben a körzetben nincs mester – próbáld %s km-rel.').replace('%s', data.suggest_radius), 'error');
        })
        .catch(() => toast(gettext('A térkép adatai most nem tölthetők be.'), 'error'));
    };

    draw();
  }

  // Saját lenyíló minden select-re és input[list]-re (APG combobox minta). A natív mező a formban marad és az
  // küldi az értéket; a select rejtve, az input[list] maga lesz a combobox (a list attribútum nélkül, így nincs natív lista).
  function initCombos() {
    const norm = s => s.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();
    $$('select:not([multiple]), input[list]').forEach((el, n) => {
      const isSelect = el.tagName === 'SELECT', id = `cb${n}`;
      const all = isSelect ? [...el.options].map((o, i) => ({ label: o.text, index: i, disabled: o.disabled }))
        : [...(el.list?.options || [])].map(o => ({ label: o.value }));
      const wrap = document.createElement('span'), pop = document.createElement('ul');
      wrap.className = 'cb';
      Object.assign(pop, { className: 'cb-pop', id: `${id}-list`, hidden: true });
      pop.setAttribute('role', 'listbox');
      const label = el.labels?.[0];
      if (label) { label.id ||= `${id}-label`; pop.setAttribute('aria-labelledby', label.id); }
      let ctrl;
      if (isSelect) {
        ctrl = document.createElement('button');
        Object.assign(ctrl, { type: 'button', className: 'cb-btn', disabled: el.disabled });
        if (label) { ctrl.setAttribute('aria-labelledby', label.id); label.addEventListener('click', e => { e.preventDefault(); ctrl.focus(); }); }
        ['aria-invalid', 'aria-describedby'].forEach(a => el.hasAttribute(a) && ctrl.setAttribute(a, el.getAttribute(a)));
        el.after(wrap); wrap.append(ctrl, pop);
        el.hidden = true; el.tabIndex = -1;
        const sync = () => { ctrl.textContent = el.selectedOptions[0]?.text || ''; ctrl.disabled = el.disabled; };
        sync();
        el.addEventListener('change', sync);
        new MutationObserver(sync).observe(el, { attributes: true, attributeFilter: ['disabled'] }); // register.html tiltja/engedi
      } else {
        ctrl = el;
        el.removeAttribute('list');
        el.setAttribute('aria-autocomplete', 'list');
        el.before(wrap); wrap.append(el, pop);
      }
      ctrl.setAttribute('role', 'combobox');
      ctrl.setAttribute('aria-controls', pop.id);
      ctrl.setAttribute('aria-expanded', 'false');

      let items = [], active = -1;
      const isOpen = () => !pop.hidden;
      const setActive = i => {
        active = i;
        $$('li', pop).forEach((li, j) => li.classList.toggle('active', j === i));
        const li = pop.children[i];
        if (li) { ctrl.setAttribute('aria-activedescendant', li.id); li.scrollIntoView({ block: 'nearest' }); }
        else ctrl.removeAttribute('aria-activedescendant');
      };
      const close = () => { pop.hidden = true; ctrl.setAttribute('aria-expanded', 'false'); setActive(-1); };
      const open = () => {
        if (isSelect) items = all;
        else {
          const q = norm(el.value.trim());
          items = q ? [...all.filter(o => norm(o.label).startsWith(q)), ...all.filter(o => !norm(o.label).startsWith(q) && norm(o.label).includes(q))] : all;
        }
        if (!items.length) return close();
        pop.innerHTML = items.map((o, i) => `<li role="option" id="${id}-o${i}" aria-selected="${isSelect ? o.index === el.selectedIndex : o.label === el.value}"${o.disabled ? ' aria-disabled="true"' : ''}>${esc(o.label)}</li>`).join('');
        pop.hidden = false;
        ctrl.setAttribute('aria-expanded', 'true');
        setActive(isSelect ? items.findIndex(o => o.index === el.selectedIndex) : -1);
      };
      const pick = i => {
        const o = items[i];
        if (!o || o.disabled) return;
        close();
        if (isSelect) { el.selectedIndex = o.index; el.dispatchEvent(new Event('change', { bubbles: true })); }
        else { el.value = o.label; el.dispatchEvent(new Event('input', { bubbles: true })); close(); } // az input újranyitná
        ctrl.focus();
      };

      ctrl.addEventListener('click', () => (isSelect && isOpen() ? close() : open()));
      if (!isSelect) el.addEventListener('input', () => { if (document.activeElement === el) open(); });
      ctrl.addEventListener('keydown', e => {
        const last = items.length - 1;
        if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
          e.preventDefault();
          if (e.altKey && e.key === 'ArrowUp') return close();
          if (!isOpen()) return open();
          const d = e.key === 'ArrowDown' ? 1 : -1;
          setActive(active < 0 ? (d > 0 ? 0 : last) : Math.min(last, Math.max(0, active + d)));
        } else if (isOpen() && isSelect && (e.key === 'Home' || e.key === 'End')) {
          e.preventDefault(); setActive(e.key === 'Home' ? 0 : last);
        } else if (isOpen() && active >= 0 && (e.key === 'Enter' || (isSelect && e.key === ' '))) {
          e.preventDefault(); pick(active);
        } else if (e.key === 'Escape' && isOpen()) {
          e.preventDefault(); e.stopPropagation(); close();
        } else if (e.key === 'Tab') close();
      });
      pop.addEventListener('mousedown', e => e.preventDefault()); // a fókusz a mezőn marad
      pop.addEventListener('click', e => { const li = e.target.closest('li'); if (li) pick([...pop.children].indexOf(li)); });
      document.addEventListener('pointerdown', e => { if (isOpen() && !wrap.contains(e.target)) close(); });
    });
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

  function initMenu() { // 900px alatt a „Menü” gomb nyitja az oldalsáv menüjét
    const btn = $('.sb-toggle');
    if (!btn) return;
    const sb = btn.closest('.sb'), open = on => btn.setAttribute('aria-expanded', sb.classList.toggle('open', on));
    btn.addEventListener('click', () => open(!sb.classList.contains('open')));
    document.addEventListener('keydown', e => { if (e.key === 'Escape' && sb.classList.contains('open')) { open(false); btn.focus(); } });
  }

  document.addEventListener('DOMContentLoaded', () => {
    // initCombos az initGeolocate után: az még az input[list=cities]-t keresi, amit a combobox átalakít.
    initMenu(); initMessages(); initGeolocate(); initCombos(); initMap(); initPreview(); initGallery(); initConfirm(); stagger();
  });
  window.FixMyHome = { toast, modal };
})();