try {
  var theme = localStorage.getItem("aa-theme");
  if (theme === "light" || theme === "dark") {
    document.documentElement.dataset.theme = theme;
  }
} catch (e) {
  // Keep the system default when storage is unavailable.
}
