/* Add Tree Form: GPS Capture, Map Picker, Photo Preview & Live Ecological Metrics */

(function () {
  "use strict";

  document.addEventListener("DOMContentLoaded", function () {
    var latInput = document.getElementById("latitude");
    var lngInput = document.getElementById("longitude");
    var gpsBtn = document.getElementById("gpsCaptureBtn");
    var gpsStatus = document.getElementById("gpsStatus");
    var girthInput = document.getElementById("girth_cm");
    var heightInput = document.getElementById("height_m");
    var densityInput = document.getElementById("wood_density");
    var statusInput = document.getElementById("health_status");
    var lossBox = document.getElementById("addLossBox");
    var photoInput = document.getElementById("photo");
    var previewWrap = document.getElementById("photoPreviewWrap");
    var previewImg = document.getElementById("photoPreviewImg");
    var pickerEl = document.getElementById("pickerMap");

    function updateCo2Preview() {
      var m = window.ECOCANOPY.calculateMetrics(
        girthInput ? girthInput.value : 0,
        heightInput ? heightInput.value : 0,
        densityInput ? densityInput.value : 0.6,
        statusInput ? statusInput.value : "Healthy"
      );
      var set = function (id, text) {
        var el = document.getElementById(id);
        if (el) el.textContent = text;
      };
      set("prevCo2Kg", m.co2_stored_kg.toFixed(1) + " kg");
      set("prevCo2Tons", m.co2_stored_tons.toFixed(4) + " tons CO₂e");
      set("prevDbh", m.dbh_cm.toFixed(1) + " cm (" + m.dbh_m.toFixed(3) + " m)");
      set("prevAgb", m.agb_kg.toFixed(1) + " kg");
      set("prevBgb", m.bgb_kg.toFixed(1) + " kg");
      set("prevBiomass", m.total_biomass_kg.toFixed(1) + " kg");
      set("prevCarbon", m.carbon_stored_kg.toFixed(1) + " kg C");
      set("prevAnnualCo2", m.annual_co2_kg.toFixed(1) + " kg/yr");
      set("prevAnnualO2", m.annual_o2_kg.toFixed(1) + " kg/yr");
    }

    if (girthInput) girthInput.addEventListener("input", updateCo2Preview);
    if (heightInput) heightInput.addEventListener("input", updateCo2Preview);
    if (statusInput) statusInput.addEventListener("change", updateCo2Preview);
    updateCo2Preview();

    function toggleLossBox() {
      if (!statusInput || !lossBox) return;
      var isLost = statusInput.value === "Lost / Removed" || statusInput.value === "No More (Removed/Fallen)";
      lossBox.classList.toggle("hidden", !isLost);
      var banner = document.getElementById("co2HighlightBox");
      var label = document.getElementById("prevCo2Label");
      if (banner) banner.classList.toggle("is-lost", isLost || statusInput.value === "Dry / Dead");
      if (label) {
        label.textContent = isLost
          ? "Historical Carbon Lost (Auto-triggers Replacement)"
          : "Total CO₂e Stored (Standing Stock)";
      }
    }
    if (statusInput) {
      statusInput.addEventListener("change", toggleLossBox);
      toggleLossBox();
    }

    if (photoInput && previewWrap && previewImg) {
      photoInput.addEventListener("change", function () {
        var file = photoInput.files && photoInput.files[0];
        if (!file) { previewWrap.classList.add("hidden"); return; }
        var reader = new FileReader();
        reader.onload = function (ev) {
          previewImg.src = ev.target.result;
          previewWrap.classList.remove("hidden");
        };
        reader.readAsDataURL(file);
      });
    }

    var map = null;
    var marker = null;
    var gpsSourceInp = document.getElementById("gps_source");
    var gpsAccInp = document.getElementById("gps_accuracy_m");
    var osmPreview = document.getElementById("manualOsmPreview");

    function updateOsmLink(latNum, lngNum) {
      if (!osmPreview) return;
      if (Number.isFinite(latNum) && Number.isFinite(lngNum) && latNum >= -90 && latNum <= 90 && lngNum >= -180 && lngNum <= 180) {
        osmPreview.href = "https://www.openstreetmap.org/?mlat=" + latNum.toFixed(6) + "&mlon=" + lngNum.toFixed(6) + "#map=19/" + latNum.toFixed(6) + "/" + lngNum.toFixed(6);
        osmPreview.classList.remove("hidden");
      } else {
        osmPreview.classList.add("hidden");
      }
    }

    function setCoords(lat, lng, pan, sourceLabel, accuracyM) {
      var latNum = Number(lat);
      var lngNum = Number(lng);
      if (!Number.isFinite(latNum) || !Number.isFinite(lngNum)) return;
      if (latInput) latInput.value = latNum.toFixed(6);
      if (lngInput) lngInput.value = lngNum.toFixed(6);
      if (gpsSourceInp) gpsSourceInp.value = sourceLabel || "Manual";
      if (gpsAccInp) gpsAccInp.value = (accuracyM !== undefined && accuracyM !== null) ? String(accuracyM) : "";
      if (marker) {
        marker.setLatLng([latNum, lngNum]);
        if (!map.hasLayer(marker)) marker.addTo(map);
      }
      if (map && pan) map.setView([latNum, lngNum], Math.max(map.getZoom(), 17));
      updateOsmLink(latNum, lngNum);
    }

    if (pickerEl && typeof L !== "undefined") {
      var initLat = parseFloat(latInput && latInput.value);
      var initLng = parseFloat(lngInput && lngInput.value);
      var hasInit = Number.isFinite(initLat) && Number.isFinite(initLng);
      var startLat = hasInit ? initLat : window.ECOCANOPY.MAP_CENTER[0];
      var startLng = hasInit ? initLng : window.ECOCANOPY.MAP_CENTER[1];
      var baseLayers = window.ECOCANOPY.createBaseLayers();
      map = L.map("pickerMap", { center: [startLat, startLng], zoom: 16, layers: [baseLayers["Street Map"]] });
      L.control.layers(baseLayers, null, { position: "topright" }).addTo(map);
      marker = L.marker([startLat, startLng], { icon: window.ECOCANOPY.makePickerIcon(), draggable: true });
      if (hasInit) {
        marker.addTo(map);
        updateOsmLink(initLat, initLng);
      }
      marker.on("dragend", function () {
        var pos = marker.getLatLng();
        setCoords(pos.lat, pos.lng, false, "Manual", "");
        if (gpsStatus) gpsStatus.textContent = "Pin dragged to " + pos.lat.toFixed(5) + ", " + pos.lng.toFixed(5) + " (Manual).";
      });
      map.on("click", function (ev) {
        setCoords(ev.latlng.lat, ev.latlng.lng, false, "Manual", "");
        if (gpsStatus) gpsStatus.textContent = "Selected: " + ev.latlng.lat.toFixed(5) + ", " + ev.latlng.lng.toFixed(5) + " (Manual map pick).";
      });
      [latInput, lngInput].forEach(function (inp) {
        if (!inp) return;
        inp.addEventListener("change", function () {
          var la = parseFloat(latInput.value);
          var ln = parseFloat(lngInput.value);
          if (Number.isFinite(la) && Number.isFinite(ln)) setCoords(la, ln, true, "Manual", "");
        });
      });
    } else if (pickerEl) {
      pickerEl.innerHTML = '<div class="map-fallback">Map tiles unavailable offline. Enter coordinates manually or use Capture GPS.</div>';
    }

    if (gpsBtn) {
      gpsBtn.addEventListener("click", function () {
        if (!navigator.geolocation) {
          if (gpsStatus) gpsStatus.textContent = "Geolocation not supported. Click the map or enter coordinates manually.";
          return;
        }
        gpsBtn.disabled = true;
        if (gpsStatus) gpsStatus.textContent = "Requesting browser location permission...";
        navigator.geolocation.getCurrentPosition(
          function (pos) {
            gpsBtn.disabled = false;
            var acc = Math.round((pos.coords.accuracy || 0) * 10) / 10;
            setCoords(pos.coords.latitude, pos.coords.longitude, true, "GPS", acc);
            if (gpsStatus) gpsStatus.textContent = "GPS captured (±" + Math.round(acc) + " m accuracy) — source: GPS.";
          },
          function (err) {
            gpsBtn.disabled = false;
            if (gpsStatus) gpsStatus.textContent = "GPS error (" + (err.message || "permission denied") + "). Click map or enter coordinates manually.";
          },
          { enableHighAccuracy: true, timeout: 10000, maximumAge: 0 }
        );
      });
    }
  });
})();
