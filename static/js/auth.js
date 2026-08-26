document.addEventListener("DOMContentLoaded", () => {
    const btnToggle = document.getElementById("btn-toggle");
    const inputPass = document.getElementById("token-input");
    const iconEye = document.getElementById("icon-eye");
    const iconEyeOff = document.getElementById("icon-eye-off");

    if (btnToggle && inputPass) {
        btnToggle.addEventListener("click", () => {
            const esPassword = inputPass.type === "password";
            inputPass.type = esPassword ? "text" : "password";
            
            if (iconEye && iconEyeOff) {
                iconEye.style.display = esPassword ? "none" : "block";
                iconEyeOff.style.display = esPassword ? "block" : "none";
            }
        });
    }
});