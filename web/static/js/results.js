/* Result & Solutions: filter the full Q&A list by outcome and subject,
   and jump to any question from the collapsible question grid. */
(function () {
  "use strict";

  var filters = document.getElementById("qa-filters");
  var subjectFilters = document.getElementById("qa-subject-filters");
  var palette = document.getElementById("question-palette");
  var list = document.getElementById("qa-list");
  var empty = document.getElementById("qa-empty");
  if (!filters || !list) return;

  var cards = Array.prototype.slice.call(list.querySelectorAll(".qa-card"));
  var state = { status: "all", section: "all" };

  function syncPills(container, attr, value) {
    if (!container) return;
    Array.prototype.forEach.call(container.querySelectorAll(".qa-pill"), function (button) {
      var active = button.getAttribute(attr) === value;
      button.classList.toggle("is-active", active);
      button.setAttribute("aria-pressed", active ? "true" : "false");
    });
  }

  function apply() {
    var shown = 0;
    cards.forEach(function (card) {
      var statusOk = state.status === "all" || card.getAttribute("data-status") === state.status;
      var sectionOk = state.section === "all" || card.getAttribute("data-section") === state.section;
      var visible = statusOk && sectionOk;
      card.hidden = !visible;
      if (visible) shown += 1;
    });
    if (empty) empty.hidden = shown > 0;
    syncPills(filters, "data-filter", state.status);
    syncPills(subjectFilters, "data-section-filter", state.section);
  }

  filters.addEventListener("click", function (event) {
    var button = event.target.closest ? event.target.closest(".qa-pill") : null;
    if (!button) return;
    state.status = button.getAttribute("data-filter") || "all";
    apply();
  });

  if (subjectFilters) {
    subjectFilters.addEventListener("click", function (event) {
      var button = event.target.closest ? event.target.closest(".qa-pill") : null;
      if (!button) return;
      state.section = button.getAttribute("data-section-filter") || "all";
      apply();
    });
  }

  if (palette) {
    palette.addEventListener("click", function (event) {
      var cell = event.target.closest ? event.target.closest("[data-jump]") : null;
      if (!cell) return;
      event.preventDefault();
      var target = document.getElementById(cell.getAttribute("data-jump") || "");
      if (!target) return;
      state.status = "all";
      state.section = "all";
      apply();
      target.scrollIntoView({ behavior: "smooth", block: "start" });
      target.classList.remove("is-highlight");
      void target.offsetWidth;
      target.classList.add("is-highlight");
      window.setTimeout(function () {
        target.classList.remove("is-highlight");
      }, 1800);
    });
  }
})();
