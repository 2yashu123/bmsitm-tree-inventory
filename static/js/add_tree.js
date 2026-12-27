/* Add Tree Form: Click-on-Map Picker, Geolocation GPS, Photo Preview & Live CO2 */

(function () {
  "use strict";

  document.addEventListener("DOMContentLoaded", function () {
    var latInput = document.getElementById("latitude");
    var lngInput = document.getElementById("longitude");
    var gpsBtn = document.getElementById("gpsCaptureBtn");
    var gpsStatus = document.getElementById("gpsStatus");
    var girthInput = document.getElementById("girth_cm");
    var heightInput = document.getElementById("height_m");
    var statusInput = document.getElementById("health_status");
    var lossBox = document.getElementById("addLossBox");
    var photoInput = document.getElementById("photo");
    var previewWrap = document.getElementById("photoPreviewWrap");
    var previewImg = document.getElementById("photoPreviewImg");
    var pickerEl = document.getElementById("pickerMap");

    // 1. Live CO2 Sequestration Preview
    function updateCo2Preview() {
      var m = window.BMSIT.calculateMetrics(
        girthInput ? girthInput.value : 0,
        heightInput ? heightInput.value : 0
      );
      var set = function (id, text) {
        var el = document.getElementById(id);
        if (el) el.textContent = text;
      };
      set("prevCo2Kg", m.co2_sequestered_kg.toFixed(2) + " kg");
      set("prevCo2Tons", m.co2_sequestered_tons.toFixed(4) + " tons CO2 eq.");
      set("prevDbh", m.dbh_m.toFixed(4) + " m");
      set("prevAgb", m.agb_kg.toFixed(2) + " kg");
      set("prevBgb", m.bgb_kg.toFixed(2) + " kg");
      set("prevBiomass", m.total_biomass_kg.toFixed(2) + " kg");
      set("prevCarbon", m.carbon_stored_kg.toFixed(2) + " kg");
    }

    if (girthInput) girthInput.addEventListener("input", updateCo2Preview);
    if (heightInput) heightInput.addEventListener("input", updateCo2Preview);
    updateCo2Preview();

    // 2. Toggle loss fields if user chooses "No More (Removed/Fallen)"
    function toggleLossBox() {
      if (!statusInput || !lossBox) return;
      var isLost = statusInput.value === "No More (Removed/Fallen)";
      lossBox.classList.toggle("hidden", !isLost);
      var banner = document.getElementById("co2HighlightBox");
      var label = document.getElementById("prevCo2Label");
      if (banner) banner.classList.toggle("is-lost", isLost);
      if (label) {
        label.textContent = isLost
          ? "Historical Carbon Lost (Auto-triggers Replanting)"
          : "Estimated Active CO2 Sequestered";
      }
    }

    if (statusInput) {
      statusInput.addEventListener("change", toggleLossBox);
      toggleLossBox();
    }

    // 3. Photo upload preview
    if (photoInput && previewWrap && previewImg) {
      photoInput.addEventListener("change", function () {
        var file = photoInput.files && photoInput.files[0];
        if (!file) {
          previewWrap.classList.add("hidden");
          return;
        }
        var reader = new FileReader();
        reader.onload = function (ev) {
          previewImg.src = ev.target.result;
          previewWrap.classList.remove("hidden");
        };
        reader.readAsDataURL(file);
      });
    }

    // 4. Interactive Coordinate Picker Map
    var map = null;
    var marker = null;

    function setCoords(lat, lng, pan) {
      var latNum = Number(lat);
      var lngNum = Number(lng);
      if (!Number.isFinite(latNum) || !Number.isFinite(lngNum)) return;
      if (latInput) latInput.value = latNum.toFixed(6);
      if (lngInput) lngInput.value = lngNum.toFixed(6);
      if (marker) marker.setLatLng([latNum, lngNum]);
      if (map && pan) map.setView([latNum, lngNum], Math.max(map.getZoom(), 18));
    }

    if (pickerEl && typeof L !== "undefined") {
      var startLat = parseFloat(latInput && latInput.value) || window.BMSIT.CAMPUS_CENTER[0];
      var startLng = parseFloat(lngInput && lngInput.value) || window.BMSIT.CAMPUS_CENTER[1];

      var baseLayers = window.BMSIT.createBaseLayers();
      map = L.map("pickerMap", {
        center: [startLat, startLng],
        zoom: 17,
        layers: [baseLayers["Street Map"]],
      });
      L.control.layers(baseLayers, null, { position: "topright" }).addTo(map);

      marker = L.marker([startLat, startLng], {
        icon: window.BMSIT.makePickerIcon(),
        draggable: true,
      }).addTo(map);

      marker.on("dragend", function () {
        var pos = marker.getLatLng();
        setCoords(pos.lat, pos.lng, false);
        if (gpsStatus) gpsStatus.textContent = "Pin dragged to " + pos.lat.toFixed(5) + ", " + pos.lng.toFixed(5);
      });

      map.on("click", function (ev) {
        setCoords(ev.latlng.lat, ev.latlng.lng, false);
        if (gpsStatus) {
          gpsStatus.textContent =
            "Map spot selected: " + ev.latlng.lat.toFixed(5) + ", " + ev.latlng.lng.toFixed(5);
        }
      });

      [latInput, lngInput].forEach(function (inp) {
        if (!inp) return;
        inp.addEventListener("change", function () {
          var la = parseFloat(latInput.value);
          var ln = parseFloat(lngInput.value);
          if (Number.isFinite(la) && Number.isFinite(ln)) {
            setCoords(la, ln, true);
          }
        });
      });
    } else if (pickerEl) {
      pickerEl.innerHTML =
        '<div class="map-fallback">Map tiles unavailable offline. Enter coordinates manually or use Auto-Capture GPS.</div>';
    }

    // 5. Auto-Capture GPS Location
    if (gpsBtn) {
      gpsBtn.addEventListener("click", function () {
        if (!navigator.geolocation) {
          if (gpsStatus) gpsStatus.textContent = "Geolocation is not supported in this browser. Pick a spot on the map instead.";
          return;
        }
        gpsBtn.disabled = true;
        if (gpsStatus) gpsStatus.textContent = "Capturing GPS location...";
        navigator.geolocation.getCurrentPosition(
          function (pos) {
            gpsBtn.disabled = false;
            setCoords(pos.coords.latitude, pos.coords.longitude, true);
            if (gpsStatus) {
              gpsStatus.textContent =
                "GPS captured (±" + Math.round(pos.coords.accuracy || 0) + " m accuracy).";
            }
          },
          function (err) {
            gpsBtn.disabled = false;
            if (gpsStatus) {
              gpsStatus.textContent =
                "Unable to get GPS (" + (err.message || "permission denied") + "). Click the map to set coordinates.";
            }
          },
          { enableHighAccuracy: true, timeout: 10000, maximumAge: 0 }
        );
      });
    }
  });
})();
