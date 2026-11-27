(() => {
  try {
    if (new URLSearchParams(window.location.search).get("app") === "1") {
      document.documentElement.classList.add("native-shell", "native-receive");
      if (/Windows/i.test(navigator.userAgent)) {
        document.documentElement.classList.add("win-shell");
      }
    }
  } catch (_) {}
})();
