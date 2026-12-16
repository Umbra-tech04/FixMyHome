/* 3. sprint tervei (#100).
   [data-states] a body-n: csak a terv. Az állapotválasztó a [data-state] elemek közül az aktuálisat mutatja (#állapot a címben). */
(() => {
  // IDEIGLENES: a #101 fixmyhome.js initCounters-e szó szerint (feature/norbi-ertekeles). A terv a main fixmyhome.js-ét
  // tölti be, amiben ez még nincs. Ha a #101 bekerül a mainbe, ezt a blokkot TÖRÖLD innen.
  document.querySelectorAll('output[data-counter-for]').forEach(out => {
    const field = document.getElementById(out.dataset.counterFor);
    field?.addEventListener('input', () => { out.textContent = field.value.length; });
  });

  const names = (document.body.dataset.states || '').split('|').filter(Boolean);
  if (names.length) document.addEventListener('DOMContentLoaded', () => mockStates(names)); // a fixmyhome.js initCombos-a után: a sáv natív select maradjon
})();

function mockStates(names) {
  const bar = document.createElement('label');
  bar.className = 'mock-bar';
  bar.innerHTML = '<span>Terv · állapot</span><select>' + names.map((n, i) => `<option value="${i + 1}">${i + 1}. ${n}</option>`).join('') + '</select>';
  document.querySelector('main').prepend(bar); // gépen lebeg (s3.css), telefonon a lap tetején áll
  const select = bar.querySelector('select');
  const show = n => {
    document.querySelectorAll('[data-state]').forEach(el => { el.hidden = !el.dataset.state.split(' ').includes(n); });
    select.value = n;
    history.replaceState(null, '', `#${n}`);
  };
  const fromHash = () => show(/^#\d+$/.test(location.hash) && +location.hash.slice(1) <= names.length ? location.hash.slice(1) : '1');
  select.addEventListener('change', () => show(select.value));
  addEventListener('hashchange', fromHash); // a tervben a gombok/linkek (#3) állapotot váltanak
  fromHash();
}
