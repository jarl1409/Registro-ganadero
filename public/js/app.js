/* El Manantial · interacciones ligeras: operador local, confirmaciones y gráfica. */
(function () {
  "use strict";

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
      });
    }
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
  });
})();
