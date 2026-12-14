// Entry grid: keyboard-first data entry with live floor warnings.
(function () {
  var form = document.getElementById('grid');
  if (!form) return;
  var rows = Array.prototype.slice.call(form.querySelectorAll('table.grid tr')).slice(1);

  function hint(row) {
    var opt = row.querySelector('select.kpi').selectedOptions[0];
    var val = row.querySelector('input.val');
    var cell = row.querySelector('.hint');
    var t = parseFloat(opt.dataset.target), f = parseFloat(opt.dataset.floor);
    var u = opt.dataset.unit || '';
    var v = parseFloat(val.value);
    var lowerBetter = t < f;
    var out = !isNaN(v) && (lowerBetter ? v >= f : v <= f);
    if (form.dataset.staff) {
      // Staff do not see targets or scores. If a value is beyond the safe limit we only prompt an incident report.
      cell.textContent = out ? 'Outside the safe limit. If something went wrong, please also report an incident.' : (u ? 'in ' + u : '');
      cell.classList.toggle('red', out);
      return;
    }
    cell.textContent = 'target ' + t + ' ' + u + ' · floor ' + f + ' ' + u;
    val.classList.toggle('out', out);
    val.title = out ? 'At or beyond the floor: this will be flagged red' : '';
  }

  rows.forEach(function (row, r) {
    row.querySelector('select.kpi').addEventListener('change', function () { hint(row); });
    var val = row.querySelector('input.val');
    val.addEventListener('input', function () { hint(row); });
    hint(row);
    row.querySelectorAll('input,select').forEach(function (el) {
      el.addEventListener('keydown', function (e) {
        var cells = Array.prototype.slice.call(row.querySelectorAll('input,select'));
        var c = cells.indexOf(el);
        if (e.key === 'Enter') {
          e.preventDefault();
          var next = cells[c + 1] || (rows[r + 1] && rows[r + 1].querySelector('select'));
          if (next) next.focus(); else form.querySelector('button').focus();
        } else if ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && el.tagName === 'INPUT' && el.type !== 'date') {
          var target = rows[r + (e.key === 'ArrowDown' ? 1 : -1)];
          if (target) { e.preventDefault(); target.querySelectorAll('input,select')[c].focus(); }
        }
      });
    });
  });
})();
