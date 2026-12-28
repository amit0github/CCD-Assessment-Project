import { api } from "./api.js";
import { confirmation } from "./confirmation.js";
import { credentialDialogs } from "./credential-dialogs.js";
import { recordList } from "./record-list.js";

const template = document.querySelector("#credential");
const filters = document.querySelector("#filters");
const category = document.querySelector("#category");
const suggestions = document.querySelector("#categories");
const add = document.querySelector("#add");

export function credentialView(context) {
    const { error, handleError } = context;
    const list = recordList(context, card, mask);
    const deletion = confirmation(context, refresh);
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
        categoryRequest++;
        dialogs.clear();
        filters.reset();
        category.length = 1;
        suggestions.replaceChildren();
        deletion.clear();
        list.clear();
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
            deletion.open(item);
        };
        return row;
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
        filters.reset();
        refreshCategories();
        return list.refresh(message);
    }

    add.onclick = () => {
        mask();
        dialogs.edit();
    };
    filters.onsubmit = event => {
        event.preventDefault();
        const query = document.querySelector("#query").value.trim();
        const search = { query, category: category.value || null };
        list.refresh("", query || category.value ? search : undefined);
    };
    filters.oninput = mask;
    document.querySelector("#clear-filters").onclick = () => refresh();
    document.addEventListener("visibilitychange", () => {
        if (document.hidden) mask();
    });
    return { load: refresh, clear, mask };
}
