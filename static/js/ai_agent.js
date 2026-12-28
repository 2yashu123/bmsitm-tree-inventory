/* Autonomous AI Tree Identification Studio (SSE Streaming + 8-Tab Profile + Auto Save) */

(function () {
  "use strict";

  document.addEventListener("DOMContentLoaded", function () {
    var esc = window.ECOCANOPY.escapeHtml;
    var csrfMeta = document.querySelector('meta[name="csrf-token"]');
    var csrfToken = csrfMeta ? csrfMeta.getAttribute("content") : "";

    var dropzone = document.getElementById("dropzone");
    var camInput = document.getElementById("agentCameraInput");
    var upInput = document.getElementById("agentUploadInput");
    var organSelect = document.getElementById("agentOrganSelect");
    var identifyBtn = document.getElementById("agentIdentifyBtn");
    var resetBtn = document.getElementById("agentResetBtn");
    var thumbStrip = document.getElementById("agentThumbStrip");
    var scannerStage = document.getElementById("scannerStage");
    var scannerEmpty = document.getElementById("scannerEmpty");
    var scannerImg = document.getElementById("scannerImg");
    var qualityBar = document.getElementById("qualityBadgeBar");
    var progressFill = document.getElementById("agentProgressFill");
    var stepsWrap = document.getElementById("agentStepsList");
    var statusBanner = document.getElementById("agentStatusBanner");

    var candSection = document.getElementById("candidatesSection");
    var candGrid = document.getElementById("candidatesGrid");
    var candProvBadge = document.getElementById("candidatesProviderBadge");

    var profSection = document.getElementById("generatedProfileSection");
    var profTabContent = document.getElementById("profileTabContent");
    var saveBtn = document.getElementById("saveToInventoryBtn");
    var saveBanner = document.getElementById("saveStatusBanner");
    var viewMapBtn = document.getElementById("viewOnMapBtn");
    var qrBtn = document.getElementById("generateQrBtn");
    var anotherBtn = document.getElementById("uploadAnotherBtn");

    var lookupInput = document.getElementById("lookupQueryInput");
    var lookupBtn = document.getElementById("lookupSearchBtn");
    var lookupBox = document.getElementById("lookupResultsBox");

    var stagedPhotos = []; // [{file, organ, url}]
    var activeProfile = null;
    var activeCandidates = [];
    var activeTab = "overview";
    var gpsSource = "";
    var gpsAccuracyM = "";
    var isSaving = false;
    var confirmCheck = document.getElementById("speciesConfirmedCheck");
    var saveGateHint = document.getElementById("saveGateHint");
    var optOsmLink = document.getElementById("optOsmLink");
    var optLatEl = document.getElementById("optLat");
    var optLngEl = document.getElementById("optLng");
    var optGpsBtn = document.getElementById("optGpsBtn");
    var optGpsStatus = document.getElementById("optGpsStatus");
    var pickerMapEl = document.getElementById("agentPickerMap");
    var pickerMap = null;
    var pickerMarker = null;

    function hasValidCoords() {
      if (!optLatEl || !optLngEl) return false;
      var rawLa = optLatEl.value.trim();
      var rawLn = optLngEl.value.trim();
      if (!rawLa || !rawLn) return false;
      var la = parseFloat(rawLa);
      var ln = parseFloat(rawLn);
      return Number.isFinite(la) && Number.isFinite(ln) && la >= -90 && la <= 90 && ln >= -180 && ln <= 180;
    }

    function syncConfirmGate() {
      if (!saveBtn) return;
      var coordsOk = hasValidCoords();
      var confOk = !!(confirmCheck && confirmCheck.checked);
      saveBtn.disabled = isSaving || !(activeProfile && coordsOk && confOk);
      if (saveGateHint) {
        if (!coordsOk && !confOk) {
          saveGateHint.style.color = "#fde68a";
          saveGateHint.textContent = "To enable Save: capture GPS (or click the tree spot on the map) AND tick Confirm Species Identification.";
        } else if (!coordsOk) {
          saveGateHint.style.color = "#fde68a";
          saveGateHint.textContent = "GPS coordinates required: click Capture GPS or click the exact tree spot on the map above.";
        } else if (!confOk) {
          saveGateHint.style.color = "#fde68a";
          saveGateHint.textContent = "Almost ready — tick Confirm Species Identification above to enable Save.";
        } else {
          saveGateHint.style.color = "#6ee7b7";
          saveGateHint.textContent = "Ready to save to SQLite and pin on the campus GIS map.";
        }
      }
    }
    if (confirmCheck) {
      confirmCheck.addEventListener("change", syncConfirmGate);
    }

    function ensurePickerMap() {
      if (!pickerMapEl || typeof L === "undefined") {
        if (pickerMapEl && !pickerMap) {
          pickerMapEl.innerHTML = '<div class="map-fallback" style="padding:1.25rem;color:#a7f3d0;">Interactive map tiles unavailable offline. Use Capture GPS or enter coordinates manually.</div>';
        }
        return;
      }
      if (!pickerMap) {
        var baseLayers = window.ECOCANOPY.createBaseLayers();
        pickerMap = L.map("agentPickerMap", {
          center: window.ECOCANOPY.MAP_CENTER,
          zoom: 16,
          layers: [baseLayers["Street Map"]],
        });
        L.control.layers(baseLayers, null, { position: "topright" }).addTo(pickerMap);
        pickerMap.on("click", function (ev) {
          applyCoords(ev.latlng.lat, ev.latlng.lng, false, "Manual", "");
          if (optGpsStatus) {
            optGpsStatus.textContent =
              "Location selected on map: " + ev.latlng.lat.toFixed(6) + ", " + ev.latlng.lng.toFixed(6) + " (Manual — drag pin to adjust).";
          }
        });
      }
      setTimeout(function () {
        if (pickerMap) pickerMap.invalidateSize();
      }, 150);
    }

    function applyCoords(latNum, lngNum, panToPin, srcLabel, accVal) {
      if (!Number.isFinite(latNum) || !Number.isFinite(lngNum)) return;
      if (optLatEl) optLatEl.value = latNum.toFixed(6);
      if (optLngEl) optLngEl.value = lngNum.toFixed(6);
      gpsSource = srcLabel || "Manual";
      gpsAccuracyM = (accVal !== undefined && accVal !== null && accVal !== "") ? String(accVal) : "";
      updateOsmPreviewLink();
      ensurePickerMap();
      if (pickerMap && typeof L !== "undefined") {
        if (!pickerMarker) {
          pickerMarker = L.marker([latNum, lngNum], {
            icon: window.ECOCANOPY.makePickerIcon(),
            draggable: true,
          }).addTo(pickerMap);
          pickerMarker.on("dragend", function () {
            var pos = pickerMarker.getLatLng();
            applyCoords(pos.lat, pos.lng, false, "Manual", "");
            if (optGpsStatus) {
              optGpsStatus.textContent =
                "Pin moved to: " + pos.lat.toFixed(6) + ", " + pos.lng.toFixed(6) + " (Manual adjustment).";
            }
          });
        } else {
          pickerMarker.setLatLng([latNum, lngNum]);
          if (!pickerMap.hasLayer(pickerMarker)) pickerMarker.addTo(pickerMap);
        }
        if (panToPin) pickerMap.setView([latNum, lngNum], 18);
      }
      syncConfirmGate();
    }

    function updateOsmPreviewLink() {
      if (!optOsmLink || !optLatEl || !optLngEl) return;
      if (hasValidCoords()) {
        var la = parseFloat(optLatEl.value);
        var ln = parseFloat(optLngEl.value);
        optOsmLink.href = "https://www.openstreetmap.org/?mlat=" + la.toFixed(6) + "&mlon=" + ln.toFixed(6) + "#map=19/" + la.toFixed(6) + "/" + ln.toFixed(6);
        optOsmLink.classList.remove("hidden");
      } else {
        optOsmLink.classList.add("hidden");
      }
    }
    [optLatEl, optLngEl].forEach(function (inp) {
      if (!inp) return;
      inp.addEventListener("input", function () {
        if (hasValidCoords()) {
          gpsSource = "Manual";
          gpsAccuracyM = "";
          var la = parseFloat(optLatEl.value);
          var ln = parseFloat(optLngEl.value);
          if (pickerMap && typeof L !== "undefined") {
            if (!pickerMarker) {
              pickerMarker = L.marker([la, ln], {
                icon: window.ECOCANOPY.makePickerIcon(),
                draggable: true,
              }).addTo(pickerMap);
              pickerMarker.on("dragend", function () {
                var pos = pickerMarker.getLatLng();
                applyCoords(pos.lat, pos.lng, false, "Manual", "");
              });
            } else {
              pickerMarker.setLatLng([la, ln]);
            }
            pickerMap.setView([la, ln], Math.max(pickerMap.getZoom(), 17));
          }
          if (optGpsStatus) optGpsStatus.textContent = "GPS source: Manually entered coordinates.";
        } else {
          gpsSource = "";
          gpsAccuracyM = "";
          if (pickerMap && pickerMarker) pickerMap.removeLayer(pickerMarker);
        }
        updateOsmPreviewLink();
        syncConfirmGate();
      });
    });

    // IndexedDB persistence so photo survives sign-in redirect seamlessly
    function openStore(cb) {
      if (typeof indexedDB === "undefined") return cb(null);
      try {
        var req = indexedDB.open("bmsitm_ai_agent_stage", 1);
        req.onupgradeneeded = function (ev) {
          var db = ev.target.result;
          if (!db.objectStoreNames.contains("items")) db.createObjectStore("items");
        };
        req.onsuccess = function (ev) { cb(ev.target.result); };
        req.onerror = function () { cb(null); };
      } catch (_e) { cb(null); }
    }

    function stashForLogin() {
      try {
        sessionStorage.setItem("bmsitm_agent_profile", JSON.stringify(activeProfile));
        sessionStorage.setItem("bmsitm_agent_survey", JSON.stringify({
          lat: optLatEl ? optLatEl.value : "",
          lng: optLngEl ? optLngEl.value : "",
          gpsSource: gpsSource,
          gpsAccuracyM: gpsAccuracyM,
          zone: document.getElementById("optZone") ? document.getElementById("optZone").value : "",
          locDesc: document.getElementById("optLocDesc") ? document.getElementById("optLocDesc").value : "",
          height: document.getElementById("optHeight") ? document.getElementById("optHeight").value : "",
          girth: document.getElementById("optGirth") ? document.getElementById("optGirth").value : "",
          health: document.getElementById("optHealth") ? document.getElementById("optHealth").value : "Healthy",
          remarks: document.getElementById("optRemarks") ? document.getElementById("optRemarks").value : "",
          confirmed: !!(confirmCheck && confirmCheck.checked),
        }));
      } catch (_e) {}
      return new Promise(function (resolve) {
        if (!stagedPhotos.length) return resolve();
        openStore(function (db) {
          if (!db) return resolve();
          try {
            var tx = db.transaction("items", "readwrite");
            var payload = stagedPhotos.map(function (p) { return { file: p.file, organ: p.organ }; });
            tx.objectStore("items").put(payload, "photos");
            tx.oncomplete = resolve;
            tx.onerror = resolve;
          } catch (_e) { resolve(); }
        });
      });
    }

    function restoreAfterLogin() {
      var saved = null;
      var savedSurvey = null;
      try {
        saved = sessionStorage.getItem("bmsitm_agent_profile");
        if (saved) sessionStorage.removeItem("bmsitm_agent_profile");
        savedSurvey = sessionStorage.getItem("bmsitm_agent_survey");
        if (savedSurvey) sessionStorage.removeItem("bmsitm_agent_survey");
      } catch (_e) {}
      if (!saved) return;
      try {
        var parsed = JSON.parse(saved);
        if (parsed && parsed.basic) {
          activeProfile = parsed;
          renderProfile(parsed);
        }
      } catch (_e) {}
      if (savedSurvey) {
        try {
          var sv = JSON.parse(savedSurvey);
          if (document.getElementById("optZone") && sv.zone) document.getElementById("optZone").value = sv.zone;
          if (document.getElementById("optLocDesc") && sv.locDesc) document.getElementById("optLocDesc").value = sv.locDesc;
          if (document.getElementById("optHeight") && sv.height) document.getElementById("optHeight").value = sv.height;
          if (document.getElementById("optGirth") && sv.girth) document.getElementById("optGirth").value = sv.girth;
          if (document.getElementById("optHealth") && sv.health) document.getElementById("optHealth").value = sv.health;
          if (document.getElementById("optRemarks") && sv.remarks) document.getElementById("optRemarks").value = sv.remarks;
          if (sv.lat && sv.lng && Number.isFinite(parseFloat(sv.lat)) && Number.isFinite(parseFloat(sv.lng))) {
            applyCoords(parseFloat(sv.lat), parseFloat(sv.lng), true, sv.gpsSource || "Manual", sv.gpsAccuracyM || "");
          }
          if (confirmCheck && sv.confirmed) {
            confirmCheck.checked = true;
          }
          syncConfirmGate();
        } catch (_e) {}
      }
      openStore(function (db) {
        if (!db) return;
        try {
          var tx = db.transaction("items", "readwrite");
          var store = tx.objectStore("items");
          var req = store.get("photos");
          req.onsuccess = function () {
            if (Array.isArray(req.result) && req.result.length) {
              store.delete("photos");
              req.result.forEach(function (item) {
                if (item && item.file) addFiles([item.file], item.organ || "leaf");
              });
            }
          };
        } catch (_e) {}
      });
    }

    function resetStepsUI() {
      if (progressFill) progressFill.style.width = "0%";
      if (stepsWrap) {
        stepsWrap.querySelectorAll(".agent-step").forEach(function (el) {
          el.classList.remove("active", "done");
        });
      }
    }

    function setStageUI(stageNum, pct, label) {
      if (progressFill) progressFill.style.width = String(pct) + "%";
      if (!stepsWrap) return;
      stepsWrap.querySelectorAll(".agent-step").forEach(function (el) {
        var s = parseInt(el.getAttribute("data-stage"), 10);
        el.classList.toggle("done", s < stageNum);
        el.classList.toggle("active", s === stageNum);
        if (s === stageNum && label) {
          var spans = el.querySelectorAll("span");
          if (spans[1]) spans[1].textContent = label;
        }
      });
    }

    function markAllStepsDone() {
      if (progressFill) progressFill.style.width = "100%";
      if (!stepsWrap) return;
      stepsWrap.querySelectorAll(".agent-step").forEach(function (el) {
        el.classList.remove("active");
        el.classList.add("done");
      });
    }

    function renderThumbs() {
      if (!stagedPhotos.length) {
        thumbStrip.classList.add("hidden");
        thumbStrip.innerHTML = "";
        identifyBtn.disabled = true;
        resetBtn.classList.add("hidden");
        scannerImg.classList.add("hidden");
        scannerEmpty.classList.remove("hidden");
        return;
      }
      thumbStrip.classList.remove("hidden");
      identifyBtn.disabled = false;
      resetBtn.classList.remove("hidden");
      scannerEmpty.classList.add("hidden");
      scannerImg.src = stagedPhotos[0].url;
      scannerImg.classList.remove("hidden");
      thumbStrip.innerHTML = stagedPhotos.map(function (it, idx) {
        return (
          '<div class="studio-thumb-chip">' +
          '<img src="' + it.url + '" alt="' + esc(it.organ) + '">' +
          '<span>' + esc(it.organ) + '</span>' +
          '<button type="button" data-rm="' + idx + '" aria-label="Remove">&times;</button></div>'
        );
      }).join("");
      thumbStrip.querySelectorAll("[data-rm]").forEach(function (b) {
        b.addEventListener("click", function () {
          stagedPhotos.splice(parseInt(b.getAttribute("data-rm"), 10), 1);
          renderThumbs();
        });
      });
    }

    function addFiles(files, forcedOrgan) {
      var allowed = ["image/jpeg", "image/png", "image/webp"];
      var organ = forcedOrgan || (organSelect ? organSelect.value : "leaf");
      Array.from(files || []).forEach(function (file) {
        if (stagedPhotos.length >= 5) return;
        if (file.type && allowed.indexOf(file.type) === -1) return;
        var reader = new FileReader();
        reader.onload = function (ev) {
          stagedPhotos.push({ file: file, organ: organ, url: ev.target.result });
          renderThumbs();
        };
        reader.readAsDataURL(file);
      });
    }

    if (camInput) camInput.addEventListener("change", function () { addFiles(camInput.files); });
    if (upInput) upInput.addEventListener("change", function () { addFiles(upInput.files); });

    if (dropzone) {
      ["dragenter", "dragover"].forEach(function (evName) {
        dropzone.addEventListener(evName, function (ev) {
          ev.preventDefault();
          dropzone.classList.add("drag-over");
        });
      });
      ["dragleave", "drop"].forEach(function (evName) {
        dropzone.addEventListener(evName, function (ev) {
          ev.preventDefault();
          dropzone.classList.remove("drag-over");
        });
      });
      dropzone.addEventListener("drop", function (ev) {
        if (ev.dataTransfer && ev.dataTransfer.files) addFiles(ev.dataTransfer.files);
      });
    }

    function resetAll() {
      stagedPhotos = [];
      activeProfile = null;
      activeCandidates = [];
      renderThumbs();
      resetStepsUI();
      qualityBar.classList.add("hidden");
      statusBanner.classList.add("hidden");
      candSection.classList.add("hidden");
      profSection.classList.add("hidden");
      saveBanner.classList.add("hidden");
      qrBtn.classList.add("hidden");
      scannerStage.classList.remove("is-scanning");
      if (confirmCheck) confirmCheck.checked = false;
      gpsSource = "";
      gpsAccuracyM = "";
      isSaving = false;
      if (optLatEl) optLatEl.value = "";
      if (optLngEl) optLngEl.value = "";
      if (pickerMap && pickerMarker) pickerMap.removeLayer(pickerMarker);
      if (optOsmLink) optOsmLink.classList.add("hidden");
      syncConfirmGate();
      saveBtn.textContent = "💾 Save to Campus Inventory";
    }
    if (resetBtn) resetBtn.addEventListener("click", resetAll);
    if (anotherBtn) anotherBtn.addEventListener("click", function () { resetAll(); window.scrollTo({ top: 0, behavior: "smooth" }); });

    function renderQuality(q) {
      if (!q || !qualityBar) return;
      var cls = q.quality_label === "Good" ? "" : "warn";
      qualityBar.innerHTML =
        '<span class="studio-badge ' + cls + '">Image Quality: ' + esc(q.quality_label) + "</span>" +
        '<span class="studio-badge">' + q.width + "&times;" + q.height + " px &bull; " + q.size_kb + " KB</span>" +
        '<span class="studio-badge">Sharpness: ' + q.sharpness + "</span>" +
        (q.issues && q.issues.length ? '<div style="width:100%;font-size:0.78rem;color:#fde68a;">' + q.issues.map(esc).join(" • ") + "</div>" : "");
      qualityBar.classList.remove("hidden");
    }

    function renderCandidates(cands, provider) {
      activeCandidates = cands || [];
      if (!activeCandidates.length) {
        candSection.classList.add("hidden");
        return;
      }
      candProvBadge.textContent = provider || "AI Provider";
      candGrid.innerHTML = activeCandidates.map(function (c, i) {
        var pct = Number(c.confidence_pct || 0);
        return (
          '<div class="cand-card ' + (i === 0 ? "selected" : "") + '" data-cand-idx="' + i + '">' +
          '<div style="display:flex;justify-content:space-between;align-items:center;gap:0.4rem;">' +
          '<strong style="font-size:0.98rem;">' + esc(c.common_name || c.scientific_name) + "</strong>" +
          '<span class="studio-badge">' + pct.toFixed(1) + "%</span></div>" +
          '<div style="font-style:italic;font-size:0.84rem;color:#a7f3d0;margin-top:0.15rem;">' + esc(c.scientific_name) + "</div>" +
          '<div style="font-size:0.76rem;color:rgba(167,243,208,0.78);margin-top:0.2rem;">Family: ' + esc(c.family_name || "—") + "</div>" +
          '<div class="conf-meter"><div class="conf-meter-fill" style="width:' + Math.min(100, Math.max(0, pct)) + '%;"></div></div>' +
          '<div style="font-size:0.74rem;color:rgba(167,243,208,0.8);margin-top:0.45rem;">' + esc((c.visual_explanation || "").slice(0, 120)) + "</div>" +
          "</div>"
        );
      }).join("");
      candSection.classList.remove("hidden");

      candGrid.querySelectorAll("[data-cand-idx]").forEach(function (card) {
        card.addEventListener("click", function () {
          var idx = parseInt(card.getAttribute("data-cand-idx"), 10);
          var c = activeCandidates[idx];
          if (!c) return;
          candGrid.querySelectorAll(".cand-card").forEach(function (el) { el.classList.remove("selected"); });
          card.classList.add("selected");
          retrieveProfileForCandidate(c, provider || "AI Selection", "Real AI model probability");
        });
      });
    }

    function kv(label, val) {
      return '<div class="studio-kv-tile"><div class="studio-kv-label">' + esc(label) + '</div><div class="studio-kv-val">' + esc(val || "Information unavailable") + "</div></div>";
    }

    function renderTab(tabName) {
      activeTab = tabName;
      profSection.querySelectorAll(".profile-tab-btn").forEach(function (b) {
        b.classList.toggle("active", b.getAttribute("data-tab") === tabName);
      });
      if (!activeProfile) return;
      var p = activeProfile;
      var b = p.basic || {};
      var ph = p.physical || {};
      var m = p.medicinal || {};
      var ec = p.ecological || {};
      var gr = p.growing || {};
      var html = "";

      if (tabName === "overview") {
        html = '<div class="studio-kv-grid">' +
          kv("Auto Tree ID", p.tree_code_suggested) +
          kv("Identification Status", p.gbif_verified ? "Verified with GBIF" : "Unverified / Reference Only") +
          kv("Identification Provider", p.provider) +
          kv("Visual Characteristics Used", p.visual_explanation) +
          kv("Identification Date", p.identification_date) +
          kv("Campus GPS & Measurements", "Pending Field Survey (optional — never fabricated)") +
          "</div>";
        if (p.wikipedia_extract) {
          html += '<div class="studio-kv-tile" style="margin-top:0.85rem;"><div class="studio-kv-label">Summary Extract (Wikipedia)</div><div class="studio-kv-val">' + esc(p.wikipedia_extract) + "</div></div>";
        }
      } else if (tabName === "botanical") {
        html = '<div class="studio-kv-grid">' +
          kv("Common English Name", b.common_name) +
          kv("Scientific Name", b.scientific_name) +
          kv("Kannada Name", b.kannada_name) +
          kv("Botanical Family", b.family_name) +
          kv("Genus", b.genus) +
          kv("Species", b.species_epithet) +
          kv("Native / Exotic", b.species_category) +
          kv("GBIF UsageKey", p.gbif_usage_key || "Information unavailable") +
          "</div>";
      } else if (tabName === "physical") {
        html = '<div class="studio-kv-grid">' +
          kv("Tree Description", ph.description) +
          kv("Leaf Characteristics", ph.leaf_characteristics) +
          kv("Bark Characteristics", ph.bark_characteristics) +
          kv("Flowering Season", ph.flowering_info) +
          kv("Fruit Characteristics", ph.fruit_info) +
          kv("Average Mature Height", ph.average_height_info) +
          kv("Growth Characteristics", ph.growth_characteristics) +
          "</div>";
      } else if (tabName === "medicinal") {
        html = '<div class="studio-notice" style="margin-bottom:0.85rem;"><strong>Medical Disclaimer:</strong> ' + esc(m.disclaimer || "Traditional reference only — NOT medical advice.") + "</div>" +
          '<div class="studio-kv-grid">' +
          kv("Traditional Medicinal Uses", m.uses) +
          kv("Parts Used", m.parts_used) +
          kv("Documented Applications", m.applications) +
          "</div>";
      } else if (tabName === "ecological") {
        html = '<div class="studio-kv-grid">' +
          kv("Biodiversity Importance", ec.importance) +
          kv("Shade Benefits", ec.shade_benefits) +
          kv("Pollinator Support", ec.pollinator_support) +
          kv("Soil Conservation", ec.soil_conservation) +
          "</div>";
      } else if (tabName === "growing") {
        html = '<div class="studio-kv-grid">' +
          kv("Overall Growing Conditions", gr.conditions) +
          kv("Suitable Soil", gr.suitable_soil) +
          kv("Water Requirements", gr.water_requirements) +
          kv("Sunlight Requirements", gr.sunlight_requirements) +
          kv("Temperature Suitability", gr.temperature_suitability) +
          kv("Rainfall Requirements", gr.rainfall_requirements) +
          kv("Climate Suitability", gr.climate_suitability) +
          kv("Geographical Distribution", gr.geographical_distribution) +
          "</div>";
      } else if (tabName === "environmental") {
        html = '<div class="studio-kv-grid">' +
          kv("Environmental Benefits", ec.environmental_benefits) +
          kv("Shade & Cooling", ec.shade_benefits) +
          kv("Wood Density (Indicative)", p.wood_density ? p.wood_density + " g/cm³ (literature midpoint)" : "Information unavailable") +
          kv("Site CO₂ / O₂ Estimate", "Pending actual on-site height & girth measurements") +
          "</div>";
      } else if (tabName === "references") {
        html = '<div style="display:flex;flex-wrap:wrap;gap:0.55rem;">' +
          (p.references || []).map(function (r) {
            var lbl = esc(r.name) + (r.verified ? " ✓" : "") + (r.note ? " — " + esc(r.note) : "");
            if (r.url) return '<a class="studio-ref-pill" target="_blank" rel="noopener" href="' + esc(r.url) + '">' + lbl + " &nearr;</a>";
            return '<span class="studio-ref-pill">' + lbl + "</span>";
          }).join("") +
          "</div>";
      }
      profTabContent.innerHTML = html;
    }

    profSection.querySelectorAll(".profile-tab-btn").forEach(function (b) {
      b.addEventListener("click", function () { renderTab(b.getAttribute("data-tab")); });
    });

    function renderProfile(p) {
      activeProfile = p;
      var b = p.basic || {};
      document.getElementById("profTreeCodeBadge").textContent = p.tree_code_suggested || "BMS-T001";
      document.getElementById("profCategoryBadge").textContent = b.species_category || "Information unavailable";
      var gbifB = document.getElementById("profGbifBadge");
      gbifB.textContent = p.gbif_verified ? "GBIF Verified" : "Unverified";
      gbifB.className = "studio-badge " + (p.gbif_verified ? "" : "warn");
      document.getElementById("profCommonName").textContent = b.common_name || b.scientific_name;
      document.getElementById("profScientificName").textContent = b.scientific_name || "";
      document.getElementById("profKannadaName").textContent = b.kannada_name || "Information unavailable";

      var thumb = document.getElementById("profileThumbImg");
      thumb.src = stagedPhotos.length ? stagedPhotos[0].url : (document.body.getAttribute("data-placeholder-url") || "");

      var confVal = document.getElementById("profConfidenceVal");
      var confBar = document.getElementById("profConfidenceBar");
      var confNote = document.getElementById("profConfidenceNote");
      if (p.confidence_pct !== null && p.confidence_pct !== undefined) {
        var pct = Math.min(100, Math.max(0, Number(p.confidence_pct)));
        confVal.textContent = pct.toFixed(1) + "%";
        requestAnimationFrame(function () { confBar.style.width = pct + "%"; });
      } else {
        confVal.textContent = "N/A";
        confBar.style.width = "0%";
      }
      confNote.textContent = p.confidence_basis || "";

      var instantBox = document.getElementById("instantUsesSummary");
      if (instantBox) {
        var med = (p.medicinal && p.medicinal.uses) ? p.medicinal.uses : "Information unavailable";
        var partsUsed = (p.medicinal && p.medicinal.parts_used) ? p.medicinal.parts_used : "";
        var eco = (p.ecological && p.ecological.environmental_benefits && p.ecological.environmental_benefits !== "Information unavailable")
          ? p.ecological.environmental_benefits
          : ((p.ecological && p.ecological.importance) ? p.ecological.importance : "Information unavailable");
        instantBox.innerHTML =
          kv("Identified Species", (b.common_name || b.scientific_name) + " (" + (b.scientific_name || "") + ")") +
          kv("Confidence Level", (p.confidence_pct !== null && p.confidence_pct !== undefined) ? Number(p.confidence_pct).toFixed(1) + "% — " + (p.provider || "AI Model") : "Manual Lookup (No AI Score)") +
          kv("Medicinal / Traditional Uses", med + (partsUsed && partsUsed !== "Information unavailable" ? " [Parts: " + partsUsed + "]" : "")) +
          kv("Ecological & Environmental Uses", eco);
      }

      renderTab(activeTab);
      if (confirmCheck) confirmCheck.checked = false;
      profSection.classList.remove("hidden");
      ensurePickerMap();
      syncConfirmGate();
      profSection.scrollIntoView({ behavior: "smooth", block: "start" });
    }

    function retrieveProfileForCandidate(cand, provider, basis) {
      scannerStage.classList.add("is-scanning");
      setStageUI(4, 68, "Verifying botanical information...");
      fetch("/api/ai-agent/retrieve", {
        method: "POST",
        headers: Object.assign({ "Content-Type": "application/json" }, csrfToken ? { "X-CSRFToken": csrfToken } : {}),
        body: JSON.stringify({
          scientific_name: cand.scientific_name,
          common_name: cand.common_name || "",
          genus: cand.genus || "",
          family_name: cand.family_name || "",
          gbif_id: cand.gbif_id || cand.gbif_usage_key || "",
          powo_id: cand.powo_id || "",
          confidence_pct: cand.confidence_pct !== undefined ? cand.confidence_pct : null,
          provider: provider,
          confidence_basis: basis,
          visual_explanation: cand.visual_explanation || "",
        }),
      })
        .then(function (r) { return r.json(); })
        .then(function (d) {
          scannerStage.classList.remove("is-scanning");
          markAllStepsDone();
          if (d.profile) renderProfile(d.profile);
        })
        .catch(function () {
          scannerStage.classList.remove("is-scanning");
        });
    }

    // Real SSE Streaming Identification
    if (identifyBtn) {
      identifyBtn.addEventListener("click", function () {
        if (!stagedPhotos.length) return;
        identifyBtn.disabled = true;
        resetStepsUI();
        statusBanner.classList.add("hidden");
        candSection.classList.add("hidden");
        profSection.classList.add("hidden");
        scannerStage.classList.add("is-scanning");

        var fd = new FormData();
        stagedPhotos.forEach(function (it) {
          fd.append("photos", it.file);
          fd.append("organs", it.organ || "auto");
        });

        fetch("/api/ai-agent/identify-stream", {
          method: "POST",
          headers: csrfToken ? { "X-CSRFToken": csrfToken } : {},
          body: fd,
        })
          .then(function (resp) {
            if (!resp.ok) return resp.json().then(function (err) { throw new Error(err.error || "Upload failed"); });
            var reader = resp.body.getReader();
            var decoder = new TextDecoder();
            var buf = "";

            function pump() {
              return reader.read().then(function (chunk) {
                if (chunk.done) return;
                buf += decoder.decode(chunk.value, { stream: true });
                var parts = buf.split("\n\n");
                buf = parts.pop() || "";
                parts.forEach(function (block) {
                  var line = block.split("\n").find(function (l) { return l.indexOf("data: ") === 0; });
                  if (!line) return;
                  var msg = JSON.parse(line.slice(6));
                  if (msg.stage) setStageUI(msg.stage, msg.pct || 20, msg.label);
                  if (msg.done && msg.result) {
                    handleAgentResult(msg.result);
                  }
                });
                return pump();
              });
            }
            return pump();
          })
          .catch(function (err) {
            scannerStage.classList.remove("is-scanning");
            identifyBtn.disabled = false;
            statusBanner.className = "studio-notice error";
            statusBanner.textContent = err.message || "Network error during AI identification.";
            statusBanner.classList.remove("hidden");
          });
      });
    }

    function handleAgentResult(res) {
      scannerStage.classList.remove("is-scanning");
      identifyBtn.disabled = false;
      renderQuality(res.image_quality);

      if (res.status === "identified") {
        markAllStepsDone();
        statusBanner.className = "studio-notice success";
        statusBanner.textContent = res.message;
        statusBanner.classList.remove("hidden");
        renderCandidates(res.candidates, res.provider);
        if (res.profile) renderProfile(res.profile);
      } else if (res.status === "low_confidence") {
        markAllStepsDone();
        statusBanner.className = "studio-notice";
        statusBanner.textContent = res.message;
        statusBanner.classList.remove("hidden");
        renderCandidates(res.candidates, res.provider);
        if (res.profile) renderProfile(res.profile);
      } else {
        setStageUI(3, 48);
        statusBanner.className = "studio-notice " + (res.status === "error" ? "error" : "");
        statusBanner.textContent = res.message;
        statusBanner.classList.remove("hidden");
      }
    }

    // Optional Verification Lookup (Live GBIF + Wikipedia retrieval)
    function runLookup() {
      var q = lookupInput ? lookupInput.value.trim() : "";
      if (!q || !lookupBox) return;
      lookupBox.innerHTML = '<div style="font-size:0.8rem;color:#a7f3d0;">Searching GBIF &amp; local verified botanical KB...</div>';
      fetch("/api/botanical/lookup?q=" + encodeURIComponent(q))
        .then(function (r) { return r.json(); })
        .then(function (data) {
          var list = data.results || [];
          if (!list.length) {
            lookupBox.innerHTML = '<div style="font-size:0.8rem;color:#fde68a;">No matching species found.</div>';
            return;
          }
          lookupBox.innerHTML = list.slice(0, 6).map(function (it, idx) {
            return (
              '<button type="button" class="btn-studio-ghost" style="justify-content:space-between;width:100%;" data-lk-idx="' + idx + '">' +
              '<span><strong>' + esc(it.common_name) + '</strong> &bull; <em>' + esc(it.scientific_name) + '</em></span>' +
              '<span style="font-size:0.75rem;color:#6ee7b7;">Retrieve Profile &rarr;</span></button>'
            );
          }).join("");
          lookupBox.querySelectorAll("[data-lk-idx]").forEach(function (btn) {
            btn.addEventListener("click", function () {
              var chosen = list[parseInt(btn.getAttribute("data-lk-idx"), 10)];
              retrieveProfileForCandidate(chosen, "Manual Botanical Lookup (No AI Guess)", "Manual selection — NOT an AI confidence score");
            });
          });
        })
        .catch(function () { lookupBox.innerHTML = '<div style="font-size:0.8rem;color:#fecaca;">Lookup failed offline.</div>'; });
    }
    if (lookupBtn) lookupBtn.addEventListener("click", runLookup);
    if (lookupInput) lookupInput.addEventListener("keydown", function (ev) { if (ev.key === "Enter") { ev.preventDefault(); runLookup(); } });

    // Browser GPS capture synced directly to the Leaflet picker map
    if (optGpsBtn) {
      optGpsBtn.addEventListener("click", function () {
        if (!navigator.geolocation) {
          if (optGpsStatus) optGpsStatus.textContent = "Geolocation unavailable in this browser — click the exact tree spot on the map below.";
          ensurePickerMap();
          return;
        }
        optGpsBtn.disabled = true;
        if (optGpsStatus) optGpsStatus.textContent = "Requesting browser location permission...";
        navigator.geolocation.getCurrentPosition(
          function (pos) {
            optGpsBtn.disabled = false;
            var acc = Math.round((pos.coords.accuracy || 0) * 10) / 10;
            applyCoords(pos.coords.latitude, pos.coords.longitude, true, "GPS", acc);
            if (optGpsStatus) {
              optGpsStatus.textContent =
                "Captured real GPS: " + pos.coords.latitude.toFixed(6) + ", " + pos.coords.longitude.toFixed(6) +
                " (±" + Math.round(acc) + " m). Drag the pin or click the map if you need to fine-tune the exact trunk position.";
            }
          },
          function (err) {
            optGpsBtn.disabled = false;
            ensurePickerMap();
            if (optGpsStatus) {
              optGpsStatus.textContent =
                "GPS permission denied or unavailable (" + (err.message || "error") + "). Click the exact tree position directly on the map below.";
            }
          },
          { enableHighAccuracy: true, timeout: 10000, maximumAge: 0 }
        );
      });
    }

    // Save to Campus Inventory (mandatory species confirmation + real GPS + duplicate-submit guard!)
    if (saveBtn) {
      saveBtn.addEventListener("click", function () {
        if (!activeProfile || isSaving) return;
        if (!hasValidCoords()) {
          saveBanner.className = "studio-notice error";
          saveBanner.textContent = "GPS coordinates are required. Click 'Capture GPS' or click the exact tree location on the map before saving.";
          saveBanner.classList.remove("hidden");
          syncConfirmGate();
          return;
        }
        if (!confirmCheck || !confirmCheck.checked) {
          saveBanner.className = "studio-notice error";
          saveBanner.textContent = "Please tick 'Confirm Species Identification' before saving this tree to SQLite.";
          saveBanner.classList.remove("hidden");
          syncConfirmGate();
          return;
        }
        isSaving = true;
        saveBtn.disabled = true;
        saveBtn.textContent = "Saving to SQLite...";
        saveBanner.classList.add("hidden");
        var fd = new FormData();
        fd.append("species_confirmed", "1");
        fd.append("profile_json", JSON.stringify(activeProfile));
        if (stagedPhotos.length) {
          fd.append("photo", stagedPhotos[0].file);
          fd.append("photo_type", stagedPhotos[0].organ === "auto" ? "full_tree" : stagedPhotos[0].organ);
          stagedPhotos.slice(1).forEach(function (extra) {
            fd.append("additional_photos", extra.file);
            fd.append("additional_photo_types", extra.organ === "auto" ? "full_tree" : extra.organ);
          });
        }
        fd.append("latitude", (optLatEl.value || "").trim());
        fd.append("longitude", (optLngEl.value || "").trim());
        fd.append("gps_source", gpsSource || "Manual");
        fd.append("gps_accuracy_m", gpsAccuracyM || "");
        fd.append("zone_name", (document.getElementById("optZone").value || "").trim());
        fd.append("location_description", (document.getElementById("optLocDesc").value || "").trim());
        fd.append("height_m", (document.getElementById("optHeight").value || "").trim());
        fd.append("girth_cm", (document.getElementById("optGirth").value || "").trim());
        fd.append("health_status", (document.getElementById("optHealth").value || "Healthy").trim());
        fd.append("remarks", (document.getElementById("optRemarks").value || "").trim());

        fetch("/api/ai-agent/save", {
          method: "POST",
          headers: csrfToken ? { "X-CSRFToken": csrfToken } : {},
          body: fd,
        })
          .then(function (r) {
            return r.text().then(function (txt) {
              var parsed = {};
              try { parsed = JSON.parse(txt); } catch (_e) { parsed = { error: "Server returned HTTP " + r.status + " (non-JSON response)." }; }
              return { status: r.status, data: parsed };
            });
          })
          .then(function (res) {
            if (res.status === 401 && res.data.auth_required) {
              isSaving = false;
              stashForLogin().then(function () { window.location.href = res.data.login_url; });
              return;
            }
            if (res.status >= 400 || !res.data.ok) {
              isSaving = false;
              syncConfirmGate();
              saveBtn.textContent = "💾 Save to Campus Inventory";
              saveBanner.className = "studio-notice error";
              saveBanner.textContent = res.data.error || "Could not save tree record.";
              saveBanner.classList.remove("hidden");
              return;
            }
            // Keep button locked after success to prevent duplicate inserts for the same identification.
            saveBtn.disabled = true;
            saveBtn.textContent = "✓ Saved as " + res.data.tree_code;
            saveBanner.className = "studio-notice success";
            saveBanner.innerHTML =
              "<strong>Saved &amp; verified in SQLite!</strong> Tree ID <strong>" + esc(res.data.tree_code) +
              "</strong> &bull; GPS: <strong>" + Number(res.data.latitude).toFixed(5) + ", " + Number(res.data.longitude).toFixed(5) +
              "</strong> (" + esc(res.data.gps_source) + ") &bull; Field Status: <strong>" + esc(res.data.field_data_status) +
              '</strong> &bull; <a href="' + esc(res.data.profile_url) + '" style="color:#6ee7b7;text-decoration:underline;font-weight:700;">Open Profile &rarr;</a>' +
              ' &bull; <a href="' + esc(res.data.map_url) + '" style="color:#93c5fd;text-decoration:underline;font-weight:700;">Pin on Map &rarr;</a>';
            saveBanner.classList.remove("hidden");
            qrBtn.href = res.data.qr_url;
            qrBtn.classList.remove("hidden");
            viewMapBtn.href = res.data.map_url;
          })
          .catch(function () {
            isSaving = false;
            syncConfirmGate();
            saveBtn.textContent = "💾 Save to Campus Inventory";
            saveBanner.className = "studio-notice error";
            saveBanner.textContent = "Network error while saving. Please retry.";
            saveBanner.classList.remove("hidden");
          });
      });
    }

    restoreAfterLogin();
  });
})();
