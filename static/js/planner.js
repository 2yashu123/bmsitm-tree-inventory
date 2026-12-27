/* Maintenance & Environmental Replanting Planner JS */

(function () {
  "use strict";

  document.addEventListener("DOMContentLoaded", function () {
    var ctx = window.BMSIT.parseJsonScript("planner-map-data", {
      trees: [],
      zones: [],
      lostTrees: [],
    });
    var esc = window.BMSIT.escapeHtml;

    var latInput = document.getElementById("zone_latitude");
    var lngInput = document.getElementById("zone_longitude");
    var nameInput = document.getElementById("zone_name");
    var microSelect = document.getElementById("zone_micro_environment");
    var airSelect = document.getElementById("zone_air_quality_context");
    var originInput = document.getElementById("zone_origin_type");
    var prevCodeInput = document.getElementById("zone_previous_tree_code");
    var prioritySelect = document.getElementById("zone_priority");
    var lostSelectWrap = document.getElementById("lostTreeSelectWrap");
    var lostSelect = document.getElementById("lostTreeDropdown");
    var modeBarrenBtn = document.getElementById("modeBarrenBtn");
    var modeLostBtn = document.getElementById("modeLostBtn");
    var pinStatus = document.getElementById("plannerPinStatus");
    var recContainer = document.getElementById("liveRecContainer");
    var recRationale = document.getElementById("liveRecRationale");
    var recTags = document.getElementById("liveRecTags");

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
          targetMarker = L.marker([la, ln], {
            icon: window.BMSIT.makePickerIcon(),
            draggable: true,
          }).addTo(map);
          targetMarker.on("dragend", function () {
            var pos = targetMarker.getLatLng();
            if (latInput) latInput.value = pos.lat.toFixed(6);
            if (lngInput) lngInput.value = pos.lng.toFixed(6);
            if (pinStatus) {
              pinStatus.textContent =
                "Target moved to " + pos.lat.toFixed(5) + ", " + pos.lng.toFixed(5);
            }
          });
        } else {
          targetMarker.setLatLng([la, ln]);
        }
        if (pan) map.setView([la, ln], 18);
      }
      if (pinStatus) {
        pinStatus.textContent =
          "Selected planting spot: " + la.toFixed(5) + ", " + ln.toFixed(5);
      }
    }

    // 1. Initialize Planner Map
    var mapEl = document.getElementById("plannerMap");
    if (mapEl && typeof L !== "undefined") {
      var baseLayers = window.BMSIT.createBaseLayers();
      map = L.map("plannerMap", {
        center: window.BMSIT.CAMPUS_CENTER,
        zoom: 17,
        layers: [baseLayers["Street Map"]],
      });
      L.control.layers(baseLayers, null, { position: "topright" }).addTo(map);

      var bounds = [];
      (ctx.trees || []).forEach(function (t) {
        var m = L.marker([t.latitude, t.longitude], {
          icon: window.BMSIT.makeTreeIcon(t.health_status),
        }).addTo(map);
        m.bindTooltip(esc(t.tree_code) + " • " + esc(t.common_name));
        bounds.push([t.latitude, t.longitude]);
      });

      (ctx.zones || []).forEach(function (z) {
        var zm = L.marker([z.latitude, z.longitude], {
          icon: window.BMSIT.makeZoneIcon(),
        }).addTo(map);
        zm.bindPopup(
          '<div class="map-popup"><h4>' +
            esc(z.zone_name) +
            "</h4><p><strong>" +
            esc(z.priority) +
            " Priority</strong> • " +
            esc(z.origin_type) +
            '</p><div class="map-popup-species">' +
            esc(z.recommended_species) +
            "</div></div>"
        );
        bounds.push([z.latitude, z.longitude]);
      });

      if (bounds.length > 0) {
        map.fitBounds(bounds, { padding: [32, 32], maxZoom: 18 });
      }

      map.on("click", function (ev) {
        setMode("Barren Gap");
        placeTargetPin(ev.latlng.lat, ev.latlng.lng, false);
      });
    } else if (mapEl) {
      mapEl.innerHTML =
        '<div class="map-fallback">Map tiles offline. Enter coordinates or pick a lost tree site from the dropdown.</div>';
    }

    // 2. Mode Switcher (Barren Gap vs Lost Tree Replacement)
    function setMode(mode) {
      var isLost = mode === "Lost Tree Replacement";
      if (originInput) originInput.value = mode;
      if (modeBarrenBtn) modeBarrenBtn.classList.toggle("active", !isLost);
      if (modeLostBtn) modeLostBtn.classList.toggle("active", isLost);
      if (lostSelectWrap) lostSelectWrap.classList.toggle("hidden", !isLost);
      if (!isLost && prevCodeInput) prevCodeInput.value = "";
      if (isLost && prioritySelect) prioritySelect.value = "High";
    }

    if (modeBarrenBtn) {
      modeBarrenBtn.addEventListener("click", function () { setMode("Barren Gap"); });
    }
    if (modeLostBtn) {
      modeLostBtn.addEventListener("click", function () { setMode("Lost Tree Replacement"); });
    }

    if (lostSelect) {
      lostSelect.addEventListener("change", function () {
        var code = lostSelect.value;
        var found = (ctx.lostTrees || []).find(function (t) { return t.tree_code === code; });
        if (!found) return;
        if (prevCodeInput) prevCodeInput.value = found.tree_code;
        if (nameInput) nameInput.value = found.zone_name + " (" + found.tree_code + " Replacement)";
        if (microSelect) microSelect.value = found.micro_environment;
        if (airSelect) {
          if (found.micro_environment === "High Dust / Roadside Pollution") {
            airSelect.value = "High PM2.5 / Vehicle Exhaust";
          } else if (found.micro_environment === "Open Sunny Lawn") {
            airSelect.value = "Heat Island / High UV";
          } else {
            airSelect.value = "Moderate Campus Air";
          }
        }
        if (prioritySelect) prioritySelect.value = "High";
        placeTargetPin(found.latitude, found.longitude, true);
        fetchRecommendations();
      });
    }

    // 3. Live Environmental Species Recommender via Flask API
    function renderRecommendations(data) {
      if (!recContainer || !data) return;
      if (recRationale) recRationale.textContent = data.rationale || "";
      if (recTags) {
        recTags.innerHTML = (data.matched_labels || [])
          .map(function (lbl) {
            return '<span class="badge badge-forest">' + esc(lbl) + "</span>";
          })
          .join(" ");
      }
      var species = data.species || [];
      if (species.length === 0) {
        recContainer.innerHTML = '<div class="empty-state">No species found for this selection.</div>';
        return;
      }
      recContainer.innerHTML = species
        .map(function (sp) {
          return (
            '<div class="species-rec-card">' +
            '<div style="display:flex;justify-content:space-between;align-items:flex-start;gap:6px;">' +
            "<h5>" +
            esc(sp.common_name) +
            " (" +
            esc(sp.kannada_name) +
            ")</h5>" +
            '<span class="badge badge-healthy" style="font-size:0.68rem;">' +
            esc(sp.apti_rating) +
            "</span></div>" +
            '<div class="species-rec-sci">' +
            esc(sp.scientific_name) +
            "</div>" +
            "<p>" +
            esc(sp.benefit) +
            "</p></div>"
          );
        })
        .join("");
    }

    function fetchRecommendations() {
      if (!microSelect || !airSelect) return;
      var url =
        "/api/recommend?micro_environment=" +
        encodeURIComponent(microSelect.value) +
        "&air_quality_context=" +
        encodeURIComponent(airSelect.value);
      fetch(url)
        .then(function (resp) { return resp.json(); })
        .then(renderRecommendations)
        .catch(function () {
          if (recRationale) {
            recRationale.textContent = "Could not refresh recommendations right now. Please try again.";
          }
        });
    }

    if (microSelect) microSelect.addEventListener("change", fetchRecommendations);
    if (airSelect) airSelect.addEventListener("change", fetchRecommendations);

    // 4. Locate buttons on Saved Zones list
    document.querySelectorAll("[data-locate-lat]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var la = parseFloat(btn.getAttribute("data-locate-lat"));
        var ln = parseFloat(btn.getAttribute("data-locate-lng"));
        if (map && Number.isFinite(la) && Number.isFinite(ln)) {
          map.setView([la, ln], 19);
          mapEl.scrollIntoView({ behavior: "smooth", block: "center" });
        }
      });
    });

    // 5. Toggle inline "Confirm Tree Fallen" panel on citizen reports
    document.querySelectorAll("[data-toggle-confirm]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var targetId = btn.getAttribute("data-toggle-confirm");
        var panel = document.getElementById(targetId);
        if (panel) panel.classList.toggle("hidden");
      });
    });
  });
})();
