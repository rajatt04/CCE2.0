/* Result & Solutions: filter the full Q&A list by outcome. */
(function () {
  "use strict";

  var filters = document.getElementById("qa-filters");
  var list = document.getElementById("qa-list");
  var empty = document.getElementById("qa-empty");
  if (!filters || !list) return;

  var cards = Array.prototype.slice.call(list.querySelectorAll(".qa-card"));

  function apply(status) {
    var shown = 0;
    cards.forEach(function (card) {
      var visible = status === "all" || card.getAttribute("data-status") === status;
      card.hidden = !visible;
      if (visible) shown += 1;
    });
    if (empty) empty.hidden = shown > 0;

    Array.prototype.forEach.call(filters.querySelectorAll(".qa-pill"), function (button) {
      var active = button.getAttribute("data-filter") === status;
      button.classList.toggle("is-active", active);
      button.setAttribute("aria-pressed", active ? "true" : "false");
    });
  }

  filters.addEventListener("click", function (event) {
    var button = event.target.closest ? event.target.closest(".qa-pill") : null;
    if (!button) return;
    apply(button.getAttribute("data-filter") || "all");
  });
})();
