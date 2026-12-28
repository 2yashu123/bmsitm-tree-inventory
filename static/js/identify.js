/* AI Tree Identification, GBIF Live Botanical Lookup & Form Auto-Fill */

(function () {
  "use strict";

  document.addEventListener("DOMContentLoaded", function () {
    var esc = window.ECOCANOPY.escapeHtml;
    var csrfMeta = document.querySelector('meta[name="csrf-token"]');
    var csrfToken = csrfMeta ? csrfMeta.getAttribute("content") : "";

    var cameraInput = document.getElementById("aiCameraInput");
    var uploadInput = document.getElementById("aiUploadInput");
    var previewWrap = document.getElementById("aiPreviewWrap");
    var previewImg = document.getElementById("aiPreviewImg");
    var fileNameLabel = document.getElementById("aiSelectedFileName");
    var analyzeBtn = document.getElementById("aiAnalyzeBtn");
    var statusBox = document.getElementById("aiStatusBox");
    var resultsWrap = document.getElementById("aiResultsContainer");

    var gbifInput = document.getElementById("gbifSearchInput");
    var gbifBtn = document.getElementById("gbifSearchBtn");
    var gbifResults = document.getElementById("gbifResultsContainer");

    var formPhotoInput = document.getElementById("photo");
    var formPreviewWrap = document.getElementById("photoPreviewWrap");
    var formPreviewImg = document.getElementById("photoPreviewImg");

    var selectedFile = null;

    // IndexedDB helper so a photo captured on /identify stays attached when moving to /add
    function openPhotoStore(cb) {
      if (typeof indexedDB === "undefined") return cb(null);
      try {
        var req = indexedDB.open("ecocanopy_staged_media", 1);
        req.onupgradeneeded = function (ev) {
          var db = ev.target.result;
          if (!db.objectStoreNames.contains("photos")) db.createObjectStore("photos");
        };
        req.onsuccess = function (ev) { cb(ev.target.result); };
        req.onerror = function () { cb(null); };
      } catch (_err) {
        cb(null);
      }
    }

    function stagePhotoForAddForm(file) {
      if (!file) return Promise.resolve();
      return new Promise(function (resolve) {
        openPhotoStore(function (db) {
          if (!db) return resolve();
          try {
            var tx = db.transaction("photos", "readwrite");
            tx.objectStore("photos").put({ file: file, name: file.name, type: file.type }, "latest");
            tx.oncomplete = function () { resolve(); };
            tx.onerror = function () { resolve(); };
          } catch (_err) {
            resolve();
          }
        });
      });
    }

    function restoreStagedPhotoOnAddForm() {
      if (!formPhotoInput) return;
      openPhotoStore(function (db) {
        if (!db) return;
        try {
          var tx = db.transaction("photos", "readwrite");
          var store = tx.objectStore("photos");
          var getReq = store.get("latest");
          getReq.onsuccess = function () {
            var rec = getReq.result;
            if (!rec || !rec.file) return;
            store.delete("latest");
            selectedFile = rec.file;
            if (fileNameLabel) fileNameLabel.textContent = rec.name + " (attached from AI Identify)";
            if (previewWrap && previewImg) {
              var reader = new FileReader();
              reader.onload = function (ev) {
                previewImg.src = ev.target.result;
                previewWrap.classList.remove("hidden");
              };
              reader.readAsDataURL(rec.file);
            }
            syncFileToMainForm(rec.file);
          };
        } catch (_err) {}
      });
    }

    function syncFileToMainForm(file) {
      if (!file || !formPhotoInput || typeof DataTransfer === "undefined") return;
      try {
        var dt = new DataTransfer();
        dt.items.add(file);
        formPhotoInput.files = dt.files;
        if (formPreviewWrap && formPreviewImg) {
          var r = new FileReader();
          r.onload = function (ev) {
            formPreviewImg.src = ev.target.result;
            formPreviewWrap.classList.remove("hidden");
          };
          r.readAsDataURL(file);
        }
      } catch (_err) {
        // Browsers that restrict programmatic assignment still keep AI preview active
      }
    }

    function handlePickedFile(file) {
      if (!file) return;
      selectedFile = file;
      if (fileNameLabel) fileNameLabel.textContent = file.name + " (" + Math.round(file.size / 1024) + " KB)";
      if (previewWrap && previewImg) {
        var reader = new FileReader();
        reader.onload = function (ev) {
          previewImg.src = ev.target.result;
          previewWrap.classList.remove("hidden");
        };
        reader.readAsDataURL(file);
      }
      if (analyzeBtn) analyzeBtn.disabled = false;
      syncFileToMainForm(file);
    }

    if (cameraInput) {
      cameraInput.addEventListener("change", function () {
        if (cameraInput.files && cameraInput.files[0]) {
          handlePickedFile(cameraInput.files[0]);
          // Auto-trigger AI analysis right after capturing a leaf photo on mobile!
          if (analyzeBtn) analyzeBtn.click();
        }
      });
    }
    if (uploadInput) {
      uploadInput.addEventListener("change", function () {
        if (uploadInput.files && uploadInput.files[0]) handlePickedFile(uploadInput.files[0]);
      });
    }

    function setField(id, val) {
      var el = document.getElementById(id);
      if (el && val !== undefined && val !== null && val !== "") {
        el.value = val;
      }
    }

    function autoFillAddForm(match, isLiveAi) {
      // Only fill botanical identity fields — NEVER auto-fill girth, height, health, GPS or zone!
      var commonInput = document.getElementById("common_name");
      if (!commonInput) {
        // Standalone /identify page: stage species + original captured photo, then redirect to /add
        try {
          sessionStorage.setItem("ecocanopy_prefill", JSON.stringify({ match: match, isLiveAi: isLiveAi }));
        } catch (_err) {}
        stagePhotoForAddForm(selectedFile).then(function () {
          window.location.href = "/add";
        });
        return;
      }

      setField("common_name", match.common_name);
      setField("scientific_name", match.scientific_name);
      setField("kannada_name", match.kannada_name);
      setField("family_name", match.family_name);
      setField("species_category", match.species_category);
      setField("characteristics", match.characteristics);
      setField("ecological_uses", match.ecological_importance);
      setField("medicinal_uses", match.medicinal_uses);
      setField("environmental_benefits", match.environmental_benefits);

      var aiFlag = document.getElementById("ai_identified");
      var aiConf = document.getElementById("ai_confidence");
      var aiProv = document.getElementById("ai_provider");
      var srcUrl = document.getElementById("botanical_source_url");
      var gbifKey = document.getElementById("gbif_usage_key");

      if (aiFlag) aiFlag.value = isLiveAi ? "1" : "0";
      if (aiConf) aiConf.value = (isLiveAi && match.confidence_pct !== null && match.confidence_pct !== undefined) ? String(match.confidence_pct) : "";
      if (aiProv) aiProv.value = match.provider || match.source_label || "";
      if (srcUrl) srcUrl.value = (match.links && match.links.gbif) ? match.links.gbif : "";
      if (gbifKey) gbifKey.value = match.gbif_usage_key || "";

      // Populate sleek read-only summary card on streamlined 3-step /add page
      var summaryBox = document.getElementById("aiFilledSummary");
      if (summaryBox) {
        var confText = (isLiveAi && match.confidence_pct !== null && match.confidence_pct !== undefined)
          ? ' <span class="badge badge-ai">' + Number(match.confidence_pct).toFixed(1) + '% AI Confidence</span>'
          : ' <span class="badge badge-forest">' + esc(match.source_label || "Reference Selection") + '</span>';
        summaryBox.innerHTML =
          '<div class="ai-match-header">' +
          '<div><strong style="font-size:1.05rem;color:var(--emerald-900);">' + esc(match.common_name) + '</strong> &bull; <em>' + esc(match.scientific_name) + '</em>' +
          (match.kannada_name ? ' &bull; ' + esc(match.kannada_name) : '') + '</div>' + confText +
          '</div>' +
          '<div class="text-small text-muted mt-1"><strong>Family:</strong> ' + esc(match.family_name || "—") + ' &bull; <strong>Category:</strong> ' + esc(match.species_category || "—") + '</div>' +
          '<div class="text-small mt-1"><strong>Characteristics:</strong> ' + esc(match.characteristics || "—") + '</div>' +
          '<div class="text-small mt-1"><strong>Ecological:</strong> ' + esc(match.ecological_importance || "—") + '</div>' +
          '<div class="text-small mt-1"><strong>Medicinal:</strong> ' + esc(match.medicinal_uses || "Not documented in local reference.") + '</div>' +
          '<div class="text-small mt-1"><strong>Environmental:</strong> ' + esc(match.environmental_benefits || "—") + '</div>' +
          renderLinksHtml(match.links);
        summaryBox.classList.remove("hidden");
      }

      var step2 = document.getElementById("step2Measurements");
      if (step2) {
        step2.scrollIntoView({ behavior: "smooth", block: "start" });
      } else {
        commonInput.scrollIntoView({ behavior: "smooth", block: "center" });
      }

      if (statusBox) {
        statusBox.className = "alert alert-success mt-2";
        statusBox.innerHTML =
          "<span><strong>Complete details filled!</strong> " +
          esc(match.common_name) + " (<em>" + esc(match.scientific_name) +
          "</em>) is ready. Now just enter <strong>Height &amp; Girth</strong> and tap <strong>Grant &amp; Capture Location</strong> below.</span>";
        statusBox.classList.remove("hidden");
      }
    }

    // Check if redirected from /identify with prefill data + staged original photo
    if (document.getElementById("common_name")) {
      restoreStagedPhotoOnAddForm();
      try {
        var saved = sessionStorage.getItem("ecocanopy_prefill");
        if (saved) {
          sessionStorage.removeItem("ecocanopy_prefill");
          var parsed = JSON.parse(saved);
          if (parsed && parsed.match) autoFillAddForm(parsed.match, !!parsed.isLiveAi);
        }
      } catch (_err) {}
    }

    function renderLinksHtml(links) {
      if (!links) return "";
      var items = [];
      if (links.gbif) items.push('<a class="botanical-link-pill" target="_blank" rel="noopener" href="' + esc(links.gbif) + '">GBIF &nearr;</a>');
      if (links.india_biodiversity) items.push('<a class="botanical-link-pill" target="_blank" rel="noopener" href="' + esc(links.india_biodiversity) + '">India Biodiversity Portal &nearr;</a>');
      if (links.kew_powo) items.push('<a class="botanical-link-pill" target="_blank" rel="noopener" href="' + esc(links.kew_powo) + '">Kew POWO &nearr;</a>');
      if (links.wfo) items.push('<a class="botanical-link-pill" target="_blank" rel="noopener" href="' + esc(links.wfo) + '">World Flora Online &nearr;</a>');
      return '<div class="botanical-links">' + items.join("") + "</div>";
    }

    function renderCandidateCards(container, list, isLiveAi) {
      if (!container) return;
      container.innerHTML = "";
      if (!list || list.length === 0) return;

      list.forEach(function (m) {
        var card = document.createElement("div");
        card.className = "ai-match-card";

        var confHtml = "";
        if (isLiveAi && m.confidence_pct !== null && m.confidence_pct !== undefined) {
          var pct = Math.max(0, Math.min(100, Number(m.confidence_pct)));
          confHtml =
            '<span class="badge badge-ai">' +
            pct.toFixed(1) +
            "% confidence</span>" +
            '<div class="confidence-bar"><div class="confidence-fill" style="width:' +
            pct +
            '%;"></div></div>';
        } else {
          confHtml = '<span class="badge badge-forest">' + esc(m.source_label || "Reference Catalog (Manual Choice)") + "</span>";
        }

        var gbifBadge = m.gbif_verified
          ? ' <span class="badge badge-verified">GBIF Verified</span>'
          : "";

        card.innerHTML =
          '<div class="ai-match-header">' +
          "<div><strong>" +
          esc(m.common_name) +
          "</strong> &bull; <em>" +
          esc(m.scientific_name) +
          "</em>" +
          (m.kannada_name ? " &bull; " + esc(m.kannada_name) : "") +
          gbifBadge +
          "</div>" +
          "<div>" +
          confHtml +
          "</div></div>" +
          '<div class="text-small text-muted mt-1">' +
          "<strong>Family:</strong> " + esc(m.family_name || "—") +
          " &bull; <strong>Category:</strong> " + esc(m.species_category || "—") +
          "</div>" +
          '<div class="text-small mt-1"><strong>Characteristics:</strong> ' + esc(m.characteristics || "—") + "</div>" +
          '<div class="text-small mt-1"><strong>Ecological Importance:</strong> ' + esc(m.ecological_importance || "—") + "</div>" +
          '<div class="text-small mt-1"><strong>Medicinal Uses:</strong> ' + esc(m.medicinal_uses || "Not documented in local reference.") + "</div>" +
          '<div class="text-small mt-1"><strong>Environmental Benefits:</strong> ' + esc(m.environmental_benefits || "—") + "</div>" +
          renderLinksHtml(m.links);

        var btnWrap = document.createElement("div");
        btnWrap.className = "mt-2";
        var fillBtn = document.createElement("button");
        fillBtn.type = "button";
        fillBtn.className = "btn btn-emerald btn-sm";
        fillBtn.textContent = document.getElementById("common_name")
          ? "Use Complete Details → Auto-Fill Form"
          : "Add This Tree (Carry Photo & Details) →";
        fillBtn.addEventListener("click", function () {
          autoFillAddForm(m, isLiveAi);
        });
        btnWrap.appendChild(fillBtn);
        card.appendChild(btnWrap);
        container.appendChild(card);
      });
    }

    if (analyzeBtn) {
      analyzeBtn.addEventListener("click", function () {
        if (!selectedFile) return;
        analyzeBtn.disabled = true;
        analyzeBtn.textContent = "Analyzing Photo...";
        if (statusBox) {
          statusBox.className = "alert alert-info mt-2";
          statusBox.textContent = "Validating image and querying configured AI identification + GBIF taxonomy...";
          statusBox.classList.remove("hidden");
        }
        if (resultsWrap) resultsWrap.innerHTML = "";

        var fd = new FormData();
        fd.append("photo", selectedFile);
        var organSel = document.getElementById("aiOrganSelect");
        fd.append("organ", organSel ? organSel.value : "leaf");

        fetch("/api/identify-tree", {
          method: "POST",
          headers: csrfToken ? { "X-CSRFToken": csrfToken } : {},
          body: fd,
        })
          .then(function (r) { return r.json().then(function (d) { return { ok: r.ok, data: d }; }); })
          .then(function (res) {
            analyzeBtn.disabled = false;
            analyzeBtn.textContent = "Identify Tree Using AI";
            if (!res.ok || res.data.error) {
              if (statusBox) {
                statusBox.className = "alert alert-danger mt-2";
                statusBox.textContent = res.data.error || "Identification failed.";
              }
              return;
            }
            var d = res.data;
            if (statusBox) {
              var cls = d.mode === "live_ai" ? (d.low_confidence ? "warning" : "success") : "warning";
              statusBox.className = "alert alert-" + cls + " mt-2";
              statusBox.innerHTML =
                "<span><strong>" + esc(d.provider) + ":</strong> " + esc(d.message) +
                "<br><small>" + esc(d.health_disclaimer || "") + "</small></span>";
            }
            if (d.matches && d.matches.length > 0) {
              renderCandidateCards(resultsWrap, d.matches, true);
            } else if (d.reference_options && d.reference_options.length > 0) {
              var heading = document.createElement("div");
              heading.className = "text-small text-muted mb-1 mt-2";
              heading.innerHTML = "<strong>Verified Local Reference Species (Manual Selection — NOT an AI Guess):</strong>";
              resultsWrap.appendChild(heading);
              var inner = document.createElement("div");
              resultsWrap.appendChild(inner);
              renderCandidateCards(inner, d.reference_options, false);
            }
          })
          .catch(function () {
            analyzeBtn.disabled = false;
            analyzeBtn.textContent = "Identify Tree Using AI";
            if (statusBox) {
              statusBox.className = "alert alert-danger mt-2";
              statusBox.textContent = "Network error while analyzing photograph.";
            }
          });
      });
    }

    // Live GBIF + Verified Local Botanical Lookup
    function runGbifSearch() {
      if (!gbifInput || !gbifResults) return;
      var q = gbifInput.value.trim();
      if (!q) return;
      gbifResults.innerHTML = '<div class="text-small text-muted mt-1">Searching verified catalog &amp; live GBIF taxonomy...</div>';
      fetch("/api/botanical/lookup?q=" + encodeURIComponent(q))
        .then(function (r) { return r.json(); })
        .then(function (data) {
          var list = data.results || [];
          if (list.length === 0) {
            gbifResults.innerHTML = '<div class="text-small text-muted mt-1">No matching species found. Try a scientific name (e.g., Ficus religiosa) or common name (e.g., Neem).</div>';
            return;
          }
          renderCandidateCards(gbifResults, list, false);
        })
        .catch(function () {
          gbifResults.innerHTML = '<div class="text-small text-muted mt-1">Lookup failed. Check connection or enter species details manually.</div>';
        });
    }

    if (gbifBtn) gbifBtn.addEventListener("click", runGbifSearch);
    if (gbifInput) {
      gbifInput.addEventListener("keydown", function (ev) {
        if (ev.key === "Enter") {
          ev.preventDefault();
          runGbifSearch();
        }
      });
    }

    // Gentle submit guard on streamlined /add form if Step 1 hasn't filled species yet
    var mainAddForm = document.querySelector('form[action="/add"]');
    if (mainAddForm) {
      mainAddForm.addEventListener("submit", function (ev) {
        var cName = document.getElementById("common_name");
        var sName = document.getElementById("scientific_name");
        if ((cName && !cName.value.trim()) || (sName && !sName.value.trim())) {
          ev.preventDefault();
          var panel = document.querySelector(".ai-panel");
          if (statusBox) {
            statusBox.className = "alert alert-warning mt-2";
            statusBox.textContent = "Please complete Step 1 first: capture/upload a leaf photo to identify the tree (or pick it from GBIF search).";
            statusBox.classList.remove("hidden");
          }
          var pWrap = document.getElementById("aiPreviewWrap");
          if (pWrap) pWrap.classList.remove("hidden");
          if (panel) panel.scrollIntoView({ behavior: "smooth", block: "start" });
        }
      });
    }

    // Quick "Verify with GBIF" button next to Scientific Name field on /add
    var verifySciBtn = document.getElementById("verifySciBtn");
    var verifySciMsg = document.getElementById("verifySciMsg");
    if (verifySciBtn) {
      verifySciBtn.addEventListener("click", function () {
        var sciInp = document.getElementById("scientific_name");
        var sci = sciInp ? sciInp.value.trim() : "";
        if (!sci) {
          if (verifySciMsg) verifySciMsg.textContent = "Enter a scientific name first.";
          return;
        }
        verifySciBtn.disabled = true;
        fetch("/api/botanical/verify?scientific_name=" + encodeURIComponent(sci))
          .then(function (r) { return r.json(); })
          .then(function (d) {
            verifySciBtn.disabled = false;
            if (d.gbif_verified && d.gbif) {
              if (sciInp) sciInp.value = d.gbif.scientific_name || sci;
              setField("family_name", d.gbif.family_name);
              setField("gbif_usage_key", d.gbif.gbif_usage_key);
              setField("botanical_source_url", d.gbif.gbif_url);
              if (verifySciMsg) {
                verifySciMsg.innerHTML =
                  '<span class="badge badge-verified">GBIF Verified</span> Family: ' +
                  esc(d.gbif.family_name || "—") +
                  ' &bull; <a target="_blank" rel="noopener" href="' + esc(d.gbif.gbif_url) + '">View on GBIF &nearr;</a>';
              }
            } else if (verifySciMsg) {
              verifySciMsg.textContent = "Could not verify online with GBIF right now (check spelling or internet).";
            }
          })
          .catch(function () {
            verifySciBtn.disabled = false;
            if (verifySciMsg) verifySciMsg.textContent = "GBIF verification unavailable offline.";
          });
      });
    }
  });
})();
