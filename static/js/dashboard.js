/* Interactive Dashboard: 7 Clickable Charts, Campus GIS Map & Smart Filters */

(function () {
  "use strict";

  document.addEventListener("DOMContentLoaded", function () {
    var trees = window.ECOCANOPY.parseJsonScript("dashboard-trees-data", []);
    var zones = window.ECOCANOPY.parseJsonScript("dashboard-zones-data", []);
    var summary = window.ECOCANOPY.parseJsonScript("dashboard-summary-data", {});
    var mapEl = document.getElementById("urbanMap");
    var detailPanel = document.getElementById("mapDetailPanel");
    var esc = window.ECOCANOPY.escapeHtml;
    var placeholder = document.body.getAttribute("data-placeholder-url") || "";

    var statusSelect = document.getElementById("filterStatus");
    var speciesSelect = document.getElementById("filterSpecies");
    var categorySelect = document.getElementById("filterCategory");
    var zoneSelect = document.getElementById("filterZone");
    var sourceSelect = document.getElementById("filterSource");
    var searchInput = document.getElementById("filterSearch");
    var matchBadge = document.getElementById("mapMatchCount");
    var fitBtn = document.getElementById("fitMapBtn");
    var resetBtn = document.getElementById("resetFiltersBtn");
    var chartFilterBar = document.getElementById("chartFilterBar");
    var chartFilterText = document.getElementById("chartFilterText");
    var clearChartFilterBtn = document.getElementById("clearChartFilterBtn");
    var tableRows = Array.from(document.querySelectorAll("#inventoryTableBody tr"));
    var tableCountBadge = document.getElementById("inventoryMatchBadge");

    var map = null;
    var markerLayer = null;

    function getFilteredTrees() {
      var statusVal = statusSelect ? statusSelect.value : "All";
      var spVal = speciesSelect ? speciesSelect.value : "All";
      var catVal = categorySelect ? categorySelect.value : "All";
      var zoneVal = zoneSelect ? zoneSelect.value : "All";
      var srcVal = sourceSelect ? sourceSelect.value : "All";
      var q = (searchInput ? searchInput.value : "").trim().toLowerCase();

      if (statusVal === "Replanting Zones") return [];

      return trees.filter(function (t) {
        if (statusVal !== "All" && t.health_status !== statusVal) return false;
        if (spVal !== "All" && t.short_name !== spVal) return false;
        if (catVal !== "All" && t.species_category !== catVal) return false;
        if (zoneVal !== "All" && t.zone_name !== zoneVal) return false;
        if (srcVal !== "All" && t.record_source !== srcVal) return false;
        if (q) {
          var hay = [
            t.tree_code, t.common_name, t.scientific_name, t.kannada_name,
            t.family_name, t.zone_name, t.health_status, t.medicinal_uses,
            t.environmental_benefits, t.ecological_uses,
          ].join(" ").toLowerCase();
          if (hay.indexOf(q) === -1) return false;
        }
        return true;
      });
    }

    function showTreeInDetailPanel(t) {
      if (!detailPanel || !t) return;
      detailPanel.dataset.userSelected = "1";
      var sCls = window.ECOCANOPY.statusClass(t.health_status);
      var srcBadge = t.is_sample
        ? '<span class="badge badge-sample">Sample Data</span>'
        : '<span class="badge badge-verified">Verified Field</span>';
      detailPanel.innerHTML =
        '<img class="map-detail-img" src="' + esc(t.photo_url || placeholder) + '" alt="' + esc(t.common_name) + '">' +
        '<div class="flex-wrap" style="justify-content:space-between;">' +
        '<span class="code-pill">' + esc(t.tree_code) + "</span>" + srcBadge +
        "</div>" +
        '<div><h4 style="margin:0.1rem 0;color:var(--emerald-900);">' + esc(t.common_name) + "</h4>" +
        '<div class="text-small text-muted"><em>' + esc(t.scientific_name) + "</em>" +
        (t.kannada_name ? " &bull; " + esc(t.kannada_name) : "") + "</div></div>" +
        '<span class="badge badge-' + sCls + '" style="align-self:flex-start;">' + esc(t.health_status) + "</span>" +
        '<div class="map-detail-kv">' +
        '<div class="map-detail-tile"><span>Category</span><strong>' + esc(t.species_category) + "</strong></div>" +
        '<div class="map-detail-tile"><span>Height / Girth</span><strong>' + Number(t.height_m).toFixed(1) + " m / " + Number(t.girth_cm).toFixed(0) + " cm</strong></div>" +
        '<div class="map-detail-tile"><span>CO₂e Stored</span><strong>' + Number(t.co2_kg).toFixed(0) + " kg</strong></div>" +
        '<div class="map-detail-tile"><span>Est. Annual O₂</span><strong>' + Number(t.annual_o2_kg || 0).toFixed(1) + " kg/yr</strong></div>" +
        "</div>" +
        '<div class="text-small"><strong>Zone:</strong> ' + esc(t.zone_name) +
        "<br><strong>GPS:</strong> " + Number(t.latitude).toFixed(5) + ", " + Number(t.longitude).toFixed(5) +
        (t.gps_source ? " (" + esc(t.gps_source) + (t.gps_accuracy_m ? " ±" + Math.round(t.gps_accuracy_m) + "m" : "") + ")" : "") + "</div>" +
        '<div class="text-small text-muted">' + esc((t.ecological_uses || "").slice(0, 140)) + "</div>" +
        '<div class="flex-wrap mt-1">' +
        '<a class="btn btn-primary btn-sm" style="flex:1;" href="' + esc(t.profile_url) + '">Full Profile</a>' +
        (t.osm_url ? '<a class="btn btn-outline btn-sm" style="flex:1;" target="_blank" rel="noopener" href="' + esc(t.osm_url) + '">OpenStreetMap &nearr;</a>' : "") +
        '<a class="btn btn-blue btn-sm" style="flex:1;" target="_blank" rel="noopener" href="' + esc(t.navigate_url) + '">Navigate &nearr;</a>' +
        "</div>";
    }

    function syncTableRows(matchedTrees) {
      var matchedIds = new Set(matchedTrees.map(function (t) { return String(t.id); }));
      var visible = 0;
      tableRows.forEach(function (tr) {
        var tid = tr.getAttribute("data-tree-id");
        var show = matchedIds.has(String(tid));
        tr.classList.toggle("hidden", !show);
        if (show) visible += 1;
      });
      if (tableCountBadge) {
        tableCountBadge.textContent = visible + " matching record" + (visible === 1 ? "" : "s");
      }
    }

    function updateFilterBanner() {
      if (!chartFilterBar || !chartFilterText) return;
      var parts = [];
      if (statusSelect && statusSelect.value !== "All") parts.push("Status: " + statusSelect.value);
      if (speciesSelect && speciesSelect.value !== "All") parts.push("Species: " + speciesSelect.value);
      if (categorySelect && categorySelect.value !== "All") parts.push("Category: " + categorySelect.value);
      if (zoneSelect && zoneSelect.value !== "All") parts.push("Zone: " + zoneSelect.value);
      if (sourceSelect && sourceSelect.value !== "All") parts.push("Source: " + sourceSelect.value);
      if (searchInput && searchInput.value.trim()) parts.push("Search: “" + searchInput.value.trim() + "”");
      if (parts.length > 0) {
        chartFilterText.textContent = "Active Filter — " + parts.join("  •  ");
        chartFilterBar.classList.remove("hidden");
      } else {
        chartFilterBar.classList.add("hidden");
      }
    }

    function renderAll(autoFit) {
      var matchedTrees = getFilteredTrees();
      syncTableRows(matchedTrees);
      updateFilterBanner();

      var statusVal = statusSelect ? statusSelect.value : "All";
      var catVal = categorySelect ? categorySelect.value : "All";
      var zoneVal = zoneSelect ? zoneSelect.value : "All";
      var spVal = speciesSelect ? speciesSelect.value : "All";
      var q = (searchInput ? searchInput.value : "").trim().toLowerCase();

      var bounds = [];
      var shownZones = 0;

      if (map && markerLayer) {
        markerLayer.clearLayers();
        var markerById = {};
        matchedTrees.forEach(function (t) {
          var sCls = window.ECOCANOPY.statusClass(t.health_status);
          var marker = L.marker([t.latitude, t.longitude], {
            icon: window.ECOCANOPY.makeTreeIcon(t.health_status),
          });
          var srcTag = t.is_sample ? "Sample" : "Verified";
          var popupHtml =
            '<div class="map-popup">' +
            '<div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">' +
            '<span class="code-pill">' + esc(t.tree_code) + "</span>" +
            '<span class="badge badge-' + sCls + '">' + esc(t.health_status) + "</span></div>" +
            "<h4>" + esc(t.common_name) + "</h4>" +
            "<p><em>" + esc(t.scientific_name) + "</em>" + (t.kannada_name ? " • " + esc(t.kannada_name) : "") + "</p>" +
            '<img class="map-popup-img" src="' + esc(t.photo_url || placeholder) + '" alt="' + esc(t.common_name) + '" loading="lazy">' +
            "<p><strong>Zone:</strong> " + esc(t.zone_name) + " (" + esc(srcTag) + ")</p>" +
            "<p><strong>GPS:</strong> " + Number(t.latitude).toFixed(5) + ", " + Number(t.longitude).toFixed(5) +
            (t.gps_source ? " (" + esc(t.gps_source) + ")" : "") + "</p>" +
            "<p><strong>CO₂e Stored:</strong> " + Number(t.co2_kg).toFixed(0) + " kg &bull; <strong>Est. Annual:</strong> " + Number(t.annual_co2_kg || 0).toFixed(1) + " kg/yr</p>" +
            '<div class="flex-wrap" style="margin-top:8px;">' +
            '<a class="btn btn-primary btn-sm" style="flex:1;color:#fff;" href="' + esc(t.profile_url) + '">Profile &amp; QR</a>' +
            (t.osm_url ? '<a class="btn btn-outline btn-sm" style="flex:1;" target="_blank" rel="noopener" href="' + esc(t.osm_url) + '">OSM &nearr;</a>' : "") +
            '<a class="btn btn-blue btn-sm" style="flex:1;color:#fff;" target="_blank" rel="noopener" href="' + esc(t.navigate_url) + '">Navigate &nearr;</a>' +
            "</div></div>";
          marker.bindPopup(popupHtml, { maxWidth: 300 });
          marker.on("click", function () { showTreeInDetailPanel(t); });
          markerLayer.addLayer(marker);
          markerById[String(t.id)] = { marker: marker, tree: t };
          bounds.push([t.latitude, t.longitude]);
        });

        if (statusVal === "All" || statusVal === "Replanting Zones") {
          zones.forEach(function (z) {
            if ((catVal !== "All" || spVal !== "All") && statusVal === "All") return;
            if (zoneVal !== "All" && z.zone_name !== zoneVal) return;
            if (q) {
              var zHay = [z.zone_name, z.previous_tree_code, z.selected_species, z.recommended_species].join(" ").toLowerCase();
              if (zHay.indexOf(q) === -1) return;
            }
            var zm = L.marker([z.latitude, z.longitude], { icon: window.ECOCANOPY.makeZoneIcon() });
            zm.bindPopup(
              '<div class="map-popup">' +
              '<span class="badge badge-zone">' + esc(z.plantation_status || "Proposed") + "</span> " +
              '<span class="badge badge-' + String(z.priority || "medium").toLowerCase() + '">' + esc(z.priority) + " Priority</span>" +
              "<h4>" + esc(z.zone_name) + "</h4>" +
              "<p><strong>Micro-Env:</strong> " + esc(z.micro_environment) + "</p>" +
              (z.selected_species ? "<p><strong>Selected:</strong> <em>" + esc(z.selected_species) + "</em></p>" : "") +
              '<div class="map-popup-species">' + esc(z.recommended_species) + "</div>" +
              '<a class="btn btn-blue btn-sm" style="width:100%;color:#fff;" href="' + esc(z.planner_url) + '">Open Planner</a></div>'
            );
            markerLayer.addLayer(zm);
            bounds.push([z.latitude, z.longitude]);
            shownZones += 1;
          });
        }

        var hashMatch = (window.location.hash || "").match(/^#tree-(\d+)$/);
        var focusedEntry = hashMatch ? markerById[hashMatch[1]] : null;
        if (focusedEntry && autoFit) {
          map.setView([focusedEntry.tree.latitude, focusedEntry.tree.longitude], 18);
          focusedEntry.marker.openPopup();
          showTreeInDetailPanel(focusedEntry.tree);
        } else if (autoFit && bounds.length > 0) {
          map.fitBounds(bounds, { padding: [42, 42], maxZoom: 17 });
        } else if (autoFit) {
          map.setView(window.ECOCANOPY.MAP_CENTER, 16);
        }
      }

      if (matchBadge) {
        matchBadge.textContent =
          matchedTrees.length + " tree" + (matchedTrees.length === 1 ? "" : "s") +
          " • " + shownZones + " zone" + (shownZones === 1 ? "" : "s");
      }
      if (matchedTrees.length > 0 && detailPanel && !detailPanel.dataset.userSelected) {
        showTreeInDetailPanel(matchedTrees[0]);
      }
    }

    function resetAllFilters() {
      if (statusSelect) statusSelect.value = "All";
      if (speciesSelect) speciesSelect.value = "All";
      if (categorySelect) categorySelect.value = "All";
      if (zoneSelect) zoneSelect.value = "All";
      if (sourceSelect) sourceSelect.value = "All";
      if (searchInput) searchInput.value = "";
      renderAll(true);

    // Sync Leaflet markers directly with live SQLite JSON endpoint (/api/trees).
    function refreshMapFromApi(autoFit) {
      fetch("/api/trees", { cache: "no-store" })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (data) {
          if (!data || !Array.isArray(data.trees)) return;
          trees = data.trees;
          if (Array.isArray(data.zones)) zones = data.zones;
          renderAll(!!autoFit);
        })
        .catch(function () {});
    }
    refreshMapFromApi(true);
    window.addEventListener("pageshow", function (ev) {
      if (ev.persisted) refreshMapFromApi(true);
    });
    }

    if (mapEl && typeof L !== "undefined") {
      var baseLayers = window.ECOCANOPY.createBaseLayers();
      map = L.map("urbanMap", {
        center: window.ECOCANOPY.MAP_CENTER,
        zoom: 16,
        layers: [baseLayers["Street Map"]],
      });
      L.control.layers(baseLayers, null, { position: "topright" }).addTo(map);
      markerLayer = L.layerGroup().addTo(map);
    } else if (mapEl) {
      mapEl.innerHTML = '<div class="map-fallback"><strong>Interactive Map Offline</strong><br>Connect to the internet to load map tiles.</div>';
    }

    [statusSelect, speciesSelect, categorySelect, zoneSelect, sourceSelect].forEach(function (el) {
      if (el) el.addEventListener("change", function () { renderAll(false); });
    });
    if (searchInput) searchInput.addEventListener("input", function () { renderAll(false); });
    if (fitBtn) fitBtn.addEventListener("click", function () { renderAll(true); });
    if (resetBtn) resetBtn.addEventListener("click", resetAllFilters);
    if (clearChartFilterBtn) clearChartFilterBtn.addEventListener("click", resetAllFilters);

    renderAll(true);

    // Sync Leaflet markers directly with live SQLite JSON endpoint (/api/trees).
    function refreshMapFromApi(autoFit) {
      fetch("/api/trees", { cache: "no-store" })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (data) {
          if (!data || !Array.isArray(data.trees)) return;
          trees = data.trees;
          if (Array.isArray(data.zones)) zones = data.zones;
          renderAll(!!autoFit);
        })
        .catch(function () {});
    }
    refreshMapFromApi(true);
    window.addEventListener("pageshow", function (ev) {
      if (ev.persisted) refreshMapFromApi(true);
    });

    // -----------------------------------------------------------------------
    // 7 Interactive Clickable Charts (Chart.js)
    // -----------------------------------------------------------------------
    function applyChartFilter(opts) {
      if (opts.status && statusSelect) statusSelect.value = opts.status;
      if (opts.species && speciesSelect) speciesSelect.value = opts.species;
      if (opts.category && categorySelect) categorySelect.value = opts.category;
      if (opts.zone && zoneSelect) zoneSelect.value = opts.zone;
      if (opts.search !== undefined && searchInput) searchInput.value = opts.search;
      renderAll(true);

    // Sync Leaflet markers directly with live SQLite JSON endpoint (/api/trees).
    function refreshMapFromApi(autoFit) {
      fetch("/api/trees", { cache: "no-store" })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (data) {
          if (!data || !Array.isArray(data.trees)) return;
          trees = data.trees;
          if (Array.isArray(data.zones)) zones = data.zones;
          renderAll(!!autoFit);
        })
        .catch(function () {});
    }
    refreshMapFromApi(true);
    window.addEventListener("pageshow", function (ev) {
      if (ev.persisted) refreshMapFromApi(true);
    });
      var tblSection = document.getElementById("inventorySection");
      if (tblSection) tblSection.scrollIntoView({ behavior: "smooth", block: "start" });
    }

    if (typeof Chart !== "undefined") {
      // 1. Species distribution (horizontal bar)
      var swCanvas = document.getElementById("speciesWiseChart");
      var swData = summary.species_wise_chart || { labels: [], values: [] };
      if (swCanvas && (swData.values || []).reduce(function (a, b) { return a + b; }, 0) > 0) {
        new Chart(swCanvas.getContext("2d"), {
          type: "bar",
          data: { labels: swData.labels, datasets: [{ label: "Trees", data: swData.values, backgroundColor: "#166549", borderRadius: 6 }] },
          options: {
            indexAxis: "y", responsive: true, maintainAspectRatio: false,
            onClick: function (_evt, el) { if (el.length) applyChartFilter({ species: swData.labels[el[0].index] }); },
            plugins: { legend: { display: false } },
            scales: { x: { beginAtZero: true, ticks: { precision: 0 }, grid: { color: "#e6eee9" } }, y: { grid: { display: false } } },
          },
        });
      }

      // 2. Tree health distribution (all 5 categories)
      var hCanvas = document.getElementById("healthChart");
      var hData = summary.health_chart || { labels: [], values: [] };
      if (hCanvas && (hData.values || []).reduce(function (a, b) { return a + b; }, 0) > 0) {
        new Chart(hCanvas.getContext("2d"), {
          type: "bar",
          data: {
            labels: hData.labels,
            datasets: [{ label: "Trees", data: hData.values, backgroundColor: ["#10b981", "#f59e0b", "#dc2626", "#78350f", "#1f2937"], borderRadius: 8, maxBarThickness: 48 }],
          },
          options: {
            responsive: true, maintainAspectRatio: false,
            onClick: function (_evt, el) { if (el.length) applyChartFilter({ status: hData.labels[el[0].index] }); },
            plugins: { legend: { display: false } },
            scales: { y: { beginAtZero: true, ticks: { precision: 0 }, grid: { color: "#e6eee9" } }, x: { grid: { display: false } } },
          },
        });
      }

      // 3. Native vs Exotic doughnut
      var catCanvas = document.getElementById("speciesChart");
      var sc = summary.native_vs_exotic || {};
      var catLabels = Object.keys(sc);
      var catVals = catLabels.map(function (k) { return sc[k] || 0; });
      if (catCanvas && catVals.reduce(function (a, b) { return a + b; }, 0) > 0) {
        new Chart(catCanvas.getContext("2d"), {
          type: "doughnut",
          data: { labels: catLabels, datasets: [{ data: catVals, backgroundColor: ["#0f3d2e", "#f59e0b"], borderColor: "#ffffff", borderWidth: 3, hoverOffset: 8 }] },
          options: {
            responsive: true, maintainAspectRatio: false, cutout: "60%",
            onClick: function (_evt, el) { if (el.length) applyChartFilter({ category: catLabels[el[0].index] }); },
            plugins: { legend: { position: "bottom", labels: { padding: 12, font: { size: 12, weight: "600" } } } },
          },
        });
      }

      // 4. Campus zone-wise tree distribution
      var zCanvas = document.getElementById("zoneChart");
      var zData = summary.zone_chart || { labels: [], values: [] };
      if (zCanvas && (zData.values || []).reduce(function (a, b) { return a + b; }, 0) > 0) {
        new Chart(zCanvas.getContext("2d"), {
          type: "bar",
          data: { labels: zData.labels, datasets: [{ label: "Trees", data: zData.values, backgroundColor: "#2563eb", borderRadius: 7, maxBarThickness: 48 }] },
          options: {
            responsive: true, maintainAspectRatio: false,
            onClick: function (_evt, el) { if (el.length) applyChartFilter({ zone: zData.labels[el[0].index] }); },
            plugins: { legend: { display: false } },
            scales: { y: { beginAtZero: true, ticks: { precision: 0 }, grid: { color: "#e6eee9" } }, x: { grid: { display: false } } },
          },
        });
      }

      // 5. CO2e Stored by Species
      var c2Canvas = document.getElementById("co2SpeciesChart");
      var c2Data = summary.co2_by_species_chart || { labels: [], values: [], annual_values: [] };
      if (c2Canvas && (c2Data.values || []).reduce(function (a, b) { return a + b; }, 0) > 0) {
        new Chart(c2Canvas.getContext("2d"), {
          type: "bar",
          data: {
            labels: c2Data.labels,
            datasets: [{ label: "CO₂e Stored (kg)", data: c2Data.values, backgroundColor: "#059669", borderRadius: 6 }],
          },
          options: {
            indexAxis: "y", responsive: true, maintainAspectRatio: false,
            onClick: function (_evt, el) { if (el.length) applyChartFilter({ species: c2Data.labels[el[0].index] }); },
            plugins: {
              legend: { display: false },
              tooltip: {
                callbacks: {
                  afterLabel: function (ctx) {
                    var ann = (c2Data.annual_values || [])[ctx.dataIndex] || 0;
                    return "Est. annual uptake: " + ann + " kg CO₂/yr";
                  },
                },
              },
            },
            scales: { x: { beginAtZero: true, grid: { color: "#e6eee9" } }, y: { grid: { display: false } } },
          },
        });
      }

      // 6. Health Changes Over Time (stacked monthly inspection counts)
      var htCanvas = document.getElementById("healthTimeChart");
      var htData = summary.health_over_time_chart || { labels: [], series: {} };
      if (htCanvas && (htData.labels || []).length > 0) {
        var seriesColors = {
          "Healthy": "#10b981",
          "Needs Attention": "#f59e0b",
          "Critical": "#dc2626",
          "Dry / Dead": "#78350f",
          "Lost / Removed": "#1f2937",
        };
        var datasets = Object.keys(seriesColors).map(function (st) {
          return {
            label: st,
            data: (htData.series && htData.series[st]) ? htData.series[st] : [],
            backgroundColor: seriesColors[st],
            borderColor: seriesColors[st],
            tension: 0.25,
            fill: false,
          };
        });
        new Chart(htCanvas.getContext("2d"), {
          type: "line",
          data: { labels: htData.labels, datasets: datasets },
          options: {
            responsive: true, maintainAspectRatio: false,
            plugins: { legend: { position: "bottom", labels: { boxWidth: 10, font: { size: 11 } } } },
            scales: { y: { beginAtZero: true, ticks: { precision: 0 }, grid: { color: "#e6eee9" } }, x: { grid: { display: false } } },
          },
        });
      }

      // 7. Tree Loss & Replanting Statistics per Campus Zone
      var lrCanvas = document.getElementById("lossReplantChart");
      var lrData = summary.loss_and_replanting_chart || { labels: [], lost: [], proposed: [], planted: [] };
      if (lrCanvas && (lrData.labels || []).length > 0) {
        new Chart(lrCanvas.getContext("2d"), {
          type: "bar",
          data: {
            labels: lrData.labels,
            datasets: [
              { label: "Lost / Dry Trees", data: lrData.lost, backgroundColor: "#1f2937", borderRadius: 5 },
              { label: "Proposed Replantings", data: lrData.proposed, backgroundColor: "#2563eb", borderRadius: 5 },
              { label: "Planted / Monitoring", data: lrData.planted, backgroundColor: "#10b981", borderRadius: 5 },
            ],
          },
          options: {
            responsive: true, maintainAspectRatio: false,
            onClick: function (_evt, el) { if (el.length) applyChartFilter({ zone: lrData.labels[el[0].index] }); },
            plugins: { legend: { position: "bottom" } },
            scales: { y: { beginAtZero: true, ticks: { precision: 0 }, grid: { color: "#e6eee9" } }, x: { grid: { display: false } } },
          },
        });
      }
    }
  });
})();
