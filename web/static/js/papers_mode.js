/* Mock Test hub: switch between Full Mock and Sectional Mock panels. */
(function () {
  "use strict";

  var buttons = document.querySelectorAll(".mode-card[data-mode]");
  var panels = {
    full: document.getElementById("mode-full"),
    sectional: document.getElementById("mode-sectional"),
  };
  if (!buttons.length || !panels.full || !panels.sectional) return;

  function setMode(mode) {
    Array.prototype.forEach.call(buttons, function (button) {
      var active = button.getAttribute("data-mode") === mode;
      button.classList.toggle("is-active", active);
      button.setAttribute("aria-pressed", active ? "true" : "false");
    });

    panels.full.hidden = mode !== "full";
    panels.sectional.hidden = mode !== "sectional";

    var url = new URL(window.location.href);
    if (mode === "sectional") url.searchParams.set("mode", "sectional");
    else url.searchParams.delete("mode");
    window.history.replaceState(null, "", url.pathname + url.search + url.hash);

    if (window.scrollY > 120) window.scrollTo({ top: 0, behavior: "smooth" });
  }

  Array.prototype.forEach.call(buttons, function (button) {
    button.addEventListener("click", function () {
      setMode(button.getAttribute("data-mode"));
    });
  });

  if (new URL(window.location.href).searchParams.get("mode") === "sectional") {
    setMode("sectional");
  }
})();
