/* El Manantial · interacciones ligeras: operador local, confirmaciones y gráfica. */
(function () {
  "use strict";

  document.documentElement.classList.add("js");

  var OPERATOR_KEY = "el-manantial.operador";

  function readOperator() {
    try {
      return window.localStorage.getItem(OPERATOR_KEY) || "";
    } catch (error) {
      return "";
    }
  }

  function saveOperator(name) {
    try {
      if (name) {
        window.localStorage.setItem(OPERATOR_KEY, name);
      } else {
        window.localStorage.removeItem(OPERATOR_KEY);
      }
    } catch (error) {
      /* El navegador puede bloquear localStorage; la app sigue funcionando. */
    }
  }

  function paintOperator() {
    var name = readOperator();
    var labels = document.querySelectorAll("[data-operator-name]");
    for (var i = 0; i < labels.length; i += 1) {
      labels[i].textContent = name || "Sin identificar";
    }
  }

  function fillOperatorInputs() {
    var name = readOperator();
    if (!name) {
      return;
    }
    var inputs = document.querySelectorAll("input[data-operator-autofill]");
    for (var i = 0; i < inputs.length; i += 1) {
      if (!inputs[i].value.trim()) {
        inputs[i].value = name;
      }
    }
  }

  function refreshQuickOperatorDisplays() {
    var wraps = document.querySelectorAll("[data-quick-operator]");
    for (var i = 0; i < wraps.length; i += 1) {
      var input = wraps[i].querySelector("[data-quick-operator-input]");
      var name = wraps[i].querySelector("[data-quick-operator-name]");
      if (!input) {
        continue;
      }
      var value = input.value.replace(/\s+/g, " ").trim();
      if (name) {
        name.textContent = value || "Sin identificar";
      }
      if (value && !wraps[i].classList.contains("is-editing")) {
        wraps[i].classList.add("has-value");
      } else if (!value) {
        wraps[i].classList.remove("has-value");
      }
    }
  }

  function setupOperator() {
    paintOperator();
    fillOperatorInputs();

    var buttons = document.querySelectorAll("[data-operator-button]");
    for (var i = 0; i < buttons.length; i += 1) {
      buttons[i].addEventListener("click", function () {
        var current = readOperator();
        var answer = window.prompt(
          "Nombre del operador (se guarda solo en este navegador):",
          current
        );
        if (answer === null) {
          return;
        }
        var next = answer.replace(/\s+/g, " ").trim().slice(0, 100);
        saveOperator(next);
        paintOperator();

        var inputs = document.querySelectorAll("input[data-operator-autofill]");
        for (var j = 0; j < inputs.length; j += 1) {
          if (!inputs[j].value.trim() || inputs[j].dataset.operatorTouched !== "1") {
            inputs[j].value = next;
            if (!next) {
              delete inputs[j].dataset.operatorTouched;
            }
          }
        }
        refreshQuickOperatorDisplays();
      });
    }

    var autofillInputs = document.querySelectorAll("input[data-operator-autofill]");
    for (var k = 0; k < autofillInputs.length; k += 1) {
      autofillInputs[k].addEventListener("input", function (event) {
        var input = event.currentTarget;
        input.dataset.operatorTouched = "1";
        var value = input.value.replace(/\s+/g, " ").trim().slice(0, 100);
        if (value) {
          saveOperator(value);
          paintOperator();
        }
        refreshQuickOperatorDisplays();
      });
    }
  }

  function setupQuickDate() {
    var wraps = document.querySelectorAll("[data-quick-date]");
    for (var i = 0; i < wraps.length; i += 1) {
      (function (wrap) {
        var input = wrap.querySelector("[data-quick-date-input]");
        var toggle = wrap.querySelector("[data-quick-date-toggle]");
        var text = wrap.querySelector("[data-quick-date-text]");
        if (!input || !toggle || !text) {
          return;
        }
        var today = wrap.dataset.today || "";

        function paintDateText() {
          if (!input.value) {
            text.textContent = "Elegir fecha";
            return;
          }
          if (input.value === today) {
            text.textContent = "Hoy";
            return;
          }
          var parts = input.value.split("-");
          var parsed = new Date(Number(parts[0]), Number(parts[1]) - 1, Number(parts[2]));
          if (isNaN(parsed.getTime())) {
            text.textContent = input.value;
            return;
          }
          try {
            text.textContent = parsed.toLocaleDateString("es-ES", {
              day: "numeric",
              month: "short",
            });
          } catch (error) {
            text.textContent = input.value;
          }
        }

        function closeDateEditor() {
          wrap.classList.remove("is-open");
          toggle.setAttribute("aria-expanded", "false");
        }

        toggle.addEventListener("click", function () {
          wrap.classList.add("is-open");
          toggle.setAttribute("aria-expanded", "true");
          input.focus();
          if (typeof input.showPicker === "function") {
            try {
              input.showPicker();
            } catch (error) {
              /* Si el navegador no permite abrirlo, el campo queda visible para tocarlo. */
            }
          }
        });
        input.addEventListener("change", function () {
          paintDateText();
          closeDateEditor();
        });
        input.addEventListener("blur", function () {
          window.setTimeout(function () {
            if (!wrap.contains(document.activeElement)) {
              paintDateText();
              closeDateEditor();
            }
          }, 140);
        });
        paintDateText();
      })(wraps[i]);
    }
  }

  function setupQuickOperator() {
    var wraps = document.querySelectorAll("[data-quick-operator]");
    for (var i = 0; i < wraps.length; i += 1) {
      (function (wrap) {
        var input = wrap.querySelector("[data-quick-operator-input]");
        var toggle = wrap.querySelector("[data-quick-operator-toggle]");
        if (!input || !toggle) {
          return;
        }
        toggle.addEventListener("click", function () {
          wrap.classList.add("is-editing");
          wrap.classList.remove("has-value");
          toggle.setAttribute("aria-expanded", "true");
          input.focus();
          input.select();
        });
        input.addEventListener("blur", function () {
          var value = input.value.replace(/\s+/g, " ").trim();
          if (value) {
            wrap.classList.remove("is-editing");
            toggle.setAttribute("aria-expanded", "false");
            refreshQuickOperatorDisplays();
          }
        });
        input.addEventListener("input", function () {
          refreshQuickOperatorDisplays();
        });
      })(wraps[i]);
    }
    refreshQuickOperatorDisplays();
  }

  function setupDateTextInputs() {
    var wraps = document.querySelectorAll("[data-date-input]");
    for (var i = 0; i < wraps.length; i += 1) {
      (function (wrap) {
        var text = wrap.querySelector("[data-date-text]");
        var native = wrap.querySelector("[data-date-native]");
        if (!text) {
          return;
        }

        function digits(value) {
          return value.replace(/\D/g, "").slice(0, 8);
        }

        function formatDigits(value) {
          var d = digits(value);
          if (d.length <= 2) {
            return d;
          }
          if (d.length <= 4) {
            return d.slice(0, 2) + "/" + d.slice(2);
          }
          return d.slice(0, 2) + "/" + d.slice(2, 4) + "/" + d.slice(4);
        }

        function isoFromText() {
          var match = /^(\d{1,2})\/(\d{1,2})\/(\d{4})$/.exec(text.value.trim());
          if (!match) {
            return "";
          }
          var day = Number(match[1]);
          var month = Number(match[2]);
          var year = Number(match[3]);
          var parsed = new Date(year, month - 1, day);
          if (
            parsed.getFullYear() !== year ||
            parsed.getMonth() !== month - 1 ||
            parsed.getDate() !== day
          ) {
            return "";
          }
          return (
            String(year).padStart(4, "0") +
            "-" +
            String(month).padStart(2, "0") +
            "-" +
            String(day).padStart(2, "0")
          );
        }

        function syncNative() {
          if (!native) {
            return;
          }
          var iso = isoFromText();
          if (iso) {
            native.value = iso;
          }
        }

        text.addEventListener("input", function () {
          var formatted = formatDigits(text.value);
          if (formatted !== text.value) {
            text.value = formatted;
          }
          syncNative();
        });

        text.addEventListener("blur", function () {
          var iso = isoFromText();
          if (iso) {
            var parts = iso.split("-");
            text.value = parts[2] + "/" + parts[1] + "/" + parts[0];
            if (native) {
              native.value = iso;
            }
          }
        });

        if (native) {
          native.addEventListener("change", function () {
            if (!native.value) {
              return;
            }
            var parts = native.value.split("-");
            if (parts.length === 3) {
              text.value = parts[2] + "/" + parts[1] + "/" + parts[0];
              text.dispatchEvent(new Event("input", { bubbles: true }));
            }
          });
        }

        syncNative();
      })(wraps[i]);
    }
  }

  function setupSanitation() {
    var items = document.querySelectorAll("[data-sanitation-item]");
    for (var i = 0; i < items.length; i += 1) {
      (function (item) {
        var toggle = item.querySelector("[data-sanitation-toggle]");
        if (!toggle) {
          return;
        }
        function paint() {
          item.classList.toggle("is-active", toggle.checked);
        }
        toggle.addEventListener("change", paint);
        paint();
      })(items[i]);
    }
  }

  function setupQuickSubmit() {
    var form = document.querySelector("[data-quick-form]");
    if (!form || !window.fetch || !window.FormData || !window.DOMParser) {
      return;
    }
    var submit = form.querySelector("[data-quick-submit]");
    var alertBox = document.querySelector("[data-quick-alert]");
    var alertText = alertBox ? alertBox.querySelector("[data-quick-alert-text]") : null;
    var dateWrap = form.querySelector("[data-quick-date]");
    var fields = {};
    var errorNodes = form.querySelectorAll("[data-quick-error]");
    for (var e = 0; e < errorNodes.length; e += 1) {
      var fieldName = errorNodes[e].getAttribute("data-quick-error");
      if (!fieldName) {
        continue;
      }
      var fieldInput = null;
      if (fieldName === "kg") {
        fieldInput = form.querySelector("#peso-kg");
      } else if (fieldName === "date") {
        fieldInput = form.querySelector("#peso-date");
      } else if (fieldName === "photo") {
        fieldInput = form.querySelector("#peso-photo");
      } else if (fieldName === "san_vaccine_next_due") {
        fieldInput = form.querySelector('[name="san_vaccine_next_due"]');
      }
      fields[fieldName] = { input: fieldInput, error: errorNodes[e] };
    }

    function setAlert(message) {
      if (!alertBox) {
        return;
      }
      if (alertText) {
        alertText.textContent = message || "";
      }
      alertBox.hidden = !message;
    }

    function setFieldError(name, message) {
      var field = fields[name];
      if (!field) {
        return;
      }
      if (field.error) {
        field.error.textContent = message || "";
        field.error.hidden = !message;
      }
      if (field.input) {
        if (message) {
          field.input.classList.add("is-invalid");
          field.input.setAttribute("aria-invalid", "true");
          if (field.error && field.error.id) {
            field.input.setAttribute("aria-describedby", field.error.id);
          }
        } else {
          field.input.classList.remove("is-invalid");
          field.input.removeAttribute("aria-invalid");
          if (field.error && field.error.id) {
            field.input.removeAttribute("aria-describedby");
          }
        }
      }
      if (name === "date" && dateWrap) {
        dateWrap.classList.toggle("has-error", !!message);
      }
    }

    function clearErrors() {
      setAlert("");
      var names = Object.keys(fields);
      for (var i = 0; i < names.length; i += 1) {
        setFieldError(names[i], "");
      }
    }

    function finishSaving() {
      delete form.dataset.submitting;
      if (submit) {
        submit.disabled = false;
        submit.classList.remove("is-saving");
      }
    }

    function showServerErrors(html) {
      var doc = new window.DOMParser().parseFromString(html, "text/html");
      var names = Object.keys(fields);
      var hasFieldError = false;
      for (var i = 0; i < names.length; i += 1) {
        var node = doc.querySelector('[data-quick-error="' + names[i] + '"]');
        var message = node ? node.textContent.replace(/\s+/g, " ").trim() : "";
        if (message) {
          hasFieldError = true;
        }
        setFieldError(names[i], message);
      }
      var serverAlert = doc.querySelector("[data-quick-alert-text]");
      var alertMessage = serverAlert ? serverAlert.textContent.replace(/\s+/g, " ").trim() : "";
      setAlert(
        alertMessage ||
          (hasFieldError
            ? "Revisa los datos del pesaje."
            : "No se pudo guardar el pesaje. Inténtalo de nuevo.")
      );
      finishSaving();
      if (fields.san_vaccine_next_due) {
        var sanError = fields.san_vaccine_next_due.error;
        if (sanError && !sanError.hidden) {
          var details = sanError.closest("details");
          if (details) {
            details.open = true;
          }
        }
      }
      if (fields.kg.error && !fields.kg.error.hidden && fields.kg.input) {
        fields.kg.input.focus();
      } else if (fields.date.error && !fields.date.error.hidden) {
        var dateToggle = form.querySelector("[data-quick-date-toggle]");
        if (dateToggle) {
          dateToggle.focus();
        }
      } else {
        for (var j = 0; j < names.length; j += 1) {
          var field = fields[names[j]];
          if (field.error && !field.error.hidden && field.input) {
            field.input.focus();
            break;
          }
        }
      }
    }

    form.addEventListener("submit", function (event) {
      event.preventDefault();
      if (form.dataset.submitting === "1") {
        return;
      }
      form.dataset.submitting = "1";
      if (submit) {
        submit.disabled = true;
        submit.classList.add("is-saving");
      }
      clearErrors();

      // Se envía por fetch para poder conservar la foto elegida si el servidor
      // responde con un error de validación (p. ej. pesaje duplicado).
      window
        .fetch(form.action, {
          method: "POST",
          body: new window.FormData(form),
          credentials: "same-origin",
          headers: { "X-Requested-With": "XMLHttpRequest" },
        })
        .then(function (response) {
          if (response.redirected && response.ok) {
            window.location.assign(response.url);
            return null;
          }
          if (response.status === 422) {
            return response.text().then(function (html) {
              showServerErrors(html);
            });
          }
          throw new Error("HTTP " + response.status);
        })
        .catch(function () {
          setAlert("No se pudo guardar el pesaje. Revisa tu conexión e inténtalo de nuevo.");
          finishSaving();
        });
    });
  }

  function setupNotices() {
    var buttons = document.querySelectorAll("[data-dismiss-notice]");
    for (var i = 0; i < buttons.length; i += 1) {
      buttons[i].addEventListener("click", function (event) {
        var notice = event.currentTarget.closest(".notice");
        if (!notice) {
          return;
        }
        var container = notice.parentElement;
        notice.remove();
        if (container && !container.querySelector(".notice")) {
          container.remove();
        }
      });
    }
  }

  function setupConfirmations() {
    var forms = document.querySelectorAll("form[data-confirm]");
    for (var i = 0; i < forms.length; i += 1) {
      forms[i].addEventListener("submit", function (event) {
        var form = event.currentTarget;
        if (!window.confirm(form.dataset.confirm || "¿Confirmas esta acción?")) {
          event.preventDefault();
          return;
        }
        if (form.dataset.submitting === "1") {
          event.preventDefault();
          return;
        }
        form.dataset.submitting = "1";
      });
    }
  }

  /* Fotos de pesajes: cámara/galería, compresión en el navegador y visor. */
  var PHOTO_MAX_SIDE = 1280;
  var PHOTO_TARGET_BYTES = 250 * 1024;
  var PHOTO_QUALITIES = [0.76, 0.68, 0.6, 0.52, 0.44, 0.36];
  var PHOTO_MAX_BYTES = 3 * 1024 * 1024;
  var PHOTO_TYPES = ["image/jpeg", "image/png", "image/webp"];

  function loadImageElement(file) {
    return new Promise(function (resolve, reject) {
      var url = window.URL.createObjectURL(file);
      var img = new Image();
      img.onload = function () {
        window.URL.revokeObjectURL(url);
        resolve(img);
      };
      img.onerror = function () {
        window.URL.revokeObjectURL(url);
        reject(new Error("No se pudo leer la imagen."));
      };
      img.src = url;
    });
  }

  function loadBitmap(file) {
    if (typeof window.createImageBitmap === "function") {
      return window.createImageBitmap(file, { imageOrientation: "from-image" })
        .catch(function () {
          return loadImageElement(file);
        });
    }
    return loadImageElement(file);
  }

  function canvasToJpeg(canvas, quality) {
    return new Promise(function (resolve, reject) {
      canvas.toBlob(
        function (blob) {
          if (blob) {
            resolve(blob);
          } else {
            reject(new Error("No se pudo comprimir la imagen."));
          }
        },
        "image/jpeg",
        quality
      );
    });
  }

  function attachWhiteBackground(canvas) {
    var ctx = canvas.getContext("2d");
    if (!ctx) {
      throw new Error("El navegador no permite procesar la imagen.");
    }
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    return ctx;
  }

  function resizeCanvas(source, width, height) {
    var canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    var ctx = attachWhiteBackground(canvas);
    ctx.drawImage(source, 0, 0, width, height);
    return canvas;
  }

  function compressCanvas(canvas) {
    var index = 0;

    function attemptQuality() {
      var quality = PHOTO_QUALITIES[Math.min(index, PHOTO_QUALITIES.length - 1)];
      return canvasToJpeg(canvas, quality).then(function (blob) {
        if (blob.size <= PHOTO_TARGET_BYTES || index >= PHOTO_QUALITIES.length - 1) {
          return blob;
        }
        index += 1;
        return attemptQuality();
      });
    }

    return attemptQuality().then(function (blob) {
      if (blob.size <= PHOTO_TARGET_BYTES || canvas.width <= 640) {
        return blob;
      }
      /* Último recurso: reducir dimensiones un 20 % y volver a probar. */
      var smallerWidth = Math.max(1, Math.round(canvas.width * 0.8));
      var smallerHeight = Math.max(
        1,
        Math.round(canvas.height * (smallerWidth / canvas.width))
      );
      return compressCanvas(resizeCanvas(canvas, smallerWidth, smallerHeight));
    });
  }

  function compressPhoto(file) {
    return loadBitmap(file).then(function (source) {
      var width = source.width || source.naturalWidth || 0;
      var height = source.height || source.naturalHeight || 0;
      if (!width || !height) {
        throw new Error("La imagen no tiene dimensiones válidas.");
      }
      var scale = Math.min(1, PHOTO_MAX_SIDE / Math.max(width, height));
      var targetWidth = Math.max(1, Math.round(width * scale));
      var targetHeight = Math.max(1, Math.round(height * scale));
      var canvas = resizeCanvas(source, targetWidth, targetHeight);
      if (typeof source.close === "function") {
        source.close();
      }
      return compressCanvas(canvas);
    });
  }

  function photoScope(input) {
    return input.closest("form") || document;
  }

  function photoStatus(input, text) {
    var status = photoScope(input).querySelector("[data-photo-status]");
    if (status) {
      status.textContent = text || "";
    }
  }

  function showPhotoPreview(input, src) {
    var scope = photoScope(input);
    var wrap = scope.querySelector("[data-photo-preview-wrap]");
    var img = scope.querySelector("[data-photo-preview]");
    var previous = input.dataset.previewObjectUrl || "";
    if (previous && window.URL && window.URL.revokeObjectURL) {
      window.URL.revokeObjectURL(previous);
      delete input.dataset.previewObjectUrl;
    }
    if (src) {
      if (img) {
        img.src = src;
      }
      if (wrap) {
        wrap.hidden = false;
      }
      return;
    }
    if (wrap) {
      wrap.hidden = true;
    }
    if (img) {
      img.removeAttribute("src");
    }
  }

  function setupPhotoPickers() {
    var inputs = document.querySelectorAll("input[data-photo-input]");
    for (var i = 0; i < inputs.length; i += 1) {
      (function (input) {
        var scope = photoScope(input);
        var camera = scope.querySelector("[data-photo-camera]");
        var gallery = scope.querySelector("[data-photo-gallery]");
        var remove = scope.querySelector("[data-photo-remove]");

        if (camera) {
          camera.addEventListener("click", function () {
            input.setAttribute("capture", "environment");
            input.click();
          });
        }
        if (gallery) {
          gallery.addEventListener("click", function () {
            input.removeAttribute("capture");
            input.click();
          });
        }
        if (remove) {
          remove.addEventListener("change", function () {
            photoStatus(
              input,
              remove.checked ? "Se quitará la foto actual al guardar." : ""
            );
          });
        }

        input.addEventListener("change", function () {
          var file = input.files && input.files[0];
          if (!file) {
            return;
          }
          if (remove) {
            remove.checked = false;
          }
          if (file.type && PHOTO_TYPES.indexOf(file.type) === -1) {
            input.value = "";
            showPhotoPreview(input, "");
            photoStatus(input, "Formato no admitido. Usa JPG, PNG o WebP.");
            return;
          }

          photoStatus(input, "Optimizando foto…");
          compressPhoto(file)
            .then(function (blob) {
              if (blob.size > PHOTO_MAX_BYTES) {
                throw new Error("La foto comprimida sigue siendo demasiado grande.");
              }
              var baseName = (file.name || "foto").replace(/\.[^.]+$/, "");
              var output;
              try {
                output = new File([blob], baseName + ".jpg", { type: "image/jpeg" });
              } catch (error) {
                output = blob;
              }
              try {
                var transfer = new DataTransfer();
                transfer.items.add(output);
                input.files = transfer.files;
              } catch (error) {
                /* Navegador antiguo: se enviará el archivo original. */
              }
              var url = window.URL.createObjectURL(output);
              showPhotoPreview(input, url);
              input.dataset.previewObjectUrl = url;
              photoStatus(
                input,
                "Foto lista (" + Math.max(1, Math.round(output.size / 1024)) + " KB). Se guardará con el pesaje."
              );
            })
            .catch(function () {
              if (file.size > PHOTO_MAX_BYTES) {
                input.value = "";
                showPhotoPreview(input, "");
                photoStatus(input, "No se pudo optimizar y supera 3 MB. Elige otra foto.");
                return;
              }
              var fallbackUrl = window.URL.createObjectURL(file);
              showPhotoPreview(input, fallbackUrl);
              input.dataset.previewObjectUrl = fallbackUrl;
              photoStatus(
                input,
                "Se usará la foto original (" + Math.max(1, Math.round(file.size / 1024)) + " KB)."
              );
            });
        });
      })(inputs[i]);
    }
  }

  function setupPhotoDialog() {
    var dialog = document.getElementById("photo-dialog");
    if (!dialog || typeof dialog.showModal !== "function") {
      return;
    }
    var img = dialog.querySelector("[data-photo-dialog-img]");
    var caption = dialog.querySelector("[data-photo-dialog-caption]");
    var link = dialog.querySelector("[data-photo-dialog-link]");
    var triggers = document.querySelectorAll("[data-photo-open]");

    for (var i = 0; i < triggers.length; i += 1) {
      triggers[i].addEventListener("click", function (event) {
        var trigger = event.currentTarget;
        var url = trigger.getAttribute("href") || "";
        if (!url || !img) {
          return;
        }
        event.preventDefault();
        var text = trigger.getAttribute("data-caption") || "";
        img.src = url;
        img.alt = text ? "Foto del animal: " + text : "Foto del animal";
        if (caption) {
          caption.textContent = text;
        }
        if (link) {
          link.href = url;
        }
        dialog.showModal();
      });
    }

    dialog.addEventListener("click", function (event) {
      if (event.target === dialog) {
        dialog.close();
      }
    });
    dialog.addEventListener("close", function () {
      if (img) {
        img.removeAttribute("src");
      }
    });
  }

  function formatKg(value, decimals) {
    try {
      return Number(value).toLocaleString("es-ES", {
        minimumFractionDigits: decimals,
        maximumFractionDigits: decimals,
      });
    } catch (error) {
      return String(value);
    }
  }

  function setupCharts() {
    var canvas = document.getElementById("weightChart");
    if (!canvas || typeof window.Chart === "undefined") {
      return;
    }

    var data;
    try {
      data = JSON.parse(canvas.dataset.chart || "{}");
    } catch (error) {
      return;
    }
    if (!data || !Array.isArray(data.values) || data.values.length === 0) {
      return;
    }

    var styles = window.getComputedStyle(document.documentElement);
    var aqua = (styles.getPropertyValue("--aqua") || "#0e7582").trim();
    var ink = (styles.getPropertyValue("--ink") || "#0f2b32").trim();
    var muted = (styles.getPropertyValue("--muted") || "#5a757b").trim();
    var surface = (styles.getPropertyValue("--surface") || "#fbfdfd").trim();

    new window.Chart(canvas, {
      type: "line",
      data: {
        labels: data.labels || [],
        datasets: [
          {
            label: "Peso (kg)",
            data: data.values,
            borderColor: aqua,
            backgroundColor: "rgba(14, 117, 130, 0.10)",
            fill: true,
            tension: 0.34,
            borderWidth: 2.5,
            pointRadius: data.values.length > 16 ? 2.5 : 4,
            pointHoverRadius: 6,
            pointBackgroundColor: surface,
            pointBorderColor: aqua,
            pointBorderWidth: 2,
            pointHitRadius: 14,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: { duration: 550 },
        interaction: { mode: "index", intersect: false },
        layout: { padding: { top: 6, right: 4, bottom: 0, left: 0 } },
        plugins: {
          legend: { display: false },
          tooltip: {
            backgroundColor: ink,
            titleColor: "#f2fbfb",
            bodyColor: "#f2fbfb",
            padding: 11,
            cornerRadius: 10,
            displayColors: false,
            titleFont: { size: 12, weight: "600" },
            bodyFont: { size: 12 },
            callbacks: {
              title: function (items) {
                if (!items.length) {
                  return "";
                }
                var index = items[0].dataIndex;
                return (data.full_labels && data.full_labels[index]) || items[0].label || "";
              },
              label: function (context) {
                var value = context.parsed && context.parsed.y;
                return " " + formatKg(value, 1) + " kg";
              },
            },
          },
        },
        scales: {
          x: {
            grid: { display: false },
            border: { display: false },
            ticks: {
              color: muted,
              maxRotation: 0,
              autoSkip: true,
              maxTicksLimit: 6,
              font: { size: 11 },
              padding: 6,
            },
          },
          y: {
            beginAtZero: false,
            grace: "10%",
            grid: { color: "rgba(15, 43, 50, 0.07)" },
            border: { display: false },
            ticks: {
              color: muted,
              padding: 8,
              font: { size: 11 },
              callback: function (value) {
                return formatKg(value, 0) + " kg";
              },
            },
          },
        },
      },
    });
  }

  function init() {
    setupOperator();
    setupDateTextInputs();
    setupQuickDate();
    setupQuickOperator();
    setupSanitation();
    setupQuickSubmit();
    setupNotices();
    setupConfirmations();
    setupPhotoPickers();
    setupPhotoDialog();
    setupCharts();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }

  window.addEventListener("pageshow", function () {
    var forms = document.querySelectorAll("form[data-submitting]");
    for (var i = 0; i < forms.length; i += 1) {
      delete forms[i].dataset.submitting;
    }
    var submits = document.querySelectorAll("[data-quick-submit].is-saving");
    for (var j = 0; j < submits.length; j += 1) {
      submits[j].disabled = false;
      submits[j].classList.remove("is-saving");
    }
  });
})();
