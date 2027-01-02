/* El Manantial · Pastos: líneas de aplicación, cálculo de costos, pica y gráficas. */
(function () {
  "use strict";

  function parseNumber(value) {
    var text = (value || "").toString().trim();
    if (!text) {
      return null;
    }
    if (text.indexOf(",") !== -1 && text.indexOf(".") !== -1) {
      text = text.replace(/\./g, "").replace(",", ".");
    } else if (text.indexOf(",") !== -1) {
      text = text.replace(",", ".");
    }
    var number = Number(text);
    if (!isFinite(number)) {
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
    var text = number.toFixed(4).replace(/0+$/, "").replace(/\.$/, "");
    return (text || "0").replace(".", ",");
  }

  function readCatalog() {
    var node = document.getElementById("pasture-catalog");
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

  function catalogMap(catalog) {
    var map = {};
    for (var i = 0; i < catalog.length; i += 1) {
      map[String(catalog[i].id)] = catalog[i];
    }
    return map;
  }

  /* ---------------------------------------------------------------------
   * Aplicaciones de insumos
   * ------------------------------------------------------------------- */
  function setupApplicationForm() {
    var form = document.querySelector("[data-pasture-application-form]");
    if (!form) {
      return;
    }
    var catalog = readCatalog();
    var byId = catalogMap(catalog);
    var container = form.querySelector("[data-pasture-lines]");
    var template = document.getElementById("pasture-application-line-template");
    var addButton = form.querySelector("[data-add-line]");
    var counter = 0;
    if (!container) {
      return;
    }

    function lineParts(line) {
      var supplySelect = line.querySelector("[data-line-supply]");
      var presentationSelect = line.querySelector("[data-line-presentation]");
      var supply = supplySelect ? byId[supplySelect.value] : null;
      var factor = 1;
      var presentationName = "";
      var presentationId = presentationSelect ? presentationSelect.value : "";
      if (supply && supply.presentations && presentationId) {
        for (var i = 0; i < supply.presentations.length; i += 1) {
          var p = supply.presentations[i];
          if (String(p.id) === String(presentationId)) {
            factor = Number(p.factor) || 1;
            presentationName = p.name;
            break;
          }
        }
      }
      return {
        supplySelect: supplySelect,
        presentationSelect: presentationSelect,
        supply: supply,
        factor: factor,
        presentationName: presentationName,
        unit: supply ? supply.unit : "",
      };
    }

    function positiveNumber(value) {
      if (value === null || value === undefined || value === "") {
        return null;
      }
      var number = Number(value);
      return isFinite(number) && number > 0 ? number : null;
    }

    function autoCost(supply) {
      if (!supply) {
        return { value: null, source: "" };
      }
      var avg = positiveNumber(supply.avg_cost);
      if (avg !== null) {
        return { value: avg, source: "promedio" };
      }
      var reference = positiveNumber(supply.reference_cost);
      if (reference !== null) {
        return { value: reference, source: "referencial" };
      }
      return { value: null, source: "" };
    }

    function populatePresentations(line, keepValue) {
      var parts = lineParts(line);
      var select = parts.presentationSelect;
      if (!select) {
        return;
      }
      var previous = keepValue !== undefined ? String(keepValue || "") : select.value;
      select.innerHTML = "";
      var baseOption = document.createElement("option");
      baseOption.value = "";
      baseOption.textContent = parts.supply
        ? "Unidad base (× 1 " + parts.supply.unit + ")"
        : "Unidad base (× 1)";
      select.appendChild(baseOption);
      var matched = "";
      if (parts.supply && parts.supply.presentations) {
        for (var i = 0; i < parts.supply.presentations.length; i += 1) {
          var p = parts.supply.presentations[i];
          var option = document.createElement("option");
          option.value = String(p.id);
          option.textContent =
            p.name + " (× " + p.factor + " " + parts.supply.unit + ")";
          select.appendChild(option);
          if (String(p.id) === previous) {
            matched = String(p.id);
          }
        }
      }
      select.value = matched;
    }

    function updateLine(line) {
      var parts = lineParts(line);
      var qtyInput = line.querySelector("[data-line-quantity]");
      var costInput = line.querySelector("[data-line-cost]");
      var reasonInput = line.querySelector('input[name="line_override_reason"]');
      var quantityLabel = line.querySelector("[data-line-quantity-label]");
      var costLabel = line.querySelector("[data-line-cost-label]");
      var helpEl = line.querySelector("[data-line-cost-help]");
      var baseEl = line.querySelector("[data-line-base]");
      var totalEl = line.querySelector("[data-line-total]");

      var quantity = parseNumber(qtyInput ? qtyInput.value : "");
      var overrideCost = parseNumber(costInput ? costInput.value : "");
      var auto = autoCost(parts.supply);
      var cost = overrideCost !== null ? overrideCost : auto.value;
      var baseQuantity = quantity !== null ? quantity * parts.factor : null;
      var total = baseQuantity !== null && cost !== null ? baseQuantity * cost : null;

      if (quantityLabel && quantityLabel.firstChild) {
        var qtyText = "Cantidad";
        if (parts.unit) {
          qtyText += parts.presentationName
            ? " de " + parts.presentationName + " "
            : " (" + parts.unit + ") ";
        }
        quantityLabel.firstChild.nodeValue = qtyText;
      }
      if (costLabel && costLabel.firstChild) {
        costLabel.firstChild.nodeValue = "Costo manual por " + (parts.unit || "unidad base") + " ";
      }
      if (helpEl) {
        if (!parts.supply) {
          helpEl.textContent = "Elige un insumo para ver su costo actual.";
        } else if (overrideCost !== null) {
          helpEl.textContent = "Se usará el costo manual indicado.";
        } else if (auto.source === "promedio") {
          helpEl.textContent =
            "Costo promedio actual: " + formatMoney(auto.value) + " por " + parts.unit + ".";
        } else if (auto.source === "referencial") {
          helpEl.textContent =
            "Sin promedio de stock: se usa la última compra (" +
            formatMoney(auto.value) +
            " por " +
            parts.unit +
            ").";
        } else {
          helpEl.textContent =
            "Sin costo disponible: escribe un costo manual y su motivo.";
        }
      }
      if (costInput) {
        costInput.required = Boolean(parts.supply && auto.value === null && overrideCost === null);
      }
      if (reasonInput) {
        var needsReason = Boolean(costInput && costInput.value.trim() !== "");
        reasonInput.required = needsReason;
      }
      if (baseEl) {
        if (baseQuantity !== null && parts.unit) {
          var text = formatQty(baseQuantity) + " " + parts.unit;
          if (parts.factor !== 1) {
            text += " (" + formatQty(parts.factor) + " " + parts.unit + "/" + (parts.presentationName || "presentación") + ")";
          }
          baseEl.textContent = text;
        } else {
          baseEl.textContent = "—";
        }
      }
      if (totalEl) {
        totalEl.textContent = total !== null ? formatMoney(total) : "—";
      }
    }

    function bindLine(line) {
      var supplySelect = line.querySelector("[data-line-supply]");
      var presentationSelect = line.querySelector("[data-line-presentation]");
      var qtyInput = line.querySelector("[data-line-quantity]");
      var costInput = line.querySelector("[data-line-cost]");
      var reasonInput = line.querySelector('input[name="line_override_reason"]');
      var removeButton = line.querySelector("[data-remove-line]");
      if (supplySelect) {
        supplySelect.addEventListener("change", function () {
          populatePresentations(line, "");
          updateLine(line);
        });
      }
      if (presentationSelect) {
        presentationSelect.addEventListener("change", function () {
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
      if (reasonInput) {
        reasonInput.addEventListener("input", function () {
          if (costInput && costInput.value.trim() === "") {
            reasonInput.required = false;
          }
        });
      }
      if (removeButton) {
        removeButton.addEventListener("click", function () {
          var all = container.querySelectorAll("[data-line]");
          if (all.length > 1) {
            line.parentNode.removeChild(line);
            return;
          }
          if (supplySelect) {
            supplySelect.value = "";
          }
          if (qtyInput) {
            qtyInput.value = "";
          }
          if (costInput) {
            costInput.value = "";
          }
          if (reasonInput) {
            reasonInput.value = "";
            reasonInput.required = false;
          }
          populatePresentations(line, "");
          updateLine(line);
        });
      }
    }

    function renumber(line) {
      var nodes = line.querySelectorAll('[id*="__IDX__"], label[for*="__IDX__"]');
      for (var i = 0; i < nodes.length; i += 1) {
        var node = nodes[i];
        if (node.id) {
          node.id = node.id.replace("__IDX__", String(counter));
        }
        if (node.htmlFor) {
          node.htmlFor = node.htmlFor.replace("__IDX__", String(counter));
        }
        var forAttr = node.getAttribute("for");
        if (forAttr) {
          node.setAttribute("for", forAttr.replace("__IDX__", String(counter)));
        }
      }
      counter += 1;
    }

    var existing = container.querySelectorAll("[data-line]");
    for (var i = 0; i < existing.length; i += 1) {
      renumber(existing[i]);
      bindLine(existing[i]);
      populatePresentations(existing[i], existing[i].querySelector("[data-line-presentation]").value);
      updateLine(existing[i]);
    }

    if (addButton && template) {
      addButton.addEventListener("click", function () {
        var fragment = template.content.cloneNode(true);
        var line = fragment.querySelector("[data-line]");
        container.appendChild(fragment);
        renumber(line);
        bindLine(line);
        populatePresentations(line, "");
        updateLine(line);
        var first = line.querySelector("[data-line-supply]");
        if (first) {
          first.focus();
        }
      });
    }
  }

  /* ---------------------------------------------------------------------
   * Pica pasto
   * ------------------------------------------------------------------- */
  function setupPicaForm() {
    var form = document.querySelector("[data-pica-form]");
    if (!form) {
      return;
    }
    var catalog = readCatalog();
    var byId = catalogMap(catalog);
    var originSelect = form.querySelector("[data-pica-origin]");
    var directBlock = form.querySelector("[data-pica-direct]");
    var stockBlock = form.querySelector("[data-pica-stock]");
    var supplySelect = form.querySelector("[data-pica-supply]");
    var quantityInput = form.querySelector("[data-pica-quantity]");
    var unitCostInput = form.querySelector("[data-pica-unit-cost]");
    var helpEl = form.querySelector("[data-pica-cost-help]");
    var computedEl = form.querySelector("[data-pica-computed]");

    function refreshOrigin() {
      var origin = originSelect ? originSelect.value : "directo";
      if (directBlock) {
        directBlock.hidden = origin !== "directo";
      }
      if (stockBlock) {
        stockBlock.hidden = origin !== "stock";
      }
    }

    function selectedSupply() {
      if (!supplySelect) {
        return null;
      }
      return byId[supplySelect.value] || null;
    }

    function refreshStock() {
      var supply = selectedSupply();
      var option = supplySelect && supplySelect.selectedOptions ? supplySelect.selectedOptions[0] : null;
      var stock = option && option.dataset.stock !== undefined ? Number(option.dataset.stock) : null;
      var catalogCost = null;
      if (supply) {
        if (supply.avg_cost !== null && supply.avg_cost !== undefined && Number(supply.avg_cost) > 0) {
          catalogCost = Number(supply.avg_cost);
        } else if (
          supply.reference_cost !== null &&
          supply.reference_cost !== undefined &&
          Number(supply.reference_cost) > 0
        ) {
          catalogCost = Number(supply.reference_cost);
        }
      }
      var override = parseNumber(unitCostInput ? unitCostInput.value : "");
      if (override !== null && override <= 0) {
        override = null;
      }
      var cost = override !== null ? override : catalogCost;
      var qty = parseNumber(quantityInput ? quantityInput.value : "");
      if (helpEl) {
        if (!supply) {
          helpEl.textContent =
            "Elige un insumo. Se usa el costo promedio actual del stock o la última compra.";
        } else if (override !== null) {
          helpEl.textContent = "Se usará el costo unitario manual indicado.";
        } else if (catalogCost !== null) {
          helpEl.textContent =
            "Costo actual: " + formatMoney(catalogCost) + " por " + supply.unit + ".";
        } else {
          helpEl.textContent =
            "Este insumo no tiene costo promedio ni compras: escribe un costo unitario manual.";
        }
        if (stock !== null) {
          helpEl.textContent += " Stock disponible: " + formatQty(stock) + ".";
        }
      }
      if (computedEl) {
        if (qty !== null && cost !== null) {
          computedEl.textContent = formatMoney(qty * cost);
        } else {
          computedEl.textContent = "0,00";
        }
      }
    }

    if (originSelect) {
      originSelect.addEventListener("change", refreshOrigin);
    }
    if (supplySelect) {
      supplySelect.addEventListener("change", refreshStock);
    }
    if (quantityInput) {
      quantityInput.addEventListener("input", refreshStock);
    }
    if (unitCostInput) {
      unitCostInput.addEventListener("input", refreshStock);
    }
    refreshOrigin();
    refreshStock();
  }

  /* ---------------------------------------------------------------------
   * Impresión y gráfica de reportes
   * ------------------------------------------------------------------- */
  function setupPrint() {
    var buttons = document.querySelectorAll("[data-print-report]");
    for (var i = 0; i < buttons.length; i += 1) {
      buttons[i].addEventListener("click", function () {
        window.print();
      });
    }
  }

  function setupCycleChart() {
    var canvas = document.getElementById("pastureCycleChart");
    if (!canvas || typeof window.Chart === "undefined") {
      return;
    }
    var rows;
    try {
      rows = JSON.parse(canvas.dataset.chart || "[]");
    } catch (error) {
      return;
    }
    if (!Array.isArray(rows) || rows.length === 0) {
      return;
    }
    rows = rows.slice().reverse();
    var styles = window.getComputedStyle(document.documentElement);
    var aqua = (styles.getPropertyValue("--aqua") || "#0e7582").trim();
    var amber = (styles.getPropertyValue("--amber") || "#b7701b").trim();
    var ink = (styles.getPropertyValue("--ink") || "#0f2b32").trim();
    var muted = (styles.getPropertyValue("--muted") || "#5a757b").trim();
    var grid = "rgba(15, 43, 50, 0.10)";
    var labels = rows.map(function (row) {
      return (row.lot_name || "") + " · " + (row.cut_date || "");
    });
    var kgs = rows.map(function (row) {
      return Number(row.kg) || 0;
    });
    var costs = rows.map(function (row) {
      return row.cost_per_kg !== null && row.cost_per_kg !== undefined
        ? Number(row.cost_per_kg)
        : null;
    });
    new window.Chart(canvas, {
      data: {
        labels: labels,
        datasets: [
          {
            type: "bar",
            label: "Kg",
            data: kgs,
            backgroundColor: "rgba(14, 117, 130, 0.35)",
            borderColor: aqua,
            borderWidth: 1,
            yAxisID: "y",
            borderRadius: 5,
          },
          {
            type: "line",
            label: "Costo por kg",
            data: costs,
            borderColor: amber,
            backgroundColor: amber,
            borderWidth: 2.2,
            pointRadius: 3.5,
            pointHoverRadius: 5,
            tension: 0.25,
            yAxisID: "y1",
            spanGaps: true,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: "index", intersect: false },
        plugins: {
          legend: {
            labels: {
              color: ink,
              usePointStyle: true,
              boxWidth: 8,
            },
          },
          tooltip: {
            backgroundColor: ink,
            titleColor: "#f2fbfb",
            bodyColor: "#f2fbfb",
            padding: 10,
            cornerRadius: 10,
          },
        },
        scales: {
          x: {
            ticks: { color: muted, maxRotation: 35 },
            grid: { display: false },
          },
          y: {
            beginAtZero: true,
            position: "left",
            title: { display: true, text: "Kg", color: muted },
            ticks: { color: muted },
            grid: { color: grid },
          },
          y1: {
            beginAtZero: true,
            position: "right",
            title: { display: true, text: "Costo/kg", color: muted },
            ticks: { color: muted },
            grid: { drawOnChartArea: false },
          },
        },
      },
    });
  }

  /* ---------------------------------------------------------------------
   * Pestañas de Pastos sin recarga
   * ------------------------------------------------------------------- */
  var SCROLL_SAVE_MS = 250;
  var renderedPage = "";
  var pendingRequest = null;
  var scrollTimer = null;

  function pageKey(url) {
    return url.pathname + url.search;
  }

  function currentUrl() {
    return new window.URL(window.location.href);
  }

  function tabsBar() {
    return document.querySelector(".pasture-tabs");
  }

  function withoutSmoothScroll(action) {
    var root = document.documentElement;
    var previous = root.style.scrollBehavior;
    root.style.scrollBehavior = "auto";
    action();
    root.style.scrollBehavior = previous;
  }

  /* Si la página nueva es más corta, se agrega el alto justo para no perder la posición. */
  function scrollToY(y) {
    var main = document.getElementById("contenido");
    var target = Math.max(0, y);
    main.style.minHeight = "";
    var root = document.documentElement;
    if (root.scrollHeight - window.innerHeight < target) {
      /* scrollHeight nunca baja del alto de la ventana: se mide con alto de sobra. */
      main.style.minHeight = window.innerHeight + target + "px";
      var extra = root.scrollHeight - window.innerHeight - target;
      main.style.minHeight = Math.ceil(main.offsetHeight - extra) + "px";
    }
    withoutSmoothScroll(function () {
      window.scrollTo(window.pageXOffset, target);
    });
  }

  function jumpToHash(hash) {
    var target = hash.length > 1 ? document.getElementById(hash.slice(1)) : null;
    if (!target) {
      return false;
    }
    /* scrollIntoView respeta el scroll-padding-top definido en la hoja de estilos. */
    withoutSmoothScroll(function () {
      target.scrollIntoView({ block: "start" });
    });
    return true;
  }

  function markActiveTab(active) {
    var links = tabsBar().querySelectorAll("a");
    for (var i = 0; i < links.length; i += 1) {
      links[i].classList.toggle("is-active", links[i] === active);
      if (links[i] === active) {
        links[i].setAttribute("aria-current", "page");
      } else {
        links[i].removeAttribute("aria-current");
      }
    }
  }

  function tabByName(name) {
    return tabsBar().querySelector('[data-pasture-tab="' + name + '"]');
  }

  /* El servidor no recibe #lotes, así que Resumen y Lotes se distinguen aquí. */
  function syncActiveTab(url) {
    var summary = tabByName("resumen");
    var lots = tabByName("lotes");
    var active = tabByName(tabsBar().getAttribute("data-active-tab"));
    if (summary && lots && url.pathname === summary.pathname) {
      active = url.hash === lots.hash ? lots : summary;
    }
    if (active) {
      markActiveTab(active);
    }
  }

  function centerActiveTab(smooth) {
    var bar = tabsBar();
    var active = bar.querySelector(".is-active");
    if (!active || bar.scrollWidth <= bar.clientWidth) {
      return;
    }
    var barBox = bar.getBoundingClientRect();
    var box = active.getBoundingClientRect();
    var left =
      bar.scrollLeft + (box.left + box.width / 2) - (barBox.left + barBox.width / 2);
    var reduced =
      window.matchMedia &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (smooth && !reduced && "scrollBehavior" in bar.style) {
      bar.scrollTo({ left: left, behavior: "smooth" });
    } else {
      bar.scrollLeft = left;
    }
  }

  function saveScroll() {
    window.clearTimeout(scrollTimer);
    scrollTimer = null;
    /* Mientras carga un popstate, la entrada actual aún no es la que se ve. */
    if (pageKey(currentUrl()) !== renderedPage) {
      return;
    }
    try {
      window.history.replaceState({ pastureY: window.pageYOffset }, "");
    } catch (error) {
      /* Safari limita la frecuencia de replaceState. */
    }
  }

  function savedScroll(state) {
    return state && typeof state.pastureY === "number" ? state.pastureY : null;
  }

  function cancelPending() {
    if (pendingRequest) {
      pendingRequest.abort();
      pendingRequest = null;
    }
    document.getElementById("contenido").removeAttribute("aria-busy");
  }

  function navigateNormally(url) {
    if (pageKey(url) === pageKey(currentUrl())) {
      /* Con la misma ruta, assign() solo movería el ancla. */
      window.history.replaceState(null, "", url.href);
      window.location.reload();
    } else {
      window.location.assign(url.href);
    }
  }

  function swapContent(doc) {
    var main = document.getElementById("contenido");
    var oldBar = tabsBar();
    var hadFocus = oldBar.contains(document.activeElement);
    var stripLeft = oldBar.scrollLeft;
    var canvas = document.getElementById("pastureCycleChart");
    var chart = canvas && window.Chart ? window.Chart.getChart(canvas) : null;
    if (chart) {
      chart.destroy();
    }

    var fragment = document.createDocumentFragment();
    var next = doc.getElementById("contenido");
    while (next.firstChild) {
      fragment.appendChild(document.adoptNode(next.firstChild));
    }
    main.textContent = "";
    main.appendChild(fragment);
    document.title = doc.title;
    tabsBar().scrollLeft = stripLeft;

    /* "Ingresar para editar" vuelve a la página actual y vive fuera de #contenido. */
    var login = document.querySelector('.nav a[href*="/acceso-edicion"]');
    var nextLogin = doc.querySelector('.nav a[href*="/acceso-edicion"]');
    if (login && nextLogin) {
      login.setAttribute("href", nextLogin.getAttribute("href"));
    }

    setupContent();
    document.dispatchEvent(new CustomEvent("manantial:contenido"));
    return hadFocus;
  }

  function loadPage(url, done) {
    cancelPending();
    var request = new AbortController();
    pendingRequest = request;
    document.getElementById("contenido").setAttribute("aria-busy", "true");
    window
      .fetch(pageKey(url), { credentials: "same-origin", signal: request.signal })
      .then(function (response) {
        if (!response.ok || response.redirected) {
          throw new Error("HTTP " + response.status);
        }
        return response.text();
      })
      .then(function (html) {
        if (pendingRequest !== request) {
          return;
        }
        var doc = new DOMParser().parseFromString(html, "text/html");
        /* Sin señal, el service worker puede responder con otra página. */
        if (!doc.querySelector("#contenido .pasture-tabs")) {
          throw new Error("Respuesta inesperada");
        }
        if (doc.getElementById("pastureCycleChart") && !window.Chart) {
          throw new Error("Falta la librería de gráficas");
        }
        done(doc);
        cancelPending();
      })
      .catch(function () {
        if (pendingRequest !== request) {
          return;
        }
        cancelPending();
        navigateNormally(url);
      });
  }

  function showTab(url, doc) {
    var top = tabsBar().getBoundingClientRect().top;
    var hadFocus = false;
    saveScroll();
    if (doc) {
      hadFocus = swapContent(doc);
      renderedPage = pageKey(url);
    }
    if (url.href !== window.location.href) {
      window.history.pushState(null, "", url.href);
    }
    syncActiveTab(url);
    if (!jumpToHash(url.hash)) {
      scrollToY(window.pageYOffset + tabsBar().getBoundingClientRect().top - top);
    }
    centerActiveTab(true);
    if (hadFocus) {
      var active = tabsBar().querySelector(".is-active");
      if (active) {
        active.focus({ preventScroll: true });
      }
    }
    saveScroll();
  }

  function onTabClick(event) {
    var link =
      event.target && event.target.closest
        ? event.target.closest(".pasture-tabs a")
        : null;
    if (
      !link ||
      event.defaultPrevented ||
      event.button !== 0 ||
      event.metaKey ||
      event.ctrlKey ||
      event.shiftKey ||
      event.altKey ||
      (link.target && link.target !== "_self") ||
      link.origin !== window.location.origin
    ) {
      return;
    }
    event.preventDefault();
    var url = new window.URL(link.href);
    markActiveTab(link);
    centerActiveTab(true);
    /* Resumen y Lotes comparten página: entre ellas no hace falta pedir nada. */
    if (pageKey(url) === renderedPage && url.hash !== window.location.hash) {
      cancelPending();
      showTab(url, null);
      return;
    }
    loadPage(url, function (doc) {
      showTab(url, doc);
    });
  }

  function onPopState(event) {
    window.clearTimeout(scrollTimer);
    scrollTimer = null;
    var url = currentUrl();
    var y = savedScroll(event.state);

    function settle() {
      syncActiveTab(url);
      if (y !== null) {
        scrollToY(y);
      } else {
        jumpToHash(url.hash);
      }
      centerActiveTab(true);
    }

    if (pageKey(url) === renderedPage) {
      cancelPending();
      settle();
      return;
    }
    loadPage(url, function (doc) {
      swapContent(doc);
      renderedPage = pageKey(url);
      settle();
    });
  }

  function setupTabs() {
    if (!tabsBar()) {
      return;
    }
    var url = currentUrl();
    syncActiveTab(url);
    centerActiveTab(false);
    if (
      !window.fetch ||
      !window.DOMParser ||
      !window.AbortController ||
      !window.history.pushState ||
      !("scrollRestoration" in window.history)
    ) {
      return;
    }
    renderedPage = pageKey(url);
    /* El contenido llega después de popstate: la posición se restaura a mano. */
    window.history.scrollRestoration = "manual";
    var y = savedScroll(window.history.state);
    if (y !== null) {
      scrollToY(y);
    }
    document.addEventListener("click", onTabClick);
    window.addEventListener("popstate", onPopState);
    window.addEventListener(
      "scroll",
      function () {
        window.clearTimeout(scrollTimer);
        scrollTimer = window.setTimeout(saveScroll, SCROLL_SAVE_MS);
      },
      { passive: true }
    );
  }

  function setupContent() {
    setupApplicationForm();
    setupPicaForm();
    setupPrint();
    setupCycleChart();
  }

  function init() {
    setupContent();
    setupTabs();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
