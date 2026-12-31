// Carregado antes do CSS para a página não piscar no tema errado.
(function () {
  let theme = null;
  try { theme = localStorage.getItem("theme"); } catch (e) { /* armazenamento bloqueado */ }
  if (theme !== "light" && theme !== "dark") {
    theme = matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  }
  document.documentElement.dataset.theme = theme;
  document.documentElement.classList.add("js");
})();
