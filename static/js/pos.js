"use strict";

// PDV. O carrinho vive no navegador; o servidor recalcula e valida tudo ao concluir.
// Valores são tratados em centavos inteiros para não acumular erro de arredondamento.
(function () {
  const $ = (id) => document.getElementById(id);
  const config = JSON.parse($("pos-config").textContent);
  const storageKey = `pos-cart-${config.user}`;
  const currency = new Intl.NumberFormat("pt-BR", { style: "currency", currency: "BRL" });
  const money = (cents) => currency.format(cents / 100);
  const METHODS = { cash: "Dinheiro", pix: "Pix", debit: "Débito", credit: "Crédito" };

  const parseNumber = (text) => {
    const clean = String(text).trim();
    const normal = clean.includes(",") ? clean.replaceAll(".", "").replace(",", ".") : clean;
    return Number(normal) || 0;
  };
  const toCents = (text) => Math.round(parseNumber(text) * 100);
  const toDecimal = (cents) => (cents / 100).toFixed(2);
  const toText = (cents) => toDecimal(cents).replace(".", ",");

  // crypto.randomUUID só existe em HTTPS ou localhost.
  const newId = () => {
    const bytes = crypto.getRandomValues(new Uint8Array(16));
    bytes[6] = (bytes[6] & 0x0f) | 0x40;
    bytes[8] = (bytes[8] & 0x3f) | 0x80;
    return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
  };

  // Entrar de novo em outra aba troca o código de segurança: o cookie tem sempre o atual.
  const csrfToken = () =>
    document.cookie.match(/(?:^|; )csrftoken=([^;]+)/)?.[1]
    || document.querySelector("[name=csrfmiddlewaretoken]").value;

  const element = (tag, props = {}, ...children) => {
    const node = Object.assign(document.createElement(tag), props);
    node.append(...children);
    return node;
  };

  // --- Estado ---------------------------------------------------------------
  const emptyState = () => ({ items: [], customer: null, discount: "", discountType: "value", requestId: newId() });
  let state = emptyState();
  let payments = [];
  try {
    const saved = JSON.parse(sessionStorage.getItem(storageKey));
    if (saved && Array.isArray(saved.items)) state = { ...state, ...saved };
  } catch (e) { /* carrinho salvo ilegível: começa vazio */ }

  const save = () => {
    try { sessionStorage.setItem(storageKey, JSON.stringify(state)); } catch (e) { /* sem persistência */ }
  };

  const subtotal = () => state.items.reduce((sum, item) => sum + item.price * item.quantity, 0);
  const discount = () => {
    const base = subtotal();
    return state.discountType === "percent"
      ? Math.round((base * parseNumber(state.discount)) / 100)
      : toCents(state.discount);
  };
  const total = () => subtotal() - discount();

  const cartProblem = () => {
    if (!state.items.length) return "";
    if (state.items.some((item) => item.quantity > item.stock)) return "Há produtos sem saldo suficiente.";
    if (discount() < 0 || total() <= 0) return "O desconto deve ser menor que o valor da venda.";
    if (config.maxDiscount !== null && discount() > Math.round((subtotal() * Number(config.maxDiscount)) / 100)) {
      return `Seu limite de desconto é de ${Number(config.maxDiscount).toLocaleString("pt-BR")}%.`;
    }
    return "";
  };

  // --- Carrinho -------------------------------------------------------------
  function render() {
    const list = $("cart");
    list.replaceChildren();
    if (!state.items.length) {
      list.append(element("li", { className: "empty-cart", textContent: "Leia um código de barras ou busque um produto para começar." }));
    }
    state.items.forEach((item) => {
      const input = element("input", { type: "number", min: 1, value: item.quantity });
      input.setAttribute("aria-label", `Quantidade de ${item.name}`);
      input.addEventListener("change", () => setQuantity(item, Math.max(1, Math.floor(Number(input.value)) || 1)));
      const step = (label, text, amount) => {
        const button = element("button", { type: "button", className: "icon-button", textContent: text });
        button.setAttribute("aria-label", `${label} ${item.name}`);
        button.addEventListener("click", () => setQuantity(item, item.quantity + amount));
        return button;
      };
      const row = element(
        "li", {},
        element("span", { textContent: item.name }),
        element("strong", { className: "num", textContent: money(item.price * item.quantity) }),
        element("small", { textContent: `${money(item.price)} cada` }),
        element("div", { className: "quantity" }, step("Diminuir", "−", -1), input, step("Aumentar", "+", 1)),
      );
      if (item.quantity > item.stock) {
        row.append(element("span", { className: "over", textContent: `Só há ${item.stock} em estoque.` }));
      }
      list.append(row);
    });
    $("customer-chosen").hidden = !state.customer;
    $("customer-picker").hidden = Boolean(state.customer);
    $("customer-name").textContent = state.customer ? state.customer.name : "";
    if ($("discount") !== document.activeElement) $("discount").value = state.discount;
    $("discount-type").value = state.discountType;
    renderTotals();
  }

  function renderTotals() {
    const problem = cartProblem();
    $("subtotal").textContent = money(subtotal());
    $("total").textContent = money(Math.max(0, total()));
    $("cart-warning").textContent = problem;
    $("checkout").disabled = !state.items.length || Boolean(problem);
    $("cart-clear").hidden = !state.items.length;
    save();
  }

  function setQuantity(item, quantity) {
    if (quantity < 1) state.items = state.items.filter((other) => other !== item);
    else item.quantity = quantity;
    render();
  }

  function addProduct(product) {
    const existing = state.items.find((item) => item.id === product.id);
    if (existing) {
      Object.assign(existing, { price: product.price, stock: product.stock, quantity: existing.quantity + 1 });
    } else {
      state.items.push({ ...product, quantity: 1 });
    }
    render();
    $("cart").lastElementChild.scrollIntoView({ block: "nearest" });
  }

  // --- Busca de produtos ----------------------------------------------------
  const readProduct = (row) => ({ ...row, price: toCents(row.price) });

  async function getJson(url) {
    const response = await fetch(url, { headers: { Accept: "application/json" } });
    if (!response.ok || response.redirected) throw new Error("unavailable");
    return response.json();
  }

  let searchNumber = 0;
  async function searchProducts(term) {
    const number = ++searchNumber;
    let data;
    try {
      data = await getJson(`${config.products}?q=${encodeURIComponent(term)}`);
    } catch (e) {
      if (number === searchNumber) {
        $("products").replaceChildren(element("p", { textContent: "Não foi possível buscar. Verifique a conexão e se você ainda está conectado." }));
      }
      return null;
    }
    if (number !== searchNumber) return data; // uma busca mais nova já começou
    const cards = data.results.map(readProduct).map((product) => {
      const card = element(
        "button", { type: "button", className: "pos-product", disabled: product.stock < 1 },
        element("b", { textContent: product.name }),
        element("small", { textContent: product.sku }),
        element("span", {}, element("strong", { textContent: money(product.price) }),
          element("small", { textContent: product.stock ? `${product.stock} em estoque` : "Sem saldo" })),
      );
      card.addEventListener("click", () => { addProduct(product); $("product-search").focus(); });
      return card;
    });
    if (!cards.length) cards.push(element("p", { textContent: "Nenhum produto encontrado." }));
    $("products").replaceChildren(...cards);
    return data;
  }

  let productTimer;
  const productSearch = $("product-search");
  productSearch.addEventListener("input", () => {
    clearTimeout(productTimer);
    productTimer = setTimeout(() => searchProducts(productSearch.value), 200);
  });
  productSearch.addEventListener("keydown", async (event) => {
    if (event.key !== "Enter") return;
    event.preventDefault();
    clearTimeout(productTimer);
    const term = productSearch.value.trim();
    if (!term) return;
    // Limpa já: o leitor pode mandar o próximo código antes de a resposta chegar.
    productSearch.value = "";
    const data = await searchProducts(term);
    if (!data) { productSearch.value = productSearch.value || term; return; }
    const match = data.results.find((row) => row.id === data.exact) || (data.results.length === 1 ? data.results[0] : null);
    if (match) {
      addProduct(readProduct(match));
      if (!productSearch.value) searchProducts("");
    } else if (!productSearch.value) {
      productSearch.value = term;
    }
  });

  // Preços e saldos podem ter mudado desde que o carrinho foi montado.
  async function refreshCart() {
    if (!state.items.length) return;
    try {
      const data = await getJson(`${config.products}?ids=${state.items.map((item) => item.id).join(",")}`);
      const fresh = new Map(data.results.map((row) => [row.id, readProduct(row)]));
      state.items = state.items.filter((item) => fresh.has(item.id));
      state.items.forEach((item) => Object.assign(item, fresh.get(item.id)));
      render();
    } catch (e) { /* mantém o carrinho; o servidor valida ao concluir */ }
  }

  // --- Cliente --------------------------------------------------------------
  let customerTimer, customerNumber = 0;
  const customerSearch = $("customer-search");
  const customerResults = $("customer-results");
  const closeCustomers = () => { customerNumber++; customerResults.hidden = true; };

  customerSearch.addEventListener("input", () => {
    clearTimeout(customerTimer);
    const term = customerSearch.value.trim();
    if (!term) { closeCustomers(); return; }
    customerTimer = setTimeout(async () => {
      const number = ++customerNumber;
      let data;
      try { data = await getJson(`${config.customers}?q=${encodeURIComponent(term)}`); } catch (e) { return; }
      if (number !== customerNumber) return;
      const rows = data.results.map((customer) => {
        const button = element("button", { type: "button" }, customer.name, element("small", { textContent: customer.detail }));
        button.addEventListener("click", () => chooseCustomer(customer));
        return element("li", {}, button);
      });
      if (!rows.length) rows.push(element("li", { className: "none", textContent: "Nenhum cliente encontrado." }));
      customerResults.replaceChildren(...rows);
      customerResults.hidden = false;
    }, 200);
  });
  customerSearch.addEventListener("keydown", (event) => {
    if (event.key === "Enter") customerResults.querySelector("button")?.click();
    if (event.key === "Escape") closeCustomers();
  });
  document.addEventListener("click", (event) => {
    if (!event.target.closest("#customer-picker")) closeCustomers();
  });
  function chooseCustomer(customer) {
    state.customer = customer;
    customerSearch.value = "";
    closeCustomers();
    render();
    productSearch.focus();
  }
  $("customer-clear").addEventListener("click", () => { state.customer = null; render(); customerSearch.focus(); });

  // --- Desconto e limpeza ---------------------------------------------------
  $("discount").addEventListener("input", (event) => { state.discount = event.target.value; renderTotals(); });
  $("discount-type").addEventListener("change", (event) => { state.discountType = event.target.value; renderTotals(); });
  $("cart-clear").addEventListener("click", () => {
    if (window.confirm("Remover todos os produtos do carrinho?")) reset();
  });
  function reset() {
    state = emptyState();
    render();
    searchProducts("");
    productSearch.value = "";
    productSearch.focus();
  }

  // --- Pagamento ------------------------------------------------------------
  const dialog = $("payment-dialog");
  const paid = () => payments.reduce((sum, payment) => sum + toCents(payment.text), 0);

  function openPayment() {
    if ($("checkout").disabled || dialog.open || $("done-dialog").open) return;
    payments = [];
    showError("");
    $("payment-total").textContent = money(total());
    dialog.showModal();
    renderPayments();
    $("methods").querySelector("button").focus();
  }

  function addPayment(method) {
    const existing = payments.find((payment) => payment.method === method);
    if (!existing) {
      payments.push({ method, text: toText(Math.max(0, total() - paid())), installments: 1 });
      renderPayments();
    }
    const input = $("payments").querySelector(`[data-amount="${method}"]`);
    input.focus();
    input.select();
  }

  function renderPayments() {
    $("payments").replaceChildren(...payments.map((payment) => {
      const row = element("li", { className: payment.method }, element("span", { textContent: METHODS[payment.method] }));
      if (payment.method === "credit") {
        const select = element("select", {});
        select.setAttribute("aria-label", "Parcelas");
        for (let n = 1; n <= config.maxInstallments; n++) select.append(new Option(`${n}x`, n, false, n === payment.installments));
        select.addEventListener("change", () => { payment.installments = Number(select.value); });
        row.append(select);
      }
      const input = element("input", { type: "text", inputMode: "decimal", value: payment.text });
      input.dataset.amount = payment.method;
      input.setAttribute("aria-label", `Valor em ${METHODS[payment.method]}`);
      input.addEventListener("input", () => { payment.text = input.value; renderBalance(); });
      const remove = element("button", { type: "button", className: "icon-button", textContent: "×" });
      remove.setAttribute("aria-label", `Remover ${METHODS[payment.method]}`);
      remove.addEventListener("click", () => { payments = payments.filter((other) => other !== payment); renderPayments(); });
      row.append(input, remove);
      return row;
    }));
    renderBalance();
  }

  function renderBalance() {
    const missing = total() - paid();
    const cash = payments.find((payment) => payment.method === "cash");
    const change = -missing;
    const validChange = change === 0 || (change > 0 && cash && change < toCents(cash.text));
    const allPositive = payments.length > 0 && payments.every((payment) => toCents(payment.text) > 0);
    let text = "";
    if (missing > 0) text = `Falta ${money(missing)}`;
    else if (change > 0) text = validChange ? `Troco ${money(change)}` : "O valor passa do total. Só o dinheiro gera troco.";
    $("balance").textContent = text;
    $("confirm").disabled = !(allPositive && missing <= 0 && validChange);
  }

  function showError(text) {
    $("payment-error").textContent = text;
    $("payment-error").hidden = !text;
  }

  $("checkout").addEventListener("click", openPayment);
  $("methods").addEventListener("click", (event) => {
    const button = event.target.closest("[data-method]");
    if (button) addPayment(button.dataset.method);
  });
  dialog.querySelector("[data-close-dialog]").addEventListener("click", () => dialog.close());
  let sending = false;
  dialog.addEventListener("cancel", (event) => { if (sending) event.preventDefault(); });

  $("payment-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    if (sending || $("confirm").disabled) return;
    sending = true;
    showError("");
    dialog.querySelectorAll("button, input, select").forEach((node) => { node.disabled = true; });
    const body = {
      request_id: state.requestId,
      customer: state.customer ? state.customer.id : null,
      discount: toDecimal(discount()),
      total: toDecimal(total()),
      items: state.items.map((item) => ({ product: item.id, quantity: item.quantity })),
      payments: payments.map((payment) => ({
        method: payment.method, amount: toDecimal(toCents(payment.text)), installments: payment.installments,
      })),
    };
    let result = null, error = "", answered = false;
    try {
      const response = await fetch(config.checkout, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken() },
        body: JSON.stringify(body),
      });
      const isJson = (response.headers.get("Content-Type") || "").includes("json");
      if (!isJson) error = "Seu acesso expirou ou houve uma falha. Entre novamente em outra aba e tente de novo.";
      else {
        const data = await response.json();
        answered = true;
        if (response.ok) result = data;
        else error = data.error;
      }
    } catch (e) {
      error = "Sem resposta do servidor. Tente de novo: a venda não será registrada duas vezes.";
    }
    sending = false;
    dialog.querySelectorAll("button, input, select").forEach((node) => { node.disabled = false; });
    if (result) {
      dialog.close();
      showDone(result);
      return;
    }
    // Resposta definitiva do servidor: a próxima tentativa é uma venda nova.
    if (answered) {
      state.requestId = newId();
      await refreshCart();
      $("payment-total").textContent = money(Math.max(0, total()));
      if (cartProblem() || !state.items.length) {
        dialog.close();
        $("cart-warning").textContent = error;
        return;
      }
    }
    renderBalance();
    showError(error);
  });

  function showDone(sale) {
    const change = toCents(sale.change);
    $("done-number").textContent = `Venda ${sale.number}, ${money(toCents(sale.total))}`;
    $("done-change").hidden = !change;
    $("done-change").querySelector("strong").textContent = money(change);
    $("done-receipt").href = sale.receipt;
    state = emptyState();
    render();
    $("done-dialog").showModal();
    $("new-sale").focus();
  }
  $("new-sale").addEventListener("click", () => $("done-dialog").close());
  $("done-dialog").addEventListener("close", reset);

  // --- Atalhos --------------------------------------------------------------
  document.addEventListener("keydown", (event) => {
    if (dialog.open) {
      const method = { 1: "cash", 2: "pix", 3: "debit", 4: "credit" }[event.key];
      if (method && !sending && !event.target.closest("input, select")) {
        event.preventDefault();
        addPayment(method);
      }
      return;
    }
    if ($("done-dialog").open) return;
    const actions = {
      F2: () => productSearch.focus(),
      F4: () => { if (!state.customer) customerSearch.focus(); },
      F8: () => $("discount").focus(),
      F9: openPayment,
    };
    if (actions[event.key] && !event.altKey && !event.ctrlKey) {
      event.preventDefault();
      actions[event.key]();
    }
  });

  render();
  refreshCart();
  searchProducts("");
})();
