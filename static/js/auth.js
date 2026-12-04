document.addEventListener("DOMContentLoaded", () => {
    const btnToggle = document.getElementById("btn-toggle");
    const input = document.getElementById("token-input");
    const iconEye = document.getElementById("icon-eye");
    const iconEyeOff = document.getElementById("icon-eye-off");

    if (btnToggle && input && iconEye && iconEyeOff) {
        btnToggle.addEventListener("click", () => {
            if (input.type === "password") {
                input.type = "text";
                iconEye.style.display = "none";
                iconEyeOff.style.display = "block";
            } else {
                input.type = "password";
                iconEye.style.display = "block";
                iconEyeOff.style.display = "none";
            }
        });
    }

    const btnTheme = document.getElementById("btn-theme-toggle");
    const themeLabel = document.getElementById("theme-label");
    let fallbackTimer = null;

    function applyTheme(theme) {
        const clean = theme === "light" ? "light" : "dark";
        document.documentElement.setAttribute("data-theme", clean);
        try {
            localStorage.setItem("javier_theme", clean);
            const raw = localStorage.getItem("javier_ui_prefs");
            if (raw) {
                const prefs = JSON.parse(raw);
                prefs.theme = clean;
                localStorage.setItem("javier_ui_prefs", JSON.stringify(prefs));
            }
        } catch (e) {}
        if (themeLabel) themeLabel.textContent = clean === "light" ? "Oscuro" : "Claro";
    }

    function transitionTheme(nextTheme, event) {
        const reduced =
            document.documentElement.getAttribute("data-motion") === "reduced" ||
            (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);

        if (typeof document.startViewTransition !== "function" || reduced) {
            document.documentElement.classList.add("theme-transitioning");
            applyTheme(nextTheme);
            if (fallbackTimer) clearTimeout(fallbackTimer);
            fallbackTimer = setTimeout(() => {
                document.documentElement.classList.remove("theme-transitioning");
            }, 480);
            return;
        }

        let x = window.innerWidth / 2;
        let y = 0;
        if (event && typeof event.clientX === "number" && (event.clientX || event.clientY)) {
            x = event.clientX;
            y = event.clientY;
        } else if (btnTheme) {
            const rect = btnTheme.getBoundingClientRect();
            x = rect.left + rect.width / 2;
            y = rect.top + rect.height / 2;
        }

        const maxRadius = Math.hypot(
            Math.max(x, window.innerWidth - x),
            Math.max(y, window.innerHeight - y)
        );

        const transition = document.startViewTransition(() => applyTheme(nextTheme));
        transition.ready
            .then(() => {
                document.documentElement.animate(
                    {
                        clipPath: [
                            `circle(0px at ${x}px ${y}px)`,
                            `circle(${maxRadius}px at ${x}px ${y}px)`,
                        ],
                    },
                    {
                        duration: 560,
                        easing: "cubic-bezier(0.22, 1, 0.36, 1)",
                        pseudoElement: "::view-transition-new(root)",
                    }
                );
            })
            .catch(() => {});
    }

    const currentTheme = document.documentElement.getAttribute("data-theme") || "dark";
    applyTheme(currentTheme);

    if (btnTheme) {
        btnTheme.addEventListener("click", (e) => {
            const next = document.documentElement.getAttribute("data-theme") === "light" ? "dark" : "light";
            transitionTheme(next, e);
        });
    }
});
