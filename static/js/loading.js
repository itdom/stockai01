(function () {
  function showLoading(form) {
    const overlay = document.querySelector("[data-loading-overlay]");
    if (!overlay) {
      return;
    }
    const button = form.querySelector("button[type='submit']");
    const text = button ? button.textContent.trim() : "任务执行中";
    const label = overlay.querySelector("[data-loading-label]");
    if (label) {
      label.textContent = text + "，请稍候...";
    }
    overlay.classList.add("active");
    if (button) {
      button.disabled = true;
    }
  }

  document.addEventListener("DOMContentLoaded", function () {
    document.querySelectorAll("form[method='post']").forEach(function (form) {
      form.addEventListener("submit", function () {
        showLoading(form);
      });
    });
  });
})();
