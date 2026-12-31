/* El Manantial · trabajo sin conexión: cola persistente, reintentos y sincronización. */
(function () {
  "use strict";

  var DB_NAME = "el-manantial-offline";
  var DB_VERSION = 2;
  var STORE = "operations";
  var DRAFT_STORE = "drafts";
  var DRAFT_TTL_MS = 7 * 24 * 60 * 60 * 1000;
  var DRAFT_LOCAL_PREFIX = "el-manantial.borrador.";
  var DRAFT_LOCAL_PHOTO_PREFIX = "el-manantial.borrador-foto.";
  var DRAFT_DEBOUNCE_MS = 350;
  var SYNCED_TTL_MS = 15 * 60 * 1000;
  var RETRY_DELAYS = [3000, 10000, 30000, 90000, 300000];
  var PRIME_KEY = "el-manantial.sinConexion.primera";
  var PRIME_TTL_MS = 12 * 60 * 60 * 1000;

  var dbPromise = null;
  var syncing = false;
  var syncPromise = null;
  var syncTimer = null;
  var toastTimer = null;
  var recentSynced = false;
  var recentSyncedTimer = null;
  var uiSeq = 0;
  var lastSyncOk = 0;
  var lastSyncReview = 0;
  var primeInFlight = false;
  var initialized = false;
  var readyResolve = null;
  var readyPromise = new Promise(function (resolve) {
    readyResolve = resolve;
  });

  function api() {
    return window.ManantialOffline;
  }

  function storageGet(key) {
    try {
      return window.localStorage.getItem(key) || "";
    } catch (error) {
      return "";
    }
  }

  function storageSet(key, value) {
    try {
      window.localStorage.setItem(key, value);
    } catch (error) {
      /* Sin localStorage la app sigue funcionando. */
    }
  }

  function storageRemove(key) {
    try {
      window.localStorage.removeItem(key);
    } catch (error) {
      /* Sin localStorage la app sigue funcionando. */
    }
  }

  function openDb() {
    if (dbPromise) {
      return dbPromise;
    }
    dbPromise = new Promise(function (resolve, reject) {
      if (!window.indexedDB) {
        reject(new Error("Este navegador no permite almacenamiento local persistente."));
        return;
      }
      var settled = false;
      var request;
      try {
        request = window.indexedDB.open(DB_NAME, DB_VERSION);
      } catch (error) {
        reject(error);
        return;
      }
      request.onupgradeneeded = function () {
        var db = request.result;
        if (!db.objectStoreNames.contains(STORE)) {
          var store = db.createObjectStore(STORE, { keyPath: "id" });
          store.createIndex("status", "status", { unique: false });
        }
        if (!db.objectStoreNames.contains(DRAFT_STORE)) {
          db.createObjectStore(DRAFT_STORE, { keyPath: "key" });
        }
      };
      request.onsuccess = function () {
        var db = request.result;
        if (settled) {
          try {
            db.close();
          } catch (error) {
            /* Conexión tardía tras un bloqueo de otra pestaña. */
          }
          return;
        }
        settled = true;
        db.onversionchange = function () {
          try {
            db.close();
          } catch (error) {
            /* La conexión ya estaba cerrada. */
          }
          dbPromise = null;
        };
        resolve(db);
      };
      request.onerror = function () {
        if (settled) {
          return;
        }
        settled = true;
        dbPromise = null;
        reject(request.error || new Error("No se pudo abrir la cola local."));
      };
      request.onblocked = function () {
        if (settled) {
          return;
        }
        settled = true;
        dbPromise = null;
        reject(
          new Error(
            "El almacenamiento local está ocupado por otra pestaña de la app."
          )
        );
      };
    });
    return dbPromise;
  }

  function allOps() {
    return openDb().then(function (db) {
      return new Promise(function (resolve, reject) {
        var transaction = db.transaction(STORE, "readonly");
        var request = transaction.objectStore(STORE).getAll();
        request.onsuccess = function () {
          resolve(request.result || []);
        };
        request.onerror = function () {
          reject(request.error || new Error("No se pudo leer la cola local."));
        };
      });
    });
  }

  function putOp(op) {
    return openDb().then(function (db) {
      return new Promise(function (resolve, reject) {
        var transaction = db.transaction(STORE, "readwrite");
        transaction.objectStore(STORE).put(op);
        transaction.oncomplete = function () {
          resolve(op);
        };
        transaction.onerror = function () {
          reject(transaction.error || new Error("No se pudo guardar en la cola local."));
        };
        transaction.onabort = function () {
          reject(transaction.error || new Error("No se pudo guardar en la cola local."));
        };
      });
    });
  }

  function deleteOp(id) {
    return openDb().then(function (db) {
      return new Promise(function (resolve, reject) {
        var transaction = db.transaction(STORE, "readwrite");
        transaction.objectStore(STORE).delete(id);
        transaction.oncomplete = function () {
          resolve();
        };
        transaction.onerror = function () {
          reject(transaction.error || new Error("No se pudo eliminar de la cola local."));
        };
      });
    });
  }

  function getDraftRecord(key) {
    return openDb().then(function (db) {
      return new Promise(function (resolve, reject) {
        var transaction = db.transaction(DRAFT_STORE, "readonly");
        var request = transaction.objectStore(DRAFT_STORE).get(key);
        request.onsuccess = function () {
          resolve(request.result || null);
        };
        request.onerror = function () {
          reject(request.error || new Error("No se pudo leer el borrador local."));
        };
      });
    });
  }

  function putDraftRecord(draft) {
    return openDb().then(function (db) {
      return new Promise(function (resolve, reject) {
        var transaction = db.transaction(DRAFT_STORE, "readwrite");
        transaction.objectStore(DRAFT_STORE).put(draft);
        transaction.oncomplete = function () {
          resolve(draft);
        };
        transaction.onerror = function () {
          reject(transaction.error || new Error("No se pudo guardar el borrador local."));
        };
        transaction.onabort = function () {
          reject(transaction.error || new Error("No se pudo guardar el borrador local."));
        };
      });
    });
  }

  function deleteDraftRecord(key) {
    return openDb().then(function (db) {
      return new Promise(function (resolve, reject) {
        var transaction = db.transaction(DRAFT_STORE, "readwrite");
        transaction.objectStore(DRAFT_STORE).delete(key);
        transaction.oncomplete = function () {
          resolve();
        };
        transaction.onerror = function () {
          reject(transaction.error || new Error("No se pudo eliminar el borrador local."));
        };
      });
    });
  }

  function localDraftGet(key) {
    try {
      var raw = window.localStorage.getItem(DRAFT_LOCAL_PREFIX + key);
      if (!raw) {
        return null;
      }
      var parsed = JSON.parse(raw);
      return parsed && typeof parsed === "object" ? parsed : null;
    } catch (error) {
      return null;
    }
  }

  function localDraftSet(key, value) {
    try {
      window.localStorage.setItem(DRAFT_LOCAL_PREFIX + key, JSON.stringify(value));
    } catch (error) {
      /* Si localStorage está lleno, IndexedDB sigue siendo la fuente principal. */
    }
  }

  function localPhotoGet(key) {
    try {
      var raw = window.localStorage.getItem(DRAFT_LOCAL_PHOTO_PREFIX + key);
      return typeof raw === "string" && raw.indexOf("data:image/") === 0 ? raw : "";
    } catch (error) {
      return "";
    }
  }

  function localPhotoSet(key, dataUrl) {
    if (!dataUrl || dataUrl.indexOf("data:image/") !== 0) {
      return;
    }
    try {
      window.localStorage.setItem(DRAFT_LOCAL_PHOTO_PREFIX + key, dataUrl);
    } catch (error) {
      /* Si no cabe en localStorage, IndexedDB sigue siendo la fuente principal. */
    }
  }

  function localPhotoRemove(key) {
    try {
      window.localStorage.removeItem(DRAFT_LOCAL_PHOTO_PREFIX + key);
    } catch (error) {
      /* Sin localStorage la app sigue funcionando. */
    }
  }

  function blobFromDataUrl(dataUrl) {
    if (typeof dataUrl !== "string" || dataUrl.indexOf("data:image/") !== 0) {
      return null;
    }
    var comma = dataUrl.indexOf(",");
    if (comma === -1) {
      return null;
    }
    var header = dataUrl.slice(0, comma);
    var payload = dataUrl.slice(comma + 1);
    var match = /^data:([^;]+)/.exec(header);
    var mime = match ? match[1] : "image/jpeg";
    try {
      var binary = window.atob(payload);
      var bytes = new Uint8Array(binary.length);
      for (var i = 0; i < binary.length; i += 1) {
        bytes[i] = binary.charCodeAt(i);
      }
      return new window.Blob([bytes], { type: mime });
    } catch (error) {
      return null;
    }
  }

  function photoFromDataUrl(dataUrl) {
    var blob = blobFromDataUrl(dataUrl);
    if (!blob) {
      return null;
    }
    return {
      name: "foto-camara.jpg",
      type: blob.type || "image/jpeg",
      blob: blob
    };
  }

  function draftKeyForForm() {
    return window.location.pathname || "/";
  }

  function isDraftForm(form) {
    if (!form || !form.getAttribute) {
      return false;
    }
    return (
      form.hasAttribute("data-quick-form") ||
      form.getAttribute("data-offline-kind") === "vaccination_new"
    );
  }

  function syncCloneControl(live, clone) {
    var tag = (live.tagName || "").toLowerCase();
    var type = (live.type || "").toLowerCase();
    if (tag === "input") {
      if (type === "file") {
        clone.removeAttribute("value");
        return;
      }
      if (type === "checkbox" || type === "radio") {
        if (live.checked) {
          clone.setAttribute("checked", "");
        } else {
          clone.removeAttribute("checked");
        }
        return;
      }
      clone.setAttribute("value", live.value == null ? "" : String(live.value));
      return;
    }
    if (tag === "textarea") {
      clone.textContent = live.value == null ? "" : String(live.value);
      return;
    }
    if (tag === "select") {
      var liveOptions = live.options || [];
      var cloneOptions = clone.options || [];
      for (var i = 0; i < cloneOptions.length; i += 1) {
        var selected = !!(liveOptions[i] && liveOptions[i].selected);
        if (selected) {
          cloneOptions[i].setAttribute("selected", "");
        } else {
          cloneOptions[i].removeAttribute("selected");
        }
      }
    }
  }

  function buildDraftHtml(form) {
    var clone = form.cloneNode(true);
    var liveControls = form.querySelectorAll("input, textarea, select");
    var cloneControls = clone.querySelectorAll("input, textarea, select");
    var count = Math.min(liveControls.length, cloneControls.length);
    for (var i = 0; i < count; i += 1) {
      syncCloneControl(liveControls[i], cloneControls[i]);
    }
    var transient = clone.querySelectorAll(
      "[data-offline-form-alert], [data-offline-queued-note], [data-draft-notice]"
    );
    for (var t = 0; t < transient.length; t += 1) {
      if (transient[t].parentNode) {
        transient[t].parentNode.removeChild(transient[t]);
      }
    }
    var errors = clone.querySelectorAll("[data-quick-error]");
    for (var e = 0; e < errors.length; e += 1) {
      errors[e].textContent = "";
      errors[e].setAttribute("hidden", "");
    }
    var invalid = clone.querySelectorAll(".is-invalid");
    for (var v = 0; v < invalid.length; v += 1) {
      invalid[v].classList.remove("is-invalid");
      invalid[v].removeAttribute("aria-invalid");
      invalid[v].removeAttribute("aria-describedby");
    }
    var errorWraps = clone.querySelectorAll(".has-error");
    for (var h = 0; h < errorWraps.length; h += 1) {
      errorWraps[h].classList.remove("has-error");
    }
    var previewWrap = clone.querySelector("[data-photo-preview-wrap]");
    if (previewWrap) {
      previewWrap.setAttribute("hidden", "");
    }
    var preview = clone.querySelector("[data-photo-preview]");
    if (preview) {
      preview.removeAttribute("src");
    }
    var status = clone.querySelector("[data-photo-status]");
    if (status) {
      status.textContent = "";
    }
    var submits = clone.querySelectorAll('button[type="submit"]');
    for (var s = 0; s < submits.length; s += 1) {
      submits[s].removeAttribute("disabled");
      submits[s].classList.remove("is-saving");
    }
    return clone.innerHTML;
  }

  function draftPhotoFromForm(form) {
    var input = form.querySelector("input[data-photo-input]");
    var file = input && input.files && input.files[0];
    if (!file) {
      return null;
    }
    return {
      name: file.name || "foto.jpg",
      type: file.type || "image/jpeg",
      blob: file
    };
  }

  function saveDraftNow(form, photoDataUrl) {
    if (
      !isDraftForm(form) ||
      form.dataset.offlineQueued === "1" ||
      form.dataset.draftSuppressed === "1"
    ) {
      return Promise.resolve(null);
    }
    var key = draftKeyForForm(form);
    var updatedAt = Date.now();
    var html;
    try {
      html = buildDraftHtml(form);
    } catch (error) {
      return Promise.resolve(null);
    }
    var photo = draftPhotoFromForm(form);
    var photoInput = form.querySelector("input[data-photo-input]");
    if (photoDataUrl) {
      localPhotoSet(key, photoDataUrl);
      if (photoInput && photoInput.dataset) {
        photoInput.dataset.draftPhotoDataUrl = photoDataUrl;
      }
    } else if (!photo) {
      localPhotoRemove(key);
      if (photoInput && photoInput.dataset) {
        delete photoInput.dataset.draftPhotoDataUrl;
      }
    }
    var submitKey = form.dataset.idempotencyKey || "";
    localDraftSet(key, {
      html: html,
      updatedAt: updatedAt,
      submitKey: submitKey
    });
    var draft = {
      key: key,
      path: key,
      html: html,
      photo: photo,
      submitKey: submitKey,
      updatedAt: updatedAt
    };
    return putDraftRecord(draft).catch(function () {
      /* El respaldo en localStorage conserva al menos los campos de texto. */
      return null;
    });
  }

  function clearDraftPhotoForForm(form) {
    var key = draftKeyForForm(form);
    localPhotoRemove(key);
    if (form) {
      var input = form.querySelector("input[data-photo-input]");
      if (input && input.dataset) {
        delete input.dataset.draftPhotoDataUrl;
      }
    }
  }

  function clearDraftForForm(form) {
    if (form) {
      form.dataset.draftSuppressed = "1";
    }
    var key = draftKeyForForm(form);
    localDraftSet(key, { clearedAt: Date.now() });
    localPhotoRemove(key);
    return deleteDraftRecord(key).catch(function () {
      return null;
    });
  }

  function applyDraftPhoto(form, photo) {
    if (!photo || !photo.blob) {
      return;
    }
    var input = form.querySelector("input[data-photo-input]");
    if (!input) {
      return;
    }
    var blob = photo.blob;
    var fileName = photo.name || "foto.jpg";
    var file = blob;
    try {
      file = new window.File([blob], fileName, {
        type: photo.type || "image/jpeg"
      });
    } catch (error) {
      file = blob;
    }
    try {
      var transfer = new window.DataTransfer();
      transfer.items.add(file);
      input.files = transfer.files;
    } catch (error) {
      /* Sin DataTransfer no se puede reasignar el archivo; queda la vista previa. */
    }
    var url = "";
    try {
      url = window.URL.createObjectURL(blob);
    } catch (error) {
      url = "";
    }
    if (!url) {
      return;
    }
    var wrap = form.querySelector("[data-photo-preview-wrap]");
    var img = form.querySelector("[data-photo-preview]");
    if (img) {
      img.src = url;
    }
    if (wrap) {
      wrap.hidden = false;
    }
    input.dataset.previewObjectUrl = url;
    var status = form.querySelector("[data-photo-status]");
    if (status) {
      var kb = Math.max(1, Math.round(blob.size / 1024));
      status.textContent = "Foto recuperada del borrador (" + kb + " KB).";
    }
  }

  function showDraftNotice(form) {
    if (!form || !form.parentNode || form.querySelector("[data-draft-notice]")) {
      return;
    }
    var notice = document.createElement("div");
    notice.className = "draft-notice";
    notice.setAttribute("data-draft-notice", "");
    notice.setAttribute("role", "status");
    var text = document.createElement("p");
    text.textContent =
      "Borrador recuperado. Revisa los datos y la foto antes de guardar.";
    notice.appendChild(text);
    var discard = document.createElement("button");
    discard.type = "button";
    discard.className = "btn btn--small btn--ghost";
    discard.setAttribute("data-draft-discard", "");
    discard.textContent = "Descartar borrador";
    notice.appendChild(discard);
    form.parentNode.insertBefore(notice, form);
    discard.addEventListener("click", function () {
      form.dataset.draftSuppressed = "1";
      var key = draftKeyForForm(form);
      localDraftSet(key, { clearedAt: Date.now() });
      localPhotoRemove(key);
      deleteDraftRecord(key).catch(function () {});
      window.location.reload();
    });
  }

  function loadDraftForForm(form) {
    var key = draftKeyForForm(form);
    var local = localDraftGet(key);
    return getDraftRecord(key)
      .catch(function () {
        return null;
      })
      .then(function (stored) {
        if (local && local.clearedAt) {
          if (stored && (stored.updatedAt || 0) <= local.clearedAt) {
            deleteDraftRecord(key).catch(function () {});
            localPhotoRemove(key);
            return null;
          }
          local = null;
        }
        var localPhotoDataUrl = local ? localPhotoGet(key) : "";
        var localPhoto = localPhotoDataUrl
          ? photoFromDataUrl(localPhotoDataUrl)
          : null;
        var useStored =
          stored &&
          (!local || (stored.updatedAt || 0) >= (local.updatedAt || 0));
        var draft = null;
        if (useStored) {
          draft = stored;
          if (
            localPhoto &&
            local &&
            (local.updatedAt || 0) >= (draft.updatedAt || 0)
          ) {
            if (!draft.photo) {
              draft.photo = localPhoto;
            }
            if (localPhotoDataUrl) {
              draft.photoDataUrl = localPhotoDataUrl;
            }
          }
        } else if (local && local.html) {
          draft = {
            key: key,
            html: local.html,
            submitKey: local.submitKey || "",
            photo: localPhoto,
            photoDataUrl: localPhoto ? localPhotoDataUrl : "",
            updatedAt: local.updatedAt || 0
          };
        }
        if (!draft || !draft.html) {
          return null;
        }
        if (draft.updatedAt && Date.now() - draft.updatedAt > DRAFT_TTL_MS) {
          localDraftSet(key, { clearedAt: Date.now() });
          localPhotoRemove(key);
          deleteDraftRecord(key).catch(function () {});
          return null;
        }
        return draft;
      });
  }

  function setupDraftForForm(form) {
    var timer = null;
    var dirty = false;

    function scheduleSave() {
      dirty = true;
      if (timer) {
        window.clearTimeout(timer);
      }
      timer = window.setTimeout(function () {
        timer = null;
        saveDraftNow(form);
      }, DRAFT_DEBOUNCE_MS);
    }

    function saveImmediately() {
      dirty = true;
      if (timer) {
        window.clearTimeout(timer);
        timer = null;
      }
      saveDraftNow(form);
    }

    form.addEventListener("input", function (event) {
      var target = event.target;
      if (target && target.matches && target.matches('input[type="file"]')) {
        return;
      }
      scheduleSave();
    });

    form.addEventListener("change", function (event) {
      var target = event.target;
      if (target && target.matches && target.matches("input[data-photo-input]")) {
        saveImmediately();
        window.setTimeout(function () {
          saveDraftNow(form);
        }, 600);
        return;
      }
      scheduleSave();
    });

    form.addEventListener(
      "click",
      function (event) {
        var target = event.target;
        if (!target || !target.closest) {
          return;
        }
        var picker = target.closest("[data-photo-camera], [data-photo-gallery]");
        if (picker && form.contains(picker)) {
          saveImmediately();
        }
      },
      true
    );

    form.addEventListener("submit", function () {
      if (!form.dataset.idempotencyKey) {
        form.dataset.idempotencyKey = newKey();
      }
      saveImmediately();
    });

    window.addEventListener("pagehide", function () {
      if (dirty) {
        saveImmediately();
      }
    });
    document.addEventListener("visibilitychange", function () {
      if (document.visibilityState === "hidden" && dirty) {
        saveImmediately();
      }
    });
    window.addEventListener("pageshow", function (event) {
      if (event.persisted && dirty) {
        saveImmediately();
      }
    });
  }

  function restoreDraftForForm(form) {
    return loadDraftForForm(form)
      .then(function (draft) {
        if (!draft) {
          return false;
        }
        form.innerHTML = draft.html;
        if (draft.submitKey) {
          form.dataset.idempotencyKey = draft.submitKey;
        }
        if (draft.photoDataUrl) {
          var photoInput = form.querySelector("input[data-photo-input]");
          if (photoInput && photoInput.dataset) {
            photoInput.dataset.draftPhotoDataUrl = draft.photoDataUrl;
          }
        }
        applyDraftPhoto(form, draft.photo);
        showDraftNotice(form);
        return true;
      })
      .catch(function () {
        return false;
      });
  }

  function setupDrafts() {
    var forms = document.querySelectorAll(
      'form[data-quick-form], form[data-offline-kind="vaccination_new"]'
    );
    var chain = Promise.resolve();
    for (var i = 0; i < forms.length; i += 1) {
      (function (form) {
        chain = chain.then(function () {
          return restoreDraftForForm(form);
        });
      })(forms[i]);
    }
    return chain.then(function () {
      var all = document.querySelectorAll(
        'form[data-quick-form], form[data-offline-kind="vaccination_new"]'
      );
      for (var j = 0; j < all.length; j += 1) {
        setupDraftForForm(all[j]);
      }
      refreshCachedToday();
    });
  }

  function newKey() {
    if (window.crypto && typeof window.crypto.randomUUID === "function") {
      return "op-" + window.crypto.randomUUID();
    }
    var random = Math.random().toString(36).slice(2, 12);
    var random2 = Math.random().toString(36).slice(2, 12);
    return "op-" + Date.now().toString(36) + "-" + random + random2;
  }

  function isErrorLike(value) {
    return (
      value &&
      typeof value === "object" &&
      typeof value.size === "number" &&
      typeof value.slice === "function"
    );
  }

  function serializeFormData(formData) {
    var fields = [];
    var files = [];
    var hasKey = false;
    formData.forEach(function (value, name) {
      if (name === "idempotency_key") {
        hasKey = true;
      }
      if (isErrorLike(value)) {
        if (value.size <= 0) {
          return;
        }
        files.push({
          field: name,
          name: value.name || "archivo.jpg",
          type: value.type || "application/octet-stream",
          blob: value,
        });
      } else {
        fields.push([name, value == null ? "" : String(value)]);
      }
    });
    return { fields: fields, files: files, hasKey: hasKey };
  }

  function buildFormData(op) {
    var formData = new window.FormData();
    var hasKey = false;
    var fields = op.fields || [];
    for (var i = 0; i < fields.length; i += 1) {
      if (fields[i][0] === "idempotency_key") {
        hasKey = true;
      }
      formData.append(fields[i][0], fields[i][1]);
    }
    if (!hasKey && op.key) {
      formData.append("idempotency_key", op.key);
    }
    var files = op.files || [];
    for (var j = 0; j < files.length; j += 1) {
      var item = files[j];
      if (item && item.blob) {
        formData.append(item.field, item.blob, item.name || "archivo.jpg");
      }
    }
    return formData;
  }

  function cleanText(value, limit) {
    return String(value == null ? "" : value)
      .replace(/\s+/g, " ")
      .trim()
      .slice(0, limit || 80);
  }

  function shortDate(value) {
    var match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(value || "").trim());
    if (!match) {
      return cleanText(value, 20);
    }
    return match[3] + "/" + match[2] + "/" + match[1];
  }

  function valuesFor(formData, name) {
    if (typeof formData.getAll === "function") {
      return formData.getAll(name);
    }
    var values = [];
    var raw = formData.get(name);
    if (raw != null) {
      values.push(raw);
    }
    return values;
  }

  function describeOperation(form, formData, serialized) {
    var kind = (form && form.getAttribute("data-offline-kind")) || "operation";
    var animal = cleanText(form && form.getAttribute("data-offline-animal"), 50);
    var animalId = (form && form.getAttribute("data-offline-animal-id")) || "";
    var date = shortDate(formData.get("date"));
    var label = "";
    var summary = "";
    var photoCount = serialized.files.filter(function (file) {
      return file.field === "photo";
    }).length;

    if (kind === "weight_new") {
      label = "Pesaje · " + (animal || "Animal");
      summary =
        cleanText(formData.get("kg"), 20) +
        " kg" +
        (date ? " · " + date : "") +
        (photoCount ? " · con foto" : "");
    } else if (kind === "vaccination_new") {
      var products = valuesFor(formData, "vaccine_product")
        .map(function (value) {
          return cleanText(value, 60);
        })
        .filter(Boolean);
      label = "Vacunación · " + (animal || "Animal");
      summary =
        (products.length ? products.join(", ") : "Vacuna") +
        (date ? " · " + date : "");
    } else if (kind === "animal_new") {
      var earTag = cleanText(formData.get("ear_tag"), 50) || animal || "Sin arete";
      label = "Animal nuevo · " + earTag;
      var bits = [
        cleanText(formData.get("name"), 60),
        cleanText(formData.get("sex"), 20),
        cleanText(formData.get("lot"), 60),
      ].filter(Boolean);
      summary = bits.join(" · ") || "Alta de animal";
    } else if (kind === "weight_edit") {
      label = "Editar pesaje · " + (animal || "Animal");
      summary =
        cleanText(formData.get("kg"), 20) +
        " kg" +
        (date ? " · " + date : "");
    } else if (kind === "vaccination_edit") {
      label = "Editar vacunación · " + (animal || "Animal");
      summary =
        (cleanText(formData.get("product"), 60) || "Vacuna") +
        (date ? " · " + date : "");
    } else if (kind === "animal_edit") {
      label = "Editar animal · " + (animal || "Animal");
      summary =
        cleanText(formData.get("name"), 60) + " · " + cleanText(formData.get("status"), 20);
    } else {
      label = "Registro pendiente";
      summary = cleanText(formData.get("date"), 20);
    }

    return {
      kind: kind,
      animal: animal || cleanText(formData.get("ear_tag"), 50) || "Animal",
      animalId: animalId,
      label: label,
      summary: summary.replace(/\s+·\s+$/, ""),
    };
  }

  function friendlyStorageError(error) {
    var name = (error && error.name) || "";
    var message = (error && error.message) || "";
    if (name === "QuotaExceededError" || /quota/i.test(name) || /quota/i.test(message)) {
      return "No hay espacio en este dispositivo para guardar el pendiente. Libera espacio e inténtalo otra vez.";
    }
    if (/indexeddb|almacenamiento local/i.test(message)) {
      return "Este navegador no permite guardar pendientes sin conexión.";
    }
    return "No se pudo guardar el pendiente en este dispositivo. Inténtalo de nuevo.";
  }

  function enqueueFormData(form, formData, key) {
    var serialized = serializeFormData(formData);
    if (!serialized.hasKey) {
      serialized.fields.push(["idempotency_key", key]);
    }
    var meta = describeOperation(form, formData, serialized);
    var now = Date.now();
    var op = {
      id: key,
      key: key,
      kind: meta.kind,
      animal: meta.animal,
      animalId: meta.animalId,
      label: meta.label,
      summary: meta.summary,
      url: form.action,
      fields: serialized.fields,
      files: serialized.files,
      status: "pending",
      attempts: 1,
      error: "",
      createdAt: now,
      updatedAt: now,
      nextAttemptAt: now + RETRY_DELAYS[0],
      completedAt: 0,
    };
    return putOp(op).then(function () {
      clearDraftForForm(form);
      refreshUi();
      scheduleNext();
      return op;
    });
  }

  function backoffDelay(attempts) {
    var index = Math.max(0, Math.min(RETRY_DELAYS.length - 1, (attempts || 1) - 1));
    var base = RETRY_DELAYS[index];
    var jitter = Math.floor(base * 0.15 * Math.random());
    return base + jitter;
  }

  function isLoginRedirect(response) {
    if (!response) {
      return false;
    }
    try {
      var target = new window.URL(response.url || "", window.location.href);
      return response.redirected && target.pathname === "/acceso-edicion";
    } catch (error) {
      return false;
    }
  }

  function extractServerError(html, status) {
    if (html && window.DOMParser) {
      try {
        var doc = new window.DOMParser().parseFromString(html, "text/html");
        var nodes = doc.querySelectorAll(
          ".field-error, [data-quick-error], .form-alert, .notice--error"
        );
        var messages = [];
        var seen = {};
        for (var i = 0; i < nodes.length; i += 1) {
          var node = nodes[i];
          if (node.hidden || node.hasAttribute("hidden")) {
            continue;
          }
          var text = cleanText(node.textContent, 140);
          if (!text || seen[text]) {
            continue;
          }
          seen[text] = true;
          messages.push(text);
          if (messages.length >= 2) {
            break;
          }
        }
        if (messages.length) {
          return messages.join(" · ");
        }
      } catch (error) {
        /* Se usa el mensaje genérico. */
      }
    }
    return "El servidor rechazó el registro (HTTP " + status + ").";
  }

  function showToast(message) {
    var node = document.querySelector("[data-offline-toast]");
    if (!node || !message) {
      return;
    }
    node.textContent = message;
    node.hidden = false;
    if (toastTimer) {
      window.clearTimeout(toastTimer);
    }
    toastTimer = window.setTimeout(function () {
      node.hidden = true;
      toastTimer = null;
    }, 4200);
  }

  function markRecentSynced() {
    recentSynced = true;
    if (recentSyncedTimer) {
      window.clearTimeout(recentSyncedTimer);
    }
    recentSyncedTimer = window.setTimeout(function () {
      recentSynced = false;
      recentSyncedTimer = null;
      refreshUi();
    }, 6000);
  }

  function opStatusLabel(status) {
    if (status === "syncing") {
      return "Sincronizando…";
    }
    if (status === "review") {
      return "Revisar";
    }
    if (status === "synced") {
      return "Sincronizado";
    }
    return "Pendiente";
  }

  function renderList(ops) {
    var list = document.querySelector("[data-offline-list]");
    if (!list) {
      return;
    }
    while (list.firstChild) {
      list.removeChild(list.firstChild);
    }
    var ordered = ops.slice().sort(function (a, b) {
      return (a.createdAt || 0) - (b.createdAt || 0);
    });
    for (var i = 0; i < ordered.length; i += 1) {
      var op = ordered[i];
      var item = document.createElement("li");
      item.className =
        "offline-item" + (op.status === "review" ? " offline-item--review" : "");
      item.setAttribute("data-op-id", op.id);

      var body = document.createElement("div");
      body.className = "offline-item__body";

      var title = document.createElement("strong");
      title.className = "offline-item__title";
      title.textContent = op.label || "Registro";
      body.appendChild(title);

      var meta = document.createElement("p");
      meta.className = "offline-item__meta";
      var statusText = opStatusLabel(op.status);
      var summary = op.summary ? " · " + op.summary : "";
      meta.textContent = statusText + summary;
      if (op.status === "review" && op.error) {
        meta.className = "offline-item__meta is-error";
        meta.textContent = statusText + summary + " · " + op.error;
      } else if (op.error && op.status !== "synced") {
        meta.className = "offline-item__meta is-error";
        meta.textContent = statusText + summary + " · " + op.error;
      } else if (op.status === "synced") {
        meta.textContent = statusText + summary + " · Confirmado por el servidor";
      } else if (op.status === "pending") {
        meta.textContent = statusText + summary + " · Se reintentará automáticamente";
      }
      body.appendChild(meta);
      item.appendChild(body);

      var actions = null;
      if (op.status === "pending" || op.status === "review") {
        actions = document.createElement("div");
        actions.className = "offline-item__actions";
        var retry = document.createElement("button");
        retry.type = "button";
        retry.className = "btn btn--small btn--ghost";
        retry.setAttribute("data-offline-action", "retry");
        retry.textContent = op.status === "review" ? "Reintentar" : "Reintentar ya";
        actions.appendChild(retry);
        var discard = document.createElement("button");
        discard.type = "button";
        discard.className = "btn btn--small btn--ghost";
        discard.setAttribute("data-offline-action", "discard");
        discard.textContent = "Descartar";
        actions.appendChild(discard);
        item.appendChild(actions);
      }
      list.appendChild(item);
    }
  }

  function refreshUi() {
    if (!document.querySelector("[data-offline-status]")) {
      return Promise.resolve();
    }
    var seq = (uiSeq += 1);
    return allOps()
      .then(function (ops) {
        if (seq !== uiSeq) {
          return;
        }
        var now = Date.now();
        for (var p = 0; p < ops.length; p += 1) {
          var candidate = ops[p];
          if (
            candidate.status === "synced" &&
            (!candidate.completedAt || now - candidate.completedAt > SYNCED_TTL_MS)
          ) {
            deleteOp(candidate.id).catch(function () {});
          }
        }
        var active = ops.filter(function (op) {
          return op.status !== "synced";
        });
        var pending = active.filter(function (op) {
          return op.status === "pending" || op.status === "syncing";
        });
        var review = active.filter(function (op) {
          return op.status === "review";
        });
        var visible = ops
          .filter(function (op) {
            if (op.status !== "synced") {
              return true;
            }
            return op.completedAt && now - op.completedAt < SYNCED_TTL_MS;
          })
          .sort(function (a, b) {
            return (a.createdAt || 0) - (b.createdAt || 0);
          });

        var statusBar = document.querySelector("[data-offline-status]");
        var statusText = document.querySelector("[data-offline-status-text]");
        var countBadge = document.querySelector("[data-offline-count]");
        var syncButton = document.querySelector("[data-offline-sync]");
        var refreshButton = document.querySelector("[data-offline-refresh]");
        var toggle = document.querySelector("[data-offline-toggle]");
        var toggleCount = document.querySelector("[data-offline-toggle-count]");
        var panel = document.querySelector("[data-offline-panel]");
        var offline = !navigator.onLine;
        var activeTotal = active.length;
        var showBar =
          offline ||
          activeTotal > 0 ||
          syncing ||
          (recentSynced && !offline);

        if (!statusBar) {
          return;
        }
        statusBar.hidden = !showBar;
        if (!showBar) {
          return;
        }
        statusBar.classList.toggle("is-offline", offline);
        statusBar.classList.toggle(
          "is-review",
          !offline && !syncing && review.length > 0
        );
        statusBar.classList.toggle(
          "is-synced",
          !offline && !syncing && activeTotal === 0 && recentSynced
        );

        var message = "";
        if (offline) {
          message =
            "Sin conexión · " +
            (pending.length
              ? pending.length +
                " pendiente" +
                (pending.length === 1 ? "" : "s") +
                "; puedes seguir registrando."
              : "trabajando con copias locales.");
          if (review.length) {
            message += " " + review.length + " por revisar.";
          }
        } else if (syncing) {
          message = "Sincronizando registros pendientes…";
        } else if (review.length > 0) {
          message =
            review.length +
            " registro" +
            (review.length === 1 ? "" : "s") +
            " necesita" +
            (review.length === 1 ? "" : "n") +
            " revisión.";
          if (pending.length) {
            message +=
              " " + pending.length + " pendiente" + (pending.length === 1 ? "" : "s") + ".";
          }
        } else if (pending.length > 0) {
          message =
            pending.length +
            " pendiente" +
            (pending.length === 1 ? "" : "s") +
            " por sincronizar.";
        } else if (recentSynced) {
          message = "Cambios sincronizados con el servidor.";
        }
        if (statusText) {
          statusText.textContent = message;
        }
        if (countBadge) {
          countBadge.hidden = activeTotal === 0;
          countBadge.textContent = activeTotal ? activeTotal + " pend." : "";
        }
        if (syncButton) {
          syncButton.hidden = offline || pending.length === 0;
          syncButton.disabled = syncing;
          syncButton.textContent = syncing ? "Sincronizando…" : "Sincronizar";
        }
        if (refreshButton) {
          var canRefresh =
            !offline && (recentSynced || (lastSyncOk > 0 && activeTotal === 0));
          refreshButton.hidden = !canRefresh;
        }
        if (toggle) {
          toggle.hidden = visible.length === 0;
          toggle.setAttribute("aria-expanded", panel && !panel.hidden ? "true" : "false");
        }
        if (toggleCount) {
          toggleCount.textContent = String(visible.length);
        }
        renderList(visible);
        if (panel && visible.length === 0) {
          panel.hidden = true;
          if (toggle) {
            toggle.setAttribute("aria-expanded", "false");
          }
        }
      })
      .catch(function () {
        /* Si IndexedDB no está disponible se conserva la interfaz básica. */
      });
  }

  function sendOperation(op) {
    op.status = "syncing";
    op.updatedAt = Date.now();
    return putOp(op)
      .then(function () {
        refreshUi();
        return window.fetch(op.url, {
          method: "POST",
          body: buildFormData(op),
          credentials: "same-origin",
          headers: {
            "X-Idempotency-Key": op.key,
            "X-Requested-With": "XMLHttpRequest",
          },
        });
      })
      .then(
        function (response) {
          if (isLoginRedirect(response)) {
            return markRetry(
              op,
              "Inicia sesión de edición para sincronizar este registro.",
              1
            );
          }
          if (response.ok) {
            return markSynced(op, response.url);
          }
          if (
            response.status === 422 ||
            (response.status >= 400 &&
              response.status < 500 &&
              response.status !== 408 &&
              response.status !== 429)
          ) {
            return response.text().then(function (html) {
              return markReview(op, extractServerError(html, response.status));
            });
          }
          return markRetry(
            op,
            "El servidor no respondió bien (HTTP " + response.status + "). Se reintentará.",
            1
          );
        },
        function () {
          return markRetry(
            op,
            "Sin conexión; se reintentará automáticamente al volver la señal.",
            1
          );
        }
      );
  }

  function markSynced(op, serverUrl) {
    op.status = "synced";
    op.error = "";
    op.files = [];
    op.completedAt = Date.now();
    op.updatedAt = op.completedAt;
    op.serverUrl = serverUrl || "";
    return putOp(op).then(function () {
      lastSyncOk += 1;
      return { stop: false, status: "synced" };
    });
  }

  function markReview(op, message) {
    op.status = "review";
    op.error = cleanText(message, 220);
    op.attempts = (op.attempts || 1) + 1;
    op.updatedAt = Date.now();
    return putOp(op).then(function () {
      lastSyncReview += 1;
      return { stop: false, status: "review" };
    });
  }

  function markRetry(op, message, stop) {
    var attempts = (op.attempts || 0) + 1;
    op.status = "pending";
    op.error = cleanText(message, 220);
    op.attempts = attempts;
    op.updatedAt = Date.now();
    op.nextAttemptAt = Date.now() + backoffDelay(attempts);
    return putOp(op).then(function () {
      return { stop: !!stop, status: "pending" };
    });
  }

  function syncNow(force) {
    if (syncPromise) {
      return syncPromise;
    }
    if (!navigator.onLine) {
      refreshUi();
      return Promise.resolve();
    }
    syncPromise = allOps()
      .then(function (ops) {
        var now = Date.now();
        var due = ops.some(function (op) {
          if (op.status === "syncing") {
            return true;
          }
          if (op.status !== "pending") {
            return false;
          }
          return force || !op.nextAttemptAt || op.nextAttemptAt <= now;
        });
        if (!due) {
          return null;
        }
        syncing = true;
        lastSyncOk = 0;
        lastSyncReview = 0;
        refreshUi();
        var pending = ops
          .filter(function (op) {
            return op.status === "pending" || op.status === "syncing";
          })
          .sort(function (a, b) {
            return (a.createdAt || 0) - (b.createdAt || 0);
          });
        var chain = Promise.resolve();
        pending.forEach(function (queued) {
          chain = chain.then(function () {
            if (!navigator.onLine) {
              return null;
            }
            return allOps().then(function (fresh) {
              var latest = null;
              for (var i = 0; i < fresh.length; i += 1) {
                if (fresh[i].id === queued.id) {
                  latest = fresh[i];
                  break;
                }
              }
              if (
                !latest ||
                (latest.status !== "pending" && latest.status !== "syncing")
              ) {
                return null;
              }
              if (!force && latest.nextAttemptAt && latest.nextAttemptAt > Date.now()) {
                return null;
              }
              return sendOperation(latest).then(function (result) {
                if (result && result.stop) {
                  throw { stopSync: true };
                }
                return null;
              });
            });
          });
        });
        return chain
          .catch(function (error) {
            if (error && error.stopSync) {
              return null;
            }
            throw error;
          })
          .then(function () {
            var didSomething = lastSyncOk > 0 || lastSyncReview > 0;
            if (!didSomething) {
              return;
            }
            markRecentSynced();
            if (lastSyncOk > 0) {
              showToast(
                lastSyncOk === 1
                  ? "1 registro sincronizado con el servidor."
                  : lastSyncOk + " registros sincronizados con el servidor."
              );
            } else if (lastSyncReview > 0) {
              showToast("Hay registros que necesitan revisión.");
            }
          });
      })
      .catch(function () {
        /* Los errores de red ya se reflejan en cada operación. */
      })
      .then(function () {
        if (syncing) {
          syncing = false;
          refreshUi();
        }
        syncPromise = null;
        scheduleNext();
      });
    return syncPromise;
  }

  function scheduleNext() {
    if (syncTimer) {
      window.clearTimeout(syncTimer);
      syncTimer = null;
    }
    if (!navigator.onLine || syncing) {
      return;
    }
    allOps()
      .then(function (ops) {
        var pending = ops.filter(function (op) {
          return op.status === "pending";
        });
        if (!pending.length || syncing || !navigator.onLine) {
          return;
        }
        var earliest = pending.reduce(function (min, op) {
          var at = op.nextAttemptAt || 0;
          return Math.min(min, at);
        }, Infinity);
        var delay = Math.max(1000, earliest - Date.now());
        delay = Math.min(delay, 300000);
        syncTimer = window.setTimeout(function () {
          syncTimer = null;
          syncNow(false);
        }, delay);
      })
      .catch(function () {});
  }

  function resetInterruptedOps() {
    return allOps()
      .then(function (ops) {
        var tasks = [];
        var now = Date.now();
        for (var i = 0; i < ops.length; i += 1) {
          var op = ops[i];
          if (op.status === "syncing") {
            op.status = "pending";
            op.updatedAt = now;
            tasks.push(putOp(op));
          } else if (
            op.status === "synced" &&
            op.completedAt &&
            now - op.completedAt > SYNCED_TTL_MS
          ) {
            tasks.push(deleteOp(op.id));
          }
        }
        return Promise.all(tasks);
      })
      .catch(function () {});
  }

  function resetBackoff() {
    return allOps()
      .then(function (ops) {
        var tasks = [];
        var now = Date.now();
        for (var i = 0; i < ops.length; i += 1) {
          var op = ops[i];
          if (op.status === "pending" && op.nextAttemptAt > now) {
            op.nextAttemptAt = 0;
            op.updatedAt = now;
            tasks.push(putOp(op));
          }
        }
        return Promise.all(tasks);
      })
      .catch(function () {});
  }

  function showFormAlert(form, message) {
    var alertNode = form.querySelector("[data-offline-form-alert]");
    if (!alertNode) {
      alertNode = document.createElement("div");
      alertNode.className = "form-alert";
      alertNode.setAttribute("role", "alert");
      alertNode.setAttribute("data-offline-form-alert", "");
      var icon = document.createElement("span");
      icon.setAttribute("aria-hidden", "true");
      icon.textContent = "!";
      alertNode.appendChild(icon);
      var text = document.createElement("span");
      text.setAttribute("data-offline-form-alert-text", "");
      alertNode.appendChild(text);
      form.insertBefore(alertNode, form.firstChild);
    }
    var label = alertNode.querySelector("[data-offline-form-alert-text]");
    if (label) {
      label.textContent = message;
    }
    alertNode.hidden = !message;
  }

  function clearFormAlert(form) {
    var alertNode = form.querySelector("[data-offline-form-alert]");
    if (alertNode) {
      alertNode.hidden = true;
    }
  }

  function setFormSubmitting(form, submitting) {
    if (submitting) {
      form.dataset.offlineSubmitting = "1";
    } else {
      delete form.dataset.offlineSubmitting;
    }
  }

  function disableSubmitButtons(form) {
    var buttons = form.querySelectorAll('button[type="submit"]');
    for (var i = 0; i < buttons.length; i += 1) {
      buttons[i].disabled = true;
    }
  }

  function showQueuedNote(form, message) {
    var existing = form.querySelector("[data-offline-queued-note]");
    if (existing) {
      existing.parentNode.removeChild(existing);
    }
    var note = document.createElement("div");
    note.className = "offline-queued-note";
    note.setAttribute("data-offline-queued-note", "");
    var title = document.createElement("strong");
    title.textContent = "Guardado en este dispositivo";
    note.appendChild(title);
    var paragraph = document.createElement("p");
    paragraph.textContent =
      message ||
      "Pendiente de sincronizar. Puedes seguir trabajando; se enviará automáticamente al volver la señal.";
    note.appendChild(paragraph);
    var actions = document.createElement("div");
    actions.className = "offline-item__actions";
    var view = document.createElement("button");
    view.type = "button";
    view.className = "btn btn--small btn--ghost";
    view.setAttribute("data-offline-open-panel", "");
    view.textContent = "Ver pendientes";
    actions.appendChild(view);
    note.appendChild(actions);
    form.insertBefore(note, form.firstChild);
  }

  function queuedQuickFileUrl(op) {
    var files = op.files || [];
    for (var i = 0; i < files.length; i += 1) {
      if (files[i].field === "photo" && files[i].blob) {
        try {
          return window.URL.createObjectURL(files[i].blob);
        } catch (error) {
          return "";
        }
      }
    }
    return "";
  }

  function handleQueuedQuick(form, op, previewUrl) {
    var card = form.closest ? form.closest(".quick-card") : null;
    if (card) {
      card.hidden = true;
    }
    var success = document.querySelector("[data-offline-success]");
    if (!success) {
      showFormAlert(
        form,
        "Guardado en este dispositivo; se sincronizará al volver la señal."
      );
      return;
    }
    var title = success.querySelector("[data-offline-success-title]");
    if (title) {
      title.textContent = op.animal || "Animal";
    }
    var text = success.querySelector("[data-offline-success-text]");
    if (text) {
      text.textContent =
        (op.summary ? op.summary + " · " : "") +
        "Pendiente de sincronizar. Puedes seguir trabajando; se enviará automáticamente al volver la señal.";
    }
    var photoWrap = success.querySelector("[data-offline-success-photo-wrap]");
    var photoImg = success.querySelector("[data-offline-success-photo]");
    if (photoWrap && photoImg) {
      var photo = previewUrl || queuedQuickFileUrl(op);
      if (photo) {
        photoImg.src = photo;
        photoWrap.hidden = false;
      } else {
        photoWrap.hidden = true;
      }
    }
    success.hidden = false;
    form.dataset.offlineQueued = "1";
    try {
      success.scrollIntoView({ behavior: "smooth", block: "start" });
    } catch (error) {
      success.scrollIntoView();
    }
    showToast("Guardado en este dispositivo; pendiente de sincronizar.");
    refreshUi();
  }

  function enqueueAndHandleQueued(form, formData, key, message) {
    return enqueueFormData(form, formData, key).then(
      function (op) {
        setFormSubmitting(form, false);
        if (
          form.getAttribute("data-offline-kind") === "vaccination_new" &&
          document.querySelector("[data-offline-success]")
        ) {
          handleQueuedQuick(form, op);
          return op;
        }
        form.dataset.offlineQueued = "1";
        form.classList.add("is-offline-queued");
        disableSubmitButtons(form);
        showQueuedNote(form, message);
        showToast("Guardado en este dispositivo; se enviará al recuperar la señal.");
        refreshUi();
        return op;
      },
      function (error) {
        setFormSubmitting(form, false);
        showFormAlert(form, friendlyStorageError(error));
        return null;
      }
    );
  }

  function handleFormResponse(form, formData, key, outcome) {
    if (!outcome) {
      return;
    }
    if (outcome.type === "success") {
      clearDraftForForm(form);
      window.location.replace(outcome.url || form.action);
      return;
    }
    if (outcome.type === "html") {
      document.open();
      document.write(outcome.html);
      document.close();
      return;
    }
    if (outcome.type === "login") {
      enqueueFormData(form, formData, key).then(
        function () {
          window.location.assign(outcome.url);
        },
        function (error) {
          setFormSubmitting(form, false);
          showFormAlert(form, friendlyStorageError(error));
        }
      );
      return;
    }
    if (outcome.type === "retry") {
      enqueueAndHandleQueued(form, formData, key, outcome.message);
      return;
    }
    setFormSubmitting(form, false);
    showFormAlert(form, outcome.message || "No se pudo guardar el registro.");
  }

  function submitWithFetch(form, key, formData) {
    return window
      .fetch(form.action, {
        method: "POST",
        body: formData,
        credentials: "same-origin",
        headers: {
          "X-Idempotency-Key": key,
          "X-Requested-With": "XMLHttpRequest",
        },
      })
      .then(
        function (response) {
          if (isLoginRedirect(response)) {
            return { type: "login", url: response.url };
          }
          if (response.redirected || response.ok) {
            return { type: "success", url: response.url };
          }
          if (response.status === 422) {
            return response.text().then(function (html) {
              return { type: "html", html: html };
            });
          }
          if (
            response.status >= 500 ||
            response.status === 408 ||
            response.status === 429
          ) {
            return {
              type: "retry",
              message:
                "El servidor no respondió bien. El registro quedó guardado en este dispositivo y se enviará automáticamente.",
            };
          }
          return {
            type: "error",
            message:
              "No se pudo guardar el registro (HTTP " + response.status + ").",
          };
        },
        function () {
          return {
            type: "retry",
            message:
              "No se pudo conectar. El registro quedó guardado en este dispositivo y se enviará automáticamente al recuperar la señal.",
          };
        }
      );
  }

  function setupOfflineForms() {
    var forms = document.querySelectorAll("form[data-offline-form]");
    for (var i = 0; i < forms.length; i += 1) {
      (function (form) {
        if (form.hasAttribute("data-quick-form")) {
          /* El pesaje rápido lo maneja app.js para conservar la validación en línea. */
          return;
        }
        form.addEventListener("submit", function (event) {
          if (form.dataset.offlineQueued === "1") {
            event.preventDefault();
            return;
          }
          if (!window.fetch || !window.FormData) {
            return;
          }
          event.preventDefault();
          if (form.dataset.offlineSubmitting === "1") {
            return;
          }
          setFormSubmitting(form, true);
          clearFormAlert(form);
          var key = form.dataset.idempotencyKey || api().newKey();
          form.dataset.idempotencyKey = key;
          var formData = new window.FormData(form);
          if (!formData.get("idempotency_key")) {
            formData.append("idempotency_key", key);
          }
          submitWithFetch(form, key, formData).then(function (outcome) {
            handleFormResponse(form, formData, key, outcome);
          });
        });
      })(forms[i]);
    }
  }

  function setupOfflineUi() {
    var toggle = document.querySelector("[data-offline-toggle]");
    var panel = document.querySelector("[data-offline-panel]");
    if (toggle && panel) {
      toggle.addEventListener("click", function () {
        var willOpen = panel.hidden;
        panel.hidden = !willOpen;
        toggle.setAttribute("aria-expanded", willOpen ? "true" : "false");
        if (willOpen) {
          refreshUi();
        }
      });
    }

    var syncButton = document.querySelector("[data-offline-sync]");
    if (syncButton) {
      syncButton.addEventListener("click", function () {
        syncNow(true);
      });
    }

    var refreshButton = document.querySelector("[data-offline-refresh]");
    if (refreshButton) {
      refreshButton.addEventListener("click", function () {
        window.location.reload();
      });
    }

    var list = document.querySelector("[data-offline-list]");
    if (list) {
      list.addEventListener("click", function (event) {
        var target = event.target;
        while (target && target !== list) {
          if (target.getAttribute && target.getAttribute("data-offline-action")) {
            break;
          }
          target = target.parentNode;
        }
        if (!target || target === list) {
          return;
        }
        var action = target.getAttribute("data-offline-action");
        var item = target.closest ? target.closest("[data-op-id]") : null;
        if (!item) {
          return;
        }
        var opId = item.getAttribute("data-op-id");
        if (action === "retry") {
          allOps().then(function (ops) {
            var found = null;
            for (var i = 0; i < ops.length; i += 1) {
              if (ops[i].id === opId) {
                found = ops[i];
                break;
              }
            }
            if (!found) {
              return;
            }
            found.status = "pending";
            found.error = "";
            found.attempts = 1;
            found.nextAttemptAt = 0;
            found.updatedAt = Date.now();
            return putOp(found).then(function () {
              return syncNow(true);
            });
          });
        } else if (action === "discard") {
          if (!window.confirm("¿Descartar este registro pendiente? Esta acción no se puede deshacer.")) {
            return;
          }
          deleteOp(opId).then(function () {
            showToast("Registro pendiente descartado.");
            refreshUi();
          });
        }
      });
    }

    document.addEventListener("click", function (event) {
      var target = event.target;
      while (target && target !== document) {
        if (target.hasAttribute && target.hasAttribute("data-offline-open-panel")) {
          break;
        }
        target = target.parentNode;
      }
      if (!target || target === document) {
        return;
      }
      if (panel) {
        panel.hidden = false;
        if (toggle) {
          toggle.setAttribute("aria-expanded", "true");
        }
        refreshUi();
        if (toggle) {
          try {
            toggle.scrollIntoView({ behavior: "smooth", block: "nearest" });
          } catch (error) {
            /* Sin scroll suave. */
          }
        }
      }
    });
  }

  function registerServiceWorker() {
    if (!("serviceWorker" in navigator)) {
      return;
    }
    if (navigator.serviceWorker.addEventListener) {
      navigator.serviceWorker.addEventListener("controllerchange", function () {
        storageRemove(PRIME_KEY);
        maybePrimeOffline();
      });
    }
    navigator.serviceWorker
      .register("/sw.js")
      .then(function () {
        return navigator.serviceWorker.ready;
      })
      .then(function () {
        window.setTimeout(maybePrimeOffline, 2000);
      })
      .catch(function () {
        /* Sin service worker la cola sigue funcionando; solo faltan páginas cacheadas. */
      });
    if (navigator.serviceWorker.addEventListener) {
      navigator.serviceWorker.addEventListener("message", function (event) {
        var data = event.data || {};
        if (data.type === "OFFLINE_CACHE_UPDATED") {
          storageRemove(PRIME_KEY);
          maybePrimeOffline();
          return;
        }
        if (data.type !== "OFFLINE_PRIMED") {
          return;
        }
        primeInFlight = false;
        if (data.failed > 0) {
          // Reintentar la preparación en una hora.
          storageSet(PRIME_KEY, String(Date.now() - (PRIME_TTL_MS - 60 * 60 * 1000)));
        } else {
          storageSet(PRIME_KEY, String(Date.now()));
        }
      });
    }
  }

  function maybePrimeOffline() {
    if (primeInFlight || !navigator.onLine || !("serviceWorker" in navigator)) {
      return;
    }
    var last = Number(storageGet(PRIME_KEY) || "0");
    var fresh = last && Date.now() - last < PRIME_TTL_MS;
    var pagesCheck =
      fresh && window.caches && typeof window.caches.keys === "function"
        ? window.caches.keys().then(function (keys) {
            for (var i = 0; i < keys.length; i += 1) {
              if (/-pages$/.test(keys[i])) {
                return true;
              }
            }
            return false;
          })
        : Promise.resolve(!!fresh);
    pagesCheck
      .catch(function () {
        return !!fresh;
      })
      .then(function (hasPages) {
        if (fresh && hasPages) {
          return;
        }
        startPrimeOffline();
      });
  }

  function startPrimeOffline() {
    if (primeInFlight || !navigator.onLine) {
      return;
    }
    primeInFlight = true;
    window
      .fetch("/offline/prefetch.json", { credentials: "same-origin" })
      .then(function (response) {
        if (!response.ok) {
          throw new Error("HTTP " + response.status);
        }
        return response.json();
      })
      .then(function (payload) {
        if (!payload || !Array.isArray(payload.urls) || !payload.urls.length) {
          return null;
        }
        return navigator.serviceWorker.ready.then(function (registration) {
          var worker =
            registration.active || registration.waiting || registration.installing;
          if (worker) {
            worker.postMessage({ type: "OFFLINE_PREFETCH", urls: payload.urls });
          }
          return null;
        });
      })
      .catch(function () {
        primeInFlight = false;
      });
  }

  function resetBackoffAndSync() {
    if (!navigator.onLine) {
      refreshUi();
      return;
    }
    resetBackoff().then(function () {
      return syncNow(true);
    });
  }

  function localTodayIso() {
    var now = new Date();
    var month = String(now.getMonth() + 1).padStart(2, "0");
    var day = String(now.getDate()).padStart(2, "0");
    return now.getFullYear() + "-" + month + "-" + day;
  }

  function refreshCachedToday() {
    // Una página cacheada ayer debe seguir permitiendo registrar hoy sin señal.
    var today = localTodayIso();
    var wraps = document.querySelectorAll("[data-quick-date]");
    for (var i = 0; i < wraps.length; i += 1) {
      var wrap = wraps[i];
      var previous = wrap.getAttribute("data-today");
      if (!previous || previous === today) {
        continue;
      }
      wrap.setAttribute("data-today", today);
      var input = wrap.querySelector("[data-quick-date-input]");
      if (!input) {
        continue;
      }
      if (input.getAttribute("max") === previous) {
        input.setAttribute("max", today);
      }
      if (input.value === previous) {
        input.value = today;
      }
    }
  }

  function finishInit() {
    refreshCachedToday();
    setupOfflineUi();
    setupOfflineForms();
    resetInterruptedOps().then(function () {
      refreshUi();
      if (navigator.onLine) {
        window.setTimeout(function () {
          syncNow(true);
        }, 600);
      }
      scheduleNext();
    });
    window.addEventListener("online", function () {
      refreshUi();
      resetBackoffAndSync();
      maybePrimeOffline();
    });
    window.addEventListener("offline", function () {
      if (syncTimer) {
        window.clearTimeout(syncTimer);
        syncTimer = null;
      }
      refreshUi();
      showToast("Sin conexión. Puedes seguir registrando; se sincronizará al volver la señal.");
    });
    document.addEventListener("visibilitychange", function () {
      if (!document.hidden && navigator.onLine) {
        syncNow(false);
        maybePrimeOffline();
      }
    });
    window.addEventListener("pageshow", function () {
      refreshUi();
      if (navigator.onLine) {
        syncNow(false);
      }
    });
    window.setInterval(function () {
      if (navigator.onLine) {
        syncNow(false);
      }
    }, 30000);
    if (navigator.storage && typeof navigator.storage.persist === "function") {
      try {
        navigator.storage.persist().catch(function () {});
      } catch (error) {
        /* Algunos navegadores exigen gesto del usuario. */
      }
    }
    registerServiceWorker();
  }

  function init() {
    if (initialized) {
      return;
    }
    initialized = true;
    setupDrafts().then(
      function () {
        finishInit();
        if (readyResolve) {
          readyResolve();
          readyResolve = null;
        }
      },
      function () {
        finishInit();
        if (readyResolve) {
          readyResolve();
          readyResolve = null;
        }
      }
    );
  }

  window.ManantialOffline = {
    ready: readyPromise,
    newKey: newKey,
    isLoginResponse: isLoginRedirect,
    enqueueFormData: enqueueFormData,
    handleQueuedQuick: handleQueuedQuick,
    saveDraftNow: saveDraftNow,
    clearDraftPhoto: clearDraftPhotoForForm,
    clearDraft: clearDraftForForm,
    syncNow: syncNow,
    refreshUi: refreshUi,
    extractServerError: extractServerError,
    friendlyStorageError: friendlyStorageError,
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
