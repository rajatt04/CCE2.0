/* Shared site behaviour: appearance settings (theme, palette, font) + snackbar. */
(function () {
  "use strict";

  var root = document.documentElement;
  var PALETTE_NAMES = {
    green: "Green",
    blue: "Blue",
    violet: "Violet",
    crimson: "Crimson",
    teal: "Teal"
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
    var palette = root.dataset.palette || "green";
    var font = root.dataset.font || "nunito";
    document.querySelectorAll("[data-set-theme]").forEach(function (button) {
      button.setAttribute("aria-pressed", String(button.dataset.setTheme === theme));
    });
    document.querySelectorAll("[data-set-palette]").forEach(function (button) {
      button.setAttribute("aria-pressed", String(button.dataset.setPalette === palette));
    });
    document.querySelectorAll("[data-set-font]").forEach(function (button) {
      button.setAttribute("aria-pressed", String(button.dataset.setFont === font));
    });
    var nameEl = document.getElementById("current-palette-name");
    if (nameEl) {
      nameEl.textContent = PALETTE_NAMES[palette] || "Green";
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

  document.querySelectorAll("[data-set-palette]").forEach(function (button) {
    button.addEventListener("click", function () {
      root.dataset.palette = button.dataset.setPalette;
      store("cce.palette", button.dataset.setPalette);
      paintSettings();
    });
  });

  document.querySelectorAll("[data-set-font]").forEach(function (button) {
    button.addEventListener("click", function () {
      root.dataset.font = button.dataset.setFont;
      store("cce.font", button.dataset.setFont);
      paintSettings();
    });
  });

  // Settings dropdown panel: toggle, outside-click close, Escape close.
  var toggle = document.getElementById("settings-toggle");
  var panel = document.getElementById("settings-panel");
  if (toggle && panel) {
    var wrap = toggle.closest(".settings-wrap") || panel.parentElement;

    function closePanel() {
      panel.hidden = true;
      toggle.setAttribute("aria-expanded", "false");
    }

    toggle.addEventListener("click", function () {
      var opening = panel.hidden;
      panel.hidden = !opening;
      toggle.setAttribute("aria-expanded", String(opening));
    });

    document.addEventListener("click", function (event) {
      if (!panel.hidden && wrap && !wrap.contains(event.target)) {
        closePanel();
      }
    });

    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && !panel.hidden) {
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
