/* Poodle's Plate: весь интерактив страниц.
   Сервер считает и рендерит, JS только отправляет запросы и обновляет DOM. */
(function () {
  'use strict';

  var dict = {};
  try {
    dict = JSON.parse(document.getElementById('i18n').textContent || '{}');
  } catch (error) {
    dict = {};
  }

  // ---------------------------------------------------------------- утилиты

  function t(key, params) {
    var text = dict[key] || key;
    if (!params) {
      return text;
    }
    return text.replace(/\{(\w+)\}/g, function (match, name) {
      return params[name] === undefined ? match : params[name];
    });
  }

  function lang() {
    return document.documentElement.lang === 'en' ? 'en' : 'ru';
  }

  function fmtNum(value, decimals) {
    var digits = decimals || 0;
    var parts = Number(value || 0).toFixed(digits).split('.');
    var thousandSep = lang() === 'ru' ? '\u00a0' : ',';
    var integer = parts[0].replace(/\B(?=(\d{3})+(?!\d))/g, thousandSep);
    var fraction = parts[1] ? (lang() === 'ru' ? ',' : '.') + parts[1] : '';
    return integer + fraction;
  }

  function pad(number) {
    return (number < 10 ? '0' : '') + number;
  }

  function fmtDate(iso) {
    if (!iso) {
      return '';
    }
    var parts = String(iso).slice(0, 10).split('-');
    return parts[2] + '.' + parts[1] + '.' + parts[0];
  }

  function fmtTime(value) {
    if (!value) {
      return '';
    }
    var parts = String(value).split(':');
    return pad(Number(parts[0])) + ':' + pad(Number(parts[1]));
  }

  function parseDate(text) {
    var match = /^(\d{2})[.\-](\d{2})[.\-](\d{4})$/.exec(String(text).trim());
    if (!match) {
      return null;
    }
    var day = Number(match[1]);
    var month = Number(match[2]);
    var year = Number(match[3]);
    var date = new Date(year, month - 1, day);
    if (date.getFullYear() !== year || date.getMonth() !== month - 1 || date.getDate() !== day) {
      return null;
    }
    return year + '-' + pad(month) + '-' + pad(day);
  }

  function parseTime(text) {
    var match = /^(\d{1,2}):(\d{2})$/.exec(String(text).trim());
    if (!match) {
      return null;
    }
    var hours = Number(match[1]);
    var minutes = Number(match[2]);
    if (hours > 23 || minutes > 59) {
      return null;
    }
    return pad(hours) + ':' + pad(minutes);
  }

  function todayIso() {
    var now = new Date();
    return now.getFullYear() + '-' + pad(now.getMonth() + 1) + '-' + pad(now.getDate());
  }

  function nowHhmm() {
    var now = new Date();
    return pad(now.getHours()) + ':' + pad(now.getMinutes());
  }

  function api(method, url, body) {
    var options = {
      method: method,
      headers: { 'X-Requested-With': 'fetch' },
      credentials: 'same-origin'
    };
    if (body !== undefined) {
      options.headers['Content-Type'] = 'application/json';
      options.body = JSON.stringify(body);
    }
    return fetch(url, options).then(function (response) {
      return response
        .json()
        .catch(function () {
          return {};
        })
        .then(function (data) {
          if (!response.ok) {
            var error = new Error(data.error || t('error.generic'));
            error.data = data;
            throw error;
          }
          return data;
        });
    });
  }

  var toastTimer = null;
  function toast(message) {
    var node = document.getElementById('toast');
    if (!node) {
      return;
    }
    node.textContent = message;
    node.hidden = false;
    node.classList.add('is-visible');
    window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(function () {
      node.classList.remove('is-visible');
      node.hidden = true;
    }, 2600);
  }

  function showError(node, message) {
    if (!node) {
      return;
    }
    node.textContent = message || '';
    node.hidden = !message;
  }

  function closeDialog(button) {
    var dialog = button.closest('dialog');
    if (dialog) {
      dialog.close();
    }
  }

  // -------------------------------------------------------------- прогрессы

  function applyBars(root) {
    var bars = (root || document).querySelectorAll('[data-fill]');
    Array.prototype.forEach.call(bars, function (bar) {
      var value = Math.max(0, Math.min(100, Number(bar.getAttribute('data-fill')) || 0));
      bar.style.width = value + '%';
      bar.classList.toggle('is-over', bar.getAttribute('data-over') === '1');
    });
  }

  // ------------------------------------------------------------------- тема

  function initTheme() {
    var button = document.querySelector('[data-action="cycle-theme"]');
    if (!button || !window.ppTheme) {
      return;
    }
    button.addEventListener('click', function () {
      var mode = window.ppTheme.next();
      window.ppTheme.save(mode);
      if (document.body.classList.contains('is-app')) {
        api('PUT', '/api/profile', { theme: mode }).catch(function () {
          /* тема уже применена локально, ошибку сети не показываем */
        });
      }
    });
  }

  // ------------------------------------------------------- «Дашборд в чат»

  function copyFallback(text) {
    return new Promise(function (resolve, reject) {
      var area = document.createElement('textarea');
      area.value = text;
      area.className = 'visually-hidden';
      document.body.appendChild(area);
      area.select();
      try {
        document.execCommand('copy');
        resolve();
      } catch (error) {
        reject(error);
      } finally {
        document.body.removeChild(area);
      }
    });
  }

  function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) {
      // В некоторых браузерах буфер обмена запрещён без разрешения — тогда
      // откатываемся на старый способ через скрытую textarea.
      return navigator.clipboard.writeText(text).catch(function () {
        return copyFallback(text);
      });
    }
    return copyFallback(text);
  }

  function initCopy() {
    document.addEventListener('click', function (event) {
      var button = event.target.closest('[data-action="copy-day"]');
      if (!button) {
        return;
      }
      fetch(button.getAttribute('data-url'), { credentials: 'same-origin' })
        .then(function (response) {
          return response.text();
        })
        .then(function (text) {
          return copyText(text);
        })
        .then(function () {
          toast(t('toast.copied'));
        })
        .catch(function () {
          toast(t('toast.copy_failed'));
        });
    });
  }

  // ------------------------------------------------------------------ вода

  function initWater() {
    var box = document.querySelector('.water');
    if (!box) {
      return;
    }
    var day = box.getAttribute('data-day');
    var glass = Number(box.getAttribute('data-glass')) || 250;
    var ml = Number(box.getAttribute('data-ml')) || 0;
    var target = Number(box.getAttribute('data-target-ml')) || 1;
    var litersNode = document.getElementById('water-liters');
    var glassesNode = document.getElementById('water-glasses');
    var bar = document.getElementById('water-bar');

    function render(nextMl) {
      ml = Math.max(0, nextMl);
      litersNode.textContent = fmtNum(ml / 1000, 2);
      var glasses = glass ? Math.floor(ml / glass) : 0;
      glassesNode.textContent = glasses
        ? t('water.glasses', { n: glasses })
        : t('water.first');
      if (bar) {
        bar.setAttribute('data-fill', String(Math.min(100, Math.round((ml / target) * 100))));
        applyBars(box);
      }
    }

    function change(delta) {
      var before = ml;
      render(ml + delta);
      api('POST', '/api/day/' + day + '/water', { delta_ml: delta })
        .then(function (data) {
          box.setAttribute('data-ml', String(data.water_ml));
          render(data.water_ml);
        })
        .catch(function (error) {
          render(before);
          toast(error.message);
        });
    }

    document.addEventListener('click', function (event) {
      if (event.target.closest('[data-action="water-up"]')) {
        change(glass);
      }
      if (event.target.closest('[data-action="water-down"]')) {
        change(-glass);
      }
    });
  }

  // ------------------------------------------------------------------ шаги

  function initSteps() {
    var box = document.querySelector('.steps');
    if (!box) {
      return;
    }
    var day = box.getAttribute('data-day');
    var valueNode = document.getElementById('steps-value');
    var bar = document.getElementById('steps-bar');
    var input = document.getElementById('steps-input');
    var current = Number(valueNode.textContent.replace(/\D/g, '')) || 0;
    var target = 10000;
    var targetNode = box.querySelector('.steps__value');
    if (targetNode) {
      target = Number(targetNode.textContent.split('/')[1].replace(/\D/g, '')) || 10000;
    }

    function render(value) {
      current = Math.max(0, value);
      valueNode.textContent = fmtNum(current);
      if (input) {
        input.value = current;
      }
      if (bar) {
        bar.setAttribute('data-fill', String(Math.min(100, Math.round((current / target) * 100))));
        applyBars(box);
      }
    }

    function save(payload, before) {
      api('POST', '/api/day/' + day + '/steps', payload)
        .then(function (data) {
          render(data.steps);
        })
        .catch(function (error) {
          render(before);
          toast(error.message);
        });
    }

    document.addEventListener('click', function (event) {
      if (event.target.closest('[data-action="steps-up"]')) {
        var before = current;
        render(current + 500);
        save({ delta: 500 }, before);
      }
      if (event.target.closest('[data-action="steps-down"]')) {
        var beforeDown = current;
        render(current - 500);
        save({ delta: -500 }, beforeDown);
      }
    });

    if (input) {
      input.addEventListener('change', function () {
        var value = Math.max(0, Number(input.value) || 0);
        render(value);
        save({ steps: value }, value);
      });
    }
  }

  // ------------------------------------------------------------------ вес

  function initWeight() {
    var form = document.getElementById('weight-form');
    if (form) {
      form.addEventListener('submit', function (event) {
        event.preventDefault();
        var data = new FormData(form);
        var payload = { day: form.getAttribute('data-day') };
        var weight = data.get('weight_kg');
        var waist = data.get('waist_cm');
        if (weight) {
          payload.weight_kg = Number(weight);
        }
        if (waist) {
          payload.waist_cm = Number(waist);
        }
        api('POST', '/api/body', payload)
          .then(function () {
            toast(t('weight.saved'));
            window.setTimeout(function () {
              window.location.reload();
            }, 300);
          })
          .catch(function (error) {
            toast(error.message);
          });
      });
    }

    var chartButton = document.querySelector('[data-action="open-chart"]');
    var chartDialog = document.getElementById('chart-dialog');
    if (!chartButton || !chartDialog) {
      return;
    }
    chartButton.addEventListener('click', function () {
      api('GET', '/api/body?days=30')
        .then(function (data) {
          renderChart(data.points || []);
        })
        .catch(function (error) {
          var box = document.getElementById('weight-chart');
          if (box) {
            box.textContent = error.message;
          }
        });
      chartDialog.showModal();
    });
  }

  function renderChart(points) {
    var box = document.getElementById('weight-chart');
    if (!box) {
      return;
    }
    if (!points.length) {
      box.textContent = t('weight.chart_empty');
      return;
    }
    var width = 320;
    var height = 160;
    var padX = 30;
    var padY = 24;
    var weights = points.map(function (point) {
      return Number(point.weight_kg);
    });
    var min = Math.min.apply(null, weights);
    var max = Math.max.apply(null, weights);
    if (max - min < 0.5) {
      min -= 0.5;
      max += 0.5;
    }
    var stepX = points.length > 1 ? (width - padX * 2) / (points.length - 1) : 0;
    var coords = points.map(function (point, index) {
      var x = padX + stepX * index;
      var y = height - padY - ((point.weight_kg - min) / (max - min)) * (height - padY * 2);
      return [Math.round(x * 10) / 10, Math.round(y * 10) / 10];
    });
    var line = coords
      .map(function (pair) {
        return pair[0] + ',' + pair[1];
      })
      .join(' ');
    var dots = coords
      .map(function (pair) {
        return '<circle cx="' + pair[0] + '" cy="' + pair[1] + '" r="2.5" class="chart__dot"></circle>';
      })
      .join('');
    box.innerHTML =
      '<svg viewBox="0 0 ' + width + ' ' + height + '" class="chart__svg" role="img" aria-label="' +
      t('weight.chart_title') + '">' +
      '<line x1="' + padX + '" y1="' + (height - padY) + '" x2="' + (width - padX) + '" y2="' + (height - padY) + '" class="chart__axis"></line>' +
      '<polyline points="' + line + '" class="chart__line"></polyline>' +
      dots +
      '<text x="4" y="' + (padY + 4) + '" class="chart__label">' + fmtNum(max, 1) + '</text>' +
      '<text x="4" y="' + (height - padY + 4) + '" class="chart__label">' + fmtNum(min, 1) + '</text>' +
      '<text x="' + (width - padX) + '" y="' + (height - 6) + '" class="chart__label chart__label--right">' + fmtDate(points[points.length - 1].day) + '</text>' +
      '</svg>';
  }

  // -------------------------------------------------------- приёмы пищи

  var draftState = { editingId: null, aiRequestId: null, sourceText: '', photoDataUrl: '', photoBusy: false };
  var MAX_PHOTO_BYTES = 10 * 1024 * 1024;
  var PHOTO_MAX_SIDE = 1400;

  function mealDialog() {
    return document.getElementById('meal-dialog');
  }

  function draftRows() {
    return document.getElementById('draft-rows');
  }

  function rowValue(row, field) {
    var input = row.querySelector('[data-field="' + field + '"]');
    return input ? input.value : '';
  }

  function recalcDraft() {
    var total = 0;
    Array.prototype.forEach.call(draftRows().children, function (row) {
      total += Number(rowValue(row, 'kcal')) || 0;
    });
    var node = document.getElementById('draft-total');
    if (node) {
      node.textContent = t('meals.total') + ': ' + fmtNum(total) + ' ' + t('unit.kcal');
    }
  }

  function addDraftRow(item) {
    item = item || {};
    var row = document.createElement('tr');
    var kcal = Number(item && item.kcal) || 0;
    var grams = Number(item && item.grams) || 0;
    var per = {
      kcal: grams ? kcal / grams : 0,
      protein: grams ? (Number(item.protein) || 0) / grams : 0,
      fat: grams ? (Number(item.fat) || 0) / grams : 0,
      carbs: grams ? (Number(item.carbs) || 0) / grams : 0
    };
    row.dataset.edited = item && item.edited_by_user ? '1' : '';
    row.dataset.perKcal = String(per.kcal);
    row.dataset.perProtein = String(per.protein);
    row.dataset.perFat = String(per.fat);
    row.dataset.perCarbs = String(per.carbs);
    row.dataset.confidence = item && item.confidence ? item.confidence : '';
    row.dataset.checkValues = item && item.check_values ? '1' : '';
    row.innerHTML =
      '<td><input class="input input--cell" data-field="name" type="text" maxlength="120" value=""></td>' +
      '<td><input class="input input--cell" data-field="grams" type="number" min="0" max="3000" step="1" value=""></td>' +
      '<td><input class="input input--cell" data-field="kcal" type="number" min="0" max="5000" step="0.1" value=""></td>' +
      '<td><input class="input input--cell" data-field="protein" type="number" min="0" max="500" step="0.1" value=""></td>' +
      '<td><input class="input input--cell" data-field="fat" type="number" min="0" max="500" step="0.1" value=""></td>' +
      '<td><input class="input input--cell" data-field="carbs" type="number" min="0" max="500" step="0.1" value=""></td>' +
      '<td><button class="iconbtn iconbtn--xs" type="button" data-remove-row aria-label="' + t('meals.remove_item') + '">&times;</button></td>';

    var values = {
      name: item && item.name ? item.name : '',
      grams: item && item.grams ? item.grams : '',
      kcal: item && item.kcal !== undefined ? item.kcal : '',
      protein: item && item.protein !== undefined ? item.protein : '',
      fat: item && item.fat !== undefined ? item.fat : '',
      carbs: item && item.carbs !== undefined ? item.carbs : ''
    };
    Object.keys(values).forEach(function (field) {
      row.querySelector('[data-field="' + field + '"]').value = values[field];
    });
    row.classList.toggle('is-warn', Boolean(row.dataset.checkValues) || row.dataset.confidence === 'low');
    if (row.classList.contains('is-warn')) {
      var reasons = [];
      if (row.dataset.checkValues === '1') {
        reasons.push(t('meals.check_values'));
      }
      if (row.dataset.confidence === 'low') {
        reasons.push(t('meals.low_confidence'));
      }
      row.title = reasons.join(', ');
    }
    draftRows().appendChild(row);
    recalcDraft();
    return row;
  }

  function fillDraft(items, title, mealType) {
    draftRows().innerHTML = '';
    (items || []).forEach(addDraftRow);
    if (!items || !items.length) {
      addDraftRow({});
    }
    document.getElementById('draft-title').value = title || '';
    if (mealType) {
      document.getElementById('meal-type').value = mealType;
    }
    document.getElementById('meal-draft').hidden = false;
    document.getElementById('meal-save').disabled = false;
    recalcDraft();
  }

  function clearMealPhoto() {
    draftState.photoDataUrl = '';
    draftState.photoBusy = false;
    var input = document.getElementById('meal-photo-input');
    if (input) {
      input.value = '';
    }
    var preview = document.getElementById('meal-photo-preview');
    if (preview) {
      preview.hidden = true;
    }
    var image = document.getElementById('meal-photo-img');
    if (image) {
      image.removeAttribute('src');
    }
    var remove = document.getElementById('meal-photo-remove');
    if (remove) {
      remove.hidden = true;
    }
    var note = document.getElementById('meal-photo-note');
    if (note) {
      note.textContent = t('meals.photo_hint');
    }
    var add = document.getElementById('meal-photo-add');
    if (add) {
      add.disabled = false;
    }
    var recognize = document.getElementById('meal-recognize');
    if (recognize) {
      recognize.disabled = false;
    }
  }

  function setMealPhoto(dataUrl) {
    draftState.photoDataUrl = dataUrl;
    var preview = document.getElementById('meal-photo-preview');
    var image = document.getElementById('meal-photo-img');
    if (preview && image) {
      image.src = dataUrl;
      preview.hidden = false;
    }
    var remove = document.getElementById('meal-photo-remove');
    if (remove) {
      remove.hidden = false;
    }
    var note = document.getElementById('meal-photo-note');
    if (note) {
      note.textContent = t('meals.photo_ready');
    }
  }

  function readMealPhoto(file) {
    var errorNode = document.getElementById('meal-error');
    if (!file.type || file.type.indexOf('image/') !== 0) {
      showError(errorNode, t('error.image_invalid'));
      return;
    }
    if (file.size > MAX_PHOTO_BYTES) {
      showError(errorNode, t('error.image_too_large'));
      return;
    }
    draftState.photoBusy = true;
    var recognize = document.getElementById('meal-recognize');
    if (recognize) {
      recognize.disabled = true;
    }
    var reader = new FileReader();
    reader.onload = function () {
      var image = new Image();
      image.onload = function () {
        try {
          var scale = Math.min(1, PHOTO_MAX_SIDE / Math.max(image.width, image.height));
          var canvas = document.createElement('canvas');
          canvas.width = Math.max(1, Math.round(image.width * scale));
          canvas.height = Math.max(1, Math.round(image.height * scale));
          var context = canvas.getContext('2d');
          context.fillStyle = '#ffffff';
          context.fillRect(0, 0, canvas.width, canvas.height);
          context.drawImage(image, 0, 0, canvas.width, canvas.height);
          setMealPhoto(canvas.toDataURL('image/jpeg', 0.82));
        } catch (error) {
          showError(errorNode, t('error.image_invalid'));
        }
        draftState.photoBusy = false;
        if (recognize) {
          recognize.disabled = false;
        }
      };
      image.onerror = function () {
        draftState.photoBusy = false;
        if (recognize) {
          recognize.disabled = false;
        }
        showError(errorNode, t('error.image_invalid'));
      };
      image.src = reader.result;
    };
    reader.onerror = function () {
      draftState.photoBusy = false;
      if (recognize) {
        recognize.disabled = false;
      }
      showError(errorNode, t('error.image_invalid'));
    };
    reader.readAsDataURL(file);
  }

  function resetMealDialog() {
    var dialog = mealDialog();
    draftState = { editingId: null, aiRequestId: null, sourceText: '', photoDataUrl: '', photoBusy: false };
    clearMealPhoto();
    document.getElementById('meal-dialog-title').textContent = t('meals.new');
    document.getElementById('meal-text').value = '';
    document.getElementById('meal-counter').textContent = '0 / 500';
    document.getElementById('meal-time').value = dialog.getAttribute('data-now') || nowHhmm();
    document.getElementById('meal-type').value = 'snack';
    document.getElementById('meal-draft').hidden = true;
    document.getElementById('meal-skeleton').hidden = true;
    document.getElementById('meal-save').disabled = true;
    document.getElementById('draft-title').value = '';
    draftRows().innerHTML = '';
    showError(document.getElementById('meal-error'), '');
  }

  function openMealDialog(meal) {
    resetMealDialog();
    if (meal) {
      draftState.editingId = meal.id;
      document.getElementById('meal-dialog-title').textContent = t('meals.edit_title');
      document.getElementById('meal-text').value = meal.source_text || '';
      document.getElementById('meal-time').value = meal.time || nowHhmm();
      document.getElementById('meal-type').value = meal.meal_type || 'snack';
      fillDraft(meal.items || [], meal.title, meal.meal_type);
      draftState.sourceText = meal.source_text || '';
    }
    mealDialog().showModal();
    document.getElementById('meal-text').focus();
  }

  function collectDraft() {
    var items = [];
    Array.prototype.forEach.call(draftRows().children, function (row) {
      var name = String(rowValue(row, 'name')).trim();
      if (!name) {
        return;
      }
      items.push({
        name: name,
        grams: Number(rowValue(row, 'grams')) || 0,
        kcal: Number(rowValue(row, 'kcal')) || 0,
        protein: Number(rowValue(row, 'protein')) || 0,
        fat: Number(rowValue(row, 'fat')) || 0,
        carbs: Number(rowValue(row, 'carbs')) || 0,
        edited_by_user: row.dataset.edited === '1'
      });
    });
    return items;
  }

  function saveMeal() {
    var dialog = mealDialog();
    var errorNode = document.getElementById('meal-error');
    var items = collectDraft();
    if (!items.length) {
      showError(errorNode, t('error.items_required'));
      return;
    }
    var time = parseTime(document.getElementById('meal-time').value || '');
    if (!time) {
      showError(errorNode, t('error.invalid_time'));
      return;
    }
    var title = document.getElementById('draft-title').value.trim() || items[0].name;
    var payload = {
      day: dialog.getAttribute('data-day'),
      time: time,
      title: title,
      meal_type: document.getElementById('meal-type').value,
      source_text: draftState.sourceText || document.getElementById('meal-text').value,
      items: items
    };
    if (draftState.aiRequestId) {
      payload.ai_request_id = draftState.aiRequestId;
    }
    if (draftState.photoDataUrl) {
      payload.image = draftState.photoDataUrl;
    }
    var request = draftState.editingId
      ? api('PUT', '/api/meals/' + draftState.editingId, payload)
      : api('POST', '/api/meals', payload);
    request
      .then(function () {
        toast(t('meals.saved'));
        window.setTimeout(function () {
          window.location.reload();
        }, 250);
      })
      .catch(function (error) {
        showError(errorNode, error.message);
      });
  }

  function recognizeMeal() {
    var text = document.getElementById('meal-text').value.trim();
    var image = draftState.photoDataUrl;
    var errorNode = document.getElementById('meal-error');
    var skeleton = document.getElementById('meal-skeleton');
    var button = document.getElementById('meal-recognize');
    showError(errorNode, '');
    if (draftState.photoBusy) {
      return;
    }
    if (!text && !image) {
      showError(errorNode, t('error.text_or_photo'));
      return;
    }
    var time = parseTime(document.getElementById('meal-time').value || '') || nowHhmm();
    skeleton.hidden = false;
    button.disabled = true;
    draftState.sourceText = text || t('meals.photo_source');
    var payload = { text: text, time: time };
    if (image) {
      payload.image = image;
    }
    api('POST', '/api/meals/parse', payload)
      .then(function (data) {
        draftState.aiRequestId = data.ai_request_id;
        fillDraft(data.items, data.title, data.meal_type);
      })
      .catch(function (error) {
        var notes = error.data && error.data.notes ? ' — ' + error.data.notes : '';
        showError(errorNode, error.message + notes + '. ' + t('meals.manual_hint'));
      })
      .finally(function () {
        skeleton.hidden = true;
        button.disabled = false;
      });
  }

  function initMeals() {
    var dialog = mealDialog();
    if (!dialog) {
      return;
    }
    var dayNode = document.getElementById('meals-list');

    document.addEventListener('click', function (event) {
      var target = event.target.closest('[data-action]');
      if (!target) {
        return;
      }
      var action = target.getAttribute('data-action');
      if (action === 'add-meal') {
        event.preventDefault();
        openMealDialog(null);
      } else if (action === 'toggle-meal') {
        var body = target.parentElement.querySelector('.meal__body');
        var expanded = body.hidden;
        body.hidden = !expanded;
        target.setAttribute('aria-expanded', String(expanded));
        target.parentElement.classList.toggle('is-open', expanded);
      } else if (action === 'delete-meal') {
        var title = target.getAttribute('data-title') || '';
        if (window.confirm(t('meals.delete_confirm', { title: title }))) {
          api('DELETE', '/api/meals/' + target.getAttribute('data-id'))
            .then(function () {
              toast(t('meals.deleted'));
              window.setTimeout(function () {
                window.location.reload();
              }, 200);
            })
            .catch(function (error) {
              toast(error.message);
            });
        }
      } else if (action === 'repeat-meal') {
        api('POST', '/api/meals/' + target.getAttribute('data-id') + '/repeat', {})
          .then(function () {
            toast(t('meals.repeated'));
            window.setTimeout(function () {
              window.location.reload();
            }, 200);
          })
          .catch(function (error) {
            toast(error.message);
          });
      } else if (action === 'edit-meal') {
        var id = Number(target.getAttribute('data-id'));
        api('GET', '/api/day/' + dialog.getAttribute('data-day'))
          .then(function (data) {
            var meal = (data.meals || []).filter(function (item) {
              return item.id === id;
            })[0];
            if (meal) {
              openMealDialog(meal);
            }
          })
          .catch(function (error) {
            toast(error.message);
          });
      } else if (action === 'close-dialog') {
        closeDialog(target);
      }
    });

    document.getElementById('meal-cancel').addEventListener('click', function () {
      dialog.close();
    });

    document.getElementById('meal-text').addEventListener('input', function () {
      document.getElementById('meal-counter').textContent = this.value.length + ' / 500';
    });

    var photoInput = document.getElementById('meal-photo-input');
    document.getElementById('meal-photo-add').addEventListener('click', function () {
      photoInput.click();
    });
    photoInput.addEventListener('change', function () {
      if (this.files && this.files[0]) {
        readMealPhoto(this.files[0]);
      }
    });
    document.getElementById('meal-photo-remove').addEventListener('click', clearMealPhoto);

    document.getElementById('meal-recognize').addEventListener('click', recognizeMeal);

    document.getElementById('meal-manual').addEventListener('click', function () {
      showError(document.getElementById('meal-error'), '');
      draftState.aiRequestId = null;
      fillDraft([{}], '', document.getElementById('meal-type').value);
      document.getElementById('draft-title').value = '';
    });

    document.getElementById('draft-add').addEventListener('click', function () {
      addDraftRow({});
    });

    document.getElementById('meal-form').addEventListener('submit', function (event) {
      event.preventDefault();
      saveMeal();
    });

    draftRows().addEventListener('click', function (event) {
      var button = event.target.closest('[data-remove-row]');
      if (button) {
        button.closest('tr').remove();
        recalcDraft();
      }
    });

    draftRows().addEventListener('input', function (event) {
      var input = event.target;
      var field = input.getAttribute('data-field');
      var row = input.closest('tr');
      if (!field || !row) {
        return;
      }
      if (field === 'grams') {
        if (row.dataset.edited !== '1') {
          var grams = Number(input.value) || 0;
          ['kcal', 'protein', 'fat', 'carbs'].forEach(function (macro) {
            var perGram = Number(row.dataset['per' + macro.charAt(0).toUpperCase() + macro.slice(1)]) || 0;
            var cell = row.querySelector('[data-field="' + macro + '"]');
            if (cell) {
              cell.value = Math.round(perGram * grams * 10) / 10;
            }
          });
        }
      } else if (['kcal', 'protein', 'fat', 'carbs'].indexOf(field) >= 0) {
        row.dataset.edited = '1';
        row.classList.remove('is-warn');
      }
      recalcDraft();
    });

    var sort = document.getElementById('meals-sort');
    if (sort && dayNode) {
      sort.addEventListener('change', function () {
        var groups = Array.prototype.slice.call(dayNode.querySelectorAll('.meal-group'));
        var compare = function (left, right) {
          if (sort.value === 'kcal') {
            return Number(left.dataset.kcal) - Number(right.dataset.kcal);
          }
          return left.querySelector('.meal__time').textContent.localeCompare(
            right.querySelector('.meal__time').textContent
          );
        };
        if (groups.length) {
          groups.forEach(function (group) {
            var groupMeals = Array.prototype.slice.call(group.querySelectorAll('.meal'));
            groupMeals.sort(compare);
            groupMeals.forEach(function (meal) {
              group.appendChild(meal);
            });
          });
          return;
        }
        var meals = Array.prototype.slice.call(dayNode.querySelectorAll('.meal'));
        meals.sort(compare);
        meals.forEach(function (meal) {
          dayNode.appendChild(meal);
        });
      });
    }
  }

  // ----------------------------------------------------- календарь и даты

  var calendarCursor = null;

  function maskDate(input) {
    var raw = input.value;
    var caret = input.selectionStart === null ? raw.length : input.selectionStart;
    // Сколько цифр стоит до курсора — столько же оставляем слева после маски.
    var digitsBefore = raw.slice(0, caret).replace(/\D/g, '').length;
    var digits = raw.replace(/\D/g, '').slice(0, 8);
    var value = digits.slice(0, 2);
    if (digits.length > 2) {
      value += '.' + digits.slice(2, 4);
    }
    if (digits.length > 4) {
      value += '.' + digits.slice(4, 8);
    }
    input.value = value;
    var position = 0;
    var seen = 0;
    while (position < value.length && seen < digitsBefore) {
      if (/\d/.test(value.charAt(position))) {
        seen += 1;
      }
      position += 1;
    }
    input.setSelectionRange(position, position);
  }

  function maskTime(input) {
    var digits = input.value.replace(/\D/g, '').slice(0, 4);
    var value = digits.slice(0, 2);
    if (digits.length > 2) {
      value += ':' + digits.slice(2, 4);
    }
    input.value = value;
  }

  function initMasks(root) {
    Array.prototype.forEach.call((root || document).querySelectorAll('.js-date'), function (input) {
      input.addEventListener('input', function () {
        maskDate(input);
      });
    });
    Array.prototype.forEach.call((root || document).querySelectorAll('.js-time'), function (input) {
      input.addEventListener('input', function () {
        maskTime(input);
      });
    });
  }

  function renderCalendar() {
    var grid = document.getElementById('calendar-grid');
    var title = document.getElementById('calendar-title');
    if (!grid || !title || !calendarCursor) {
      return;
    }
    var year = calendarCursor.year;
    var month = calendarCursor.month;
    title.textContent = t('month.' + (month + 1)) + ' ' + year;
    var html = '';
    for (var weekday = 0; weekday < 7; weekday++) {
      html += '<span class="calendar__weekday">' + t('weekday.' + ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'][weekday]) + '</span>';
    }
    var firstDay = new Date(year, month, 1);
    var offset = (firstDay.getDay() + 6) % 7;
    for (var blank = 0; blank < offset; blank++) {
      html += '<span class="calendar__blank"></span>';
    }
    var daysInMonth = new Date(year, month + 1, 0).getDate();
    var today = todayIso();
    for (var day = 1; day <= daysInMonth; day++) {
      var iso = year + '-' + pad(month + 1) + '-' + pad(day);
      var classes = 'calendar__day';
      if (iso === today) {
        classes += ' is-today';
      }
      if (iso > today) {
        classes += ' is-disabled';
      }
      html += '<button class="' + classes + '" type="button" data-cal-day="' + iso + '"' + (iso > today ? ' disabled' : '') + '>' + day + '</button>';
    }
    grid.innerHTML = html;
  }

  function initDatePicker() {
    var dialog = document.getElementById('date-dialog');
    var picker = document.querySelector('[data-action="open-date"]');
    if (!dialog || !picker) {
      return;
    }
    var selected = dialog.getAttribute('data-selected') || todayIso();
    var input = document.getElementById('date-input');

    picker.addEventListener('click', function () {
      selected = dialog.getAttribute('data-selected');
      input.value = fmtDate(selected);
      var parts = selected.split('-');
      calendarCursor = { year: Number(parts[0]), month: Number(parts[1]) - 1 };
      renderCalendar();
      dialog.showModal();
      input.focus();
      input.select();
    });

    document.addEventListener('click', function (event) {
      var cell = event.target.closest('[data-cal-day]');
      if (cell) {
        if (!cell.disabled) {
          window.location.href = '/day/' + fmtDate(cell.getAttribute('data-cal-day'));
        }
        return;
      }
      var action = event.target.closest('[data-action]');
      if (!action) {
        return;
      }
      if (action.getAttribute('data-action') === 'cal-today') {
        window.location.href = '/day/' + fmtDate(dialog.getAttribute('data-today') || todayIso());
        return;
      }
      if (action.getAttribute('data-action') === 'cal-prev') {
        calendarCursor.month -= 1;
        if (calendarCursor.month < 0) {
          calendarCursor.month = 11;
          calendarCursor.year -= 1;
        }
        renderCalendar();
      }
      if (action.getAttribute('data-action') === 'cal-next') {
        calendarCursor.month += 1;
        if (calendarCursor.month > 11) {
          calendarCursor.month = 0;
          calendarCursor.year += 1;
        }
        renderCalendar();
      }
      if (action.getAttribute('data-action') === 'close-dialog') {
        closeDialog(action);
      }
    });

    document.getElementById('date-form').addEventListener('submit', function (event) {
      event.preventDefault();
      var parsed = parseDate(input.value);
      if (!parsed) {
        toast(t('error.invalid_date'));
        return;
      }
      window.location.href = '/day/' + fmtDate(parsed);
    });

    input.addEventListener('input', function () {
      maskDate(input);
    });
  }

  function initFieldDatePicker() {
    var dialog = document.getElementById('field-date-dialog');
    if (!dialog) {
      return;
    }
    var grid = document.getElementById('field-calendar-grid');
    var monthSelect = document.getElementById('field-calendar-month');
    var yearSelect = document.getElementById('field-calendar-year');
    var activeInput = null;
    var cursor = null;

    for (var month = 1; month <= 12; month += 1) {
      var monthOption = document.createElement('option');
      monthOption.value = String(month - 1);
      monthOption.textContent = t('month.' + month);
      monthSelect.appendChild(monthOption);
    }
    var currentYear = new Date().getFullYear();
    for (var year = 1900; year <= currentYear + 20; year += 1) {
      var yearOption = document.createElement('option');
      yearOption.value = String(year);
      yearOption.textContent = String(year);
      yearSelect.appendChild(yearOption);
    }

    function render() {
      monthSelect.value = String(cursor.month);
      yearSelect.value = String(cursor.year);
      var html = '';
      var weekdays = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'];
      for (var index = 0; index < weekdays.length; index += 1) {
        html += '<span class="calendar__weekday">' + t('weekday.' + weekdays[index]) + '</span>';
      }
      var offset = (new Date(cursor.year, cursor.month, 1).getDay() + 6) % 7;
      for (var blank = 0; blank < offset; blank += 1) {
        html += '<span class="calendar__blank"></span>';
      }
      var days = new Date(cursor.year, cursor.month + 1, 0).getDate();
      var today = todayIso();
      for (var day = 1; day <= days; day += 1) {
        var iso = cursor.year + '-' + pad(cursor.month + 1) + '-' + pad(day);
        var classes = 'calendar__day' + (iso === today ? ' is-today' : '');
        html += '<button class="' + classes + '" type="button" data-field-day="' + iso + '">' + day + '</button>';
      }
      grid.innerHTML = html;
    }

    function open(input) {
      activeInput = input;
      var parsed = parseDate(input.value) || todayIso();
      var parts = parsed.split('-');
      cursor = { year: Number(parts[0]), month: Number(parts[1]) - 1 };
      render();
      dialog.showModal();
    }

    monthSelect.addEventListener('change', function () {
      cursor.month = Number(monthSelect.value);
      render();
    });
    yearSelect.addEventListener('change', function () {
      cursor.year = Number(yearSelect.value);
      render();
    });

    Array.prototype.forEach.call(document.querySelectorAll('.js-date'), function (input) {
      input.addEventListener('dblclick', function (event) {
        event.preventDefault();
        open(input);
      });
    });

    dialog.addEventListener('click', function (event) {
      if (event.target.closest('[data-field-close]')) {
        dialog.close();
        return;
      }
      if (event.target.closest('[data-field-today]')) {
        var now = new Date();
        cursor = { year: now.getFullYear(), month: now.getMonth() };
        render();
        return;
      }
      var cell = event.target.closest('[data-field-day]');
      if (cell && activeInput) {
        activeInput.value = fmtDate(cell.getAttribute('data-field-day'));
        dialog.close();
        activeInput.focus();
        activeInput.setSelectionRange(activeInput.value.length, activeInput.value.length);
      }
    });

    dialog.addEventListener('close', function () {
      activeInput = null;
    });
  }

  // ------------------------------------------------------------ вход/выход

  function initLogin() {
    var form = document.getElementById('login-form');
    if (!form) {
      return;
    }
    form.addEventListener('submit', function (event) {
      event.preventDefault();
      var errorNode = document.getElementById('login-error');
      var login = document.getElementById('login').value.trim();
      var password = document.getElementById('password').value;
      showError(errorNode, '');
      api('POST', '/login', { login: login, password: password })
        .then(function (data) {
          window.location.href = data.redirect || '/';
        })
        .catch(function (error) {
          showError(errorNode, error.message);
        });
    });
  }

  function initLogout() {
    document.addEventListener('click', function (event) {
      var button = event.target.closest('[data-action="logout"]');
      if (!button) {
        return;
      }
      api('POST', '/logout', {})
        .then(function (data) {
          window.location.href = data.redirect || '/login';
        })
        .catch(function (error) {
          toast(error.message);
        });
    });
  }

  // -------------------------------------------------------------- профиль

  var NUMBER_FIELDS = [
    'height_cm',
    'start_weight_kg',
    'goal_weight_kg',
    'kcal_target',
    'calorie_adjust_pct',
    'protein_g',
    'fat_g',
    'carbs_g',
    'water_ml_target',
    'glass_ml',
    'steps_target'
  ];
  var INTEGER_FIELDS = ['kcal_target', 'protein_g', 'fat_g', 'carbs_g', 'water_ml_target', 'glass_ml', 'steps_target'];

  // Белки — максимум диапазона, жиры — минимум, углеводы — остаток до 100 %.
  var MACRO_PERCENTS = {
    loss: { protein: 35, fat: 25 },
    maintain: { protein: 30, fat: 25 },
    gain: { protein: 35, fat: 20 }
  };

  function initProfile() {
    var form = document.getElementById('profile-form');
    if (!form) {
      return;
    }

    var macroFields = {
      protein: { input: form.elements['protein_g'], note: form.querySelector('[data-macro-note="protein"]'), factor: 4 },
      fat: { input: form.elements['fat_g'], note: form.querySelector('[data-macro-note="fat"]'), factor: 9 },
      carbs: { input: form.elements['carbs_g'], note: form.querySelector('[data-macro-note="carbs"]'), factor: 4 }
    };

    function updateMacroNotes() {
      var goalNode = document.getElementById('goal-type');
      var goal = goalNode ? goalNode.value : 'loss';
      var percents = MACRO_PERCENTS[goal] || MACRO_PERCENTS.loss;
      percents = {
        protein: percents.protein,
        fat: percents.fat,
        carbs: 100 - percents.protein - percents.fat
      };
      Object.keys(macroFields).forEach(function (key) {
        var note = macroFields[key].note;
        var value = Number(macroFields[key].input.value) || 0;
        if (!note) {
          return;
        }
        if (!value) {
          note.textContent = '';
          return;
        }
        note.textContent = t('profile.macro_note', {
          grams: fmtNum(value, 1),
          kcal: fmtNum(Math.round(value * macroFields[key].factor)),
          percent: fmtNum(percents[key], 1)
        });
      });
    }

    function recalcMacros() {
      var kcal = Math.round(Number((form.elements['kcal_target'] || {}).value) || 0);
      var goalNode = document.getElementById('goal-type');
      var percents = MACRO_PERCENTS[goalNode ? goalNode.value : 'loss'] || MACRO_PERCENTS.loss;
      var carbsPct = 100 - percents.protein - percents.fat;
      var grams = {
        protein: kcal > 0 ? Math.round((kcal * percents.protein) / 100 / 4) : '',
        fat: kcal > 0 ? Math.round((kcal * percents.fat) / 100 / 9) : '',
        carbs: kcal > 0 ? Math.round((kcal * carbsPct) / 100 / 4) : ''
      };
      Object.keys(macroFields).forEach(function (key) {
        if (macroFields[key].input) {
          macroFields[key].input.value = grams[key];
        }
      });
      updateMacroNotes();
    }

    var kcalField = form.elements['kcal_target'];
    if (kcalField) {
      kcalField.addEventListener('input', recalcMacros);
    }
    recalcMacros();

    var goalSelect = document.getElementById('goal-type');
    var adjustField = form.elements['calorie_adjust_pct'];

    function syncAdjustField() {
      if (!goalSelect || !adjustField) {
        return;
      }
      var maintain = goalSelect.value === 'maintain';
      adjustField.disabled = maintain;
      if (maintain) {
        adjustField.value = 0;
      } else if (!Number(adjustField.value)) {
        adjustField.value = 20;
      }
    }

    if (goalSelect) {
      goalSelect.addEventListener('change', function () {
        syncAdjustField();
        recalcMacros();
      });
      syncAdjustField();
    }

    form.addEventListener('submit', function (event) {
      event.preventDefault();
      var data = {};
      new FormData(form).forEach(function (value, key) {
        if (NUMBER_FIELDS.indexOf(key) >= 0) {
          data[key] = value === '' ? null : Number(value);
        } else {
          data[key] = value;
        }
      });
      api('PUT', '/api/profile', data)
        .then(function () {
          toast(t('profile.saved'));
          window.setTimeout(function () {
            window.location.reload();
          }, 300);
        })
        .catch(function (error) {
          toast(error.message);
        });
    });

    var autoButton = document.getElementById('auto-targets');
    if (autoButton) {
      autoButton.addEventListener('click', function () {
        // Отправляем то, что сейчас в форме: цели считаются даже без сохранения.
        var payload = {};
        ['sex', 'birth_date', 'height_cm', 'start_weight_kg', 'goal_weight_kg',
          'activity_level', 'goal_type', 'calorie_adjust_pct'].forEach(function (name) {
          var field = form.elements[name];
          if (field) {
            payload[name] = field.value;
          }
        });
        api('POST', '/api/profile/auto-targets', payload)
          .then(function (targets) {
            var names = { kcal: 'kcal_target', protein: 'protein_g', fat: 'fat_g', carbs: 'carbs_g' };
            Object.keys(names).forEach(function (key) {
              var field = form.querySelector('[name="' + names[key] + '"]');
              if (field && targets[key] !== undefined) {
                field.value = targets[key];
              }
            });
            var bmrNode = document.getElementById('profile-bmr');
            if (bmrNode && targets.bmr !== undefined) {
              bmrNode.value = targets.bmr;
            }
            var tdeeNode = document.getElementById('profile-tdee');
            if (tdeeNode && targets.tdee !== undefined) {
              tdeeNode.value = targets.tdee;
            }
            var adjustField = form.elements['calorie_adjust_pct'];
            if (adjustField && targets.adjust_pct !== undefined) {
              adjustField.value = targets.adjust_pct;
            }
            updateMacroNotes();
            toast(t('profile.auto_applied'));
          })
          .catch(function (error) {
            toast(error.message);
          });
      });
    }

    var passwordForm = document.getElementById('password-form');
    if (passwordForm) {
      passwordForm.addEventListener('submit', function (event) {
        event.preventDefault();
        var data = new FormData(passwordForm);
        api('POST', '/api/profile/password', {
          current_password: data.get('current_password'),
          new_password: data.get('new_password')
        })
          .then(function () {
            toast(t('profile.password_changed'));
            passwordForm.reset();
          })
          .catch(function (error) {
            toast(error.message);
          });
      });
    }
  }

  // ---------------------------------------------------------------- админка

  function initAdminTable() {
    var table = document.getElementById('users-table');
    if (!table) {
      return;
    }
    var tbody = table.tBodies[0];
    var emptyRow = document.getElementById('users-empty');
    var rows = Array.prototype.slice.call(tbody.querySelectorAll('tr[data-login]'));
    var filters = { login: '', name: '', role: '', status: '', created: '' };
    var sortKey = null;
    var sortDir = 1;

    function rowValue(row, key) {
      return String(row.getAttribute('data-' + key) || '');
    }

    function matches(row) {
      if (filters.login && rowValue(row, 'login').toLowerCase().indexOf(filters.login) < 0) {
        return false;
      }
      if (filters.name && rowValue(row, 'name').toLowerCase().indexOf(filters.name) < 0) {
        return false;
      }
      if (filters.role && rowValue(row, 'role') !== filters.role) {
        return false;
      }
      if (filters.status && rowValue(row, 'status') !== filters.status) {
        return false;
      }
      if (filters.created && row.getAttribute('data-created-day') !== filters.created) {
        return false;
      }
      return true;
    }

    function render() {
      var visible = 0;
      rows.forEach(function (row) {
        var show = matches(row);
        row.hidden = !show;
        if (show) {
          visible += 1;
        }
      });
      if (emptyRow) {
        emptyRow.hidden = visible > 0;
      }
      Array.prototype.forEach.call(table.querySelectorAll('[data-sort]'), function (button) {
        var key = button.getAttribute('data-sort');
        var arrow = button.querySelector('.th-sort__arrow');
        var active = key === sortKey;
        if (arrow) {
          arrow.textContent = active ? (sortDir === 1 ? '▲' : '▼') : '';
        }
        var header = button.closest('th');
        if (header) {
          header.setAttribute('aria-sort', active ? (sortDir === 1 ? 'ascending' : 'descending') : 'none');
        }
      });
    }

    function sortRows() {
      if (!sortKey) {
        return;
      }
      rows.sort(function (left, right) {
        var a = rowValue(left, sortKey);
        var b = rowValue(right, sortKey);
        var result;
        if (sortKey === 'status') {
          result = Number(a) - Number(b);
        } else if (sortKey === 'created') {
          result = a < b ? -1 : a > b ? 1 : 0;
        } else {
          result = a.localeCompare(b, undefined, { sensitivity: 'base' });
        }
        return result * sortDir;
      });
      rows.forEach(function (row) {
        tbody.insertBefore(row, emptyRow || null);
      });
    }

    Array.prototype.forEach.call(document.querySelectorAll('#users-filters [data-filter]'), function (input) {
      var key = input.getAttribute('data-filter');
      function apply() {
        var value = input.value.trim();
        if (key === 'created') {
          var parsed = parseDate(value);
          // Пока дата не введена полностью, фильтр не применяем.
          if (value && value.length < 10) {
            return;
          }
          filters.created = value ? parsed || '__invalid__' : '';
        } else {
          filters[key] = value.toLowerCase();
        }
        render();
      }
      if (key === 'created') {
        input.addEventListener('change', apply);
      } else {
        input.addEventListener('input', apply);
        input.addEventListener('change', apply);
      }
    });

    var reset = document.getElementById('users-filter-reset');
    if (reset) {
      reset.addEventListener('click', function () {
        Array.prototype.forEach.call(document.querySelectorAll('#users-filters [data-filter]'), function (input) {
          input.value = '';
        });
        filters = { login: '', name: '', role: '', status: '', created: '' };
        render();
      });
    }

    Array.prototype.forEach.call(table.querySelectorAll('[data-sort]'), function (button) {
      button.addEventListener('click', function () {
        var key = button.getAttribute('data-sort');
        if (sortKey === key) {
          sortDir = -sortDir;
        } else {
          sortKey = key;
          sortDir = 1;
        }
        sortRows();
        render();
      });
    });

    render();
  }

  function initAdmin() {
    var form = document.getElementById('create-user-form');
    if (!form) {
      return;
    }
    form.addEventListener('submit', function (event) {
      event.preventDefault();
      var data = new FormData(form);
      api('POST', '/admin/users', {
        login: data.get('login'),
        display_name: data.get('display_name'),
        password: data.get('password'),
        role: data.get('role')
      })
        .then(function () {
          toast(t('admin.user_created'));
          window.setTimeout(function () {
            window.location.reload();
          }, 300);
        })
        .catch(function (error) {
          toast(error.message);
        });
    });

    var deleteDialog = document.getElementById('delete-dialog');
    var deleteForm = document.getElementById('delete-form');
    var deletePassword = document.getElementById('delete-password');
    var deleteError = document.getElementById('delete-error');
    var deleteText = document.getElementById('delete-text');
    var pendingDeleteId = null;

    var resetDialog = document.getElementById('reset-dialog');
    var resetForm = document.getElementById('reset-form');
    var resetText = document.getElementById('reset-text');
    var resetError = document.getElementById('reset-error');
    var pendingResetId = null;
    var pendingResetLogin = '';

    var passwordDialog = document.getElementById('password-dialog');
    var passwordValue = document.getElementById('password-value');
    var passwordText = document.getElementById('password-text');
    var passwordCopy = document.getElementById('password-copy');

    [deleteDialog, resetDialog, passwordDialog].forEach(function (dialog) {
      if (!dialog) {
        return;
      }
      Array.prototype.forEach.call(dialog.querySelectorAll('[data-close]'), function (button) {
        button.addEventListener('click', function () {
          dialog.close();
        });
      });
    });

    function showPassword(login, password) {
      if (!passwordDialog) {
        return;
      }
      passwordText.textContent = t('admin.password_for', { login: login });
      passwordValue.value = password;
      passwordDialog.showModal();
      passwordValue.select();
    }

    if (deleteDialog && deleteForm) {
      deleteDialog.addEventListener('close', function () {
        pendingDeleteId = null;
      });
      deleteForm.addEventListener('submit', function (event) {
        event.preventDefault();
        if (!pendingDeleteId) {
          return;
        }
        api('POST', '/admin/users/' + pendingDeleteId + '/delete', { password: deletePassword.value })
          .then(function () {
            window.location.reload();
          })
          .catch(function (error) {
            showError(deleteError, error.message);
            deletePassword.select();
          });
      });
    }

    if (resetDialog && resetForm) {
      resetDialog.addEventListener('close', function () {
        pendingResetId = null;
        pendingResetLogin = '';
      });
      resetForm.addEventListener('submit', function (event) {
        event.preventDefault();
        if (!pendingResetId) {
          return;
        }
        api('POST', '/admin/users/' + pendingResetId + '/password', {})
          .then(function (data) {
            var login = pendingResetLogin;
            resetDialog.close();
            showPassword(login, data.password);
          })
          .catch(function (error) {
            showError(resetError, error.message);
          });
      });
    }

    if (passwordDialog) {
      passwordDialog.addEventListener('close', function () {
        passwordValue.value = '';
        passwordText.textContent = '';
      });
    }
    if (passwordCopy) {
      passwordCopy.addEventListener('click', function () {
        copyText(passwordValue.value)
          .then(function () {
            toast(t('toast.copied'));
          })
          .catch(function () {
            toast(t('toast.copy_failed'));
          });
      });
    }

    document.addEventListener('click', function (event) {
      var button = event.target.closest('[data-action]');
      if (!button) {
        return;
      }
      var action = button.getAttribute('data-action');
      var id = button.getAttribute('data-id');
      if (action === 'reset-password') {
        if (!resetDialog) {
          return;
        }
        pendingResetId = id;
        pendingResetLogin = button.getAttribute('data-login') || '';
        resetText.textContent = t('admin.reset_confirm', { login: pendingResetLogin });
        showError(resetError, '');
        resetDialog.showModal();
      } else if (action === 'toggle-user') {
        api('POST', '/admin/users/' + id + '/toggle', {})
          .then(function () {
            window.location.reload();
          })
          .catch(function (error) {
            toast(error.message);
          });
      } else if (action === 'delete-user') {
        if (!deleteDialog) {
          return;
        }
        pendingDeleteId = id;
        deleteText.textContent = t('admin.delete_confirm', { login: button.getAttribute('data-login') });
        deletePassword.value = '';
        showError(deleteError, '');
        deleteDialog.showModal();
        deletePassword.focus();
      }
    });
  }

  // ------------------------------------------------------------------ старт

  function init() {
    applyBars(document);
    initTheme();
    initCopy();
    initWater();
    initSteps();
    initWeight();
    initMeals();
    initMasks(document);
    initDatePicker();
    initFieldDatePicker();
    initLogin();
    initLogout();
    initProfile();
    initAdminTable();
    initAdmin();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
