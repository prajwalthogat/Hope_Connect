document.addEventListener("DOMContentLoaded", () => {
  if (window.lucide) {
    window.lucide.createIcons();
  }

  // Navbar scroll shadow
  const navbar = document.querySelector(".hc-navbar");
  if (navbar) {
    const onScroll = () => {
      navbar.classList.toggle("scrolled", window.scrollY > 18);
    };
    window.addEventListener("scroll", onScroll, { passive: true });
    onScroll();
  }

  // Auto-dismiss flash toasts cleanly
  document.querySelectorAll(".hc-auto-toast").forEach((toastEl) => {
    setTimeout(() => {
      toastEl.style.opacity = "0";
      toastEl.style.transform = "translateY(10px)";
      setTimeout(() => toastEl.remove(), 350);
    }, 5200);
  });

  // Respect user reduced-motion accessibility preference
  const prefersReduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (!prefersReduced && window.gsap) {
    if (window.ScrollTrigger) {
      gsap.registerPlugin(ScrollTrigger);
    }

    // Hero entrance choreography
    const heroItems = document.querySelectorAll(".gsap-hero");
    if (heroItems.length) {
      gsap.from(heroItems, {
        y: 28,
        opacity: 0,
        duration: 0.85,
        stagger: 0.11,
        ease: "power3.out",
        clearProps: "transform",
      });
    }

    // Scroll reveal cards
    document.querySelectorAll(".gsap-reveal-group").forEach((group) => {
      const cards = group.querySelectorAll(".gsap-reveal-item");
      if (!cards.length) return;
      gsap.from(cards, {
        y: 26,
        opacity: 0,
        duration: 0.7,
        stagger: 0.09,
        ease: "power2.out",
        clearProps: "transform",
        scrollTrigger: window.ScrollTrigger
          ? { trigger: group, start: "top 86%", once: true }
          : undefined,
      });
    });
  }

  // Live Counter Animation for Impact Numbers (only animates actual DB values)
  document.querySelectorAll("[data-count-target]").forEach((el) => {
    const raw = parseFloat(el.dataset.countTarget || "0");
    if (isNaN(raw) || raw === 0 || prefersReduced) {
      el.textContent = Number.isInteger(raw) ? raw.toLocaleString("en-IN") : raw.toFixed(1);
      return;
    }
    const isFloat = !Number.isInteger(raw);
    const start = performance.now();
    const duration = 950;
    const step = (now) => {
      const progress = Math.min((now - start) / duration, 1);
      const eased = 1 - Math.pow(1 - progress, 3);
      const val = raw * eased;
      el.textContent = isFloat ? val.toFixed(1) : Math.round(val).toLocaleString("en-IN");
      if (progress < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  });
});

// Toast Notification Helper
window.showHopeToast = function (message, type = "info") {
  let container = document.querySelector(".hc-toast-container");
  if (!container) {
    container = document.createElement("div");
    container.className = "hc-toast-container d-flex flex-column gap-2";
    document.body.appendChild(container);
  }
  const toast = document.createElement("div");
  toast.className = `alert alert-${type} shadow-lg border-0 rounded-4 mb-0 hc-auto-toast`;
  toast.style.transition = "all 0.3s ease";
  toast.textContent = message;
  container.appendChild(toast);
  setTimeout(() => {
    toast.style.opacity = "0";
    setTimeout(() => toast.remove(), 350);
  }, 4500);
};

// Browser Geolocation Helper for Mysuru Forms & Discovery
window.detectUserLocation = function (latInputId, lngInputId, statusElId) {
  const statusEl = statusElId ? document.getElementById(statusElId) : null;
  if (!navigator.geolocation) {
    window.showHopeToast("Geolocation is not supported by your browser.", "warning");
    return;
  }
  if (statusEl) statusEl.textContent = "Detecting your coordinates...";
  navigator.geolocation.getCurrentPosition(
    (pos) => {
      const lat = pos.coords.latitude.toFixed(6);
      const lng = pos.coords.longitude.toFixed(6);
      const latEl = document.getElementById(latInputId);
      const lngEl = document.getElementById(lngInputId);
      if (latEl) latEl.value = lat;
      if (lngEl) lngEl.value = lng;
      if (statusEl) statusEl.textContent = `Detected: ${lat}, ${lng}`;
      window.showHopeToast("Location coordinates updated.", "success");
    },
    (err) => {
      if (statusEl) statusEl.textContent = "Permission denied or unavailable.";
      window.showHopeToast("Unable to access GPS location: " + err.message, "warning");
    },
    { enableHighAccuracy: true, timeout: 8000 }
  );
};

// Admin Sidebar Collapse & Dark/Light Theme Persistence
document.addEventListener("DOMContentLoaded", () => {
  const themeBtn = document.getElementById("hcThemeToggle");
  if (localStorage.getItem("hc_admin_theme") === "dark") {
    document.body.classList.add("hc-dark-mode");
  }
  if (themeBtn) {
    themeBtn.addEventListener("click", () => {
      document.body.classList.toggle("hc-dark-mode");
      const isDark = document.body.classList.contains("hc-dark-mode");
      localStorage.setItem("hc_admin_theme", isDark ? "dark" : "light");
    });
  }

  const sidebar = document.getElementById("hcAdminSidebar");
  const collapseBtn = document.getElementById("hcSidebarCollapseBtn");
  const mobileBtn = document.getElementById("hcSidebarMobileBtn");
  if (sidebar && collapseBtn) {
    if (localStorage.getItem("hc_sidebar_collapsed") === "1") {
      sidebar.classList.add("collapsed");
    }
    collapseBtn.addEventListener("click", () => {
      sidebar.classList.toggle("collapsed");
      localStorage.setItem("hc_sidebar_collapsed", sidebar.classList.contains("collapsed") ? "1" : "0");
    });
  }
  if (sidebar && mobileBtn) {
    mobileBtn.addEventListener("click", () => {
      sidebar.classList.toggle("mobile-open");
    });
  }
});
