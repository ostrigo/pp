/* Тема ставится до отрисовки: файл подключён в <head> без defer.
   Режимов два — светлый (по умолчанию) и тёмный. */
(function () {
  'use strict';

  var MODES = ['light', 'dark'];

  function stored() {
    try {
      return window.localStorage.getItem('pp-theme');
    } catch (error) {
      return null;
    }
  }

  function apply(mode) {
    var resolved = mode === 'dark' ? 'dark' : 'light';
    document.documentElement.setAttribute('data-theme', resolved);
    var meta = document.querySelector('meta[name="theme-color"]');
    if (meta) {
      meta.setAttribute('content', resolved === 'dark' ? '#0E1311' : '#F5F7F4');
    }
  }

  var saved = stored();
  apply(MODES.indexOf(saved) >= 0 ? saved : document.documentElement.getAttribute('data-theme') || 'light');

  window.ppTheme = {
    apply: apply,
    current: function () {
      return document.documentElement.getAttribute('data-theme') === 'dark' ? 'dark' : 'light';
    },
    next: function () {
      return this.current() === 'dark' ? 'light' : 'dark';
    },
    save: function (mode) {
      try {
        window.localStorage.setItem('pp-theme', mode);
      } catch (error) {
        /* приватный режим браузера — не страшно */
      }
      apply(mode);
    }
  };
})();
