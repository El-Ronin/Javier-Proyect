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
    const themeIcon = document.getElementById("theme-icon");
    const themeLabel = document.getElementById("theme-label");

    function applyTheme(theme) {
        const clean = theme === "light" ? "light" : "dark";
        document.documentElement.setAttribute("data-theme", clean);
        try {
            localStorage.setItem("javier_theme", clean);
        } catch (e) {}
        if (themeIcon) themeIcon.textContent = clean === "light" ? "🌙" : "☀️";
        if (themeLabel) themeLabel.textContent = clean === "light" ? "Oscuro" : "Claro";
    }

    const currentTheme = document.documentElement.getAttribute("data-theme") || "dark";
    applyTheme(currentTheme);

    if (btnTheme) {
        btnTheme.addEventListener("click", () => {
            const next = document.documentElement.getAttribute("data-theme") === "light" ? "dark" : "light";
            applyTheme(next);
        });
    }
});
