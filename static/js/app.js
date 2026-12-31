"use strict";

const menu = document.getElementById("menu");
const menuButton = document.querySelector("[data-menu-toggle]");

function setMenu(open) {
  if (!menu || !menuButton) return;
  menu.classList.toggle("open", open);
  menuButton.setAttribute("aria-expanded", String(open));
}

document.addEventListener("click", (event) => {
  if (event.target.closest("[data-print]")) {
    window.print();
  } else if (event.target.closest("[data-theme-toggle]")) {
    const root = document.documentElement;
    root.dataset.theme = root.dataset.theme === "dark" ? "light" : "dark";
    try { localStorage.setItem("theme", root.dataset.theme); } catch (e) { /* sem persistência */ }
  } else if (event.target.closest("[data-menu-toggle]")) {
    setMenu(!menu.classList.contains("open"));
  } else if (menu && !event.target.closest("#menu")) {
    setMenu(false);
  }
});

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") setMenu(false);
});

document.addEventListener("submit", (event) => {
  const text = event.target.dataset.confirm;
  if (text && !window.confirm(text)) {
    event.preventDefault();
    return;
  }
  // Evita registrar duas vezes a mesma operação com um clique duplo.
  // Um download não troca de página, então o formulário precisa continuar valendo.
  if (event.target.method === "post" && !("repeatable" in event.target.dataset)) {
    if (event.target.dataset.sent) event.preventDefault();
    event.target.dataset.sent = "1";
  }
});

// Ao voltar pelo histórico, o navegador pode restaurar a página já enviada.
window.addEventListener("pageshow", () => {
  document.querySelectorAll("form[data-sent]").forEach((form) => delete form.dataset.sent);
});

// O papel é branco: imprime no tema claro e depois volta ao escolhido.
let screenTheme = null;
window.addEventListener("beforeprint", () => {
  screenTheme = document.documentElement.dataset.theme;
  document.documentElement.dataset.theme = "light";
});
window.addEventListener("afterprint", () => {
  if (screenTheme) document.documentElement.dataset.theme = screenTheme;
});

// Itens do pedido de compra: adicionar, remover e somar linhas.
const items = document.querySelector("[data-items]");
if (items) {
  const total = document.querySelector("[name$='-TOTAL_FORMS']");
  const template = document.getElementById("item-template");
  const costs = JSON.parse(document.getElementById("product-costs").textContent);
  const money = new Intl.NumberFormat("pt-BR", { style: "currency", currency: "BRL" });
  const field = (row, name) => row.querySelector(`[name$="-${name}"]`);
  const parseMoney = (text) => {
    const clean = text.trim();
    const normal = clean.includes(",") ? clean.replaceAll(".", "").replace(",", ".") : clean;
    return Number(normal) || 0;
  };

  const refresh = () => {
    let sum = 0;
    items.querySelectorAll(".item-row").forEach((row) => {
      if (row.hidden) return;
      const value = (Number(field(row, "quantity").value) || 0) * parseMoney(field(row, "unit_cost").value);
      row.querySelector("output").textContent = money.format(value);
      sum += value;
    });
    document.querySelector("[data-items-total]").textContent = money.format(sum);
  };

  document.querySelector("[data-add-item]").addEventListener("click", () => {
    const html = template.innerHTML.replaceAll("__prefix__", total.value);
    items.insertAdjacentHTML("beforeend", html);
    total.value = Number(total.value) + 1;
    field(items.lastElementChild, "product").focus();
    refresh();
  });
  items.addEventListener("click", (event) => {
    const button = event.target.closest("[data-remove-item]");
    if (!button) return;
    const row = button.closest(".item-row");
    field(row, "DELETE").checked = true;
    row.hidden = true;
    refresh();
  });
  items.addEventListener("change", (event) => {
    if (event.target.name.endsWith("-product")) {
      field(event.target.closest(".item-row"), "unit_cost").value = costs[event.target.value] || "";
      refresh();
    }
  });
  items.addEventListener("input", refresh);
  refresh();
}
