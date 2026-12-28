import { api, messageFor } from "./api.js";

export function confirmation({ section, handleError }, refresh) {
    const dialog = document.querySelector("#confirmation");
    const name = dialog.querySelector("strong");
    const error = dialog.querySelector('[role="alert"]');
    const confirm = dialog.querySelector("#confirm");
    const cancel = dialog.querySelector(".cancel");
    let path;

    function clear() {
        dialog.close();
        path = null;
        name.textContent = "";
        error.textContent = "";
    }

    cancel.onclick = clear;
    dialog.oncancel = event => {
        event.preventDefault();
        if (!confirm.disabled) clear();
    };
    confirm.onclick = async () => {
        confirm.disabled = cancel.disabled = true;
        error.textContent = "";
        try {
            await api(path, "DELETE");
            if (!path) return;
            clear();
            refresh(section === "credentials" ? "Credential deleted." : "Document deleted.");
        } catch (failure) {
            if (!path) return;
            if (failure.status === 401) {
                handleError(failure);
            } else {
                error.textContent = failure.status === 404
                    ? "This item is no longer available. Close and reload the list."
                    : messageFor(failure);
            }
        } finally {
            confirm.disabled = cancel.disabled = false;
        }
    };
    return {
        clear,
        open(item) {
            path = "/" + section + "/" + item.id;
            name.textContent = item.title ?? item.filename;
            dialog.showModal();
        },
    };
}
