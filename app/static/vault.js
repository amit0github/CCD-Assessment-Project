import { api, messageFor } from "./api.js";

const account = document.querySelector("#account");
const vault = document.querySelector("#vault");
const section = vault.dataset.section;
const records = document.querySelector("#records");
const logout = document.querySelector("#logout");
const notice = document.querySelector("#notice");
const email = document.querySelector("#account-email");
const error = document.querySelector("#error");

function clearVault() {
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
        const items = await api("/" + section);
        for (const item of items) {
            const row = document.createElement("li");
            row.textContent = section === "credentials" ? item.title : item.filename;
            records.append(row);
        }
        notice.textContent = items.length ? "" : "No " + section + " yet.";
    } catch (failure) {
        notice.textContent = "";
        handleError(failure);
    }
}

logout.addEventListener("click", async () => {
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
