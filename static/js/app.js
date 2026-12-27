document.addEventListener("DOMContentLoaded", () => {
  // Подтверждение опасных действий (возврат, отмена брони).
  document.querySelectorAll("form[data-confirm]").forEach((form) => {
    form.addEventListener("submit", (event) => {
      const message = form.dataset.confirm || "Вы уверены?";
      if (!window.confirm(message)) {
        event.preventDefault();
      }
    });
  });

  // Успешные и информационные уведомления исчезают сами; ошибки остаются.
  const bootstrapApi = window.bootstrap;
  if (bootstrapApi && bootstrapApi.Alert) {
    document.querySelectorAll(".flash-alert.alert-success, .flash-alert.alert-info").forEach((alertNode) => {
      window.setTimeout(() => {
        bootstrapApi.Alert.getOrCreateInstance(alertNode).close();
      }, 7000);
    });
  }

  // Закрываем мобильное меню после перехода по ссылке.
  const nav = document.getElementById("mainNav");
  if (nav && bootstrapApi && bootstrapApi.Collapse) {
    nav.querySelectorAll(".nav-link").forEach((link) => {
      link.addEventListener("click", () => {
        if (nav.classList.contains("show")) {
          bootstrapApi.Collapse.getOrCreateInstance(nav).hide();
        }
      });
    });
  }

  // Живой предпросмотр обложки в форме книги.
  const coverInput = document.querySelector("[data-cover-input]");
  const preview = document.getElementById("coverPreview");
  if (coverInput && preview) {
    const image = preview.querySelector("img");
    const showPreview = (url) => {
      if (!url) {
        preview.classList.remove("has-preview");
        image.removeAttribute("src");
        return;
      }
      image.onload = () => preview.classList.add("has-preview");
      image.onerror = () => preview.classList.remove("has-preview");
      image.src = url;
    };
    showPreview(coverInput.value.trim());
    coverInput.addEventListener("input", () => showPreview(coverInput.value.trim()));
  }
});
