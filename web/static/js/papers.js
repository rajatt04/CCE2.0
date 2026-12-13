/* Papers library: fetch summaries from the API and render the grid. */
(function () {
  "use strict";

  var grid = document.getElementById("papers-grid");
  var count = document.getElementById("papers-count");
  var empty = document.getElementById("papers-empty");
  var search = document.getElementById("paper-search");
  var randomButton = document.getElementById("random-paper");

  if (!grid) return;

  var all = [];
  var durationSeconds = 7200;

  function formatDuration(seconds) {
    var minutes = Math.round((Number(seconds) || 7200) / 60);
    if (minutes % 60 === 0) {
      var hours = minutes / 60;
      return hours + (hours === 1 ? " hour" : " hours");
    }
    return minutes + " minutes";
  }

  function pad(number) {
    return String(number).padStart(2, "0");
  }

  function icon(name) {
    var span = document.createElement("span");
    span.className = "material-symbols-rounded";
    span.setAttribute("aria-hidden", "true");
    span.textContent = name;
    return span;
  }

  function metaItem(iconName, text, title) {
    var span = document.createElement("span");
    if (title) span.title = title;
    span.appendChild(icon(iconName));
    span.appendChild(document.createTextNode(text));
    return span;
  }

  function renderCard(paper) {
    var card = document.createElement("article");
    card.className = "card paper-card";

    var top = document.createElement("div");
    top.className = "paper-card-top";

    var number = document.createElement("span");
    number.className = "paper-number";
    number.textContent = pad(paper.paper);
    top.appendChild(number);

    if (paper.bilingual_questions > 0) {
      var chip = document.createElement("span");
      chip.className = "chip tonal";
      chip.appendChild(icon("translate"));
      chip.appendChild(document.createTextNode(paper.bilingual_questions + " bilingual"));
      top.appendChild(chip);
    }

    card.appendChild(top);

    var heading = document.createElement("div");
    var title = document.createElement("h3");
    title.textContent = "Paper " + pad(paper.paper);
    var sub = document.createElement("p");
    sub.className = "paper-sub";
    sub.textContent = paper.total_questions + " questions · " + paper.total_marks + " marks";
    heading.appendChild(title);
    heading.appendChild(sub);
    card.appendChild(heading);

    var meta = document.createElement("div");
    meta.className = "paper-meta";
    meta.appendChild(metaItem("schedule", formatDuration(durationSeconds), "Time allowed"));
    meta.appendChild(metaItem("translate", paper.bilingual_questions + " bilingual", "Questions available in English and Gujarati"));
    if (paper.image_count > 0) {
      meta.appendChild(metaItem("image", paper.image_count + " diagrams", "Image-based questions"));
    }
    if (paper.ignored_questions > 0) {
      meta.appendChild(metaItem("info", paper.ignored_questions + " not scored", "Officially ignored questions"));
    }
    card.appendChild(meta);

    var link = document.createElement("a");
    link.className = "btn filled";
    link.href = "/paper/" + paper.paper;
    link.appendChild(document.createTextNode("Start test"));
    link.appendChild(icon("arrow_forward"));
    card.appendChild(link);

    return card;
  }

  function draw(list) {
    grid.innerHTML = "";
    list.forEach(function (paper) {
      grid.appendChild(renderCard(paper));
    });
    empty.hidden = list.length > 0;
    if (all.length) {
      count.textContent =
        list.length === all.length
          ? all.length + " papers available"
          : "Showing " + list.length + " of " + all.length + " papers";
    }
  }

  function applyFilter() {
    var term = (search.value || "").trim();
    if (!term) {
      draw(all);
      return;
    }
    var list = all.filter(function (paper) {
      return String(paper.paper).indexOf(term) !== -1 || pad(paper.paper).indexOf(term) !== -1;
    });
    draw(list);
  }

  function failed(message) {
    count.textContent = message;
    grid.innerHTML = "";
    empty.hidden = false;
  }

  fetch("/api/papers", { headers: { Accept: "application/json" } })
    .then(function (response) {
      if (!response.ok) throw new Error("HTTP " + response.status);
      return response.json();
    })
    .then(function (data) {
      all = data.papers || [];
      durationSeconds = data.durationSeconds || 7200;
      draw(all);
    })
    .catch(function () {
      failed("Could not load the paper library. Is the server connected to MongoDB?");
    });

  if (search) {
    search.addEventListener("input", applyFilter);
  }

  if (randomButton) {
    randomButton.addEventListener("click", function () {
      if (!all.length) return;
      var paper = all[Math.floor(Math.random() * all.length)];
      window.location.href = "/paper/" + paper.paper;
    });
  }
})();
