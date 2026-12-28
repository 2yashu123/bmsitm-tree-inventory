/* Smart 12-Factor Replantation Planner & Species Comparison Matrix */

(function () {
  "use strict";

  document.addEventListener("DOMContentLoaded", function () {
    var ctx = window.ECOCANOPY.parseJsonScript("planner-map-data", { trees: [], zones: [], lostTrees: [] });
    var initialRec = window.ECOCANOPY.parseJsonScript("planner-default-rec", { species: [] });
    var esc = window.ECOCANOPY.escapeHtml;
    var placeholder = document.body.getAttribute("data-placeholder-url") || "";

    var latInput = document.getElementById("zone_latitude");
    var lngInput = document.getElementById("zone_longitude");
    var nameInput = document.getElementById("zone_name");
    var microSelect = document.getElementById("zone_micro_environment");
    var airSelect = document.getElementById("zone_air_quality_context");
    var sunSelect = document.getElementById("zone_sunlight");
    var soilSelect = document.getElementById("zone_soil_type");
    var moistSelect = document.getElementById("zone_soil_moisture");
    var waterSelect = document.getElementById("zone_water");
    var tempInput = document.getElementById("zone_temp");
    var rainInput = document.getElementById("zone_rain");
    var spaceSelect = document.getElementById("zone_space");
    var rootSelect = document.getElementById("zone_root");
    var sizeSelect = document.getElementById("zone_size");
    var nativeSelect = document.getElementById("zone_native");
    var selectedSpeciesInput = document.getElementById("zone_selected_species");

    var originInput = document.getElementById("zone_origin_type");
    var prevCodeInput = document.getElementById("zone_previous_tree_code");
    var prioritySelect = document.getElementById("zone_priority");
    var lostSelectWrap = document.getElementById("lostTreeSelectWrap");
    var lostSelect = document.getElementById("lostTreeDropdown");
    var modeBarrenBtn = document.getElementById("modeBarrenBtn");
    var modeLostBtn = document.getElementById("modeLostBtn");
    var pinStatus = document.getElementById("plannerPinStatus");
    var refreshBtn = document.getElementById("refreshRecBtn");
    var recContainer = document.getElementById("liveRecContainer");
    var recRationale = document.getElementById("liveRecRationale");
    var recTags = document.getElementById("liveRecTags");
    var compareSection = document.getElementById("compareSection");
    var compareTable = document.getElementById("compareTable");
    var clearCompareBtn = document.getElementById("clearCompareBtn");

    var currentSpecies = (initialRec && initialRec.species) ? initialRec.species : [];
    var comparedSet = new Map();
    var map = null;
    var targetMarker = null;

    function placeTargetPin(lat, lng, pan) {
      var la = Number(lat);
      var ln = Number(lng);
      if (!Number.isFinite(la) || !Number.isFinite(ln)) return;
      if (latInput) latInput.value = la.toFixed(6);
      if (lngInput) lngInput.value = ln.toFixed(6);
      if (map) {
        if (!targetMarker) {
          targetMarker = L.marker([la, ln], { icon: window.ECOCANOPY.makePickerIcon(), draggable: true }).addTo(map);
          targetMarker.on("dragend", function () {
            var pos = targetMarker.getLatLng();
            if (latInput) latInput.value = pos.lat.toFixed(6);
            if (lngInput) lngInput.value = pos.lng.toFixed(6);
          });
        } else {
          targetMarker.setLatLng([la, ln]);
        }
        if (pan) map.setView([la, ln], 17);
      }
      if (pinStatus) pinStatus.textContent = "Selected spot: " + la.toFixed(5) + ", " + ln.toFixed(5);
    }

    var mapEl = document.getElementById("plannerMap");
    if (mapEl && typeof L !== "undefined") {
      var baseLayers = window.ECOCANOPY.createBaseLayers();
      map = L.map("plannerMap", { center: window.ECOCANOPY.MAP_CENTER, zoom: 16, layers: [baseLayers["Street Map"]] });
      L.control.layers(baseLayers, null, { position: "topright" }).addTo(map);

      var bounds = [];
      (ctx.trees || []).forEach(function (t) {
        L.marker([t.latitude, t.longitude], { icon: window.ECOCANOPY.makeTreeIcon(t.health_status) })
          .addTo(map)
          .bindTooltip(esc(t.tree_code) + " • " + esc(t.common_name));
        bounds.push([t.latitude, t.longitude]);
      });
      (ctx.zones || []).forEach(function (z) {
        L.marker([z.latitude, z.longitude], { icon: window.ECOCANOPY.makeZoneIcon() })
          .addTo(map)
          .bindPopup(
            '<div class="map-popup"><h4>' + esc(z.zone_name) + "</h4><p><strong>" +
            esc(z.priority) + "</strong> • " + esc(z.plantation_status || "Proposed") + "</p>" +
            (z.selected_species ? "<p><em>" + esc(z.selected_species) + "</em></p>" : "") + "</div>"
          );
        bounds.push([z.latitude, z.longitude]);
      });
      if (bounds.length) map.fitBounds(bounds, { padding: [36, 36], maxZoom: 17 });
      map.on("click", function (ev) { setMode("Barren Gap"); placeTargetPin(ev.latlng.lat, ev.latlng.lng, false); });
    } else if (mapEl) {
      mapEl.innerHTML = '<div class="map-fallback">Map offline. Enter coordinates or pick a lost tree site.</div>';
    }

    function setMode(mode) {
      var isLost = mode === "Lost Tree Replacement";
      if (originInput) originInput.value = mode;
      if (modeBarrenBtn) modeBarrenBtn.classList.toggle("active", !isLost);
      if (modeLostBtn) modeLostBtn.classList.toggle("active", isLost);
      if (lostSelectWrap) lostSelectWrap.classList.toggle("hidden", !isLost);
      if (!isLost && prevCodeInput) prevCodeInput.value = "";
      if (isLost && prioritySelect) prioritySelect.value = "High";
    }
    if (modeBarrenBtn) modeBarrenBtn.addEventListener("click", function () { setMode("Barren Gap"); });
    if (modeLostBtn) modeLostBtn.addEventListener("click", function () { setMode("Lost Tree Replacement"); });

    if (lostSelect) {
      lostSelect.addEventListener("change", function () {
        var found = (ctx.lostTrees || []).find(function (t) { return t.tree_code === lostSelect.value; });
        if (!found) return;
        if (prevCodeInput) prevCodeInput.value = found.tree_code;
        if (nameInput) nameInput.value = found.zone_name + " (" + found.tree_code + " Replacement)";
        if (microSelect) microSelect.value = found.micro_environment;
        if (prioritySelect) prioritySelect.value = "High";
        placeTargetPin(found.latitude, found.longitude, true);
        fetchRecommendations();
      });
    }

    function renderComparisonMatrix() {
      if (!compareSection || !compareTable) return;
      var items = Array.from(comparedSet.values());
      if (items.length < 2) {
        compareSection.classList.add("hidden");
        return;
      }
      compareSection.classList.remove("hidden");
      var rows = [
        ["Category", function (s) { return s.species_category; }],
        ["Suitability Score", function (s) { return s.suitability_score + "%"; }],
        ["Sunlight", function (s) { return s.sunlight_req; }],
        ["Water Need", function (s) { return s.water_req; }],
        ["Space / Canopy", function (s) { return s.space_needed + " / " + s.canopy_size; }],
        ["Root Behavior", function (s) { return s.root_behavior; }],
        ["Growth Rate", function (s) { return s.growth_rate; }],
        ["Maintenance", function (s) { return s.maintenance; }],
        ["Est. CO₂ (maturing)", function (s) { return "~" + s.est_annual_co2_kg + " kg/yr"; }],
        ["Est. O₂ (maturing)", function (s) { return "~" + s.est_annual_o2_kg + " kg/yr"; }],
        ["Biodiversity", function (s) { return s.biodiversity_benefits; }],
      ];
      var head = "<thead><tr><th>Factor</th>" + items.map(function (s) {
        return "<th>" + esc(s.common_name) + "<br><em style='font-weight:400;font-size:0.75rem;'>" + esc(s.scientific_name) + "</em></th>";
      }).join("") + "</tr></thead>";
      var body = "<tbody>" + rows.map(function (r) {
        return "<tr><td><strong>" + esc(r[0]) + "</strong></td>" + items.map(function (s) {
          return "<td class='text-small'>" + esc(r[1](s)) + "</td>";
        }).join("") + "</tr>";
      }).join("") + "</tbody>";
      compareTable.innerHTML = head + body;
    }

    function bindSpeciesCardEvents() {
      if (!recContainer) return;
      recContainer.querySelectorAll("[data-select-species]").forEach(function (btn) {
        btn.addEventListener("click", function () {
          var sci = btn.getAttribute("data-select-species");
          if (selectedSpeciesInput) selectedSpeciesInput.value = sci;
          selectedSpeciesInput.scrollIntoView({ behavior: "smooth", block: "center" });
        });
      });
      recContainer.querySelectorAll("[data-compare-species]").forEach(function (cb) {
        cb.addEventListener("change", function () {
          var sci = cb.getAttribute("data-compare-species");
          var found = currentSpecies.find(function (s) { return s.scientific_name === sci; });
          if (!found) return;
          if (cb.checked) comparedSet.set(sci, found);
          else comparedSet.delete(sci);
          renderComparisonMatrix();
        });
      });
    }

    function renderRecommendations(data) {
      if (!recContainer || !data) return;
      currentSpecies = data.species || [];
      comparedSet.clear();
      if (recRationale) recRationale.textContent = data.rationale || "";
      if (recTags) {
        recTags.innerHTML = (data.matched_labels || []).map(function (l) {
          return '<span class="badge badge-forest">' + esc(l) + "</span>";
        }).join(" ");
      }
      if (!currentSpecies.length) {
        recContainer.innerHTML = '<div class="empty-state">No matching species found.</div>';
        return;
      }
      recContainer.innerHTML = currentSpecies.map(function (sp) {
        var imgUrl = sp.photo_url || placeholder;
        return (
          '<div class="species-rec-card">' +
          '<img src="' + esc(imgUrl) + '" alt="' + esc(sp.common_name) + '" style="width:100%;height:110px;object-fit:cover;border-radius:8px;margin-bottom:0.45rem;" loading="lazy">' +
          '<div style="display:flex;justify-content:space-between;align-items:flex-start;gap:6px;">' +
          "<h5>" + esc(sp.common_name) + "</h5>" +
          '<span class="badge badge-healthy" style="font-size:0.68rem;">' + Number(sp.suitability_score).toFixed(0) + "%</span></div>" +
          '<div class="species-rec-sci">' + esc(sp.scientific_name) + " &bull; " + esc(sp.species_category) + "</div>" +
          (sp.kannada_name ? '<div class="text-small text-muted">' + esc(sp.kannada_name) + "</div>" : "") +
          '<p class="text-small mt-1 mb-1"><strong>Why:</strong> ' + esc(sp.reason) + "</p>" +
          '<div class="text-small text-muted mb-1">Sun: ' + esc(sp.sunlight_req) + " &bull; Water: " + esc(sp.water_req) + " &bull; Space: " + esc(sp.space_needed) + "<br>Growth: " + esc(sp.growth_rate) + " &bull; Maint: " + esc(sp.maintenance) + " &bull; Est. CO₂: ~" + Number(sp.est_annual_co2_kg).toFixed(1) + " kg/yr</div>" +
          (sp.caution ? '<div class="text-small" style="color:#991b1b;">' + esc(sp.caution) + "</div>" : "") +
          '<div class="flex-wrap mt-1" style="justify-content:space-between;align-items:center;">' +
          '<button type="button" class="btn btn-emerald btn-sm" data-select-species="' + esc(sp.scientific_name) + '">Select</button>' +
          '<label class="text-small" style="display:flex;gap:0.25rem;align-items:center;cursor:pointer;"><input type="checkbox" data-compare-species="' + esc(sp.scientific_name) + '"> Compare</label>' +
          "</div></div>"
        );
      }).join("");
      bindSpeciesCardEvents();
      renderComparisonMatrix();
    }

    function fetchRecommendations() {
      var params = new URLSearchParams({
        micro_environment: microSelect ? microSelect.value : "",
        air_quality_context: airSelect ? airSelect.value : "",
        sunlight: sunSelect ? sunSelect.value : "",
        soil_type: soilSelect ? soilSelect.value : "",
        soil_moisture: moistSelect ? moistSelect.value : "",
        water_availability: waterSelect ? waterSelect.value : "",
        avg_temp_c: tempInput ? tempInput.value : "24",
        rainfall_mm: rainInput ? rainInput.value : "970",
        planting_space: spaceSelect ? spaceSelect.value : "Medium",
        root_clearance: rootSelect ? rootSelect.value : "Moderate",
        size_preference: sizeSelect ? sizeSelect.value : "Any",
        native_preference: nativeSelect ? nativeSelect.value : "Prefer Native",
      });
      fetch("/api/recommend/v2?" + params.toString())
        .then(function (r) { return r.json(); })
        .then(renderRecommendations)
        .catch(function () { if (recRationale) recRationale.textContent = "Could not refresh recommendations right now."; });
    }

    [microSelect, airSelect, sunSelect, soilSelect, moistSelect, waterSelect, spaceSelect, rootSelect, sizeSelect, nativeSelect].forEach(function (el) {
      if (el) el.addEventListener("change", fetchRecommendations);
    });
    if (refreshBtn) refreshBtn.addEventListener("click", fetchRecommendations);
    if (clearCompareBtn) {
      clearCompareBtn.addEventListener("click", function () {
        comparedSet.clear();
        if (recContainer) recContainer.querySelectorAll("[data-compare-species]").forEach(function (cb) { cb.checked = false; });
        renderComparisonMatrix();
      });
    }

    // Load photos/comparison checkboxes on initial default top 5
    fetchRecommendations();

    document.querySelectorAll("[data-locate-lat]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var la = parseFloat(btn.getAttribute("data-locate-lat"));
        var ln = parseFloat(btn.getAttribute("data-locate-lng"));
        if (map && Number.isFinite(la) && Number.isFinite(ln)) {
          map.setView([la, ln], 18);
          mapEl.scrollIntoView({ behavior: "smooth", block: "center" });
        }
      });
    });

    document.querySelectorAll("[data-toggle-confirm]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var p = document.getElementById(btn.getAttribute("data-toggle-confirm"));
        if (p) p.classList.toggle("hidden");
      });
    });
  });
})();
