/* Shared helpers for BMSIT&M AI-Powered Campus Tree Inventory */

(function () {
  "use strict";

  window.ECOCANOPY = {
    MAP_CENTER: [13.1331, 77.5685], // BMSIT&M, Yelahanka, Bengaluru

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
      if (s.indexOf("lost") !== -1 || s.indexOf("no more") !== -1 || s.indexOf("removed") !== -1 || s.indexOf("fallen") !== -1) {
        return "lost";
      }
      if (s.indexOf("dead") !== -1 || s === "dry / dead") {
        return "dead";
      }
      if (s.indexOf("critical") !== -1) {
        return "critical";
      }
      if (s.indexOf("attention") !== -1) {
        return "attention";
      }
      return "healthy";
    },

    makeTreeIcon: function (status) {
      var cls = this.statusClass(status);
      var symbol = "♣";
      if (cls === "lost") symbol = "✕";
      else if (cls === "dead") symbol = "⊘";
      else if (cls === "critical") symbol = "!";
      else if (cls === "attention") symbol = "▲";

      var size = (cls === "lost" || cls === "dead") ? [28, 28] : [30, 34];
      var anchor = (cls === "lost" || cls === "dead") ? [14, 14] : [15, 32];
      return L.divIcon({
        className: "custom-marker-wrap",
        html: '<div class="marker-pin marker-' + cls + '"><span>' + symbol + "</span></div>",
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

    // Matches services/ecology.py: Chave et al. (2014), IPCC (2006), Mokany et al. (2006), Nowak et al. (2007).
    calculateMetrics: function (girthCm, heightM, woodDensity, healthStatus) {
      var g = Math.max(0, parseFloat(girthCm) || 0);
      var h = Math.max(0, parseFloat(heightM) || 0);
      var rho = parseFloat(woodDensity);
      if (!Number.isFinite(rho) || rho < 0.15 || rho > 1.35) rho = 0.6;
      var dbhCm = g / Math.PI;
      var dbhM = dbhCm / 100.0;

      function raw(d, ht) {
        if (d <= 0 || ht <= 0) return { agb: 0, bgb: 0, bio: 0, c: 0, co2: 0 };
        var agb = 0.0673 * Math.pow(rho * d * d * ht, 0.976);
        var bgb = 0.24 * agb;
        var bio = agb + bgb;
        var c = 0.47 * bio;
        return { agb: agb, bgb: bgb, bio: bio, c: c, co2: c * (44.0 / 12.0) };
      }

      var cur = raw(dbhCm, h);
      var sCls = this.statusClass(healthStatus || "Healthy");
      var hf = sCls === "lost" || sCls === "dead" ? 0 : sCls === "critical" ? 0.25 : sCls === "attention" ? 0.65 : 1.0;
      var annualC = 0;
      if (dbhCm > 0 && h > 0 && hf > 0) {
        var taper = dbhCm <= 45 ? 1.0 : dbhCm <= 80 ? 0.72 : 0.48;
        var sap = dbhCm < 8 ? 0.7 : 1.0;
        var nxt = raw(dbhCm + 0.75 * taper * sap, h + 0.35 * taper * (h >= 18 ? 0.35 : 0.75));
        annualC = Math.max(0, Math.min(140, (nxt.c - cur.c) * hf));
      }
      var annualCo2 = annualC * (44.0 / 12.0);
      var annualO2 = annualC * (32.0 / 12.0);

      return {
        dbh_cm: dbhCm,
        dbh_m: dbhM,
        agb_kg: cur.agb,
        bgb_kg: cur.bgb,
        total_biomass_kg: cur.bio,
        carbon_stored_kg: cur.c,
        co2_stored_kg: cur.co2,
        co2_stored_tons: cur.co2 / 1000.0,
        annual_co2_kg: annualCo2,
        annual_o2_kg: annualO2,
      };
    },
  };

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
