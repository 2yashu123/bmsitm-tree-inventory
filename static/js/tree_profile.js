/* Tree Profile: Mini Map, Health Timeline Chart, Recovery Projection, Photo Compare & AI Health Screen */

(function () {
  "use strict";

  document.addEventListener("DOMContentLoaded", function () {
    var esc = window.ECOCANOPY.escapeHtml;
    var treeData = window.ECOCANOPY.parseJsonScript("tree-profile-data", null);
    var inspections = window.ECOCANOPY.parseJsonScript("tree-inspections-data", []);
    var healthChartData = window.ECOCANOPY.parseJsonScript("tree-health-chart-data", null);
    var recoveryData = window.ECOCANOPY.parseJsonScript("tree-recovery-data", null);
    var csrfMeta = document.querySelector('meta[name="csrf-token"]');
    var csrfToken = csrfMeta ? csrfMeta.getAttribute("content") : "";

    var miniMapEl = document.getElementById("treeMiniMap");
    if (miniMapEl && treeData && treeData.has_gps && treeData.latitude !== null && typeof L !== "undefined") {
      var baseLayers = window.ECOCANOPY.createBaseLayers();
      var map = L.map("treeMiniMap", {
        center: [treeData.latitude, treeData.longitude],
        zoom: 17,
        layers: [baseLayers["Street Map"]],
        scrollWheelZoom: false,
      });
      L.control.layers(baseLayers, null, { position: "topright" }).addTo(map);
      L.marker([treeData.latitude, treeData.longitude], {
        icon: window.ECOCANOPY.makeTreeIcon(treeData.health_status),
      }).addTo(map).bindPopup("<strong>" + esc(treeData.tree_code) + "</strong><br>" + esc(treeData.zone_name));
    }

    var copyBtn = document.getElementById("copyCoordsBtn");
    if (copyBtn && treeData) {
      copyBtn.addEventListener("click", function () {
        var text = treeData.latitude.toFixed(6) + ", " + treeData.longitude.toFixed(6);
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(text).then(function () {
            copyBtn.textContent = "Copied!";
            setTimeout(function () { copyBtn.textContent = "Copy"; }, 1800);
          });
        } else {
          window.prompt("Copy GPS coordinates:", text);
        }
      });
    }

    // Before / After Comparison
    var beforeSelect = document.getElementById("beforeSelect");
    var afterSelect = document.getElementById("afterSelect");
    function updateComparePane(prefix, insp) {
      if (!insp) return;
      var img = document.getElementById(prefix + "Img");
      var dateEl = document.getElementById(prefix + "Date");
      var statusEl = document.getElementById(prefix + "Status");
      var girthEl = document.getElementById(prefix + "Girth");
      var notesEl = document.getElementById(prefix + "Notes");
      if (img) { delete img.dataset.fallbackApplied; img.src = insp.photo_url; }
      if (dateEl) dateEl.textContent = insp.inspection_date;
      if (statusEl) {
        statusEl.textContent = insp.health_status;
        statusEl.className = "badge badge-" + window.ECOCANOPY.statusClass(insp.health_status);
      }
      if (girthEl) girthEl.textContent = Number(insp.girth_cm || 0).toFixed(1) + " cm";
      if (notesEl) notesEl.textContent = insp.notes || "No notes.";
    }
    function refreshComparison() {
      if (!beforeSelect || !afterSelect || !inspections.length) return;
      var bInsp = inspections[parseInt(beforeSelect.value, 10) || 0] || inspections[0];
      var aInsp = inspections[parseInt(afterSelect.value, 10) || 0] || inspections[inspections.length - 1];
      updateComparePane("before", bInsp);
      updateComparePane("after", aInsp);
      var deltaEl = document.getElementById("compareGirthDelta");
      if (deltaEl) {
        var diff = Number(aInsp.girth_cm || 0) - Number(bInsp.girth_cm || 0);
        deltaEl.textContent = (diff > 0 ? "+" : "") + diff.toFixed(1) + " cm girth change";
      }
    }
    if (beforeSelect) beforeSelect.addEventListener("change", refreshComparison);
    if (afterSelect) afterSelect.addEventListener("change", refreshComparison);

    // Health Changes Over Time Chart (Module 6)
    var hChartEl = document.getElementById("profileHealthChart");
    if (hChartEl && healthChartData && healthChartData.labels && healthChartData.labels.length >= 2 && typeof Chart !== "undefined") {
      var rankLabels = ["Lost", "Dry/Dead", "Critical", "Attention", "Healthy"];
      new Chart(hChartEl.getContext("2d"), {
        type: "line",
        data: {
          labels: healthChartData.labels,
          datasets: [
            { label: "Health Condition", data: healthChartData.scores, borderColor: "#059669", backgroundColor: "rgba(16,185,129,0.12)", tension: 0.25, yAxisID: "y" },
            { label: "Girth (cm)", data: healthChartData.girths, borderColor: "#2563eb", borderDash: [5, 4], tension: 0.25, yAxisID: "y1" },
          ],
        },
        options: {
          responsive: true, maintainAspectRatio: false,
          scales: {
            y: { min: 0, max: 4, ticks: { stepSize: 1, callback: function (v) { return rankLabels[v] || ""; } } },
            y1: { position: "right", grid: { drawOnChartArea: false }, title: { display: true, text: "cm" } },
          },
        },
      });
    }

    // Sapling Replacement Recovery Curve (Module 9)
    var recChartEl = document.getElementById("recoveryChart");
    if (recChartEl && recoveryData && recoveryData.points && typeof Chart !== "undefined") {
      var labels = recoveryData.points.map(function (p) { return "Yr " + p.year; });
      var sapVals = recoveryData.points.map(function (p) { return p.sapling_co2_kg; });
      var targetLine = recoveryData.points.map(function () { return recoveryData.lost_co2_stored_kg; });
      new Chart(recChartEl.getContext("2d"), {
        type: "line",
        data: {
          labels: labels,
          datasets: [
            { label: "Replacement Sapling CO₂e (kg)", data: sapVals, borderColor: "#10b981", backgroundColor: "rgba(16,185,129,0.14)", fill: true, tension: 0.3 },
            { label: "Lost Mature Tree CO₂e (kg)", data: targetLine, borderColor: "#991b1b", borderDash: [6, 4], pointRadius: 0 },
          ],
        },
        options: { responsive: true, maintainAspectRatio: false },
      });
    }

    // Module 7 Inline AI Health Screening on Inspection Photo
    var runHealthBtn = document.getElementById("runHealthAiBtn");
    var inspPhoto = document.getElementById("insp_photo");
    var healthOut = document.getElementById("profileHealthAiOutput");
    if (runHealthBtn && inspPhoto && healthOut) {
      runHealthBtn.addEventListener("click", function () {
        if (!inspPhoto.files || !inspPhoto.files[0]) {
          healthOut.className = "alert alert-warning";
          healthOut.textContent = "Select an inspection photograph first.";
          healthOut.classList.remove("hidden");
          return;
        }
        runHealthBtn.disabled = true;
        runHealthBtn.textContent = "Screening...";
        var fd = new FormData();
        fd.append("photo", inspPhoto.files[0]);
        fetch("/api/analyze-health", {
          method: "POST",
          headers: csrfToken ? { "X-CSRFToken": csrfToken } : {},
          body: fd,
        })
          .then(function (r) { return r.json().then(function (d) { return { ok: r.ok, data: d }; }); })
          .then(function (res) {
            runHealthBtn.disabled = false;
            runHealthBtn.textContent = "AI Screen";
            if (!res.ok || res.data.error) {
              healthOut.className = "alert alert-danger";
              healthOut.textContent = res.data.error || "Screening failed.";
              healthOut.classList.remove("hidden");
              return;
            }
            var d = res.data;
            var sumInp = document.getElementById("ai_health_summary");
            var prioInp = document.getElementById("ai_health_priority");
            var confInp = document.getElementById("ai_health_confidence");
            if (sumInp) sumInp.value = d.preliminary_assessment || "";
            if (prioInp) prioInp.value = d.inspection_priority || "";
            if (confInp && d.confidence_pct !== null && d.confidence_pct !== undefined) confInp.value = String(d.confidence_pct);

            var syms = (d.visible_symptoms || []).map(function (s) { return "<li>" + esc(s) + "</li>"; }).join("");
            healthOut.className = "ai-match-card";
            healthOut.innerHTML =
              '<div class="ai-match-header"><strong>' + esc(d.provider) + '</strong>' +
              '<span class="badge badge-' + String(d.inspection_priority || "medium").toLowerCase() + '">Priority: ' + esc(d.inspection_priority) + "</span></div>" +
              '<p class="text-small mt-1 mb-1">' + esc(d.preliminary_assessment) + "</p>" +
              '<ul class="text-small" style="margin:0.2rem 0 0.35rem 1.15rem;">' + syms + "</ul>" +
              '<div class="text-small text-muted"><em>' + esc(d.disclaimer) + "</em></div>";
            healthOut.classList.remove("hidden");
          })
          .catch(function () {
            runHealthBtn.disabled = false;
            runHealthBtn.textContent = "AI Screen";
            healthOut.className = "alert alert-danger";
            healthOut.textContent = "Network error during AI visual screening.";
            healthOut.classList.remove("hidden");
          });
      });
    }

    var inspStatus = document.getElementById("insp_health_status");
    var inspLossFields = document.getElementById("inspLossExtra");
    if (inspStatus && inspLossFields) {
      var syncInspLoss = function () {
        inspLossFields.classList.toggle("hidden", inspStatus.value !== "Lost / Removed");
      };
      inspStatus.addEventListener("change", syncInspLoss);
      syncInspLoss();
    }
  });
})();
