/* Analysis dashboard: interactive accuracy/score timeline (no external libs). */
(function () {
  "use strict";

  var dataEl = document.getElementById("timeline-data");
  var svg = document.getElementById("timeline-chart");
  var wrap = document.getElementById("timeline-wrap");
  var tip = document.getElementById("timeline-tooltip");
  var toggle = document.getElementById("timeline-toggle");
  if (!dataEl || !svg || !wrap || !tip || !toggle) return;

  var all = [];
  try {
    all = JSON.parse(dataEl.textContent || "[]");
  } catch (error) {
    all = [];
  }

  var NS = "http://www.w3.org/2000/svg";
  var type = "full";

  function chartIsMobile() {
    try {
      return window.matchMedia("(max-width: 640px)").matches;
    } catch (error) {
      return false;
    }
  }

  function chartSize(mobile) {
    return {
      w: mobile ? 640 : 900,
      h: mobile ? 300 : 320,
      pad: {
        l: mobile ? 42 : 46,
        r: mobile ? 46 : 64,
        t: 24,
        b: mobile ? 48 : 54
      }
    };
  }

  function node(name, attrs, text) {
    var element = document.createElementNS(NS, name);
    Object.keys(attrs || {}).forEach(function (key) {
      element.setAttribute(key, attrs[key]);
    });
    if (text !== undefined && text !== null) element.textContent = text;
    return element;
  }

  function val(value) {
    var number = Number(value);
    return isFinite(number) ? number : 0;
  }

  function shortDateLabel(label) {
    var comma = String(label || "").indexOf(", ");
    return comma > 0 ? String(label).slice(0, comma) : String(label || "#?");
  }

  function scorePercent(row) {
    return val(row.total) ? (val(row.score) / val(row.total)) * 100 : 0;
  }

  function escapeHtml(value) {
    return String(value || "").replace(/[&<>"']/g, function (char) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[char];
    });
  }

  function showTip(dot, row, index, rows) {
    var delta = index === 0 ? null : val(row.accuracy) - val(rows[index - 1].accuracy);
    var lines = [
      "<strong>" + escapeHtml(row.title || "Mock") + "</strong>",
      "<span class='tip-date'>" + escapeHtml(row.label || "") + "</span>",
      "<span>Accuracy <b>" + row.accuracy + "%</b></span>",
      "<span>Score <b>" + row.score + " / " + row.total + "</b></span>"
    ];
    if (delta !== null) {
      var cls = delta >= 0 ? "up" : "down";
      lines.push(
        "<span class='" + cls + "'>" +
          (delta >= 0 ? "▲ +" : "▼ ") + Math.abs(delta).toFixed(1) + "% vs previous</span>"
      );
    }
    tip.innerHTML = lines.join("");
    tip.hidden = false;

    var wrapBox = wrap.getBoundingClientRect();
    var dotBox = dot.getBoundingClientRect();
    var left = dotBox.left - wrapBox.left + dotBox.width / 2;
    var top = dotBox.top - wrapBox.top;
    var tipWidth = tip.offsetWidth || 200;
    var tipHeight = tip.offsetHeight || 110;
    if (left + tipWidth + 8 > wrapBox.width) left = wrapBox.width - tipWidth - 8;
    if (left < 8) left = 8;
    tip.style.left = left + "px";
    tip.style.top = Math.max(0, top - tipHeight - 14) + "px";
  }

  function setToggle(next) {
    type = next;
    Array.prototype.forEach.call(toggle.querySelectorAll("button[data-type]"), function (button) {
      var active = button.getAttribute("data-type") === type;
      button.classList.toggle("is-active", active);
      button.setAttribute("aria-pressed", active ? "true" : "false");
    });
  }

  function render() {
    var mobile = chartIsMobile();
    var size = chartSize(mobile);
    var W = size.w;
    var H = size.h;
    var PAD = size.pad;
    svg.setAttribute("viewBox", "0 0 " + W + " " + H);
    svg.classList.toggle("is-mobile", mobile);

    var rows = all.filter(function (row) {
      return row.type === type;
    });
    while (svg.firstChild) svg.removeChild(svg.firstChild);

    if (!rows.length) {
      svg.appendChild(node("text", {
        x: W / 2, y: H / 2 - 8, "text-anchor": "middle", class: "chart-empty"
      }, "No " + (type === "full" ? "Full Mock" : "Sectional") + " attempts yet"));
      svg.appendChild(node("text", {
        x: W / 2, y: H / 2 + 22, "text-anchor": "middle", class: "chart-empty-sub"
      }, "Finish a mock to see your timeline"));
      return;
    }

    var innerW = W - PAD.l - PAD.r;
    var innerH = H - PAD.t - PAD.b;
    var baseY = PAD.t + innerH;
    var count = rows.length;

    function xAt(index) {
      return count === 1 ? PAD.l + innerW / 2 : PAD.l + (index / (count - 1)) * innerW;
    }
    function yAt(percent) {
      var clamped = Math.max(0, Math.min(100, val(percent)));
      return baseY - (clamped / 100) * innerH;
    }

    [0, 25, 50, 75, 100].forEach(function (tick) {
      var y = yAt(tick);
      svg.appendChild(node("line", {
        x1: PAD.l, y1: y, x2: W - PAD.r, y2: y, class: "chart-grid"
      }));
      svg.appendChild(node("text", {
        x: PAD.l - 10, y: y + 4, "text-anchor": "end", class: "chart-axis-label"
      }, tick + "%"));
    });

    function pathFor(getter) {
      return rows.map(function (row, index) {
        return (index === 0 ? "M" : "L") + xAt(index).toFixed(1) + " " + yAt(getter(row)).toFixed(1);
      }).join(" ");
    }

    var accuracyPath = pathFor(function (row) { return row.accuracy; });
    var scorePath = pathFor(scorePercent);

    if (count > 1) {
      svg.appendChild(node("path", {
        d: accuracyPath + " L" + xAt(count - 1).toFixed(1) + " " + baseY +
          " L" + xAt(0).toFixed(1) + " " + baseY + " Z",
        class: "chart-area"
      }));
    }
    svg.appendChild(node("path", { d: accuracyPath, class: "chart-line chart-line-accuracy" }));
    svg.appendChild(node("path", { d: scorePath, class: "chart-line chart-line-score" }));

    for (var i = 1; i < count; i += 1) {
      var diff = val(rows[i].accuracy) - val(rows[i - 1].accuracy);
      if (Math.abs(diff) < 0.05) continue;
      var midX = (xAt(i - 1) + xAt(i)) / 2;
      var midY = (yAt(rows[i - 1].accuracy) + yAt(rows[i].accuracy)) / 2 - 12;
      svg.appendChild(node("text", {
        x: midX, y: midY, "text-anchor": "middle",
        class: "chart-delta " + (diff >= 0 ? "up" : "down")
      }, (diff >= 0 ? "+" : "") + diff.toFixed(1) + "%"));
    }

    var stride = Math.max(1, Math.ceil(count / 6));
    rows.forEach(function (row, index) {
      if (index % stride !== 0 && index !== count - 1) return;
      var fullLabel = row.label || ("#" + (index + 1));
      var label = mobile ? shortDateLabel(fullLabel) : fullLabel;
      var anchor = "middle";
      var labelX = xAt(index);
      if (index === 0) {
        anchor = "start";
        labelX = PAD.l + 2;
      } else if (index === count - 1) {
        anchor = "end";
        labelX = W - PAD.r - 2;
      }
      svg.appendChild(node("text", {
        x: labelX, y: H - 26, "text-anchor": anchor,
        class: "chart-x-label" + (mobile ? " is-mobile" : "")
      }, label));
    });

    rows.forEach(function (row, index) {
      var group = node("g", {
        class: "chart-point-group", tabindex: "0", role: "button",
        "aria-label": row.title + ", accuracy " + row.accuracy + " percent, score " + row.score + " out of " + row.total
      });
      group.appendChild(node("circle", {
        cx: xAt(index), cy: yAt(row.accuracy), r: 12, class: "chart-hit"
      }));
      var dot = node("circle", {
        cx: xAt(index), cy: yAt(row.accuracy), r: 5, class: "chart-dot accuracy"
      });
      group.appendChild(dot);
      group.appendChild(node("circle", {
        cx: xAt(index), cy: yAt(scorePercent(row)), r: 4, class: "chart-dot score"
      }));

      function show() { showTip(dot, row, index, rows); }
      function hide() { tip.hidden = true; }
      group.addEventListener("mouseenter", show);
      group.addEventListener("mousemove", show);
      group.addEventListener("mouseleave", hide);
      group.addEventListener("focus", show);
      group.addEventListener("blur", hide);
      group.addEventListener("click", show);
      svg.appendChild(group);
    });
  }

  toggle.addEventListener("click", function (event) {
    var button = event.target.closest ? event.target.closest("button[data-type]") : null;
    if (!button) return;
    tip.hidden = true;
    setToggle(button.getAttribute("data-type") || "full");
    render();
  });

  var resizeTimer = null;
  window.addEventListener("resize", function () {
    if (resizeTimer) window.clearTimeout(resizeTimer);
    resizeTimer = window.setTimeout(function () {
      resizeTimer = null;
      tip.hidden = true;
      render();
    }, 120);
  });

  var hasFull = all.some(function (row) { return row.type === "full"; });
  var hasSectional = all.some(function (row) { return row.type === "sectional"; });
  if (!hasFull && hasSectional) setToggle("sectional");
  render();
})();
