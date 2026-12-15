/* Horizon Club progressive enhancement: mobile menu, live image previews, cancel modal */
(function () {
  "use strict";

  // Mobile Account Menu toggle (with Escape dismiss)
  const menuToggle = document.getElementById("account-menu-toggle");
  const mobileDrawer = document.getElementById("mobile-account-drawer");
  if (menuToggle && mobileDrawer) {
    const closeDrawer = function () {
      menuToggle.setAttribute("aria-expanded", "false");
      mobileDrawer.classList.remove("is-open");
    };
    menuToggle.addEventListener("click", function () {
      const expanded = menuToggle.getAttribute("aria-expanded") === "true";
      menuToggle.setAttribute("aria-expanded", String(!expanded));
      mobileDrawer.classList.toggle("is-open", !expanded);
    });
    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && mobileDrawer.classList.contains("is-open")) {
        closeDrawer();
        menuToggle.focus();
      }
    });
  }

  // Motion: scroll-triggered poster reveals & offscreen marquee pause
  const prefersReduced =
    window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  if (!prefersReduced && "IntersectionObserver" in window) {
    const revealCards = document.querySelectorAll(".reveal-card");
    if (revealCards.length > 0) {
      document.documentElement.classList.add("has-motion");
      const cardObserver = new IntersectionObserver(
        function (entries, observer) {
          entries.forEach(function (entry) {
            if (entry.isIntersecting) {
              entry.target.classList.add("is-visible");
              observer.unobserve(entry.target);
            }
          });
        },
        { rootMargin: "0px 0px -24px 0px", threshold: 0.05 }
      );
      revealCards.forEach(function (card) {
        cardObserver.observe(card);
      });
    }

    const marquee = document.querySelector("[data-marquee]");
    if (marquee) {
      const marqueeObserver = new IntersectionObserver(
        function (entries) {
          entries.forEach(function (entry) {
            marquee.classList.toggle("is-paused", !entry.isIntersecting);
          });
        },
        { threshold: 0 }
      );
      marqueeObserver.observe(marquee);
    }
  }

  // Live image preview for file inputs with [data-preview-target]
  document.querySelectorAll("input[type='file'][data-preview-target]").forEach(function (input) {
    input.addEventListener("change", function () {
      const targetId = input.getAttribute("data-preview-target");
      const box = targetId ? document.getElementById(targetId) : null;
      const heroId = input.getAttribute("data-hero-target");
      const heroBox = heroId ? document.getElementById(heroId) : null;

      if (!input.files || !input.files[0]) {
        return;
      }

      const file = input.files[0];
      if (!file.type || !file.type.startsWith("image/")) {
        return;
      }

      const objectUrl = URL.createObjectURL(file);

      if (box) {
        box.innerHTML = "";
        const img = document.createElement("img");
        img.src = objectUrl;
        img.alt = "Selected image preview";
        box.appendChild(img);
      }

      if (heroBox) {
        heroBox.innerHTML = "";
        const heroImg = document.createElement("img");
        heroImg.src = objectUrl;
        heroImg.alt = "Selected profile photo preview";
        heroBox.appendChild(heroImg);
      }
    });
  });

  // Cancel event confirmation dialog on Admin Dashboard
  const cancelDialog = document.getElementById("cancel-event-dialog");
  const cancelForm = document.getElementById("cancel-event-dialog-form");
  const cancelTitleSpan = document.getElementById("cancel-dialog-event-title");
  const cancelCountSpan = document.getElementById("cancel-dialog-participant-count");
  const cancelReasonInput = document.getElementById("cancel-dialog-reason");
  const cancelCloseBtn = document.getElementById("cancel-dialog-close");

  if (cancelDialog && typeof cancelDialog.showModal === "function" && cancelForm) {
    document.querySelectorAll("[data-cancel-trigger]").forEach(function (trigger) {
      trigger.addEventListener("click", function (event) {
        event.preventDefault();
        const actionUrl = trigger.getAttribute("data-cancel-url");
        const eventTitle = trigger.getAttribute("data-event-title") || "this event";
        const participants = trigger.getAttribute("data-participant-count") || "0";

        cancelForm.setAttribute("action", actionUrl);
        if (cancelTitleSpan) {
          cancelTitleSpan.textContent = eventTitle;
        }
        if (cancelCountSpan) {
          const countNum = parseInt(participants, 10) || 0;
          cancelCountSpan.textContent =
            countNum === 1
              ? "1 registered participant will be notified."
              : countNum + " registered participants will be notified.";
        }
        if (cancelReasonInput) {
          cancelReasonInput.value = "";
        }
        cancelDialog.showModal();
      });
    });

    if (cancelCloseBtn) {
      cancelCloseBtn.addEventListener("click", function () {
        cancelDialog.close();
      });
    }
  }
})();
