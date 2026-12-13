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
