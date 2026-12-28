import { api, messageFor } from "./api.js";
import { credentialView } from "./credentials.js";

const account = document.querySelector("#account");
const vault = document.querySelector("#vault");
const section = vault.dataset.section;
const records = document.querySelector("#records");
const logout = document.querySelector("#logout");
const notice = document.querySelector("#notice");
const email = document.querySelector("#account-email");
const error = document.querySelector("#error");
let credentials;

function clearVault() {
    credentials?.clear();
    account.hidden = true;
    vault.hidden = true;
    email.textContent = "";
    records.replaceChildren();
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
        notice.textContent = "Loading " + section + "…";
        if (section === "credentials") {
            credentials = credentialView({ records, notice, error, handleError });
            await credentials.load();
            return;
        }
        const items = await api("/documents");
        for (const item of items) {
            const row = document.createElement("li");
            row.textContent = item.filename;
            records.append(row);
        }
        notice.textContent = items.length ? "" : "No " + section + " yet.";
    } catch (failure) {
        notice.textContent = "";
        handleError(failure);
    }
}

logout.addEventListener("click", async () => {
    credentials?.mask();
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
