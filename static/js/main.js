// Small browser behavior the Figma prototype handled in React.
// Page changes themselves are ordinary links and form submissions.

var toggles = document.querySelectorAll("[data-toggle]");
toggles.forEach(function (button) {
  button.addEventListener("click", function () {
    var target = document.querySelector(button.getAttribute("data-toggle"));
    var openClass = button.getAttribute("data-open-class");
    if (!target || !openClass) {
      return;
    }
    var isOpen = target.classList.toggle(openClass);
    button.classList.toggle("is-open", isOpen);
    button.setAttribute("aria-expanded", isOpen ? "true" : "false");
  });
});

// Room, inventory, and report dropdowns submit as soon as they change,
// which matches the prototype's instant filters.
document.querySelectorAll("[data-autosubmit]").forEach(function (field) {
  field.addEventListener("change", function () {
    field.form.submit();
  });
});

// Guest search updates while typing. The server does the filtering so the
// same parameter can later be passed to a SQLite query.
document.querySelectorAll("[data-live-search]").forEach(function (field) {
  var timer = null;
  field.addEventListener("input", function () {
    window.clearTimeout(timer);
    timer = window.setTimeout(function () {
      field.form.submit();
    }, 350);
  });
  if (field.value) {
    field.focus();
    var end = field.value.length;
    if (field.setSelectionRange) {
      field.setSelectionRange(end, end);
    }
  }
});

// Invoice rows are not links, so a click (or Enter) opens the side panel.
document.querySelectorAll("[data-href]").forEach(function (row) {
  row.addEventListener("click", function () {
    window.location.href = row.getAttribute("data-href");
  });
  row.addEventListener("keydown", function (event) {
    if (event.key === "Enter") {
      window.location.href = row.getAttribute("data-href");
    }
  });
});
