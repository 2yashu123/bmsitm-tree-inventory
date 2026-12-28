/* Live Autocomplete Suggestions for Advanced Tree Search */

(function () {
  "use strict";

  document.addEventListener("DOMContentLoaded", function () {
    var input = document.getElementById("smartQueryInput");
    var dropdown = document.getElementById("suggestDropdown");
    var form = document.getElementById("advancedSearchForm");
    if (!input || !dropdown) return;
    var esc = window.ECOCANOPY.escapeHtml;
    var timer = null;

    function fetchSuggestions(q) {
      fetch("/api/search/suggest?q=" + encodeURIComponent(q))
        .then(function (r) { return r.json(); })
        .then(function (data) {
          var list = data.suggestions || [];
          if (!list.length) { dropdown.classList.add("hidden"); return; }
          dropdown.innerHTML = list
            .map(function (s) {
              return (
                '<button type="button" class="suggest-item" data-val="' + esc(s.label) + '">' +
                '<span>' + esc(s.label) + '</span>' +
                '<small>' + esc(s.kind) + "</small></button>"
              );
            })
            .join("");
          dropdown.classList.remove("hidden");
          dropdown.querySelectorAll(".suggest-item").forEach(function (btn) {
            btn.addEventListener("click", function () {
              input.value = btn.getAttribute("data-val") || "";
              dropdown.classList.add("hidden");
              if (form) form.submit();
            });
          });
        })
        .catch(function () { dropdown.classList.add("hidden"); });
    }

    input.addEventListener("input", function () {
      clearTimeout(timer);
      timer = setTimeout(function () { fetchSuggestions(input.value.trim()); }, 180);
    });
    input.addEventListener("focus", function () {
      fetchSuggestions(input.value.trim());
    });
    document.addEventListener("click", function (ev) {
      if (!dropdown.contains(ev.target) && ev.target !== input) {
        dropdown.classList.add("hidden");
      }
    });
  });
})();
