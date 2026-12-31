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

    var containers = document.querySelectorAll("[data-sanitation]");
    for (var c = 0; c < containers.length; c += 1) {
      (function (container) {
        var list = container.querySelector("[data-san-vaccines]");
        var template = container.querySelector("[data-san-vaccine-template]");
        var addButton = container.querySelector("[data-san-add-vaccine]");
        if (!list) {
          return;
        }
        if (addButton) {
          addButton.hidden = false;
        }
        function refreshRows() {
          var rows = list.querySelectorAll("[data-san-vaccine-row]");
          for (var r = 0; r < rows.length; r += 1) {
            var remove = rows[r].querySelector("[data-san-remove-vaccine]");
            if (remove) {
              remove.hidden = rows.length <= 1;
            }
            var title = rows[r].querySelector(".sanitation-vaccine__title");
            if (title) {
              title.textContent = "Vacuna " + (r + 1);
            }
          }
        }
        refreshRows();
        list.addEventListener("click", function (event) {
          var button = event.target.closest("[data-san-remove-vaccine]");
          if (!button) {
            return;
          }
          var row = button.closest("[data-san-vaccine-row]");
          var rows = list.querySelectorAll("[data-san-vaccine-row]");
          if (row && rows.length > 1) {
            row.remove();
            refreshRows();
          }
        });
        if (addButton && template) {
          addButton.addEventListener("click", function () {
            var rows = list.querySelectorAll("[data-san-vaccine-row]");
            var index = rows.length + 1;
            var html = template.innerHTML.replace(/__INDEX__/g, String(index));
            list.insertAdjacentHTML("beforeend", html);
            refreshRows();
            var added = list.lastElementChild;
            var product = added
              ? added.querySelector('[name="san_vaccine_product"]')
              : null;
            if (product) {
              product.focus();
            }
          });
        }
      })(containers[c]);
    }
  }

  function setupVaccineRows() {
    var batches = document.querySelectorAll(".vaccine-batch");
    for (var i = 0; i < batches.length; i += 1) {
      (function (batch) {
        var list = batch.querySelector("[data-vaccine-rows]");
        var template = batch.querySelector("template[data-vaccine-template]");
        var addButton = batch.querySelector("[data-vaccine-add]");
        if (!list) {
          return;
        }
        var nextIndex = list.querySelectorAll("[data-vaccine-row]").length + 1;

        function refreshRows() {
          var rows = list.querySelectorAll("[data-vaccine-row]");
          for (var r = 0; r < rows.length; r += 1) {
            var remove = rows[r].querySelector("[data-vaccine-remove]");
            if (remove) {
              remove.hidden = rows.length <= 1;
            }
            var title = rows[r].querySelector(".sanitation-vaccine__title");
            if (title) {
              title.textContent = "Vacuna " + (r + 1);
            }
          }
        }

        refreshRows();
        list.addEventListener("click", function (event) {
          var button = event.target.closest("[data-vaccine-remove]");
          if (!button) {
            return;
          }
          var row = button.closest("[data-vaccine-row]");
          var rows = list.querySelectorAll("[data-vaccine-row]");
          if (row && rows.length > 1) {
            row.remove();
            refreshRows();
          }
        });
        if (addButton && template) {
          addButton.addEventListener("click", function () {
            var html = template.innerHTML.replace(/__INDEX__/g, String(nextIndex));
            nextIndex += 1;
            list.insertAdjacentHTML("beforeend", html);
            refreshRows();
            var added = list.lastElementChild;
            var product = added
              ? added.querySelector('select[name="vaccine_product"]')
              : null;
            if (product) {
              product.focus();
            }
          });
        }
      })(batches[i]);
    }
  }

  function readProductCatalog() {
    var node = document.getElementById("catalogo-dosis");
    if (!node) {
      return [];
    }
    var raw = node.getAttribute("data-catalogo") || "";
    if (!raw) {
      return [];
    }
    try {
      var parsed = JSON.parse(raw);
      return Array.isArray(parsed) ? parsed : [];
    } catch (error) {
      return [];
    }
  }

  function normalizeProductKey(value) {
    var text = (value || "").toString().toLowerCase();
    if (text.normalize) {
      text = text.normalize("NFD").replace(/[\u0300-\u036f]/g, "");
    }
    return text.replace(/[^a-z0-9]+/g, "");
  }

  function findCatalogProduct(value, catalog) {
    var key = normalizeProductKey(value);
    if (!key || key === "vacunacion") {
      return null;
    }
    for (var i = 0; i < catalog.length; i += 1) {
      var product = catalog[i];
      var keys = product.keys && product.keys.length
        ? product.keys
        : [normalizeProductKey(product.name)];
      if (keys.indexOf(key) !== -1) {
        return product;
      }
    }
    return null;
  }

  function parseDoseWeight(raw) {
    if (raw === null || raw === undefined) {
      return NaN;
    }
    var text = String(raw).trim().replace(",", ".");
    if (!text) {
      return NaN;
    }
    var number = Number(text);
    return isFinite(number) && number > 0 ? number : NaN;
  }

  function roundDoseValue(raw, rounding) {
    if (rounding === "half") {
      return Math.floor(raw * 2 + 0.5) / 2;
    }
    if (rounding === "decimal") {
      return Math.floor(raw * 10 + 0.5) / 10;
    }
    return Math.floor(raw + 0.5);
  }

  function formatMlNumber(value) {
    var rounded = Math.round(value * 10) / 10;
    if (Math.abs(rounded - Math.round(rounded)) < 1e-9) {
      return String(Math.round(rounded));
    }
    return String(rounded).replace(".", ",");
  }

  function formatWeight(value) {
    var rounded = Math.round(value * 10) / 10;
    return String(rounded).replace(".", ",");
  }

  function weightForProductBlock(block) {
    var fixed = block.getAttribute("data-dose-weight");
    if (fixed && String(fixed).trim() !== "") {
      return parseDoseWeight(fixed);
    }
    var form = block.closest("form");
    if (!form) {
      return NaN;
    }
    var input =
      form.querySelector("[data-dose-weight-input]") ||
      form.querySelector('input[name="kg"]');
    return input ? parseDoseWeight(input.value) : NaN;
  }

  function setupDoseSuggestions() {
    var catalog = readProductCatalog();
    if (!catalog.length) {
      return;
    }

    function refresh(input) {
      if (!input || !input.matches("[data-product-input]")) {
        return;
      }
      var block = input.closest("[data-vaccine-block]") || input.closest("form");
      if (!block) {
        return;
      }
      var doseInput = block.querySelector("[data-dose-input]");
      if (!doseInput) {
        return;
      }
      var field = doseInput.closest("[data-dose-field]") || doseInput.parentElement;
      if (!field) {
        return;
      }
      var box = field.querySelector("[data-dose-suggestions]");
      if (!box) {
        box = document.createElement("div");
        box.className = "dose-suggestions";
        box.setAttribute("data-dose-suggestions", "");
        box.hidden = true;
        field.appendChild(box);
      }
      box.innerHTML = "";
      var product = findCatalogProduct(input.value, catalog);
      if (!product) {
        box.hidden = true;
        return;
      }

      var values = [];
      var hint = "";
      if (product.type === "options") {
        values = (product.options || []).slice();
        if (!values.length) {
          box.hidden = true;
          return;
        }
        hint = "Dosis fija:";
      } else if (product.type === "linear") {
        var weight = weightForProductBlock(block);
        if (!isFinite(weight)) {
          var form = block.closest("form");
          var weightInput = form
            ? form.querySelector("[data-dose-weight-input], input[name='kg']")
            : null;
          box.innerHTML =
            '<span class="dose-suggestions__hint">' +
            (weightInput
              ? "Escribe el peso para sugerir la dosis."
              : "Sin peso registrado para sugerir la dosis.") +
            "</span>";
          box.hidden = false;
          return;
        }
        var doseMl = Number(product.dose_ml);
        var perKg = Number(product.per_kg);
        var raw = (weight * doseMl) / perKg;
        if (!isFinite(raw) || raw <= 0 || !isFinite(perKg) || perKg <= 0) {
          box.hidden = true;
          return;
        }
        var value = roundDoseValue(raw, product.rounding || "integer");
        if (raw > 0 && value < 1) {
          value = 1;
        }
        values = [value];
        hint = "Sugerida para " + formatWeight(weight) + " kg:";
      } else {
        box.hidden = true;
        return;
      }

      var hintNode = document.createElement("span");
      hintNode.className = "dose-suggestions__hint";
      hintNode.textContent = hint;
      box.appendChild(hintNode);
      var current = parseDoseWeight(String(doseInput.value || "").replace(/\s*ml\s*$/i, ""));
      for (var i = 0; i < values.length; i += 1) {
        (function (dose) {
          var button = document.createElement("button");
          button.type = "button";
          button.className = "dose-chip";
          button.setAttribute("data-dose-chip", formatMlNumber(dose));
          button.textContent = formatMlNumber(dose) + " ml";
          if (isFinite(current) && Math.abs(current - dose) < 1e-9) {
            button.classList.add("is-selected");
          }
          button.addEventListener("click", function () {
            doseInput.value = formatMlNumber(dose);
            doseInput.focus();
            if (typeof window.Event === "function") {
              doseInput.dispatchEvent(new window.Event("input", { bubbles: true }));
            }
            var chips = box.querySelectorAll("[data-dose-chip]");
            for (var c = 0; c < chips.length; c += 1) {
              chips[c].classList.toggle(
                "is-selected",
                chips[c].getAttribute("data-dose-chip") === formatMlNumber(dose)
              );
            }
          });
          box.appendChild(button);
        })(values[i]);
      }
      box.hidden = false;
    }

    function refreshForm(input) {
      var form = input.closest("form");
      if (!form) {
        return;
      }
      var products = form.querySelectorAll("[data-product-input]");
      for (var i = 0; i < products.length; i += 1) {
        refresh(products[i]);
      }
    }

    document.addEventListener("input", function (event) {
      var target = event.target;
      if (!target || !target.matches) {
        return;
      }
      if (target.matches("[data-product-input]")) {
        refresh(target);
      } else if (
        target.matches("[data-dose-weight-input]") ||
        target.matches('input[name="kg"]')
      ) {
        refreshForm(target);
      }
    });

    document.addEventListener("change", function (event) {
      var target = event.target;
      if (!target || !target.matches) {
        return;
      }
      if (target.matches("[data-product-input]")) {
        var product = findCatalogProduct(target.value, catalog);
        if (product && target.value.trim() !== product.name) {
          target.value = product.name;
        }
        /* Diferido para no reemplazar el chip justo cuando se toca. */
        window.setTimeout(function () {
          refresh(target);
        }, 0);
      } else if (
        target.matches("[data-dose-weight-input]") ||
        target.matches('input[name="kg"]')
      ) {
        window.setTimeout(function () {
          refreshForm(target);
        }, 0);
      }
    });

    var inputs = document.querySelectorAll("[data-product-input]");
    for (var i = 0; i < inputs.length; i += 1) {
      refresh(inputs[i]);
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
    var singleSelectors = {
      kg: "#peso-kg",
      date: "#peso-date",
      photo: "#peso-photo",
    };
    var names = [];
    var seen = {};
    var errorNodes = form.querySelectorAll("[data-quick-error]");
    for (var e = 0; e < errorNodes.length; e += 1) {
      var fieldName = errorNodes[e].getAttribute("data-quick-error");
      if (fieldName && !seen[fieldName]) {
        seen[fieldName] = true;
        names.push(fieldName);
      }
    }

    function inputsFor(name) {
      if (name === "san_vaccine_next_due") {
        return form.querySelectorAll('input[name="san_vaccine_next_due"]');
      }
      var selector = singleSelectors[name];
      var input = selector ? form.querySelector(selector) : null;
      return input ? [input] : [];
    }

    function errorsFor(name) {
      return form.querySelectorAll('[data-quick-error="' + name + '"]');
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

    function applyError(node, input, message) {
      if (node) {
        node.textContent = message || "";
        node.hidden = !message;
      }
      if (!input) {
        return;
      }
      if (message) {
        input.classList.add("is-invalid");
        input.setAttribute("aria-invalid", "true");
        if (node && node.id) {
          input.setAttribute("aria-describedby", node.id);
        }
      } else {
        input.classList.remove("is-invalid");
        input.removeAttribute("aria-invalid");
        if (node && node.id) {
          input.removeAttribute("aria-describedby");
        }
      }
    }

    function setFieldError(name, message) {
      var editors = errorsFor(name);
      var inputs = inputsFor(name);
      for (var k = 0; k < editors.length; k += 1) {
        applyError(editors[k], inputs[k] || null, message);
      }
      if (name === "date" && dateWrap) {
        dateWrap.classList.toggle("has-error", !!message);
      }
    }

    function clearErrors() {
      setAlert("");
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
      var hasFieldError = false;
      for (var i = 0; i < names.length; i += 1) {
        var name = names[i];
        var serverNodes = doc.querySelectorAll('[data-quick-error="' + name + '"]');
        var liveNodes = errorsFor(name);
        var inputs = inputsFor(name);
        for (var j = 0; j < liveNodes.length; j += 1) {
          var serverNode = serverNodes[j] || null;
          var message = serverNode
            ? serverNode.textContent.replace(/\s+/g, " ").trim()
            : "";
          if (message) {
            hasFieldError = true;
          }
          applyError(liveNodes[j], inputs[j] || null, message);
        }
        if (name === "date" && dateWrap) {
          dateWrap.classList.toggle(
            "has-error",
            !!(inputs[0] && inputs[0].classList.contains("is-invalid"))
          );
        }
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

      var sanErrors = errorsFor("san_vaccine_next_due");
      for (var s = 0; s < sanErrors.length; s += 1) {
        if (!sanErrors[s].hidden) {
          var details = sanErrors[s].closest("details");
          if (details) {
            details.open = true;
          }
          break;
        }
      }

      var kgInput = inputsFor("kg")[0];
      var kgError = errorsFor("kg")[0];
      var dateError = errorsFor("date")[0];
      if (kgInput && kgError && !kgError.hidden) {
        kgInput.focus();
      } else if (dateError && !dateError.hidden) {
        var dateToggle = form.querySelector("[data-quick-date-toggle]");
        if (dateToggle) {
          dateToggle.focus();
        }
      } else {
        for (var n = 0; n < names.length; n += 1) {
          var targetErrors = errorsFor(names[n]);
          var targetInputs = inputsFor(names[n]);
          var focused = false;
          for (var t = 0; t < targetErrors.length; t += 1) {
            if (!targetErrors[t].hidden && targetInputs[t]) {
              targetInputs[t].focus();
              focused = true;
              break;
            }
          }
          if (focused) {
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
      var photoInput = form.querySelector('input[name="photo"]');

      function sendNow() {
      var offline = window.ManantialOffline || null;
      var key = offline
        ? form.dataset.idempotencyKey || offline.newKey()
        : "";
      if (key && offline) {
        form.dataset.idempotencyKey = key;
      }
      var formData = new window.FormData(form);
      if (key && !formData.get("idempotency_key")) {
        formData.append("idempotency_key", key);
      }
      var previewUrl =
        photoInput && photoInput.dataset ? photoInput.dataset.previewObjectUrl || "" : "";

      function queueForLater() {
        if (!offline) {
          setAlert("No se pudo guardar el pesaje. Revisa tu conexión e inténtalo de nuevo.");
          finishSaving();
          return;
        }
        offline.enqueueFormData(form, formData, key).then(
          function (op) {
            offline.handleQueuedQuick(form, op, previewUrl);
            finishSaving();
          },
          function (error) {
            setAlert(offline.friendlyStorageError(error));
            finishSaving();
          }
        );
      }

      var requestHeaders = { "X-Requested-With": "XMLHttpRequest" };
      if (key) {
        requestHeaders["X-Idempotency-Key"] = key;
      }
      window
        .fetch(form.action, {
          method: "POST",
          body: formData,
          credentials: "same-origin",
          headers: requestHeaders,
        })
        .then(
          function (response) {
            if (offline && offline.isLoginResponse(response)) {
              offline
                .enqueueFormData(form, formData, key)
                .then(
                  function () {
                    window.location.assign(response.url);
                  },
                  function (error) {
                    setAlert(offline.friendlyStorageError(error));
                    finishSaving();
                  }
                );
              return null;
            }
            if (response.redirected && response.ok) {
              if (offline && offline.clearDraft) {
                offline.clearDraft(form);
              }
              window.location.assign(response.url);
              return null;
            }
            if (response.ok) {
              if (offline && offline.clearDraft) {
                offline.clearDraft(form);
              }
              window.location.assign(response.url || form.action);
              return null;
            }
            if (response.status === 422) {
              return response.text().then(function (html) {
                showServerErrors(html);
              });
            }
            if (
              response.status >= 500 ||
              response.status === 408 ||
              response.status === 429
            ) {
              queueForLater();
              return null;
            }
            throw new Error("HTTP " + response.status);
          },
          function () {
            queueForLater();
            return null;
          }
        )
        .catch(function (error) {
          if (error && /^HTTP /.test(error.message || "")) {
            setAlert("No se pudo guardar el pesaje. Inténtalo de nuevo.");
            finishSaving();
          }
        });
      }

      if (
        photoInput &&
        photoInput._photoProcessing &&
        typeof photoInput._photoProcessing.then === "function"
      ) {
        photoInput._photoProcessing.then(sendNow, sendNow);
      } else {
        sendNow();
      }
    });
  }

  function setupLiveSearch() {
    var form = document.querySelector("[data-live-search]");
    if (!form || !window.fetch || !window.URLSearchParams || !window.URL) {
      return;
    }
    var input = form.querySelector("[data-live-search-input]");
    var results = document.querySelector("[data-live-results]");
    if (!input || !results) {
      return;
    }
    var clear = form.querySelector("[data-live-search-clear]");
    var estadoInput = form.querySelector('input[name="estado"]');
    var estado = estadoInput ? estadoInput.value : "Activo";
    var timer = null;
    var controller = null;
    var requestSeq = 0;

    function fragmentUrl(query) {
      var params = new window.URLSearchParams();
      params.set("estado", estado);
      if (query) {
        params.set("q", query);
      }
      params.set("fragment", "1");
      return form.action + "?" + params.toString();
    }

    function syncUrlAndLinks(query) {
      if (clear) {
        clear.hidden = !query;
      }
      var tabs = document.querySelectorAll(".filter-tab");
      for (var i = 0; i < tabs.length; i += 1) {
        var raw = tabs[i].getAttribute("href");
        if (!raw) {
          continue;
        }
        var linkUrl = new window.URL(raw, window.location.href);
        if (query) {
          linkUrl.searchParams.set("q", query);
        } else {
          linkUrl.searchParams.delete("q");
        }
        tabs[i].setAttribute("href", linkUrl.pathname + linkUrl.search);
      }
      if (window.history && typeof window.history.replaceState === "function") {
        var ownUrl = new window.URL(window.location.href);
        if (query) {
          ownUrl.searchParams.set("q", query);
        } else {
          ownUrl.searchParams.delete("q");
        }
        window.history.replaceState(
          null,
          "",
          ownUrl.pathname + ownUrl.search + ownUrl.hash
        );
      }
    }

    function runSearch(query) {
      requestSeq += 1;
      var current = requestSeq;
      if (controller) {
        controller.abort();
      }
      controller =
        typeof window.AbortController === "function" ? new window.AbortController() : null;
      results.classList.add("is-updating");
      results.setAttribute("aria-busy", "true");
      var options = {
        credentials: "same-origin",
        headers: { "X-Requested-With": "XMLHttpRequest" },
      };
      if (controller) {
        options.signal = controller.signal;
      }
      window
        .fetch(fragmentUrl(query), options)
        .then(function (response) {
          if (!response.ok) {
            throw new Error("HTTP " + response.status);
          }
          return response.text();
        })
        .then(function (html) {
          if (current === requestSeq) {
            results.innerHTML = html;
          }
        })
        .catch(function (error) {
          if (error && error.name === "AbortError") {
            return;
          }
          /* Si falla la red se conserva la lista actual; el formulario sigue disponible. */
        })
        .then(function () {
          if (current === requestSeq) {
            results.classList.remove("is-updating");
            results.removeAttribute("aria-busy");
          }
        });
    }

    function search(rawValue, immediate) {
      var query = rawValue.replace(/\s+/g, " ").trim();
      syncUrlAndLinks(query);
      if (timer) {
        window.clearTimeout(timer);
      }
      if (immediate) {
        timer = null;
        runSearch(query);
        return;
      }
      timer = window.setTimeout(function () {
        timer = null;
        runSearch(query);
      }, 120);
    }

    input.addEventListener("input", function () {
      search(input.value, false);
    });
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      search(input.value, true);
    });
    if (clear) {
      clear.addEventListener("click", function (event) {
        event.preventDefault();
        input.value = "";
        search("", true);
        input.focus();
      });
    }
  }

  function setupPendingSearch() {
    var input = document.querySelector("[data-pending-search]");
    var list = document.querySelector("[data-pending-list]");
    if (!input || !list) {
      return;
    }
    var items = list.querySelectorAll("[data-pending-animal]");
    var empty = document.querySelector("[data-pending-empty]");

    function normalize(value) {
      var text = (value || "").toString().toLowerCase();
      if (text.normalize) {
        text = text.normalize("NFD").replace(/[\u0300-\u036f]/g, "");
      }
      return text.replace(/\s+/g, " ").trim();
    }

    function apply() {
      var tokens = normalize(input.value).split(" ").filter(Boolean);
      var visible = 0;
      for (var i = 0; i < items.length; i += 1) {
        var haystack = normalize(items[i].getAttribute("data-search") || items[i].textContent);
        var matches = tokens.every(function (token) {
          return haystack.indexOf(token) !== -1;
        });
        items[i].hidden = !matches;
        if (matches) {
          visible += 1;
        }
      }
      if (empty) {
        empty.hidden = visible > 0;
      }
    }

    input.addEventListener("input", apply);
    apply();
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
    document.addEventListener("submit", function (event) {
      var target = event.target;
      var form = target && target.closest ? target.closest("form[data-confirm]") : null;
      if (!form) {
        return;
      }
      if (form.dataset.submitting === "1") {
        event.preventDefault();
        return;
      }
      if (!window.confirm(form.dataset.confirm || "¿Confirmas esta acción?")) {
        event.preventDefault();
        return;
      }
      form.dataset.submitting = "1";
    });
  }

  function setupRecordDialogFallback() {
    var openers = document.querySelectorAll("[data-record-dialog-open]");
    for (var i = 0; i < openers.length; i += 1) {
      openers[i].setAttribute("aria-expanded", "false");
    }

    document.addEventListener("click", function (event) {
      var target = event.target;
      if (!target || !target.closest) {
        return;
      }

      var closeButton = target.closest("[data-record-fallback-close]");
      if (closeButton) {
        var openRow = closeButton.closest(".record-fallback-row");
        if (!openRow) {
          return;
        }
        var previousRow = openRow.previousElementSibling;
        openRow.remove();
        var previousButton = previousRow
          ? previousRow.querySelector("[data-record-dialog-open]")
          : null;
        if (previousButton) {
          previousButton.setAttribute("aria-expanded", "false");
          previousButton.focus();
        }
        return;
      }

      var button = target.closest("[data-record-dialog-open]");
      if (!button) {
        return;
      }
      var row = button.closest("tr");
      var template = row ? row.querySelector("template[data-record-dialog-content]") : null;
      if (!row || !template) {
        return;
      }
      event.preventDefault();

      var existing = row.nextElementSibling;
      if (existing && existing.classList.contains("record-fallback-row")) {
        existing.remove();
        button.setAttribute("aria-expanded", "false");
        return;
      }

      var openRows = document.querySelectorAll(".record-fallback-row");
      for (var j = 0; j < openRows.length; j += 1) {
        var prior = openRows[j].previousElementSibling;
        var priorButton = prior ? prior.querySelector("[data-record-dialog-open]") : null;
        openRows[j].remove();
        if (priorButton) {
          priorButton.setAttribute("aria-expanded", "false");
        }
      }

      var detailRow = document.createElement("tr");
      detailRow.className = "record-fallback-row";
      var cell = document.createElement("td");
      cell.colSpan = Math.max(row.children.length, 1);

      var panel = document.createElement("div");
      panel.className = "record-dialog record-dialog--inline";
      var head = document.createElement("div");
      head.className = "record-dialog__head";
      var title = document.createElement("h2");
      title.textContent =
        button.getAttribute("data-record-dialog-title") || "Detalle del registro";
      var close = document.createElement("button");
      close.className = "record-dialog__close";
      close.type = "button";
      close.setAttribute("data-record-fallback-close", "");
      close.setAttribute("aria-label", "Cerrar");
      close.textContent = "×";
      head.append(title, close);

      var body = document.createElement("div");
      body.className = "record-dialog__body";
      body.append(template.content.cloneNode(true));
      panel.append(head, body);
      cell.append(panel);
      detailRow.append(cell);

      row.parentNode.insertBefore(detailRow, row.nextSibling);
      button.setAttribute("aria-expanded", "true");
      close.focus();
    });
  }

  function setupRecordDialogs() {
    var dialog = document.querySelector("[data-record-dialog]");
    if (!dialog || typeof dialog.showModal !== "function") {
      setupRecordDialogFallback();
      return;
    }
    var title = dialog.querySelector("[data-record-dialog-title]");
    var body = dialog.querySelector("[data-record-dialog-body]");
    var close = dialog.querySelector("[data-record-dialog-close]");
    var opener = null;

    document.addEventListener("click", function (event) {
      var target = event.target;
      var button = target && target.closest ? target.closest("[data-record-dialog-open]") : null;
      if (!button) {
        return;
      }
      var row = button.closest("tr");
      var template = row ? row.querySelector("template[data-record-dialog-content]") : null;
      if (!template || !body || !title) {
        return;
      }
      event.preventDefault();
      body.replaceChildren(template.content.cloneNode(true));
      title.textContent = button.getAttribute("data-record-dialog-title") || "Detalle del registro";
      opener = button;
      dialog.showModal();
      if (close) {
        close.focus();
      }
    });

    if (close) {
      close.addEventListener("click", function () {
        dialog.close();
      });
    }
    dialog.addEventListener("click", function (event) {
      if (event.target === dialog) {
        dialog.close();
      }
    });
    dialog.addEventListener("close", function () {
      if (body) {
        body.replaceChildren();
      }
      if (opener && opener.isConnected) {
        opener.focus();
      }
      opener = null;
    });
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

  function saveFormDraft(form, photoDataUrl) {
    var offline = window.ManantialOffline;
    if (form && offline && typeof offline.saveDraftNow === "function") {
      offline.saveDraftNow(form, photoDataUrl);
    }
  }

  function clearFormDraftPhoto(form) {
    var offline = window.ManantialOffline;
    if (form && offline && typeof offline.clearDraftPhoto === "function") {
      offline.clearDraftPhoto(form);
    }
  }

  function photoBlobFromDataUrl(dataUrl) {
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
      return new Blob([bytes], { type: mime });
    } catch (error) {
      return null;
    }
  }

  function persistPhotoDataUrl(input, blob, draftForm) {
    if (!input || !blob || input.dataset.draftPhotoDataUrl) {
      return;
    }
    if (typeof window.FileReader !== "function") {
      return;
    }
    try {
      var reader = new window.FileReader();
      reader.onload = function () {
        if (typeof reader.result !== "string") {
          return;
        }
        if (input.dataset.draftPhotoDataUrl) {
          return;
        }
        input.dataset.draftPhotoDataUrl = reader.result;
        saveFormDraft(draftForm, reader.result);
      };
      reader.readAsDataURL(blob);
    } catch (error) {
      /* El borrador en IndexedDB sigue funcionando. */
    }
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

  function assignPhotoInputFile(input, file) {
    try {
      var transfer = new DataTransfer();
      transfer.items.add(file);
      input.files = transfer.files;
      return true;
    } catch (error) {
      return false;
    }
  }

  function processPhotoFile(input, file) {
    var scope = photoScope(input);
    var remove = scope.querySelector("[data-photo-remove]");
    if (remove) {
      remove.checked = false;
    }
    var draftForm = input.closest("form");
    if (file.type && PHOTO_TYPES.indexOf(file.type) === -1) {
      input.value = "";
      showPhotoPreview(input, "");
      photoStatus(input, "Formato no admitido. Usa JPG, PNG o WebP.");
      clearFormDraftPhoto(draftForm);
      if (input.dataset) {
        delete input.dataset.draftPhotoDataUrl;
      }
      saveFormDraft(draftForm);
      return Promise.resolve();
    }

    photoStatus(input, "Optimizando foto…");
    var processing = compressPhoto(file)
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
        assignPhotoInputFile(input, output);
        var url = window.URL.createObjectURL(output);
        showPhotoPreview(input, url);
        input.dataset.previewObjectUrl = url;
        photoStatus(
          input,
          "Foto lista (" + Math.max(1, Math.round(output.size / 1024)) + " KB). Se guardará con el registro."
        );
        saveFormDraft(draftForm);
        persistPhotoDataUrl(input, output, draftForm);
      })
      .catch(function () {
        if (file.size > PHOTO_MAX_BYTES) {
          input.value = "";
          showPhotoPreview(input, "");
          photoStatus(input, "No se pudo optimizar y supera 3 MB. Elige otra foto.");
          clearFormDraftPhoto(draftForm);
          if (input.dataset) {
            delete input.dataset.draftPhotoDataUrl;
          }
          saveFormDraft(draftForm);
          return;
        }
        if (!input.files || !input.files[0]) {
          assignPhotoInputFile(input, file);
        }
        var fallbackUrl = window.URL.createObjectURL(file);
        showPhotoPreview(input, fallbackUrl);
        input.dataset.previewObjectUrl = fallbackUrl;
        photoStatus(
          input,
          "Se usará la foto original (" + Math.max(1, Math.round(file.size / 1024)) + " KB)."
        );
        saveFormDraft(draftForm);
      });
    input._photoProcessing = processing;
    processing.then(
      function () {
        if (input._photoProcessing === processing) {
          input._photoProcessing = null;
        }
      },
      function () {
        if (input._photoProcessing === processing) {
          input._photoProcessing = null;
        }
      }
    );
    return processing;
  }

  var cameraState = null;

  function stopCameraStream() {
    if (!cameraState || !cameraState.stream) {
      return;
    }
    var tracks =
      typeof cameraState.stream.getTracks === "function"
        ? cameraState.stream.getTracks()
        : [];
    for (var i = 0; i < tracks.length; i += 1) {
      try {
        tracks[i].stop();
      } catch (error) {
        /* La pista ya estaba detenida. */
      }
    }
    cameraState.stream = null;
  }

  function fallbackToNativeCamera(input) {
    input.setAttribute("capture", "environment");
    try {
      input.click();
    } catch (error) {
      photoStatus(input, "No se pudo abrir la cámara. Usa Galería.");
    }
  }

  function openCameraCapture(input) {
    var dialog = document.getElementById("camera-dialog");
    var video = dialog ? dialog.querySelector("[data-camera-video]") : null;
    if (
      !dialog ||
      !video ||
      typeof dialog.showModal !== "function" ||
      !navigator.mediaDevices ||
      typeof navigator.mediaDevices.getUserMedia !== "function"
    ) {
      return false;
    }
    var status = dialog.querySelector("[data-camera-status]");
    var capture = dialog.querySelector("[data-camera-capture]");
    stopCameraStream();
    var state = {
      input: input,
      stream: null,
      dialog: dialog,
      video: video,
      status: status,
      capture: capture,
      busy: false,
    };
    cameraState = state;
    if (status) {
      status.textContent = "Solicitando permiso para usar la cámara…";
    }
    if (capture) {
      capture.disabled = true;
    }
    try {
      video.pause();
    } catch (error) {
      /* El video aún no estaba reproduciendo. */
    }
    video.srcObject = null;
    if (!dialog.open) {
      dialog.showModal();
    }

    var request;
    try {
      request = navigator.mediaDevices.getUserMedia({
        audio: false,
        video: {
          facingMode: { ideal: "environment" },
          width: { ideal: 1920 },
          height: { ideal: 1080 },
        },
      });
    } catch (error) {
      if (dialog.open) {
        dialog.close();
      }
      fallbackToNativeCamera(input);
      return true;
    }
    request.then(
      function (stream) {
        if (cameraState !== state || !dialog.open) {
          var tracks =
            typeof stream.getTracks === "function" ? stream.getTracks() : [];
          for (var i = 0; i < tracks.length; i += 1) {
            try {
              tracks[i].stop();
            } catch (error) {
              /* La pista ya estaba detenida. */
            }
          }
          return;
        }
        state.stream = stream;
        video.srcObject = stream;
        video.muted = true;
        video.setAttribute("playsinline", "");
        video.setAttribute("autoplay", "");
        var playing = video.play();
        if (playing && typeof playing.catch === "function") {
          playing.catch(function () {});
        }
        if (status) {
          status.textContent = "Encuadra el animal y pulsa Capturar foto.";
        }
        if (capture) {
          capture.disabled = false;
        }
      },
      function () {
        if (cameraState !== state) {
          return;
        }
        stopCameraStream();
        state.busy = true;
        if (capture) {
          capture.disabled = true;
        }
        if (status) {
          status.textContent =
            "No se pudo abrir la cámara aquí. Toca «Usar cámara del sistema» o revisa el permiso de cámara del navegador.";
        }
      }
    );
    return true;
  }

  function captureCameraFrame() {
    var state = cameraState;
    if (!state || state.busy || !state.dialog || !state.dialog.open) {
      return;
    }
    var video = state.video;
    if (!video.videoWidth || !video.videoHeight) {
      if (state.status) {
        state.status.textContent = "La cámara aún está iniciando. Inténtalo de nuevo.";
      }
      return;
    }
    state.busy = true;
    if (state.capture) {
      state.capture.disabled = true;
    }
    var maxSide = 1280;
    var scale = Math.min(
      1,
      maxSide / Math.max(video.videoWidth, video.videoHeight)
    );
    var canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(video.videoWidth * scale));
    canvas.height = Math.max(1, Math.round(video.videoHeight * scale));
    var ctx = canvas.getContext("2d");
    if (!ctx) {
      state.busy = false;
      if (state.capture) {
        state.capture.disabled = false;
      }
      if (state.status) {
        state.status.textContent =
          "Este navegador no permite capturar la foto aquí. Usa Galería.";
      }
      return;
    }
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(video, 0, 0, canvas.width, canvas.height);

    var dataUrl = "";
    try {
      dataUrl = canvas.toDataURL("image/jpeg", 0.78);
    } catch (error) {
      dataUrl = "";
    }
    var blob = photoBlobFromDataUrl(dataUrl);
    if (!blob) {
      state.busy = false;
      if (state.capture) {
        state.capture.disabled = false;
      }
      if (state.status) {
        state.status.textContent =
          "No se pudo capturar la foto. Prueba con «Usar cámara del sistema».";
      }
      return;
    }
    var file;
    try {
      file = new File([blob], "camara-" + Date.now() + ".jpg", {
        type: "image/jpeg",
      });
    } catch (error) {
      file = blob;
    }
    var input = state.input;
    var draftForm = input ? input.closest("form") : null;
    if (input) {
      if (!input.dataset) {
        input.dataset = {};
      }
      input.dataset.draftPhotoDataUrl = dataUrl;
      /* Se guarda de forma síncrona antes de cualquier recarga del navegador. */
      saveFormDraft(draftForm, dataUrl);
      assignPhotoInputFile(input, file);
    }
    if (state.dialog && state.dialog.open) {
      state.dialog.close();
    }
    if (!input) {
      return;
    }
    processPhotoFile(input, file);
  }

  function setupCameraDialog() {
    var dialog = document.getElementById("camera-dialog");
    if (!dialog) {
      return;
    }
    var close = dialog.querySelector("[data-camera-close]");
    var capture = dialog.querySelector("[data-camera-capture]");
    var nativeButton = dialog.querySelector("[data-camera-native]");
    if (close) {
      close.addEventListener("click", function () {
        dialog.close();
      });
    }
    if (capture) {
      capture.addEventListener("click", captureCameraFrame);
    }
    if (nativeButton) {
      nativeButton.addEventListener("click", function () {
        var input = cameraState && cameraState.input;
        if (dialog.open) {
          dialog.close();
        }
        if (input) {
          fallbackToNativeCamera(input);
        }
      });
    }
    dialog.addEventListener("click", function (event) {
      if (event.target === dialog) {
        dialog.close();
      }
    });
    dialog.addEventListener("close", function () {
      stopCameraStream();
      var video = dialog.querySelector("[data-camera-video]");
      if (video) {
        video.srcObject = null;
      }
      cameraState = null;
    });
    document.addEventListener("visibilitychange", function () {
      if (document.hidden && dialog.open) {
        dialog.close();
      }
    });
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
            if (openCameraCapture(input)) {
              return;
            }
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
          var nativeForm = input.closest("form");
          clearFormDraftPhoto(nativeForm);
          if (input.dataset) {
            delete input.dataset.draftPhotoDataUrl;
          }
          processPhotoFile(input, file);
        });
      })(inputs[i]);
    }
  }

  /* Formulario de compras: líneas dinámicas, presentaciones y totales. */
  function readSupplyCatalog() {
    var node = document.getElementById("catalogo-insumos");
    if (!node) {
      return [];
    }
    var raw = node.getAttribute("data-supply-catalog") || "";
    if (!raw) {
      return [];
    }
    try {
      var parsed = JSON.parse(raw);
      return Array.isArray(parsed) ? parsed : [];
    } catch (error) {
      return [];
    }
  }

  function setupPurchaseForm() {
    var form = document.querySelector("[data-purchase-form]");
    if (!form) {
      return;
    }
    var catalog = readSupplyCatalog();
    var byId = {};
    for (var c = 0; c < catalog.length; c += 1) {
      byId[String(catalog[c].id)] = catalog[c];
    }
    var container = form.querySelector("[data-purchase-lines]");
    var template = document.getElementById("purchase-line-template");
    var addButton = form.querySelector("[data-add-line]");
    var totalInput = form.querySelector("[data-purchase-total]");
    var totalHint = form.querySelector("[data-total-hint]");
    var sumEl = form.querySelector("[data-lines-sum]");
    if (!container) {
      return;
    }

    function parseAmount(value) {
      var text = (value || "").toString().trim();
      if (!text) {
        return null;
      }
      if (text.indexOf(",") !== -1 && text.indexOf(".") !== -1) {
        text = text.replace(/\./g, "").replace(",", ".");
      } else if (text.indexOf(",") !== -1) {
        text = text.replace(",", ".");
      } else if (/^\d{1,3}(\.\d{3})+$/.test(text)) {
        text = text.replace(/\./g, "");
      }
      var number = Number(text);
      if (!isFinite(number) || number < 0) {
        return null;
      }
      return number;
    }

    function formatMoney(value) {
      var number = isFinite(value) ? value : 0;
      try {
        return number.toLocaleString("es-CO", {
          minimumFractionDigits: 2,
          maximumFractionDigits: 2,
        });
      } catch (error) {
        return number.toFixed(2).replace(".", ",");
      }
    }

    function formatQty(value) {
      var number = isFinite(value) ? value : 0;
      var text = number.toFixed(3).replace(/0+$/, "").replace(/\.$/, "");
      return (text || "0").replace(".", ",");
    }

    function lineParts(line) {
      var supplySelect = line.querySelector("[data-line-supply]");
      var presentationSelect = line.querySelector("[data-line-presentation]");
      var isNew = supplySelect && supplySelect.value === "__new__";
      var supply = !isNew && supplySelect ? byId[supplySelect.value] : null;
      var factor = 1;
      var presentationName = "";
      var unit = "";
      if (isNew) {
        var unitSelect = line.querySelector("[data-line-new-unit]");
        unit = unitSelect ? unitSelect.value : "";
      } else if (supply) {
        unit = supply.unit;
        if (presentationSelect && presentationSelect.value) {
          var list = supply.presentations || [];
          for (var i = 0; i < list.length; i += 1) {
            if (String(list[i].id) === String(presentationSelect.value)) {
              factor = Number(list[i].factor) || 1;
              presentationName = list[i].name;
              break;
            }
          }
        }
      }
      return {
        supplySelect: supplySelect,
        presentationSelect: presentationSelect,
        isNew: isNew,
        supply: supply,
        factor: factor,
        presentationName: presentationName,
        unit: unit,
      };
    }

    function updateTotals() {
      var lines = container.querySelectorAll("[data-line]");
      var sum = 0;
      for (var i = 0; i < lines.length; i += 1) {
        sum += Number(lines[i].dataset.subtotal || 0);
      }
      if (sumEl) {
        sumEl.textContent = formatMoney(sum);
      }
      if (!totalInput || !totalHint) {
        return;
      }
      var raw = totalInput.value.trim();
      totalHint.classList.remove("field-help--error", "field-help--ok");
      if (!raw) {
        totalHint.textContent =
          "Si lo dejas vacío se usará la suma de las líneas: " + formatMoney(sum) + ".";
        return;
      }
      var declared = parseAmount(raw);
      if (declared === null) {
        totalHint.textContent = "Escribe un total válido o déjalo vacío.";
        totalHint.classList.add("field-help--error");
        return;
      }
      if (Math.abs(declared - sum) > 0.009) {
        totalHint.textContent =
          "La suma de las líneas (" +
          formatMoney(sum) +
          ") no coincide con el total de la factura (" +
          formatMoney(declared) +
          "). Se avisará al guardar.";
        totalHint.classList.add("field-help--error");
        return;
      }
      totalHint.textContent = "El total coincide con la suma de las líneas.";
      totalHint.classList.add("field-help--ok");
    }

    function updateLine(line) {
      var parts = lineParts(line);
      var qtyInput = line.querySelector("[data-line-quantity]");
      var costInput = line.querySelector("[data-line-cost]");
      var subtotalEl = line.querySelector("[data-line-subtotal]");
      var baseEl = line.querySelector("[data-line-base]");
      var quantityLabel = line.querySelector("[data-line-quantity-label]");
      var costLabel = line.querySelector("[data-line-cost-label]");
      var quantity = parseAmount(qtyInput ? qtyInput.value : "");
      var cost = parseAmount(costInput ? costInput.value : "");
      var subtotal = quantity !== null && cost !== null ? cost : 0;
      if (quantityLabel && quantityLabel.firstChild) {
        quantityLabel.firstChild.nodeValue = parts.presentationName
          ? "Cantidad de " + parts.presentationName + " "
          : "Cantidad (" + (parts.unit || "unidades") + ") ";
      }
      if (costLabel && costLabel.firstChild) {
        costLabel.firstChild.nodeValue = "Costo total de esta compra ";
      }
      if (subtotalEl) {
        subtotalEl.textContent = formatMoney(subtotal);
      }
      line.dataset.subtotal = subtotal ? String(subtotal) : "";
      if (baseEl) {
        if (quantity !== null && quantity > 0 && parts.unit) {
          var baseQty = quantity * parts.factor;
          var text = "Equivale a " + formatQty(baseQty) + " " + parts.unit;
          if (parts.factor !== 1) {
            text +=
              " · " +
              (parts.presentationName ? parts.presentationName : "presentación");
          }
          if (baseQty > 0 && cost !== null) {
            text += " · costo por " + parts.unit + ": " + formatMoney(subtotal / baseQty);
          }
          baseEl.textContent = text;
        } else {
          baseEl.textContent = "";
        }
      }
      updateTotals();
    }

    function populatePresentations(line, keepValue) {
      var parts = lineParts(line);
      var select = parts.presentationSelect;
      if (!select) {
        return;
      }
      var supply = parts.supply;
      var previous = keepValue !== undefined ? String(keepValue || "") : select.value;
      select.innerHTML = "";
      var baseOption = document.createElement("option");
      baseOption.value = "";
      baseOption.textContent = supply
        ? "Unidad base (× 1 " + supply.unit + ")"
        : "Unidad base (× 1)";
      select.appendChild(baseOption);
      var matched = "";
      if (supply && supply.presentations) {
        for (var i = 0; i < supply.presentations.length; i += 1) {
          var item = supply.presentations[i];
          var option = document.createElement("option");
          option.value = String(item.id);
          option.textContent =
            item.name + " (× " + item.factor + " " + supply.unit + ")";
          select.appendChild(option);
          if (String(item.id) === previous) {
            matched = String(item.id);
          }
        }
      }
      select.value = matched;
    }

    function syncLine(line, forcePresentations) {
      var parts = lineParts(line);
      var wrap = line.querySelector("[data-line-presentation-wrap]");
      var newBlocks = line.querySelectorAll("[data-line-new]");
      for (var i = 0; i < newBlocks.length; i += 1) {
        newBlocks[i].hidden = !parts.isNew;
      }
      if (wrap) {
        wrap.hidden = parts.isNew;
      }
      if (!parts.isNew && (forcePresentations || !parts.presentationSelect.dataset.populated)) {
        populatePresentations(line);
        if (parts.presentationSelect) {
          parts.presentationSelect.dataset.populated = "1";
        }
      }
      if (parts.isNew && parts.presentationSelect) {
        parts.presentationSelect.value = "";
        parts.presentationSelect.dataset.populated = "";
      }
      updateLine(line);
    }

    function bindLine(line) {
      var supplySelect = line.querySelector("[data-line-supply]");
      var presentationSelect = line.querySelector("[data-line-presentation]");
      var qtyInput = line.querySelector("[data-line-quantity]");
      var costInput = line.querySelector("[data-line-cost]");
      var unitSelect = line.querySelector("[data-line-new-unit]");
      var removeButton = line.querySelector("[data-remove-line]");
      if (supplySelect) {
        supplySelect.addEventListener("change", function () {
          if (presentationSelect) {
            presentationSelect.dataset.populated = "";
          }
          syncLine(line, true);
        });
      }
      if (presentationSelect) {
        presentationSelect.addEventListener("change", function () {
          updateLine(line);
        });
      }
      if (unitSelect) {
        unitSelect.addEventListener("change", function () {
          updateLine(line);
        });
      }
      if (qtyInput) {
        qtyInput.addEventListener("input", function () {
          updateLine(line);
        });
      }
      if (costInput) {
        costInput.addEventListener("input", function () {
          updateLine(line);
        });
      }
      if (removeButton) {
        removeButton.addEventListener("click", function () {
          var all = container.querySelectorAll("[data-line]");
          if (all.length > 1) {
            line.parentNode.removeChild(line);
            updateTotals();
            return;
          }
          if (supplySelect) {
            supplySelect.value = "";
          }
          if (presentationSelect) {
            presentationSelect.dataset.populated = "";
          }
          if (qtyInput) {
            qtyInput.value = "";
          }
          if (costInput) {
            costInput.value = "";
          }
          var newName = line.querySelector('input[name="line_new_name"]');
          if (newName) {
            newName.value = "";
          }
          syncLine(line, true);
        });
      }
    }

    var existing = container.querySelectorAll("[data-line]");
    for (var i = 0; i < existing.length; i += 1) {
      bindLine(existing[i]);
      syncLine(existing[i], true);
    }

    if (addButton && template) {
      addButton.addEventListener("click", function () {
        var fragment = template.content.cloneNode(true);
        var line = fragment.querySelector("[data-line]");
        container.appendChild(fragment);
        bindLine(line);
        syncLine(line, true);
        var first = line.querySelector("[data-line-supply]");
        if (first) {
          first.focus();
        }
      });
    }
    if (totalInput) {
      totalInput.addEventListener("input", updateTotals);
    }
    updateTotals();
  }

  function setupSupplyDoseFields() {
    var section = document.querySelector("[data-supply-dose-fields]");
    var category = document.getElementById("insumo-category");
    var unit = document.getElementById("insumo-unit");
    if (!section || !category || !unit) {
      return;
    }
    function refresh() {
      section.hidden = category.value !== "Medicina" || (unit.value !== "ml" && unit.value !== "L");
    }
    category.addEventListener("change", refresh);
    unit.addEventListener("change", refresh);
    refresh();
  }

  function setupDoseCreateDialog() {
    var dialog = document.querySelector("[data-dose-create-dialog]");
    if (!dialog) {
      return;
    }
    var openButton = document.querySelector("[data-dose-modal-open]");
    var closeButtons = dialog.querySelectorAll("[data-dose-modal-close]");
    var search = dialog.querySelector("[data-dose-supply-search]");
    var select = dialog.querySelector("[data-dose-supply-select]");
    var noResults = dialog.querySelector("[data-dose-no-results]");
    if (openButton) {
      openButton.addEventListener("click", function () {
        dialog.showModal();
        if (search) {
          search.focus();
        }
      });
    }
    for (var i = 0; i < closeButtons.length; i += 1) {
      closeButtons[i].addEventListener("click", function () {
        dialog.close();
      });
    }
    if (search && select) {
      search.addEventListener("input", function () {
        var query = normalizeProductKey(search.value);
        var matches = 0;
        var options = select.querySelectorAll("option");
        for (var j = 1; j < options.length; j += 1) {
          var matchesQuery = !query || normalizeProductKey(options[j].textContent).indexOf(query) !== -1;
          options[j].hidden = !matchesQuery;
          if (matchesQuery) {
            matches += 1;
          } else if (select.value === options[j].value) {
            select.value = "";
          }
        }
        if (noResults) {
          noResults.hidden = matches > 0;
        }
      });
    }
    if (dialog.hasAttribute("data-dose-open-on-load")) {
      dialog.showModal();
      if (search) {
        search.focus();
      }
    }
  }

  function setupPhotoDialog() {
    var dialog = document.getElementById("photo-dialog");
    if (!dialog || typeof dialog.showModal !== "function") {
      return;
    }
    var img = dialog.querySelector("[data-photo-dialog-img]");
    var viewport = dialog.querySelector("[data-photo-dialog-viewport]");
    var caption = dialog.querySelector("[data-photo-dialog-caption]");
    var link = dialog.querySelector("[data-photo-dialog-link]");
    var zoomOut = dialog.querySelector("[data-photo-zoom-out]");
    var zoomIn = dialog.querySelector("[data-photo-zoom-in]");
    var zoomReset = dialog.querySelector("[data-photo-zoom-reset]");
    var zoomLevel = dialog.querySelector("[data-photo-zoom-level]");
    var zoom = 1;
    var maxZoom = 4;

    function updateZoom() {
      if (!img || !viewport || !img.naturalWidth || !img.naturalHeight) {
        return;
      }
      var availableWidth = Math.max(120, viewport.clientWidth - 16);
      var availableHeight = Math.max(120, viewport.clientHeight - 16);
      var fit = Math.min(
        availableWidth / img.naturalWidth,
        availableHeight / img.naturalHeight,
        1
      );
      var fitWidth = img.naturalWidth * fit;
      img.style.width = Math.round(fitWidth * zoom) + "px";
      if (zoomLevel) {
        zoomLevel.textContent = Math.round(zoom * 100) + "%";
      }
      if (zoomOut) {
        zoomOut.disabled = zoom <= 1;
      }
      if (zoomIn) {
        zoomIn.disabled = zoom >= maxZoom;
      }
      img.style.cursor = zoom > 1 ? "zoom-out" : "zoom-in";
    }

    function setZoom(nextZoom) {
      if (!img || !viewport || !img.naturalWidth) {
        return;
      }
      var focalX = (viewport.scrollLeft + viewport.clientWidth / 2) / Math.max(1, img.offsetWidth);
      var focalY = (viewport.scrollTop + viewport.clientHeight / 2) / Math.max(1, img.offsetHeight);
      zoom = Math.max(1, Math.min(maxZoom, nextZoom));
      updateZoom();
      viewport.scrollLeft = Math.max(0, focalX * img.offsetWidth - viewport.clientWidth / 2);
      viewport.scrollTop = Math.max(0, focalY * img.offsetHeight - viewport.clientHeight / 2);
    }

    function resetZoom() {
      zoom = 1;
      updateZoom();
      if (viewport) {
        viewport.scrollLeft = 0;
        viewport.scrollTop = 0;
      }
    }

    document.addEventListener("click", function (event) {
      var target = event.target;
      var trigger = target && target.closest ? target.closest("[data-photo-open]") : null;
      if (!trigger) {
        return;
      }
      var url =
        trigger.getAttribute("href") ||
        trigger.currentSrc ||
        trigger.getAttribute("src") ||
        "";
      if (!url || !img) {
        return;
      }
      event.preventDefault();
      var text =
        trigger.getAttribute("data-caption") ||
        trigger.getAttribute("alt") ||
        "Foto ampliada";
      zoom = 1;
      img.src = url;
      img.alt = text;
      if (caption) {
        caption.textContent = text;
      }
      if (link) {
        link.href = url;
      }
      dialog.showModal();
      if (img.complete) {
        updateZoom();
      }
    });

    if (img) {
      img.addEventListener("load", updateZoom);
      img.addEventListener("dblclick", function () {
        setZoom(zoom > 1 ? 1 : 2);
      });
    }
    if (zoomOut) {
      zoomOut.addEventListener("click", function () {
        setZoom(zoom - 0.25);
      });
    }
    if (zoomIn) {
      zoomIn.addEventListener("click", function () {
        setZoom(zoom + 0.25);
      });
    }
    if (zoomReset) {
      zoomReset.addEventListener("click", resetZoom);
    }
    dialog.addEventListener("keydown", function (event) {
      if (event.key === "+" || event.key === "=") {
        event.preventDefault();
        setZoom(zoom + 0.25);
      } else if (event.key === "-") {
        event.preventDefault();
        setZoom(zoom - 0.25);
      } else if (event.key === "0") {
        event.preventDefault();
        resetZoom();
      }
    });

    dialog.addEventListener("click", function (event) {
      if (event.target === dialog) {
        dialog.close();
      }
    });
    dialog.addEventListener("close", function () {
      if (img) {
        img.removeAttribute("src");
        img.style.removeProperty("width");
      }
      resetZoom();
    });
    window.addEventListener("resize", function () {
      if (dialog.open) {
        updateZoom();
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
    setupVaccineRows();
    setupDoseSuggestions();
    setupQuickSubmit();
    setupNotices();
    setupConfirmations();
    setupRecordDialogs();
    setupLiveSearch();
    setupPendingSearch();
    setupPhotoPickers();
    setupCameraDialog();
    setupPhotoDialog();
    setupPurchaseForm();
    setupSupplyDoseFields();
    setupDoseCreateDialog();
    setupCharts();
  }

  function boot() {
    var offline = window.ManantialOffline;
    var ready =
      offline && offline.ready && typeof offline.ready.then === "function"
        ? offline.ready
        : Promise.resolve();
    ready.then(init, init);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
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
