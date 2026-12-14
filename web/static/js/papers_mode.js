/* Mock Test hub: mode switch + sectional question-count setup. */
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

  // --- Sectional setup dialog -------------------------------------------
  var dialog = document.getElementById("section-setup-dialog");
  var cards = document.querySelectorAll(".sectional-card[data-section]");
  var countInput = document.getElementById("section-question-count");
  var presets = document.getElementById("section-count-presets");
  var preview = document.getElementById("section-time-preview");
  var sectionLabel = document.getElementById("section-setup-section");
  var startButton = document.getElementById("section-setup-start");
  var cancelButton = document.getElementById("section-setup-cancel");
  var closeButton = document.getElementById("section-setup-close");
  if (!dialog || !countInput || !presets || !preview) return;

  var currentSection = "";
  var maxQuestions = 60;

  // Official CCE pace: 150 marks in 120 minutes => 0.8 minute per mark.
  function minutesFor(count) {
    return Math.max(5, Math.round((Number(count) * 120) / 150));
  }

  function plural(count, word) {
    return word + (count === 1 ? "" : "s");
  }

  function refresh() {
    var value = parseInt(countInput.value, 10);
    if (!isFinite(value) || value < 1) value = 1;
    if (value > maxQuestions) value = maxQuestions;
    countInput.value = value;
    countInput.max = String(maxQuestions);

    var minutes = minutesFor(value);
    preview.textContent =
      value + " " + plural(value, "question") + " → " + minutes + " " + plural(minutes, "minute") + " at official exam pace";

    Array.prototype.forEach.call(presets.querySelectorAll("button[data-count]"), function (chip) {
      var n = Number(chip.getAttribute("data-count"));
      chip.disabled = n > maxQuestions;
      chip.classList.toggle("is-active", n === value);
    });
  }

  function openFor(card) {
    currentSection = card.getAttribute("data-section") || "";
    var preferred = Number(card.getAttribute("data-default")) || 15;
    maxQuestions = Number(card.getAttribute("data-max")) || preferred;
    sectionLabel.textContent = currentSection;
    countInput.value = String(Math.min(preferred, maxQuestions));
    refresh();
    if (dialog.showModal) dialog.showModal();
    else dialog.setAttribute("open", "");
  }

  Array.prototype.forEach.call(cards, function (card) {
    card.addEventListener("click", function () {
      openFor(card);
    });
  });

  countInput.addEventListener("input", refresh);

  presets.addEventListener("click", function (event) {
    var chip = event.target.closest ? event.target.closest("button[data-count]") : null;
    if (!chip || chip.disabled) return;
    countInput.value = chip.getAttribute("data-count");
    refresh();
  });

  function closeDialog() {
    if (dialog.close) dialog.close();
    else dialog.removeAttribute("open");
  }
  if (cancelButton) cancelButton.addEventListener("click", closeDialog);
  if (closeButton) closeButton.addEventListener("click", closeDialog);
  dialog.addEventListener("click", function (event) {
    if (event.target === dialog) closeDialog();
  });

  if (startButton) {
    startButton.addEventListener("click", function () {
      if (!currentSection) return;
      refresh();
      var count = parseInt(countInput.value, 10) || 1;
      window.location.href =
        "/mock?section=" + encodeURIComponent(currentSection) + "&count=" + count;
    });
  }

  // Analysis deep-link: /papers?mode=sectional&section=<name> opens that setup.
  var wantedSection = new URL(window.location.href).searchParams.get("section");
  if (wantedSection) {
    var match = Array.prototype.find.call(cards, function (card) {
      return card.getAttribute("data-section") === wantedSection;
    });
    if (match) openFor(match);
  }
})();
