/* Tree Profile: Mini Locator Map, Before/After Photo Comparison & Form Helpers */

(function () {
  "use strict";

  document.addEventListener("DOMContentLoaded", function () {
    var treeData = window.BMSIT.parseJsonScript("tree-profile-data", null);
    var inspections = window.BMSIT.parseJsonScript("tree-inspections-data", []);

    // 1. Mini Locator Map
    var miniMapEl = document.getElementById("treeMiniMap");
    if (miniMapEl && treeData && typeof L !== "undefined") {
      var baseLayers = window.BMSIT.createBaseLayers();
      var map = L.map("treeMiniMap", {
        center: [treeData.latitude, treeData.longitude],
        zoom: 18,
        layers: [baseLayers["Street Map"]],
        scrollWheelZoom: false,
      });
      L.control.layers(baseLayers, null, { position: "topright" }).addTo(map);
      L.marker([treeData.latitude, treeData.longitude], {
        icon: window.BMSIT.makeTreeIcon(treeData.health_status),
      })
        .addTo(map)
        .bindPopup(
          "<strong>" +
            window.BMSIT.escapeHtml(treeData.tree_code) +
            "</strong><br>" +
            window.BMSIT.escapeHtml(treeData.zone_name)
        );
    }

    // 2. Copy GPS Coordinates button
    var copyBtn = document.getElementById("copyCoordsBtn");
    if (copyBtn && treeData) {
      copyBtn.addEventListener("click", function () {
        var text = treeData.latitude.toFixed(6) + ", " + treeData.longitude.toFixed(6);
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(text).then(function () {
            copyBtn.textContent = "Copied!";
            setTimeout(function () { copyBtn.textContent = "Copy GPS"; }, 1800);
          });
        } else {
          window.prompt("Copy GPS coordinates:", text);
        }
      });
    }

    // 3. Before vs After Photo Comparison Switcher
    var beforeSelect = document.getElementById("beforeSelect");
    var afterSelect = document.getElementById("afterSelect");

    function badgeClassFor(status) {
      return "badge badge-" + window.BMSIT.statusClass(status);
    }

    function updateComparePane(prefix, insp) {
      if (!insp) return;
      var img = document.getElementById(prefix + "Img");
      var dateEl = document.getElementById(prefix + "Date");
      var statusEl = document.getElementById(prefix + "Status");
      var girthEl = document.getElementById(prefix + "Girth");
      var notesEl = document.getElementById(prefix + "Notes");
      if (img) img.src = insp.photo_url;
      if (dateEl) dateEl.textContent = insp.inspection_date;
      if (statusEl) {
        statusEl.textContent = insp.health_status;
        statusEl.className = badgeClassFor(insp.health_status);
      }
      if (girthEl) girthEl.textContent = Number(insp.girth_cm || 0).toFixed(1) + " cm";
      if (notesEl) notesEl.textContent = insp.notes || "No field notes recorded.";
    }

    function refreshComparison() {
      if (!beforeSelect || !afterSelect || inspections.length === 0) return;
      var bIdx = parseInt(beforeSelect.value, 10) || 0;
      var aIdx = parseInt(afterSelect.value, 10) || 0;
      var bInsp = inspections[bIdx] || inspections[0];
      var aInsp = inspections[aIdx] || inspections[inspections.length - 1];
      updateComparePane("before", bInsp);
      updateComparePane("after", aInsp);

      var deltaEl = document.getElementById("compareGirthDelta");
      if (deltaEl && bInsp && aInsp) {
        var diff = Number(aInsp.girth_cm || 0) - Number(bInsp.girth_cm || 0);
        var sign = diff > 0 ? "+" : "";
        deltaEl.textContent = sign + diff.toFixed(1) + " cm girth change";
      }
    }

    if (beforeSelect) beforeSelect.addEventListener("change", refreshComparison);
    if (afterSelect) afterSelect.addEventListener("change", refreshComparison);

    // 4. Show Loss Reason field inside Log Inspection if user selects No More
    var inspStatus = document.getElementById("insp_health_status");
    var inspLossFields = document.getElementById("inspLossExtra");
    if (inspStatus && inspLossFields) {
      var syncInspLoss = function () {
        inspLossFields.classList.toggle(
          "hidden",
          inspStatus.value !== "No More (Removed/Fallen)"
        );
      };
      inspStatus.addEventListener("change", syncInspLoss);
      syncInspLoss();
    }
  });
})();
