/* Multi-Organ AI Tree Identification, Preliminary Health Screening & Editable Form Auto-Fill */

(function () {
  "use strict";

  document.addEventListener("DOMContentLoaded", function () {
    var esc = window.ECOCANOPY.escapeHtml;
    var csrfMeta = document.querySelector('meta[name="csrf-token"]');
    var csrfToken = csrfMeta ? csrfMeta.getAttribute("content") : "";

    var cameraInput = document.getElementById("aiCameraInput");
    var uploadInput = document.getElementById("aiUploadInput");
    var organSelect = document.getElementById("aiOrganSelect");
    var previewWrap = document.getElementById("aiPreviewWrap");
    var previewImg = document.getElementById("aiPreviewImg");
    var thumbStrip = document.getElementById("aiThumbStrip");
    var fileNameLabel = document.getElementById("aiSelectedFileName");
    var analyzeBtn = document.getElementById("aiAnalyzeBtn");
    var clearBtn = document.getElementById("aiClearPhotosBtn");
    var spinner = document.getElementById("aiLoadingSpinner");
    var statusBox = document.getElementById("aiStatusBox");
    var resultsWrap = document.getElementById("aiResultsContainer");

    var gbifInput = document.getElementById("gbifSearchInput");
    var gbifBtn = document.getElementById("gbifSearchBtn");
    var gbifResults = document.getElementById("gbifResultsContainer");

    var formPhotoInput = document.getElementById("photo");
    var formPreviewWrap = document.getElementById("photoPreviewWrap");
    var formPreviewImg = document.getElementById("photoPreviewImg");

    // Holds up to 5 { file, organ, url } items for multi-organ identification.
    var stagedPhotos = [];

    function openPhotoStore(cb) {
      if (typeof indexedDB === "undefined") return cb(null);
      try {
        var req = indexedDB.open("bmsitm_staged_media", 1);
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

    function stagePhotoForAddForm(item) {
      if (!item || !item.file) return Promise.resolve();
      return new Promise(function (resolve) {
        openPhotoStore(function (db) {
          if (!db) return resolve();
          try {
            var tx = db.transaction("photos", "readwrite");
            tx.objectStore("photos").put(
              { file: item.file, name: item.file.name, organ: item.organ || "full_tree" },
              "latest"
            );
            tx.oncomplete = resolve;
            tx.onerror = resolve;
          } catch (_err) { resolve(); }
        });
      });
    }

    function syncFileToMainForm(file, organ) {
      if (!file || !formPhotoInput || typeof DataTransfer === "undefined") return;
      try {
        var dt = new DataTransfer();
        dt.items.add(file);
        formPhotoInput.files = dt.files;
        var pt = document.getElementById("photo_type_hidden");
        if (pt && organ && organ !== "auto") pt.value = organ;
        if (formPreviewWrap && formPreviewImg) {
          var r = new FileReader();
          r.onload = function (ev) {
            formPreviewImg.src = ev.target.result;
            formPreviewWrap.classList.remove("hidden");
          };
          r.readAsDataURL(file);
        }
      } catch (_err) {}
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
            addFilesToStage([rec.file], rec.organ || "leaf");
            syncFileToMainForm(rec.file, rec.organ || "leaf");
            if (fileNameLabel) fileNameLabel.textContent = rec.name + " (carried from AI Identify)";
          };
        } catch (_err) {}
      });
    }

    function renderThumbStrip() {
      if (!thumbStrip) return;
      if (stagedPhotos.length === 0) {
        thumbStrip.classList.add("hidden");
        thumbStrip.innerHTML = "";
        if (clearBtn) clearBtn.classList.add("hidden");
        if (analyzeBtn) analyzeBtn.disabled = true;
        return;
      }
      thumbStrip.classList.remove("hidden");
      if (clearBtn) clearBtn.classList.remove("hidden");
      if (analyzeBtn) analyzeBtn.disabled = false;
      thumbStrip.innerHTML = stagedPhotos
        .map(function (it, idx) {
          return (
            '<div class="photo-thumb-chip">' +
            '<img src="' + it.url + '" alt="' + esc(it.organ) + '">' +
            '<span>' + esc(it.organ) + '</span>' +
            '<button type="button" data-remove-idx="' + idx + '" aria-label="Remove">&times;</button>' +
            "</div>"
          );
        })
        .join("");
      thumbStrip.querySelectorAll("[data-remove-idx]").forEach(function (b) {
        b.addEventListener("click", function () {
          var idx = parseInt(b.getAttribute("data-remove-idx"), 10);
          stagedPhotos.splice(idx, 1);
          renderThumbStrip();
          if (stagedPhotos.length > 0 && previewImg) {
            previewImg.src = stagedPhotos[0].url;
          } else if (previewWrap) {
            previewWrap.classList.add("hidden");
          }
        });
      });
    }

    function addFilesToStage(fileList, defaultOrgan) {
      var organ = defaultOrgan || (organSelect ? organSelect.value : "leaf");
      Array.from(fileList || []).forEach(function (file) {
        if (stagedPhotos.length >= 5) return;
        var reader = new FileReader();
        reader.onload = function (ev) {
          var item = { file: file, organ: organ, url: ev.target.result };
          stagedPhotos.push(item);
          if (previewWrap && previewImg) {
            previewImg.src = stagedPhotos[0].url;
            previewWrap.classList.remove("hidden");
          }
          if (fileNameLabel) {
            fileNameLabel.textContent =
              stagedPhotos.length + " photo(s) staged (original bytes preserved). Add leaves, bark, flowers, or fruit to improve accuracy.";
          }
          renderThumbStrip();
          syncFileToMainForm(stagedPhotos[0].file, stagedPhotos[0].organ);
        };
        reader.readAsDataURL(file);
      });
    }

    if (cameraInput) {
      cameraInput.addEventListener("change", function () {
        if (cameraInput.files && cameraInput.files.length) addFilesToStage(cameraInput.files);
      });
    }
    if (uploadInput) {
      uploadInput.addEventListener("change", function () {
        if (uploadInput.files && uploadInput.files.length) addFilesToStage(uploadInput.files);
      });
    }
    if (clearBtn) {
      clearBtn.addEventListener("click", function () {
        stagedPhotos = [];
        renderThumbStrip();
        if (previewWrap) previewWrap.classList.add("hidden");
        if (resultsWrap) resultsWrap.innerHTML = "";
        if (fileNameLabel) fileNameLabel.textContent = "Upload up to 5 real JPG, JPEG, PNG, or WEBP photos.";
      });
    }

    function setField(id, val) {
      var el = document.getElementById(id);
      if (el && val !== undefined && val !== null && val !== "") {
        el.value = val;
      }
    }

    function autoFillAddForm(match, isLiveAi) {
      var commonInput = document.getElementById("common_name");
      if (!commonInput) {
        try {
          sessionStorage.setItem("bmsitm_prefill", JSON.stringify({ match: match, isLiveAi: isLiveAi }));
        } catch (_err) {}
        stagePhotoForAddForm(stagedPhotos[0]).then(function () {
          window.location.href = "/add";
        });
        return;
      }

      setField("common_name", match.common_name);
      setField("scientific_name", match.scientific_name);
      setField("kannada_name", match.kannada_name);
      setField("family_name", match.family_name);
      setField("species_category", match.species_category === "Exotic" ? "Exotic" : "Native");
      setField("characteristics", match.characteristics);
      setField("leaf_characteristics", match.leaf_characteristics);
      setField("bark_characteristics", match.bark_characteristics);
      setField("flowering_info", match.flowering_info);
      setField("fruit_info", match.fruit_info);
      setField("ecological_uses", match.ecological_importance);
      setField("medicinal_uses", match.medicinal_uses);
      setField("environmental_benefits", match.environmental_benefits);
      setField("growing_conditions", match.growing_conditions);
      setField("geographical_distribution", match.geographical_distribution);
      if (match.wood_density) setField("wood_density", String(match.wood_density));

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

      var summaryBox = document.getElementById("aiFilledSummary");
      if (summaryBox) {
        var confBadge = (isLiveAi && match.confidence_pct !== null && match.confidence_pct !== undefined)
          ? '<span class="badge badge-ai">' + Number(match.confidence_pct).toFixed(1) + "% confidence</span>"
          : '<span class="badge badge-forest">' + esc(match.source_label || "Reference Selection") + "</span>";
        summaryBox.innerHTML =
          '<div class="ai-match-header"><div><strong style="color:var(--emerald-900);">Populated: ' + esc(match.common_name) +
          "</strong> &bull; <em>" + esc(match.scientific_name) + "</em></div>" + confBadge + "</div>" +
          '<div class="text-small text-muted mt-1">All fields below are now filled and <strong>fully editable</strong> before you save.</div>' +
          renderLinksHtml(match.links);
        summaryBox.classList.remove("hidden");
      }

      var step2 = document.getElementById("step2Measurements");
      if (step2) step2.scrollIntoView({ behavior: "smooth", block: "start" });
    }

    if (document.getElementById("common_name")) {
      restoreStagedPhotoOnAddForm();
      try {
        var saved = sessionStorage.getItem("bmsitm_prefill");
        if (saved) {
          sessionStorage.removeItem("bmsitm_prefill");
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
      (list || []).forEach(function (m) {
        var card = document.createElement("div");
        card.className = "ai-match-card";
        var confHtml = (isLiveAi && m.confidence_pct !== null && m.confidence_pct !== undefined)
          ? '<span class="badge badge-ai">' + Number(m.confidence_pct).toFixed(1) + '% confidence</span>' +
            '<div class="confidence-bar"><div class="confidence-fill" style="width:' + Math.min(100, Math.max(0, Number(m.confidence_pct))) + '%;"></div></div>'
          : '<span class="badge badge-forest">' + esc(m.source_label || "Manual Reference Choice") + "</span>";
        var gbifBadge = m.gbif_verified ? ' <span class="badge badge-verified">GBIF Verified</span>' : "";
        card.innerHTML =
          '<div class="ai-match-header"><div><strong>' + esc(m.common_name) + "</strong> &bull; <em>" + esc(m.scientific_name) + "</em>" +
          (m.kannada_name ? " &bull; " + esc(m.kannada_name) : "") + gbifBadge + "</div><div>" + confHtml + "</div></div>" +
          '<div class="text-small text-muted mt-1"><strong>Family:</strong> ' + esc(m.family_name || "—") + " &bull; <strong>Category:</strong> " + esc(m.species_category || "—") + "</div>" +
          '<div class="text-small mt-1"><strong>Tree:</strong> ' + esc(m.characteristics || "—") + "</div>" +
          (m.leaf_characteristics ? '<div class="text-small mt-1"><strong>Leaves:</strong> ' + esc(m.leaf_characteristics) + "</div>" : "") +
          (m.bark_characteristics ? '<div class="text-small mt-1"><strong>Bark:</strong> ' + esc(m.bark_characteristics) + "</div>" : "") +
          (m.flowering_info ? '<div class="text-small mt-1"><strong>Flowering:</strong> ' + esc(m.flowering_info) + "</div>" : "") +
          (m.fruit_info ? '<div class="text-small mt-1"><strong>Fruit:</strong> ' + esc(m.fruit_info) + "</div>" : "") +
          '<div class="text-small mt-1"><strong>Ecological:</strong> ' + esc(m.ecological_importance || "—") + "</div>" +
          '<div class="text-small mt-1"><strong>Medicinal (traditional ref.):</strong> ' + esc(m.medicinal_uses || "—") + "</div>" +
          '<div class="text-small mt-1"><strong>Environmental:</strong> ' + esc(m.environmental_benefits || "—") + "</div>" +
          (m.growing_conditions ? '<div class="text-small mt-1"><strong>Growing Conditions:</strong> ' + esc(m.growing_conditions) + "</div>" : "") +
          (m.geographical_distribution ? '<div class="text-small mt-1"><strong>Distribution:</strong> ' + esc(m.geographical_distribution) + "</div>" : "") +
          renderLinksHtml(m.links);

        var btnWrap = document.createElement("div");
        btnWrap.className = "mt-2";
        var fillBtn = document.createElement("button");
        fillBtn.type = "button";
        fillBtn.className = "btn btn-emerald btn-sm";
        fillBtn.textContent = document.getElementById("common_name")
          ? "Select Species → Populate Editable Form"
          : "Add This Tree (Carry Photo & Details) →";
        fillBtn.addEventListener("click", function () { autoFillAddForm(m, isLiveAi); });
        btnWrap.appendChild(fillBtn);
        card.appendChild(btnWrap);
        container.appendChild(card);
      });
    }

    if (analyzeBtn) {
      analyzeBtn.addEventListener("click", function () {
        if (stagedPhotos.length === 0) return;
        analyzeBtn.disabled = true;
        if (spinner) spinner.classList.remove("hidden");
        if (resultsWrap) resultsWrap.innerHTML = "";
        if (statusBox) statusBox.classList.add("hidden");

        var fd = new FormData();
        stagedPhotos.forEach(function (it) {
          fd.append("photos", it.file);
          fd.append("organs", it.organ || "auto");
        });

        fetch("/api/identify-tree", {
          method: "POST",
          headers: csrfToken ? { "X-CSRFToken": csrfToken } : {},
          body: fd,
        })
          .then(function (r) { return r.json().then(function (d) { return { ok: r.ok, data: d }; }); })
          .then(function (res) {
            analyzeBtn.disabled = false;
            if (spinner) spinner.classList.add("hidden");
            if (!res.ok || res.data.error) {
              if (statusBox) {
                statusBox.className = "alert alert-danger mt-2";
                statusBox.textContent = res.data.error || "Identification failed.";
                statusBox.classList.remove("hidden");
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
              statusBox.classList.remove("hidden");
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
            if (spinner) spinner.classList.add("hidden");
            if (statusBox) {
              statusBox.className = "alert alert-danger mt-2";
              statusBox.textContent = "Network error while analyzing photograph(s).";
              statusBox.classList.remove("hidden");
            }
          });
      });
    }

    // Module 7: Preliminary Health Screening on /identify page
    var healthInput = document.getElementById("healthScanInput");
    var healthBtn = document.getElementById("healthScanBtn");
    var healthSpinner = document.getElementById("healthLoadingSpinner");
    var healthResultBox = document.getElementById("healthResultBox");
    if (healthBtn && healthInput && healthResultBox) {
      healthBtn.addEventListener("click", function () {
        if (!healthInput.files || !healthInput.files[0]) {
          healthResultBox.className = "alert alert-warning mt-2";
          healthResultBox.textContent = "Please choose or capture a tree photograph first.";
          healthResultBox.classList.remove("hidden");
          return;
        }
        healthBtn.disabled = true;
        if (healthSpinner) healthSpinner.classList.remove("hidden");
        healthResultBox.classList.add("hidden");
        var fd = new FormData();
        fd.append("photo", healthInput.files[0]);
        fetch("/api/analyze-health", {
          method: "POST",
          headers: csrfToken ? { "X-CSRFToken": csrfToken } : {},
          body: fd,
        })
          .then(function (r) { return r.json().then(function (d) { return { ok: r.ok, data: d }; }); })
          .then(function (res) {
            healthBtn.disabled = false;
            if (healthSpinner) healthSpinner.classList.add("hidden");
            if (!res.ok || res.data.error) {
              healthResultBox.className = "alert alert-danger mt-2";
              healthResultBox.textContent = res.data.error || "Health analysis failed.";
              healthResultBox.classList.remove("hidden");
              return;
            }
            var d = res.data;
            var symHtml = (d.visible_symptoms || []).map(function (s) { return "<li>" + esc(s) + "</li>"; }).join("");
            var recHtml = (d.recommendations || []).map(function (r) { return "<li>" + esc(r) + "</li>"; }).join("");
            var confHtml = d.confidence_pct !== null && d.confidence_pct !== undefined
              ? '<span class="badge badge-ai">' + Number(d.confidence_pct).toFixed(0) + "% visual confidence</span>"
              : '<span class="badge badge-sample">Heuristic Screening (No ML Probability)</span>';
            healthResultBox.className = "ai-match-card mt-2";
            healthResultBox.innerHTML =
              '<div class="ai-match-header"><strong>' + esc(d.provider) + '</strong><div class="flex-wrap">' + confHtml +
              ' <span class="badge badge-' + String(d.inspection_priority || "medium").toLowerCase() + '">Priority: ' + esc(d.inspection_priority) + "</span></div></div>" +
              '<p class="text-small mt-1 mb-1">' + esc(d.preliminary_assessment) + "</p>" +
              (d.indicators
                ? '<div class="text-small text-muted mb-1">Green canopy: <strong>' + d.indicators.green_canopy_pct + '%</strong> &bull; Yellow: <strong>' + d.indicators.yellow_discoloration_pct + '%</strong> &bull; Brown/Dry: <strong>' + d.indicators.brown_dry_pct + "%</strong></div>"
                : "") +
              '<div class="text-small"><strong>Observed Indicators:</strong><ul style="margin:0.2rem 0 0.4rem 1.2rem;">' + symHtml + "</ul></div>" +
              '<div class="text-small"><strong>Recommended Follow-Up:</strong><ul style="margin:0.2rem 0 0.4rem 1.2rem;">' + recHtml + "</ul></div>" +
              '<div class="text-small text-muted"><em>' + esc(d.disclaimer) + "</em></div>";
            healthResultBox.classList.remove("hidden");
          })
          .catch(function () {
            healthBtn.disabled = false;
            if (healthSpinner) healthSpinner.classList.add("hidden");
            healthResultBox.className = "alert alert-danger mt-2";
            healthResultBox.textContent = "Network error during visual health screening.";
            healthResultBox.classList.remove("hidden");
          });
      });
    }

    function runGbifSearch() {
      if (!gbifInput || !gbifResults) return;
      var q = gbifInput.value.trim();
      if (!q) return;
      gbifResults.innerHTML = '<div class="text-small text-muted mt-1">Searching verified local KB &amp; live GBIF taxonomy...</div>';
      fetch("/api/botanical/lookup?q=" + encodeURIComponent(q))
        .then(function (r) { return r.json(); })
        .then(function (data) {
          var list = data.results || [];
          if (!list.length) {
            gbifResults.innerHTML = '<div class="text-small text-muted mt-1">No matches found. Try a scientific or common name.</div>';
            return;
          }
          renderCandidateCards(gbifResults, list, false);
        })
        .catch(function () {
          gbifResults.innerHTML = '<div class="text-small text-muted mt-1">Lookup failed. Check connection or enter details manually.</div>';
        });
    }
    if (gbifBtn) gbifBtn.addEventListener("click", runGbifSearch);
    if (gbifInput) gbifInput.addEventListener("keydown", function (ev) { if (ev.key === "Enter") { ev.preventDefault(); runGbifSearch(); } });

    var verifySciBtn = document.getElementById("verifySciBtn");
    var verifySciMsg = document.getElementById("verifySciMsg");
    if (verifySciBtn) {
      verifySciBtn.addEventListener("click", function () {
        var sciInp = document.getElementById("scientific_name");
        var sci = sciInp ? sciInp.value.trim() : "";
        if (!sci) return;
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
                verifySciMsg.innerHTML = '<span class="badge badge-verified">GBIF Verified</span> Family: ' + esc(d.gbif.family_name || "—") +
                  ' &bull; <a target="_blank" rel="noopener" href="' + esc(d.gbif.gbif_url) + '">GBIF &nearr;</a>';
              }
            } else if (verifySciMsg) {
              verifySciMsg.textContent = "Could not verify online with GBIF right now.";
            }
          })
          .catch(function () { verifySciBtn.disabled = false; });
      });
    }
  });
})();
