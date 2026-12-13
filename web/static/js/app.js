/* Shared site behaviour: theme toggle + snackbar. */
(function () {
  "use strict";

  var root = document.documentElement;

  function currentTheme() {
    return root.dataset.theme === "dark" ? "dark" : "light";
  }

  function paintThemeButtons() {
    var dark = currentTheme() === "dark";
    document.querySelectorAll("[data-theme-toggle]").forEach(function (button) {
      button.setAttribute("aria-label", dark ? "Switch to light mode" : "Switch to dark mode");
      var icon = button.querySelector("[data-theme-icon]");
      if (icon) icon.textContent = dark ? "light_mode" : "dark_mode";
    });
  }

  document.querySelectorAll("[data-theme-toggle]").forEach(function (button) {
    button.addEventListener("click", function () {
      var next = currentTheme() === "dark" ? "light" : "dark";
      root.dataset.theme = next;
      try {
        localStorage.setItem("cce.theme", next);
      } catch (error) {
        /* storage may be blocked */
      }
      paintThemeButtons();
      window.dispatchEvent(new CustomEvent("cce:theme", { detail: next }));
    });
  });

  paintThemeButtons();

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
