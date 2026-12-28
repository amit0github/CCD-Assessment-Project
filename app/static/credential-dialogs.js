import { api, messageFor } from "./api.js";

export function credentialDialogs(refresh, handleError) {
    const editor = document.querySelector("#editor");
    const confirmation = document.querySelector("#confirmation");
    const form = document.querySelector("#credential-form");
    const password = document.querySelector("#password");
    const strength = document.querySelector("#strength");
    const generate = document.querySelector("#generate");
    const submit = form.querySelector('button[type="submit"]');
    const confirm = document.querySelector("#confirm");
    let item;
    let busy = false;
    let revision = 0;
    let timer;

    function clear() {
        revision++;
        clearTimeout(timer);
        item = null;
        form.reset();
        strength.textContent = "";
        generate.disabled = false;
        submit.disabled = false;
        editor.close();
        confirmation.close();
        confirmation.querySelector("strong").textContent = "";
    }

    function show(dialog, record) {
        item = record;
        dialog.querySelector('[role="alert"]').textContent = "";
        dialog.showModal();
    }

    function edit(record) {
        form.reset();
        form.querySelector("details").open = false;
        document.querySelector("#editor-title").textContent = record ? "Edit credential" : "Add credential";
        document.querySelector("#title").value = record?.title ?? "";
        document.querySelector("#username").value = record?.username ?? "";
        document.querySelector("#url").value = record?.url ?? "";
        document.querySelector("#group").value = record?.category ?? "";
        password.required = !record;
        document.querySelector("#password-hint").textContent = record
            ? "Leave blank to keep the saved password."
            : "Enter a password or use the generator.";
        show(editor, record);
    }

    function remove(record) {
        confirmation.querySelector("strong").textContent = record.title;
        show(confirmation, record);
    }

    function report(dialog, failure) {
        if (failure.status === 401) {
            handleError(failure);
            return;
        }
        dialog.querySelector('[role="alert"]').textContent = failure.status === 404
            ? "This credential is no longer available. Close and refresh the list."
            : messageFor(failure);
    }

    async function save(dialog, path, method, data, message) {
        if (busy) return;
        busy = true;
        const controls = dialog.querySelectorAll("button, input");
        controls.forEach(control => control.disabled = true);
        try {
            await api(path, method, data);
            clear();
            refresh(message);
        } catch (failure) {
            report(dialog, failure);
        } finally {
            controls.forEach(control => control.disabled = false);
            busy = false;
        }
    }

    form.onsubmit = event => {
        event.preventDefault();
        if (submit.disabled) return;
        const data = {
            title: document.querySelector("#title").value.trim(),
            username: document.querySelector("#username").value.trim(),
            url: document.querySelector("#url").value.trim() || null,
            category: document.querySelector("#group").value.trim() || null,
        };
        if (item) {
            for (const field of Object.keys(data)) {
                if (data[field] === item[field]) delete data[field];
            }
        }
        if (password.value) data.password = password.value;
        if (!Object.keys(data).length) {
            clear();
            return;
        }
        const path = item ? "/credentials/" + item.id : "/credentials";
        save(editor, path, item ? "PATCH" : "POST", data, "Credential saved.");
    };

    confirm.onclick = () => {
        save(confirmation, "/credentials/" + item.id, "DELETE", undefined, "Credential deleted.");
    };

    function checkStrength() {
        const id = ++revision;
        clearTimeout(timer);
        strength.textContent = "";
        if (!password.value) return;
        if ([...password.value].length > 72) {
            strength.textContent = "Strength estimates cover up to 72 characters.";
            return;
        }
        timer = setTimeout(async () => {
            try {
                const result = await api("/passwords/strength", "POST", { password: password.value });
                if (revision === id) strength.textContent = "Estimated strength: " + result.label;
            } catch (failure) {
                if (revision === id) report(editor, failure);
            }
        }, 350);
    }

    password.oninput = checkStrength;
    generate.onclick = async () => {
        const length = document.querySelector("#length");
        if (!length.reportValidity()) return;
        const options = { length: length.valueAsNumber };
        for (const group of ["lowercase", "uppercase", "digits", "symbols"]) {
            options[group] = document.querySelector("#" + group).checked;
        }
        const alert = editor.querySelector('[role="alert"]');
        alert.textContent = "";
        if (!options.lowercase && !options.uppercase && !options.digits && !options.symbols) {
            alert.textContent = "Select at least one character group.";
            return;
        }
        const id = ++revision;
        clearTimeout(timer);
        generate.disabled = true;
        submit.disabled = true;
        try {
            const result = await api("/passwords/generate", "POST", options);
            if (revision !== id) return;
            password.value = result.password;
            checkStrength();
        } catch (failure) {
            if (revision === id) report(editor, failure);
        } finally {
            if (!busy) {
                generate.disabled = false;
                submit.disabled = false;
            }
        }
    };

    for (const dialog of [editor, confirmation]) {
        dialog.querySelector(".cancel").onclick = clear;
        dialog.oncancel = event => {
            event.preventDefault();
            if (!busy) clear();
        };
    }
    return { edit, remove, clear };
}
