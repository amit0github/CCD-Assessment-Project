import { api } from "./api.js";

const pageSize = 50;

export function recordList({ section, records, notice, error, handleError }, card, beforeClear) {
    const pages = document.querySelector("#pages");
    const previous = document.querySelector("#previous");
    const next = document.querySelector("#next");
    let offset = 0;
    let requestId = 0;
    let filters;

    function clear() {
        beforeClear?.();
        requestId++;
        records.replaceChildren();
        pages.hidden = true;
        notice.textContent = "";
        error.textContent = "";
    }

    async function load(message = "") {
        clear();
        const id = requestId;
        notice.textContent = "Loading " + section + "…";
        const limit = pageSize + 1;
        try {
            const items = filters
                ? await api("/credentials/search", "POST", { ...filters, limit, offset })
                : await api("/" + section + "?limit=" + limit + "&offset=" + offset);
            if (id !== requestId) return;
            if (!items.length && offset > 0) {
                offset -= pageSize;
                return load(message);
            }
            records.replaceChildren(...items.slice(0, pageSize).map(card));
            notice.textContent = message;
            if (!items.length) {
                const empty = filters ? "No matching credentials." : "No " + section + " yet.";
                notice.textContent = [message, empty].filter(Boolean).join(" ");
            }
            previous.disabled = offset === 0;
            next.disabled = items.length <= pageSize;
            pages.hidden = previous.disabled && next.disabled;
            document.querySelector("#page").textContent = "Page " + (offset / pageSize + 1);
        } catch (failure) {
            if (id !== requestId) return;
            notice.textContent = message;
            handleError(failure);
        }
    }

    previous.onclick = () => {
        offset -= pageSize;
        load();
    };
    next.onclick = () => {
        offset += pageSize;
        load();
    };
    return {
        clear,
        refresh(message, search) {
            offset = 0;
            filters = search;
            return load(message);
        },
    };
}
