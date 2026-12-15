/* Shared site behaviour: appearance settings (dark mode + design theme) + snackbar. */
(function () {
  "use strict";

  var root = document.documentElement;
  var DESIGN_NAMES = {
    montserrat: "Olive Minimal",
    volkhov: "Classic Crimson"
  };
  var DEFAULT_DESIGN = "volkhov";
  var FONT_SIZES = ["small", "medium", "large"];
  var DEFAULT_FONT_SIZE = "medium";

  function store(key, value) {
    try {
      localStorage.setItem(key, value);
    } catch (error) {
      /* storage may be blocked */
    }
  }

  var THEME_MODES = ["light", "dark", "auto"];

  function readThemeMode() {
    try {
      var saved = localStorage.getItem("cce.theme");
      return THEME_MODES.indexOf(saved) >= 0 ? saved : "auto";
    } catch (error) {
      return "auto";
    }
  }

  function readFontSize() {
    try {
      var saved = localStorage.getItem("cce.fontSize");
      return FONT_SIZES.indexOf(saved) >= 0 ? saved : DEFAULT_FONT_SIZE;
    } catch (error) {
      return DEFAULT_FONT_SIZE;
    }
  }

  function effectiveTheme(mode) {
    if (mode === "light" || mode === "dark") return mode;
    return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  }

  function paintSettings() {
    var theme = readThemeMode();
    root.dataset.theme = effectiveTheme(theme);
    var design = DESIGN_NAMES[root.dataset.design] ? root.dataset.design : DEFAULT_DESIGN;
    if (root.dataset.design !== design) {
      root.dataset.design = design;
      store("cce.design", design);
    }
    var fontSize = readFontSize();
    root.dataset.fontSize = fontSize;
    document.querySelectorAll("[data-set-theme]").forEach(function (button) {
      button.setAttribute("aria-pressed", String(button.dataset.setTheme === theme));
    });
    document.querySelectorAll("[data-set-design]").forEach(function (button) {
      button.setAttribute("aria-pressed", String(button.dataset.setDesign === design));
    });
    document.querySelectorAll("[data-set-font-size]").forEach(function (button) {
      button.setAttribute("aria-pressed", String(button.dataset.setFontSize === fontSize));
    });
    var nameEl = document.getElementById("current-design-name");
    if (nameEl) {
      nameEl.textContent = DESIGN_NAMES[design] || "Classic Crimson";
    }
  }

  function setTheme(next) {
    var mode = THEME_MODES.indexOf(next) >= 0 ? next : "auto";
    root.dataset.theme = effectiveTheme(mode);
    store("cce.theme", mode);
    paintSettings();
    window.dispatchEvent(new CustomEvent("cce:theme", { detail: root.dataset.theme }));
  }

  // Auto follows the operating-system colour scheme live.
  var colorSchemeQuery = window.matchMedia("(prefers-color-scheme: dark)");
  function handleSchemeChange(event) {
    if (readThemeMode() !== "auto") return;
    root.dataset.theme = event.matches ? "dark" : "light";
    paintSettings();
    window.dispatchEvent(new CustomEvent("cce:theme", { detail: root.dataset.theme }));
  }
  if (colorSchemeQuery.addEventListener) {
    colorSchemeQuery.addEventListener("change", handleSchemeChange);
  } else if (colorSchemeQuery.addListener) {
    colorSchemeQuery.addListener(handleSchemeChange);
  }

  document.querySelectorAll("[data-set-theme]").forEach(function (button) {
    button.addEventListener("click", function () {
      setTheme(button.dataset.setTheme);
    });
  });

  document.querySelectorAll("[data-set-design]").forEach(function (button) {
    button.addEventListener("click", function () {
      root.dataset.design = button.dataset.setDesign;
      store("cce.design", button.dataset.setDesign);
      paintSettings();
    });
  });

  document.querySelectorAll("[data-set-font-size]").forEach(function (button) {
    button.addEventListener("click", function () {
      var next = FONT_SIZES.indexOf(button.dataset.setFontSize) >= 0 ? button.dataset.setFontSize : DEFAULT_FONT_SIZE;
      root.dataset.fontSize = next;
      store("cce.fontSize", next);
      paintSettings();
    });
  });

  // Settings now lives on its own /settings page; the gear is a plain link.

  // Header profile menu (logged-in): Profile / Settings / Log out in one menu.
  var userToggle = document.getElementById("user-menu-toggle");
  var userMenu = document.getElementById("user-menu");
  if (userToggle && userMenu) {
    function closeUserMenu() {
      userMenu.hidden = true;
      userToggle.setAttribute("aria-expanded", "false");
    }

    userToggle.addEventListener("click", function () {
      userMenu.hidden = !userMenu.hidden;
      userToggle.setAttribute("aria-expanded", String(!userMenu.hidden));
    });

    userMenu.addEventListener("click", function (event) {
      if (event.target.closest("a")) closeUserMenu();
    });

    document.addEventListener("click", function (event) {
      if (!userMenu.hidden && !event.target.closest(".user-menu-wrap")) closeUserMenu();
    });

    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && !userMenu.hidden) {
        closeUserMenu();
        userToggle.focus();
      }
    });
  }

  // Pre-test default language (Mock Test page): stored as cce.lang, which
  // the test screen reads as its starting language.
  function paintLang() {
    var lang = "en";
    try {
      lang = localStorage.getItem("cce.lang") === "gu" ? "gu" : "en";
    } catch (error) {
      /* storage may be blocked */
    }
    document.querySelectorAll("[data-set-lang]").forEach(function (button) {
      button.setAttribute("aria-pressed", String(button.dataset.setLang === lang));
    });
  }

  document.querySelectorAll("[data-set-lang]").forEach(function (button) {
    button.addEventListener("click", function () {
      try {
        localStorage.setItem("cce.lang", button.dataset.setLang === "gu" ? "gu" : "en");
      } catch (error) {
        /* storage may be blocked */
      }
      paintLang();
      if (window.CCE && typeof window.CCE.snackbar === "function") {
        window.CCE.snackbar("Default language saved — your next mock starts in " + (button.dataset.setLang === "gu" ? "Gujarati" : "English") + ".");
      }
    });
  });

  paintLang();

  // Blueprint card starts collapsed on small screens to save scrolling.
  document.querySelectorAll(".blueprint-details").forEach(function (details) {
    if (window.matchMedia("(max-width: 920px)").matches) {
      details.removeAttribute("open");
    }
  });

  // Password visibility toggles (eye buttons on login / signup / reset).
  document.querySelectorAll("[data-toggle-password]").forEach(function (button) {
    button.addEventListener("click", function (event) {
      event.preventDefault();
      var input = document.getElementById(button.dataset.togglePassword);
      if (!input) return;
      var show = input.type === "password";
      input.type = show ? "text" : "password";
      button.setAttribute("aria-pressed", String(show));
      var label = show ? "Hide password" : "Show password";
      button.setAttribute("aria-label", label);
      button.title = label;
      var icon = button.querySelector(".material-symbols-rounded");
      if (icon) icon.textContent = show ? "visibility_off" : "visibility";
      input.focus();
    });
  });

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
