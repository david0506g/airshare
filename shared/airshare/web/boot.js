(() => {
  try {
    if (new URLSearchParams(window.location.search).get("app") === "1") {
      document.documentElement.classList.add("native-shell", "native-receive");
    }
  } catch (_) {}
})();
