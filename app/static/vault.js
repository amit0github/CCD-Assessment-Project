import { api, messageFor } from "./api.js";
import { credentialView } from "./credentials.js";
import { documentView } from "./documents.js";

const account = document.querySelector("#account");
const vault = document.querySelector("#vault");
const section = vault.dataset.section;
const records = document.querySelector("#records");
const logout = document.querySelector("#logout");
const notice = document.querySelector("#notice");
const email = document.querySelector("#account-email");
const error = document.querySelector("#error");
let view;

function clearVault() {
    view?.clear();
    account.hidden = true;
    vault.hidden = true;
    email.textContent = "";
}

function handleError(failure) {
    if (failure.status === 401) {
        clearVault();
        location.replace("/login?reason=expired");
        return;
    }
    error.textContent = messageFor(failure);
}

async function loadVault() {
    try {
        const user = await api("/auth/me");
        email.textContent = user.email;
        account.hidden = false;
        vault.hidden = false;
        const context = { section, records, notice, error, handleError };
        view = section === "credentials" ? credentialView(context) : documentView(context);
        await view.load();
    } catch (failure) {
        notice.textContent = "";
        handleError(failure);
    }
}

logout.addEventListener("click", async () => {
    view?.mask?.();
    logout.disabled = true;
    error.textContent = "";
    try {
        await api("/auth/logout", "POST");
        clearVault();
        location.replace("/login?reason=signed-out");
    } catch (failure) {
        handleError(failure);
        if (failure.status !== 401) {
            error.textContent = "Sign-out could not be confirmed. Try again.";
        }
        logout.disabled = false;
        logout.focus();
    }
});

window.addEventListener("pagehide", clearVault);
window.addEventListener("pageshow", (event) => {
    if (event.persisted) location.reload();
});
loadVault();
