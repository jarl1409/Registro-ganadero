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
