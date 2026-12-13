/* Shared site behaviour: appearance settings (dark mode + design theme) + snackbar. */
(function () {
  "use strict";

  var root = document.documentElement;
  var DESIGN_NAMES = {
    official: "Official",
    britney: "Britney",
    montserrat: "Montserrat",
    pretendard: "Pretendard",
    teko: "Teko",
    volkhov: "Volkhov"
  };

  function store(key, value) {
    try {
      localStorage.setItem(key, value);
    } catch (error) {
      /* storage may be blocked */
    }
  }

  function paintSettings() {
    var theme = root.dataset.theme === "dark" ? "dark" : "light";
    var design = root.dataset.design || "official";
    document.querySelectorAll("[data-set-theme]").forEach(function (button) {
      button.setAttribute("aria-pressed", String(button.dataset.setTheme === theme));
    });
    document.querySelectorAll("[data-set-design]").forEach(function (button) {
      button.setAttribute("aria-pressed", String(button.dataset.setDesign === design));
    });
    var nameEl = document.getElementById("current-design-name");
    if (nameEl) {
      nameEl.textContent = DESIGN_NAMES[design] || "Official";
    }
  }

  function setTheme(next) {
    root.dataset.theme = next;
    store("cce.theme", next);
    paintSettings();
    window.dispatchEvent(new CustomEvent("cce:theme", { detail: next }));
  }

  document.querySelectorAll("[data-set-theme]").forEach(function (button) {
    button.addEventListener("click", function () {
      setTheme(button.dataset.setTheme === "dark" ? "dark" : "light");
    });
  });

  document.querySelectorAll("[data-set-design]").forEach(function (button) {
    button.addEventListener("click", function () {
      root.dataset.design = button.dataset.setDesign;
      store("cce.design", button.dataset.setDesign);
      paintSettings();
    });
  });

  // Settings dialog: open/close, overlay-click close, Escape close.
  var toggle = document.getElementById("settings-toggle");
  var overlay = document.getElementById("settings-panel");
  var closeBtn = document.getElementById("settings-close");
  if (toggle && overlay) {
    function closePanel() {
      overlay.hidden = true;
      toggle.setAttribute("aria-expanded", "false");
    }

    toggle.addEventListener("click", function () {
      overlay.hidden = !overlay.hidden;
      toggle.setAttribute("aria-expanded", String(!overlay.hidden));
      if (!overlay.hidden && closeBtn) closeBtn.focus();
    });

    if (closeBtn) {
      closeBtn.addEventListener("click", closePanel);
    }

    overlay.addEventListener("click", function (event) {
      if (event.target === overlay) closePanel();
    });

    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && !overlay.hidden) {
        closePanel();
        toggle.focus();
      }
    });
  }

  paintSettings();

  var snackbar = document.getElementById("snackbar");
  var snackTimer = null;

  window.CCE = window.CCE || {};
  window.CCE.snackbar = function (message, duration) {
    if (!snackbar) return;
    snackbar.textContent = message;
    snackbar.classList.add("is-visible");
    clearTimeout(snackTimer);
    snackTimer = setTimeout(function () {
      snackbar.classList.remove("is-visible");
    }, duration || 2600);
  };
})();
