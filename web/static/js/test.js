/* CCE 2.0 test player: timer, palette, bilingual rendering, scoring, review. */
(function () {
  "use strict";

  var body = document.body;
  var isMock = body.dataset.mock === "1";
  var isCa = body.dataset.ca === "1";
  var sectionName = body.dataset.section || "";
  var questionCount = body.dataset.count || "";
  var isSectional = isMock && !!sectionName && !isCa;
  var paperNumber = Number(body.dataset.paper || 0);
  if (!isMock && !paperNumber) return;
  var paperLabel = isCa
    ? "CA Latest Mock"
    : (isSectional
      ? sectionName + " Sectional Mock"
      : (isMock ? "Full Mock" : "Paper " + paperNumber));
  var apiBase = isCa
    ? "/api/ca-mock?count=" + encodeURIComponent(questionCount)
    : (isSectional
      ? "/api/mock?section=" + encodeURIComponent(sectionName) + "&count=" + encodeURIComponent(questionCount)
      : (isMock ? "/api/mock" : "/api/papers/" + paperNumber));
  var submitBase = isCa
    ? "/api/ca-mock/submit"
    : (isSectional
      ? "/api/mock/submit?section=" + encodeURIComponent(sectionName)
      : (isMock ? "/api/mock/submit" : apiBase + "/submit"));

  var el = {
    loading: document.getElementById("loading-state"),
    error: document.getElementById("error-state"),
    errorMessage: document.getElementById("error-message"),
    shell: document.getElementById("test-shell"),
    result: document.getElementById("result-screen"),
    progress: document.getElementById("test-progress-bar"),
    timer: document.getElementById("timer"),
    timerText: document.getElementById("timer-text"),
    langToggle: document.getElementById("lang-toggle"),
    paletteToggle: document.getElementById("palette-toggle"),
    palettePane: document.getElementById("palette-pane"),
    paletteClose: document.getElementById("palette-close"),
    paletteScrim: document.getElementById("palette-scrim"),
    submitTop: document.getElementById("submit-top"),
    submitSide: document.getElementById("submit-side"),
    dialog: document.getElementById("submit-dialog"),
    dialogAnswered: document.getElementById("dialog-answered"),
    dialogUnanswered: document.getElementById("dialog-unattempted"),
    dialogMarked: document.getElementById("dialog-marked"),
    dialogCancel: document.getElementById("dialog-cancel"),
    dialogConfirm: document.getElementById("dialog-confirm"),
    section: document.getElementById("question-section"),
    counter: document.getElementById("question-counter"),
    scoredChip: document.getElementById("question-scored-chip"),
    langChip: document.getElementById("question-lang-chip"),
    note: document.getElementById("question-note"),
    stem: document.getElementById("question-stem"),
    images: document.getElementById("question-images"),
    options: document.getElementById("options"),
    prev: document.getElementById("btn-prev"),
    mark: document.getElementById("btn-mark"),
    markLabel: document.getElementById("mark-label"),
    clear: document.getElementById("btn-clear"),
    next: document.getElementById("btn-next"),
    palette: document.getElementById("palette"),
    countAnswered: document.getElementById("count-answered"),
    countMarked: document.getElementById("count-marked"),
    countUnanswered: document.getElementById("count-unanswered"),
    resultScore: document.getElementById("result-score"),
    resultTotal: document.getElementById("result-total"),
    scoreRing: document.getElementById("score-ring"),
    resultHeadline: document.getElementById("result-headline"),
    resultSubline: document.getElementById("result-subline"),
    resultStats: document.getElementById("result-stats"),
    resultSections: document.getElementById("result-sections"),
    resultReview: document.getElementById("result-review"),
    retake: document.getElementById("retake"),
    snackbar: document.getElementById("snackbar")
  };

  var state = {
    paper: null,
    questions: [],
    index: 0,
    answers: {},
    marked: {},
    visited: {},
    lang: readLang(),
    remaining: 0,
    deadline: 0,
    timerId: null,
    submitted: false,
    submitting: false,
    result: null,
    paletteButtons: []
  };

  function readLang() {
    try {
      return localStorage.getItem("cce.lang") === "gu" ? "gu" : "en";
    } catch (error) {
      return "en";
    }
  }

  function snack(message) {
    if (window.CCE && typeof window.CCE.snackbar === "function") {
      window.CCE.snackbar(message);
      return;
    }
    if (!el.snackbar) return;
    el.snackbar.textContent = message;
    el.snackbar.classList.add("is-visible");
    setTimeout(function () {
      el.snackbar.classList.remove("is-visible");
    }, 2400);
  }

  function icon(name, className) {
    var span = document.createElement("span");
    span.className = "material-symbols-rounded" + (className ? " " + className : "");
    span.setAttribute("aria-hidden", "true");
    span.textContent = name;
    return span;
  }

  function hasImages(groups) {
    return Array.isArray(groups) && groups.some(function (group) {
      return Array.isArray(group) && group.length > 0;
    });
  }

  function textLang(text) {
    return /[\u0A80-\u0AFF]/.test(text || "") ? "gu" : "en";
  }

  function questionView(question) {
    var hasGujaratiStem =
      typeof question.question_gu === "string" && question.question_gu.trim() !== "";
    var useGujarati = state.lang === "gu" && hasGujaratiStem;
    var options = question.options || [];
    if (useGujarati && Array.isArray(question.options_gu) && question.options_gu.length) {
      options = question.options_gu;
    }
    var optionImages = useGujarati ? question.option_images_gu : question.option_images;

    if (useGujarati && hasImages(question.option_images_gu)) {
      optionImages = question.option_images_gu;
    } else if (useGujarati && hasImages(question.option_images)) {
      optionImages = question.option_images;
    }

    var stemImages = useGujarati ? question.question_images_gu : question.question_images;
    if (!Array.isArray(stemImages) || stemImages.length === 0) {
      stemImages = question.question_images || [];
    }

    return {
      stem: useGujarati ? question.question_gu : question.question,
      stemImages: stemImages || [],
      options: options || [],
      optionImages: optionImages || []
    };
  }

  function letter(index) {
    return "ABCD".charAt(index);
  }

  function currentQuestion() {
    return state.questions[state.index];
  }

  function isIgnored(question) {
    return question.status === "ignored";
  }

  function answeredCount() {
    return Object.keys(state.answers).length;
  }

  function markedCount() {
    return Object.keys(state.marked).length;
  }

  // -------------------------------------------------------------------------
  // Render question
  // -------------------------------------------------------------------------

  function renderQuestion() {
    var question = currentQuestion();
    if (!question) return;
    var view = questionView(question);
    var selected = state.answers[question.question_id];

    el.section.textContent = question.sectionName || question.section || "Question";
    el.counter.textContent = "Question " + question.number + " of " + state.questions.length;
    el.scoredChip.hidden = !isIgnored(question);

    var languages = question.languages || [];
    if (languages.length === 1) {
      el.langChip.hidden = false;
      el.langChip.textContent = languages[0] === "gu" ? "ગુજરાતી only" : "English only";
      el.langChip.lang = languages[0] === "gu" ? "gu" : "en";
    } else {
      el.langChip.hidden = true;
      el.langChip.textContent = "";
    }

    if (isIgnored(question)) {
      el.note.hidden = false;
      var note = (question.note || "").trim();
      el.note.textContent = note
        ? note + " This question is not scored."
        : "This question was officially ignored, so it is shown for completeness but not scored.";
    } else {
      el.note.hidden = true;
      el.note.textContent = "";
    }

    el.stem.textContent = view.stem || "";
    el.stem.lang = textLang(view.stem);
    el.stem.hidden = !view.stem;

    el.images.innerHTML = "";
    (view.stemImages || []).forEach(function (url) {
      var img = document.createElement("img");
      img.src = url;
      img.alt = "Question diagram";
      img.loading = "lazy";
      el.images.appendChild(img);
    });

    el.options.innerHTML = "";
    (view.options || []).forEach(function (text, index) {
      el.options.appendChild(buildOption(question, text, (view.optionImages || [])[index] || [], index, selected === index));
    });

    var marked = Boolean(state.marked[question.question_id]);
    el.mark.classList.toggle("is-marked", marked);
    el.markLabel.textContent = marked ? "Unmark review" : "Mark for review";
    el.mark.querySelector(".material-symbols-rounded").textContent = marked ? "bookmark_added" : "bookmark";

    el.prev.disabled = state.index === 0;
    el.next.innerHTML = "";
    if (state.index === state.questions.length - 1) {
      el.next.appendChild(document.createTextNode("Review & submit"));
      el.next.appendChild(icon("done_all"));
    } else {
      el.next.appendChild(document.createTextNode("Save & next"));
      el.next.appendChild(icon("arrow_forward"));
    }

    el.clear.disabled = isIgnored(question) || selected === undefined;
    updatePalette();
    updateCounts();
  }

  function buildOption(question, text, images, index, selected) {
    var button = document.createElement("button");
    button.type = "button";
    button.className = "option-row";
    button.setAttribute("role", "radio");
    button.setAttribute("aria-checked", selected ? "true" : "false");
    button.disabled = isIgnored(question);
    button.dataset.index = String(index);

    var badge = document.createElement("span");
    badge.className = "option-letter";
    badge.textContent = letter(index);
    button.appendChild(badge);

    var content = document.createElement("span");
    content.className = "option-body";

    if (text) {
      var textSpan = document.createElement("span");
      textSpan.textContent = text;
      textSpan.lang = textLang(text);
      content.appendChild(textSpan);
    }

    (images || []).forEach(function (url) {
      var img = document.createElement("img");
      img.src = url;
      img.alt = "Option " + letter(index) + " diagram";
      img.loading = "lazy";
      content.appendChild(img);
    });

    button.appendChild(content);

    button.addEventListener("click", function () {
      chooseOption(index);
    });

    return button;
  }

  function refreshOptionStates() {
    var question = currentQuestion();
    var selected = state.answers[question.question_id];
    Array.prototype.forEach.call(el.options.children, function (button) {
      var index = Number(button.dataset.index);
      button.setAttribute("aria-checked", selected === index ? "true" : "false");
    });
    el.clear.disabled = isIgnored(question) || selected === undefined;
  }

  function chooseOption(index) {
    var question = currentQuestion();
    if (isIgnored(question)) return;
    state.answers[question.question_id] = index;
    state.visited[question.question_id] = true;
    refreshOptionStates();
    updatePalette();
    updateCounts();
  }

  function clearAnswer() {
    var question = currentQuestion();
    if (isIgnored(question)) return;
    delete state.answers[question.question_id];
    refreshOptionStates();
    updatePalette();
    updateCounts();
    snack("Answer cleared");
  }

  function toggleMark() {
    var question = currentQuestion();
    var qid = question.question_id;
    if (state.marked[qid]) {
      delete state.marked[qid];
    } else {
      state.marked[qid] = true;
    }
    state.visited[qid] = true;
    renderQuestion();
    snack(state.marked[qid] ? "Marked for review" : "Review mark removed");
  }

  function goTo(index) {
    if (index < 0 || index >= state.questions.length) return;
    state.visited[currentQuestion().question_id] = true;
    state.index = index;
    closePalette();
    renderQuestion();
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  function nextQuestion() {
    if (state.index === state.questions.length - 1) {
      openSubmitDialog();
      return;
    }
    goTo(state.index + 1);
  }

  // -------------------------------------------------------------------------
  // Palette
  // -------------------------------------------------------------------------

  function buildPalette() {
    el.palette.innerHTML = "";
    state.paletteButtons = [];

    var order = [];
    var groups = {};
    state.questions.forEach(function (question, index) {
      var name = question.sectionName || question.section || "Questions";
      if (!groups[name]) {
        groups[name] = [];
        order.push(name);
      }
      groups[name].push({ question: question, index: index });
    });

    order.forEach(function (name) {
      var section = document.createElement("div");
      section.className = "palette-section";

      var heading = document.createElement("h3");
      heading.textContent = name;
      section.appendChild(heading);

      var grid = document.createElement("div");
      grid.className = "palette-grid";

      groups[name].forEach(function (entry) {
        var button = document.createElement("button");
        button.type = "button";
        button.className = "palette-btn";
        button.textContent = String(entry.question.number);
        button.setAttribute(
          "aria-label",
          "Question " + entry.question.number + ", " + name
        );
        button.addEventListener("click", function () {
          goTo(entry.index);
        });
        grid.appendChild(button);
        state.paletteButtons.push({ button: button, index: entry.index, question: entry.question });
      });

      section.appendChild(grid);
      el.palette.appendChild(section);
    });
  }

  function updatePalette() {
    state.paletteButtons.forEach(function (entry) {
      var question = entry.question;
      var qid = question.question_id;
      entry.button.classList.toggle("is-current", entry.index === state.index);
      entry.button.classList.toggle("is-answered", state.answers[qid] !== undefined);
      entry.button.classList.toggle("is-marked", Boolean(state.marked[qid]));
      entry.button.classList.toggle("is-ignored", isIgnored(question));
    });

    if (el.progress) {
      var total = state.questions.length || 1;
      el.progress.style.width = (answeredCount() * 100) / total + "%";
    }
  }

  function updateCounts() {
    var answered = answeredCount();
    var total = state.questions.length;
    el.countAnswered.textContent = String(answered);
    el.countMarked.textContent = String(markedCount());
    el.countUnanswered.textContent = String(Math.max(0, total - answered));
  }

  function openPalette() {
    el.palettePane.classList.add("is-open");
    el.paletteScrim.hidden = false;
    el.paletteToggle.setAttribute("aria-expanded", "true");
  }

  function closePalette() {
    el.palettePane.classList.remove("is-open");
    el.paletteScrim.hidden = true;
    el.paletteToggle.setAttribute("aria-expanded", "false");
  }

  // -------------------------------------------------------------------------
  // Timer
  // -------------------------------------------------------------------------

  function pad(value) {
    return String(value).padStart(2, "0");
  }

  function formatTime(seconds) {
    var hours = Math.floor(seconds / 3600);
    var minutes = Math.floor((seconds % 3600) / 60);
    var secs = seconds % 60;
    return pad(hours) + ":" + pad(minutes) + ":" + pad(secs);
  }

  function startTimer() {
    state.deadline = Date.now() + state.remaining * 1000;
    tick();
    state.timerId = window.setInterval(tick, 1000);
  }

  function tick() {
    var left = Math.max(0, Math.round((state.deadline - Date.now()) / 1000));
    state.remaining = left;
    el.timerText.textContent = formatTime(left);
    el.timer.classList.toggle("is-warning", left <= 300);
    el.timer.title = "Time remaining: " + formatTime(left);
    if (left <= 0) {
      window.clearInterval(state.timerId);
      if (!state.submitted && !state.submitting) {
        snack("Time is up — submitting your paper…");
        submitPaper(true);
      }
    }
  }

  // -------------------------------------------------------------------------
  // Language
  // -------------------------------------------------------------------------

  function paintLangToggle() {
    Array.prototype.forEach.call(el.langToggle.querySelectorAll("button"), function (button) {
      button.setAttribute("aria-pressed", button.dataset.lang === state.lang ? "true" : "false");
    });
  }

  function setLang(lang) {
    state.lang = lang === "gu" ? "gu" : "en";
    try {
      localStorage.setItem("cce.lang", state.lang);
    } catch (error) {
      /* ignore */
    }
    paintLangToggle();
    if (state.submitted && state.result) {
      renderResult(state.result, true);
    } else if (state.questions.length) {
      renderQuestion();
    }
  }

  // -------------------------------------------------------------------------
  // Submit + result
  // -------------------------------------------------------------------------

  function openSubmitDialog() {
    if (state.submitted || state.submitting) return;
    el.dialogAnswered.textContent = String(answeredCount());
    el.dialogUnanswered.textContent = String(Math.max(0, state.questions.length - answeredCount()));
    el.dialogMarked.textContent = String(markedCount());
    if (typeof el.dialog.showModal === "function") {
      el.dialog.showModal();
    } else {
      el.dialog.setAttribute("open", "");
    }
  }

  function closeSubmitDialog() {
    if (typeof el.dialog.close === "function") {
      el.dialog.close();
    } else {
      el.dialog.removeAttribute("open");
    }
  }

  function submitPaper(auto) {
    if (state.submitted || state.submitting) return;
    state.submitting = true;
    closeSubmitDialog();
    el.submitTop.disabled = true;
    el.submitSide.disabled = true;

    var payload = {
      answers: state.answers,
      marked: Object.keys(state.marked),
      elapsed_seconds: Math.max(0, (state.paper.durationSeconds || 0) - state.remaining),
      question_ids: state.questions.map(function (q) { return q.question_id; })
    };

    fetch(submitBase, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify(payload)
    })
      .then(function (response) {
        if (!response.ok) throw new Error("HTTP " + response.status);
        return response.json();
      })
      .then(function (data) {
        state.submitted = true;
        state.submitting = false;
        window.clearInterval(state.timerId);
        renderResult(data, false);
        if (auto) snack("Time is up — paper submitted");
      })
      .catch(function () {
        state.submitting = false;
        el.submitTop.disabled = false;
        el.submitSide.disabled = false;
        snack("Could not submit right now. Please try again.");
      });
  }

  function renderResult(data, keepScroll) {
    var result = data.result;
    state.result = data;

    el.shell.hidden = true;
    el.result.hidden = false;
    document.title = paperLabel + " result — CCE 2.0";
    if (!keepScroll) window.scrollTo({ top: 0, behavior: "smooth" });

    el.resultScore.textContent = String(result.score);
    el.resultTotal.textContent = String(result.total);
    el.resultTotal.parentElement.setAttribute("aria-label", result.score + " out of " + result.total);

    var percentage = result.total ? (result.correct * 100) / result.total : 0;
    el.scoreRing.style.setProperty("--pct", String(Math.round(percentage)));

    var headline = paperLabel + " submitted";
    var scorePercentage = result.total ? (result.score * 100) / result.total : 0;
    if (scorePercentage >= 60) headline = "Excellent work on " + paperLabel;
    else if (scorePercentage >= 35) headline = "Good effort on " + paperLabel;
    else if (result.attempted > 0) headline = "Keep practising — " + paperLabel + " done";
    el.resultHeadline.textContent = headline;
    el.resultSubline.textContent =
      "You scored " + result.score + " out of " + result.total + " · " +
      result.correct + " correct from " + result.attempted + " attempted (" +
      result.accuracy + "% accuracy)." +
      (state.paper && state.paper.ignoredQuestions
        ? " " + state.paper.ignoredQuestions + " ignored question" +
          (state.paper.ignoredQuestions === 1 ? " is" : "s are") + " excluded."
        : "");

    el.resultStats.innerHTML = "";
    [
      { label: "Correct", value: result.correct, tone: "correct" },
      { label: "Wrong", value: result.wrong, tone: "wrong" },
      { label: "Unattempted", value: result.unattempted, tone: "muted" },
      { label: "Accuracy", value: result.accuracy + "%", tone: "" }
    ].forEach(function (item) {
      var card = document.createElement("div");
      card.className = "result-stat " + item.tone;
      var label = document.createElement("span");
      label.textContent = item.label;
      var value = document.createElement("strong");
      value.textContent = String(item.value);
      card.appendChild(label);
      card.appendChild(value);
      el.resultStats.appendChild(card);
    });

    el.resultSections.innerHTML = "";
    (result.sections || []).forEach(function (section) {
      var row = document.createElement("div");
      row.className = "section-row";

      var head = document.createElement("div");
      head.className = "section-row-head";
      var name = document.createElement("span");
      name.textContent = section.name;
      var score = document.createElement("strong");
      score.textContent = section.correct + " / " + section.total;
      head.appendChild(name);
      head.appendChild(score);

      var meter = document.createElement("div");
      meter.className = "meter";
      var fill = document.createElement("span");
      fill.style.setProperty(
        "--value",
        (section.total ? (section.correct * 100) / section.total : 0).toFixed(1) + "%"
      );
      meter.appendChild(fill);

      var detail = document.createElement("div");
      detail.className = "paper-sub";
      detail.textContent =
        section.wrong + " wrong · " + section.unattempted + " unattempted";

      row.appendChild(head);
      row.appendChild(meter);
      row.appendChild(detail);
      el.resultSections.appendChild(row);
    });

    buildReview(data);

    el.retake.onclick = function () {
      window.location.reload();
    };
  }

  function optionText(question, index) {
    var view = questionView(question);
    var text = (view.options || [])[index];
    if (text) return text;
    return "Image option";
  }

  function shorten(text, limit) {
    var clean = String(text || "").replace(/\s+/g, " ").trim();
    if (clean.length <= limit) return clean;
    return clean.slice(0, limit - 1).trimEnd() + "…";
  }

  function buildReview(data) {
    el.resultReview.innerHTML = "";

    var groups = {};
    var order = [];
    state.questions.forEach(function (question) {
      var name = question.sectionName || question.section || "Questions";
      if (!groups[name]) {
        groups[name] = [];
        order.push(name);
      }
      groups[name].push(question);
    });

    order.forEach(function (name) {
      var details = document.createElement("details");
      details.className = "review-section";

      var summary = document.createElement("summary");
      var label = document.createElement("span");
      label.textContent = name;
      var count = document.createElement("span");
      count.className = "review-count";
      var sectionResult = (data.result.sections || []).find(function (section) {
        return section.name === name;
      });
      count.textContent = sectionResult
        ? sectionResult.correct + "/" + sectionResult.total
        : String(groups[name].length);
      summary.appendChild(label);
      summary.appendChild(count);
      details.appendChild(summary);

      groups[name].forEach(function (question) {
        var review = data.review[question.question_id] || {};
        var item = document.createElement("div");
        var status;
        var statusIcon;

        if (!review.scored) {
          status = "is-ignored";
          statusIcon = "block";
        } else if (review.chosen === null || review.chosen === undefined) {
          status = "is-skipped";
          statusIcon = "radio_button_unchecked";
        } else if (review.chosen === review.correct) {
          status = "is-correct";
          statusIcon = "check_circle";
        } else {
          status = "is-wrong";
          statusIcon = "cancel";
        }

        item.className = "review-item " + status;
        item.appendChild(icon(statusIcon));

        var content = document.createElement("div");

        var prompt = document.createElement("p");
        prompt.className = "review-question";
        var questionText = questionView(question).stem;
        prompt.textContent = "Q" + question.number + " · " + shorten(questionText || "Diagram-based question", 150);
        content.appendChild(prompt);

        var answers = document.createElement("div");
        answers.className = "review-answers";

        if (!review.scored) {
          answers.appendChild(pill("Not scored", "skipped", "block"));
        } else if (review.chosen === null || review.chosen === undefined) {
          answers.appendChild(pill("Not attempted", "skipped", "radio_button_unchecked"));
          answers.appendChild(
            pill("Correct: " + letter(review.correct) + " · " + shorten(optionText(question, review.correct), 70), "correct", "check")
          );
        } else if (review.chosen === review.correct) {
          answers.appendChild(
            pill("Your answer: " + letter(review.chosen) + " · " + shorten(optionText(question, review.chosen), 70), "correct", "check")
          );
        } else {
          answers.appendChild(
            pill("Your answer: " + letter(review.chosen) + " · " + shorten(optionText(question, review.chosen), 70), "wrong", "close")
          );
          answers.appendChild(
            pill("Correct: " + letter(review.correct) + " · " + shorten(optionText(question, review.correct), 70), "correct", "check")
          );
        }

        content.appendChild(answers);
        item.appendChild(content);
        details.appendChild(item);
      });

      el.resultReview.appendChild(details);
    });
  }

  function pill(text, tone, iconName) {
    var span = document.createElement("span");
    span.className = "answer-pill " + tone;
    span.appendChild(icon(iconName));
    span.appendChild(document.createTextNode(text));
    return span;
  }

  // -------------------------------------------------------------------------
  // Events
  // -------------------------------------------------------------------------

  function bindEvents() {
    el.prev.addEventListener("click", function () {
      goTo(state.index - 1);
    });
    el.next.addEventListener("click", nextQuestion);
    el.mark.addEventListener("click", toggleMark);
    el.clear.addEventListener("click", clearAnswer);

    el.submitTop.addEventListener("click", openSubmitDialog);
    el.submitSide.addEventListener("click", openSubmitDialog);
    el.dialogCancel.addEventListener("click", closeSubmitDialog);
    el.dialogConfirm.addEventListener("click", function () {
      submitPaper(false);
    });

    el.dialog.addEventListener("cancel", function (event) {
      event.preventDefault();
      closeSubmitDialog();
    });

    el.paletteToggle.addEventListener("click", function () {
      if (el.palettePane.classList.contains("is-open")) closePalette();
      else openPalette();
    });
    el.paletteClose.addEventListener("click", closePalette);
    el.paletteScrim.addEventListener("click", closePalette);

    el.langToggle.addEventListener("click", function (event) {
      var button = event.target.closest("button[data-lang]");
      if (button) setLang(button.dataset.lang);
    });

    document.addEventListener("keydown", function (event) {
      if (event.metaKey || event.ctrlKey || event.altKey) return;
      if (el.dialog.open) return;
      if (state.submitted) return;

      if (event.key >= "1" && event.key <= "4") {
        event.preventDefault();
        chooseOption(Number(event.key) - 1);
      } else if (event.key.toLowerCase() === "m") {
        event.preventDefault();
        toggleMark();
      } else if (event.key === "ArrowRight") {
        event.preventDefault();
        nextQuestion();
      } else if (event.key === "ArrowLeft") {
        event.preventDefault();
        goTo(state.index - 1);
      } else if (event.key === "Escape") {
        closePalette();
      }
    });

    window.addEventListener("beforeunload", function (event) {
      if (state.submitted) return;
      if (answeredCount() === 0 && markedCount() === 0) return;
      event.preventDefault();
      event.returnValue = "";
    });
  }

  // -------------------------------------------------------------------------
  // Boot
  // -------------------------------------------------------------------------

  function showError(message) {
    el.loading.hidden = true;
    el.error.hidden = false;
    if (el.errorMessage) el.errorMessage.textContent = message;
  }

  function boot() {
    paintLangToggle();

    fetch(apiBase, { headers: { Accept: "application/json" } })
      .then(function (response) {
        if (!response.ok) throw new Error("HTTP " + response.status);
        return response.json();
      })
      .then(function (data) {
        state.paper = data;
        state.remaining = data.durationSeconds || 7200;
        state.questions = [];
        (data.sections || []).forEach(function (section) {
          (section.questions || []).forEach(function (question) {
            state.questions.push(
              Object.assign({}, question, { sectionName: section.name })
            );
          });
        });

        if (!state.questions.length) {
          showError("This paper has no questions yet.");
          return;
        }

        el.loading.hidden = true;
        el.shell.hidden = false;

        buildPalette();
        bindEvents();
        renderQuestion();
        startTimer();
      })
      .catch(function () {
        showError("The paper could not be loaded. Check your connection and try again.");
      });
  }

  boot();
})();
