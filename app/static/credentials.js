import { api } from "./api.js";
import { credentialDialogs } from "./credential-dialogs.js";

const pageSize = 50;
const template = document.querySelector("#credential");
const filters = document.querySelector("#filters");
const category = document.querySelector("#category");
const suggestions = document.querySelector("#categories");
const pages = document.querySelector("#pages");
const previous = document.querySelector("#previous");
const next = document.querySelector("#next");
const add = document.querySelector("#add");

export function credentialView({ records, notice, error, handleError }) {
    let offset = 0;
    let search = {};
    let requestId = 0;
    let categoryRequest = 0;
    let active;
    const dialogs = credentialDialogs(refresh, handleError);

    function mask() {
        if (!active) return;
        clearTimeout(active.timer);
        active.password.textContent = "••••••••";
        active.reveal.textContent = "Reveal";
        active.reveal.removeAttribute("aria-busy");
        active.copy.hidden = true;
        active.status.textContent = "";
        active = null;
    }

    function clear() {
        requestId++;
        categoryRequest++;
        mask();
        dialogs.clear();
        filters.reset();
        category.length = 1;
        suggestions.replaceChildren();
        records.replaceChildren();
        notice.textContent = "";
        error.textContent = "";
    }

    async function revealPassword(item, row) {
        const reveal = row.querySelector(".reveal");
        if (active?.reveal === reveal) {
            mask();
            return;
        }
        mask();
        const view = {
            reveal,
            password: row.querySelector(".password"),
            copy: row.querySelector(".copy"),
            status: row.querySelector('[role="status"]'),
        };
        active = view;
        reveal.setAttribute("aria-busy", "true");
        try {
            const result = await api("/credentials/" + item.id + "/reveal", "POST");
            if (active !== view) return;
            view.password.textContent = result.password;
            reveal.textContent = "Hide";
            reveal.removeAttribute("aria-busy");
            view.copy.hidden = false;
            view.timer = setTimeout(mask, 30000);
        } catch (failure) {
            if (active !== view) return;
            mask();
            handleError(failure);
        }
    }

    function card(item) {
        const row = template.content.firstElementChild.cloneNode(true);
        row.querySelector("h2").textContent = item.title;
        row.querySelector(".username").textContent = item.username;
        row.querySelector(".url").textContent = item.url;
        row.querySelector(".category").textContent = item.category;
        row.querySelector(".reveal").onclick = () => revealPassword(item, row);
        row.querySelector(".copy").onclick = async () => {
            const view = active;
            if (!view) return;
            try {
                await navigator.clipboard.writeText(view.password.textContent);
                if (active === view) view.status.textContent = "Password copied.";
            } catch {
                if (active === view) view.status.textContent = "Copy failed. Check clipboard permissions.";
            }
        };
        row.querySelector(".edit").onclick = () => {
            mask();
            dialogs.edit(item);
        };
        row.querySelector(".delete").onclick = () => {
            mask();
            dialogs.remove(item);
        };
        return row;
    }

    async function load(message = "") {
        const id = ++requestId;
        mask();
        error.textContent = "";
        notice.textContent = "Loading credentials…";
        records.replaceChildren();
        pages.hidden = true;
        const limit = pageSize + 1;
        const filtered = search.query || search.category;
        try {
            const items = filtered
                ? await api("/credentials/search", "POST", { ...search, limit, offset })
                : await api("/credentials?limit=" + limit + "&offset=" + offset);
            if (id !== requestId) return;
            records.replaceChildren(...items.slice(0, pageSize).map(card));
            if (!items.length && offset > 0) {
                offset -= pageSize;
                return load(message);
            }
            notice.textContent = message;
            if (!items.length) {
                const empty = filtered ? "No matching credentials." : "No credentials yet.";
                notice.textContent = [message, empty].filter(Boolean).join(" ");
            }
            previous.disabled = offset === 0;
            next.disabled = items.length <= pageSize;
            pages.hidden = previous.disabled && next.disabled;
            document.querySelector("#page").textContent = "Page " + (offset / pageSize + 1);
        } catch (failure) {
            if (id !== requestId) return;
            notice.textContent = "";
            handleError(failure);
        }
    }

    async function refreshCategories() {
        const id = ++categoryRequest;
        try {
            const names = await api("/credentials/categories");
            if (id !== categoryRequest) return;
            const selected = category.value;
            category.length = 1;
            suggestions.replaceChildren();
            for (const name of names) {
                category.add(new Option(name, name));
                suggestions.append(new Option(name, name));
            }
            category.value = names.includes(selected) ? selected : "";
        } catch (failure) {
            if (id !== categoryRequest) return;
            if (failure.status === 409) {
                error.textContent = "Search and filters support up to 1,000 credentials. Clear filters to browse.";
            } else {
                handleError(failure);
            }
        }
    }

    function refresh(message) {
        if (message) {
            filters.reset();
            search = {};
            offset = 0;
        }
        refreshCategories();
        return load(message);
    }

    add.onclick = () => {
        mask();
        dialogs.edit();
    };
    filters.onsubmit = event => {
        event.preventDefault();
        search = { query: document.querySelector("#query").value.trim(), category: category.value || null };
        offset = 0;
        load();
    };
    filters.oninput = mask;
    document.querySelector("#clear-filters").onclick = () => {
        filters.reset();
        search = {};
        offset = 0;
        refresh();
    };
    previous.onclick = () => {
        offset -= pageSize;
        load();
    };
    next.onclick = () => {
        offset += pageSize;
        load();
    };
    document.addEventListener("visibilitychange", () => {
        if (document.hidden) mask();
    });
    return { load: refresh, clear, mask };
}
