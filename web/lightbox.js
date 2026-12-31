const lightbox = document.querySelector(".lightbox");

if (typeof lightbox.showModal === "function") {
  const image = lightbox.querySelector("img");
  let opener;

  document.querySelectorAll(".screenshot").forEach((link) => {
    link.addEventListener("click", (event) => {
      if (event.defaultPrevented || event.button !== 0 ||
          event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;

      image.alt = link.querySelector("img").alt;
      image.src = link.href;
      opener = link;
      lightbox.showModal();
      event.preventDefault();
    });
  });

  lightbox.addEventListener("close", () => opener?.focus({ preventScroll: true }));
}
