// frontend/public/boot.js
// Start-up helpers loaded from index.html. They used to be an inline script;
// the Content-Security-Policy (script-src 'self') allows no inline code.

// Remove loading class when DOM is ready
document.addEventListener("DOMContentLoaded", function () {
  document.body.classList.remove("loading");
});

// No service worker any more (public/sw.js only removes the old one): drop a
// registration left by an earlier release.
if ("serviceWorker" in navigator && navigator.serviceWorker.getRegistrations) {
  navigator.serviceWorker.getRegistrations().then(function (registrations) {
    registrations.forEach(function (registration) {
      registration.unregister();
    });
  });
}

// Global error handler for unhandled errors
window.addEventListener("error", function (event) {
  console.error("Global error:", event.error);

  // Hide loading screen if there's an error
  const loadingScreen = document.getElementById("loading-screen");
  if (loadingScreen) {
    loadingScreen.style.display = "none";
  }

  // Show error message in root if React hasn't mounted
  const root = document.getElementById("root");
  if (root && !root.hasChildNodes()) {
    root.innerHTML = `
      <div style="display: flex; flex-direction: column; align-items: center; justify-content: center; min-height: 100vh; padding: 2rem; text-align: center; font-family: system-ui, sans-serif;">
        <div style="background: white; padding: 2rem; border-radius: 8px; box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.1); max-width: 500px; width: 100%;">
          <h1 style="color: #dc2626; margin-bottom: 1rem;">Application Error</h1>
          <p style="color: #6b7280; margin-bottom: 1rem;">
            Unable to load the application. Please check your internet connection and try again.
          </p>
          <button id="app-reload" type="button" style="background: #4f46e5; color: white; padding: 0.5rem 1rem; border: none; border-radius: 4px; cursor: pointer; margin-top: 1rem;">
            Reload Application
          </button>
        </div>
      </div>
    `;
    var reload = document.getElementById("app-reload");
    if (reload) {
      reload.addEventListener("click", function () {
        window.location.reload();
      });
    }
  }
});
