import { api, messageFor } from "./api.js";

const form = document.querySelector("form");
const submit = form.querySelector("button");
const password = form.elements.password;
const error = document.querySelector("#error");
const notice = document.querySelector("#notice");
const action = form.dataset.action;
const messages = new Map([
    ["registered", "Registration processed. Sign in with your email and password."],
    ["expired", "Your session has ended. Sign in to access your vault."],
    ["signed-out", "You have signed out."],
]);

if (action === "login") {
    const reason = new URLSearchParams(location.search).get("reason");
    notice.textContent = messages.get(reason) ?? "";
}

form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (submit.disabled) return;

    submit.disabled = true;
    error.textContent = "";
    notice.textContent = action === "login" ? "Signing in…" : "Registering…";
    try {
        await api("/auth/" + action, "POST", {
            email: form.elements.email.value,
            password: password.value,
        });
        location.replace(action === "login" ? "/vault" : "/login?reason=registered");
    } catch (failure) {
        notice.textContent = "";
        error.textContent = failure.status === 401 ? "Invalid email or password." : messageFor(failure);
        submit.disabled = false;
        password.focus();
    } finally {
        password.value = "";
    }
});

window.addEventListener("pagehide", () => {
    password.value = "";
});
window.addEventListener("pageshow", (event) => {
    if (event.persisted) location.reload();
});
submit.disabled = false;
