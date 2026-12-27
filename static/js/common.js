/* Shared helpers for EcoCanopy — Urban Tree Health Inventory & Geotagging */

(function () {
  "use strict";

  window.ECOCANOPY = {
    MAP_CENTER: [12.9763, 77.5929], // Cubbon Park / MG Road, Bengaluru

    escapeHtml: function (str) {
      if (str === null || str === undefined) return "";
      return String(str)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#39;");
    },

    parseJsonScript: function (id, fallback) {
      var el = document.getElementById(id);
      if (!el) return fallback;
      try {
        return JSON.parse(el.textContent || "null") ?? fallback;
      } catch (_err) {
        return fallback;
      }
    },

    createBaseLayers: function () {
      var street = L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 20,
        attribution: "&copy; OpenStreetMap contributors",
      });
      var satellite = L.tileLayer(
        "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        {
          maxZoom: 20,
          attribution: "Tiles &copy; Esri &mdash; World Imagery",
        }
      );
      return {
        "Street Map": street,
        "Satellite View": satellite,
      };
    },

    statusClass: function (status) {
      var s = String(status || "").toLowerCase();
      if (s.indexOf("no more") !== -1 || s.indexOf("removed") !== -1 || s.indexOf("fallen") !== -1) {
        return "lost";
      }
      if (s.indexOf("critical") !== -1 || s.indexOf("dry") !== -1) {
        return "critical";
      }
      if (s.indexOf("attention") !== -1) {
        return "attention";
      }
      return "healthy";
    },

    makeTreeIcon: function (status) {
      var cls = this.statusClass(status);
      var symbol = "●";
      if (cls === "lost") symbol = "✕";
      else if (cls === "critical") symbol = "!";
      else if (cls === "attention") symbol = "▲";
      else symbol = "♣";

      var size = cls === "lost" ? [28, 28] : [30, 34];
      var anchor = cls === "lost" ? [14, 14] : [15, 32];
      return L.divIcon({
        className: "custom-marker-wrap",
        html:
          '<div class="marker-pin marker-' +
          cls +
          '"><span>' +
          symbol +
          "</span></div>",
        iconSize: size,
        iconAnchor: anchor,
        popupAnchor: [0, -26],
      });
    },

    makeZoneIcon: function () {
      var sproutSvg =
        '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="white" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round">' +
        '<path d="M12 22V12"/><path d="M12 12C12 7 7 5 3 6c0 5 3 8 9 6Z"/>' +
        '<path d="M12 12c0-4 4-7 9-6 0 4-3 8-9 6Z"/></svg>';
      return L.divIcon({
        className: "custom-marker-wrap",
        html: '<div class="marker-pin marker-zone"><span>' + sproutSvg + "</span></div>",
        iconSize: [32, 36],
        iconAnchor: [16, 34],
        popupAnchor: [0, -28],
      });
    },

    makePickerIcon: function () {
      return L.divIcon({
        className: "custom-marker-wrap",
        html: '<div class="marker-pin marker-picker"><span>+</span></div>',
        iconSize: [32, 36],
        iconAnchor: [16, 34],
        popupAnchor: [0, -28],
      });
    },

    calculateMetrics: function (girthCm, heightM) {
      var g = Math.max(0, parseFloat(girthCm) || 0);
      var h = Math.max(0, parseFloat(heightM) || 0);
      var dbhM = g / 100.0 / 3.14159;
      var agb = 0.25 * Math.pow(dbhM, 2) * h * 600.0;
      var bgb = 0.26 * agb;
      var totalBiomass = agb + bgb;
      var carbonStored = 0.5 * totalBiomass;
      var co2Kg = carbonStored * 3.6663;
      return {
        dbh_m: dbhM,
        agb_kg: agb,
        bgb_kg: bgb,
        total_biomass_kg: totalBiomass,
        carbon_stored_kg: carbonStored,
        co2_sequestered_kg: co2Kg,
        co2_sequestered_tons: co2Kg / 1000.0,
      };
    },
  };

  // Global graceful fallback if an external photo fails to load
  document.addEventListener(
    "error",
    function (ev) {
      var target = ev.target;
      if (target && target.tagName === "IMG" && !target.dataset.fallbackApplied) {
        var placeholder = document.body.getAttribute("data-placeholder-url");
        if (placeholder) {
          target.dataset.fallbackApplied = "1";
          target.src = placeholder;
        }
      }
    },
    true
  );

  // Mobile navigation toggle & flash alert dismissal
  document.addEventListener("DOMContentLoaded", function () {
    var navToggle = document.getElementById("navToggle");
    var navLinks = document.getElementById("navLinks");
    if (navToggle && navLinks) {
      navToggle.addEventListener("click", function () {
        var isOpen = navLinks.classList.toggle("open");
        navToggle.setAttribute("aria-expanded", String(isOpen));
      });
    }

    document.querySelectorAll("[data-dismiss-alert]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var alertEl = btn.closest(".alert");
        if (alertEl) alertEl.remove();
      });
    });
  });
})();
