/* Dashboard GIS Map, Live Filters & Chart.js Analytics */

(function () {
  "use strict";

  document.addEventListener("DOMContentLoaded", function () {
    var trees = window.ECOCANOPY.parseJsonScript("dashboard-trees-data", []);
    var zones = window.ECOCANOPY.parseJsonScript("dashboard-zones-data", []);
    var summary = window.ECOCANOPY.parseJsonScript("dashboard-summary-data", {});
    var mapEl = document.getElementById("urbanMap");
    var esc = window.ECOCANOPY.escapeHtml;
    var placeholder = document.body.getAttribute("data-placeholder-url") || "";

    // 1. Interactive Leaflet GIS Map
    if (mapEl && typeof L !== "undefined") {
      var baseLayers = window.ECOCANOPY.createBaseLayers();
      var map = L.map("urbanMap", {
        center: window.ECOCANOPY.MAP_CENTER,
        zoom: 16,
        layers: [baseLayers["Street Map"]],
      });
      L.control.layers(baseLayers, null, { position: "topright" }).addTo(map);

      var markerLayer = L.layerGroup().addTo(map);

      var statusSelect = document.getElementById("filterStatus");
      var categorySelect = document.getElementById("filterCategory");
      var zoneSelect = document.getElementById("filterZone");
      var searchInput = document.getElementById("filterSearch");
      var matchBadge = document.getElementById("mapMatchCount");
      var fitBtn = document.getElementById("fitMapBtn");
      var resetBtn = document.getElementById("resetFiltersBtn");

      function renderMarkers(autoFit) {
        markerLayer.clearLayers();
        var statusVal = statusSelect ? statusSelect.value : "All";
        var catVal = categorySelect ? categorySelect.value : "All";
        var zoneVal = zoneSelect ? zoneSelect.value : "All";
        var q = (searchInput ? searchInput.value : "").trim().toLowerCase();

        var bounds = [];
        var shownTrees = 0;
        var shownZones = 0;

        if (statusVal !== "Replanting Zones") {
          trees.forEach(function (t) {
            if (statusVal !== "All" && t.health_status !== statusVal) return;
            if (catVal !== "All" && t.species_category !== catVal) return;
            if (zoneVal !== "All" && t.zone_name !== zoneVal) return;
            if (q) {
              var hay = [
                t.tree_code,
                t.common_name,
                t.scientific_name,
                t.kannada_name,
                t.zone_name,
                t.micro_environment,
              ]
                .join(" ")
                .toLowerCase();
              if (hay.indexOf(q) === -1) return;
            }

            var sCls = window.ECOCANOPY.statusClass(t.health_status);
            var marker = L.marker([t.latitude, t.longitude], {
              icon: window.ECOCANOPY.makeTreeIcon(t.health_status),
            });

            var lossBlock = t.is_lost
              ? '<p style="color:#991b1b;font-weight:600;">Lost: ' +
                esc(t.loss_reason || "Recorded") +
                (t.loss_date ? " (" + esc(t.loss_date) + ")" : "") +
                "</p>"
              : "";

            var co2Label = t.is_lost ? "Carbon Lost" : "CO2 Sequestered";
            var imgSrc = t.photo_url || placeholder;
            var popupHtml =
              '<div class="map-popup">' +
              '<div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">' +
              '<span class="code-pill">' +
              esc(t.tree_code) +
              "</span>" +
              '<span class="badge badge-' +
              sCls +
              '">' +
              esc(t.health_status) +
              "</span></div>" +
              "<h4>" +
              esc(t.common_name) +
              "</h4>" +
              '<p><em>' +
              esc(t.scientific_name) +
              "</em>" +
              (t.kannada_name ? " • " + esc(t.kannada_name) : "") +
              "</p>" +
              '<img class="map-popup-img" src="' +
              esc(imgSrc) +
              '" alt="' +
              esc(t.common_name) +
              '" loading="lazy">' +
              lossBlock +
              "<p><strong>Zone:</strong> " +
              esc(t.zone_name) +
              " (" +
              esc(t.species_category) +
              ")</p>" +
              "<p><strong>" +
              co2Label +
              ":</strong> " +
              Number(t.co2_kg || 0).toLocaleString(undefined, {
                maximumFractionDigits: 1,
              }) +
              " kg CO2</p>" +
              '<div style="margin-top:9px;">' +
              '<a class="btn btn-primary btn-sm" style="width:100%;color:#fff;" href="' +
              esc(t.profile_url) +
              '">Open Tree Profile &amp; QR</a>' +
              "</div></div>";

            marker.bindPopup(popupHtml, { maxWidth: 300 });
            markerLayer.addLayer(marker);
            bounds.push([t.latitude, t.longitude]);
            shownTrees += 1;
          });
        }

        if (statusVal === "All" || statusVal === "Replanting Zones") {
          zones.forEach(function (z) {
            if (catVal !== "All" && statusVal === "All") return;
            if (zoneVal !== "All" && z.zone_name !== zoneVal) return;
            if (q) {
              var zHay = [
                z.zone_name,
                z.origin_type,
                z.previous_tree_code,
                z.micro_environment,
                z.air_quality_context,
                z.recommended_species,
              ]
                .join(" ")
                .toLowerCase();
              if (zHay.indexOf(q) === -1) return;
            }

            var zMarker = L.marker([z.latitude, z.longitude], {
              icon: window.ECOCANOPY.makeZoneIcon(),
            });

            var originText = z.previous_tree_code
              ? esc(z.origin_type) + " (replaces " + esc(z.previous_tree_code) + ")"
              : esc(z.origin_type);
            var pBadge = z.priority === "High" ? "badge-high" : "badge-medium";

            var zPopup =
              '<div class="map-popup">' +
              '<div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">' +
              '<span class="badge badge-zone">Plantation Zone</span>' +
              '<span class="badge ' +
              pBadge +
              '">' +
              esc(z.priority) +
              " Priority</span></div>" +
              "<h4>" +
              esc(z.zone_name) +
              "</h4>" +
              "<p><strong>Origin:</strong> " +
              originText +
              "</p>" +
              "<p><strong>Micro-Env:</strong> " +
              esc(z.micro_environment) +
              "</p>" +
              "<p><strong>Air Context:</strong> " +
              esc(z.air_quality_context) +
              "</p>" +
              '<div class="map-popup-species"><strong>Recommended Native Species:</strong><br>' +
              esc(z.recommended_species) +
              "</div>" +
              '<a class="btn btn-blue btn-sm" style="width:100%;color:#fff;" href="' +
              esc(z.planner_url) +
              '">Open Replanting Planner</a>' +
              "</div>";

            zMarker.bindPopup(zPopup, { maxWidth: 300 });
            markerLayer.addLayer(zMarker);
            bounds.push([z.latitude, z.longitude]);
            shownZones += 1;
          });
        }

        if (matchBadge) {
          matchBadge.textContent =
            shownTrees + " tree" + (shownTrees === 1 ? "" : "s") +
            " • " +
            shownZones + " zone" + (shownZones === 1 ? "" : "s");
        }

        if (autoFit && bounds.length > 0) {
          map.fitBounds(bounds, { padding: [42, 42], maxZoom: 17 });
        } else if (autoFit) {
          map.setView(window.ECOCANOPY.MAP_CENTER, 16);
        }
      }

      [statusSelect, categorySelect, zoneSelect].forEach(function (el) {
        if (el) el.addEventListener("change", function () { renderMarkers(false); });
      });
      if (searchInput) {
        searchInput.addEventListener("input", function () { renderMarkers(false); });
      }
      if (fitBtn) {
        fitBtn.addEventListener("click", function () { renderMarkers(true); });
      }
      if (resetBtn) {
        resetBtn.addEventListener("click", function () {
          if (statusSelect) statusSelect.value = "All";
          if (categorySelect) categorySelect.value = "All";
          if (zoneSelect) zoneSelect.value = "All";
          if (searchInput) searchInput.value = "";
          renderMarkers(true);
        });
      }

      renderMarkers(true);
    } else if (mapEl) {
      mapEl.innerHTML =
        '<div class="map-fallback"><strong>Interactive Map Offline</strong><br>Connect to the internet to load Leaflet.js map tiles. All tree records and metrics remain available below.</div>';
    }

    // 2. Chart.js Analytics Charts
    if (typeof Chart !== "undefined") {
      var speciesCanvas = document.getElementById("speciesChart");
      var speciesCounts = summary.species_counts || {};
      var speciesLabels = Object.keys(speciesCounts);
      var speciesValues = speciesLabels.map(function (k) { return speciesCounts[k] || 0; });
      var totalActiveSpecies = speciesValues.reduce(function (a, b) { return a + b; }, 0);

      if (speciesCanvas && totalActiveSpecies > 0) {
        new Chart(speciesCanvas.getContext("2d"), {
          type: "doughnut",
          data: {
            labels: speciesLabels,
            datasets: [
              {
                data: speciesValues,
                backgroundColor: ["#0f3d2e", "#10b981", "#0f766e", "#f59e0b"],
                borderColor: "#ffffff",
                borderWidth: 3,
                hoverOffset: 7,
              },
            ],
          },
          options: {
            responsive: true,
            maintainAspectRatio: false,
            cutout: "62%",
            plugins: {
              legend: {
                position: "bottom",
                labels: { padding: 14, font: { size: 12, weight: "600" } },
              },
            },
          },
        });
      }

      var healthCanvas = document.getElementById("healthChart");
      var hData = summary.health_chart || { labels: [], values: [] };
      var totalHealth = (hData.values || []).reduce(function (a, b) { return a + b; }, 0);

      if (healthCanvas && totalHealth > 0) {
        new Chart(healthCanvas.getContext("2d"), {
          type: "bar",
          data: {
            labels: hData.labels,
            datasets: [
              {
                label: "Trees",
                data: hData.values,
                backgroundColor: ["#10b981", "#f59e0b", "#dc2626", "#1f2937"],
                borderRadius: 9,
                maxBarThickness: 58,
              },
            ],
          },
          options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
              legend: { display: false },
            },
            scales: {
              y: {
                beginAtZero: true,
                ticks: { precision: 0 },
                grid: { color: "#e6eee9" },
              },
              x: {
                grid: { display: false },
              },
            },
          },
        });
      }
    }
  });
})();
