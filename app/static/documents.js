import { api, downloadBlob, messageFor } from "./api.js";
import { confirmation } from "./confirmation.js";
import { recordList } from "./record-list.js";

const formats = {
    jpg: "image/jpeg",
    jpeg: "image/jpeg",
    png: "image/png",
    pdf: "application/pdf",
};
const maxBytes = 5 * 1024 * 1024;

function describe(size, type) {
    const label = type === "application/pdf" ? "PDF" : type.split("/")[1].toUpperCase();
    return label + " · " + size.toLocaleString("en-GB") + " bytes";
}

function validate(file) {
    if (!file.size) return "Choose a non-empty file.";
    if (file.size > maxBytes) return "File exceeds 5 MiB. Choose a smaller file.";
    const extension = file.name.split(".").pop().toLowerCase();
    if (!file.name.includes(".") || !formats[extension] || file.type !== formats[extension]) {
        return "Choose a JPEG, PNG or PDF with a matching file extension.";
    }
    if ([...file.name].length > 120 || file.name.startsWith(".") || file.name.trim() !== file.name) {
        return "Use a filename of up to 120 characters without a leading dot or surrounding spaces.";
    }
    return "";
}

export function documentView(context) {
    const form = document.querySelector("#upload-form");
    const input = document.querySelector("#file");
    const upload = document.querySelector("#upload");
    const info = document.querySelector("#file-info");
    const error = document.querySelector("#file-error");
    const template = document.querySelector("#document-row");
    let downloads = new AbortController();
    let retryKey;
    const list = recordList(context, card, cancelDownloads);
    const deletion = confirmation(context, list.refresh);

    function cancelDownloads() {
        downloads.abort();
        downloads = new AbortController();
    }

    function clearSelection() {
        form.reset();
        retryKey = null;
        info.textContent = "";
        error.textContent = "";
        upload.disabled = true;
        input.removeAttribute("aria-invalid");
    }

    input.onchange = () => {
        retryKey = null;
        const file = input.files[0];
        if (!file) return clearSelection();
        error.textContent = validate(file);
        upload.disabled = !!error.textContent;
        input.setAttribute("aria-invalid", String(upload.disabled));
        info.textContent = upload.disabled ? "" : describe(file.size, file.type);
    };

    form.onsubmit = async event => {
        event.preventDefault();
        if (upload.disabled) return;
        const body = new FormData();
        body.append("file", input.files[0]);
        retryKey ||= crypto.randomUUID();
        const key = retryKey;
        input.disabled = upload.disabled = true;
        upload.textContent = "Uploading…";
        error.textContent = "";
        try {
            await api("/documents", "POST", body, { "Idempotency-Key": key });
            if (key !== retryKey) return;
            clearSelection();
            list.refresh("Document uploaded.");
        } catch (failure) {
            if (key !== retryKey) return;
            if (failure.status === 401) {
                context.handleError(failure);
                return;
            }
            const messages = {
                413: "File exceeds 5 MiB. Choose a smaller file.",
                422: "Invalid document. Check the file contents, format and filename, then choose another file.",
                409: "Upload conflict. Choose the file again to start a new upload.",
            };
            error.textContent = messages[failure.status] || messageFor(failure);
            upload.disabled = !!messages[failure.status];
            input.setAttribute("aria-invalid", String(upload.disabled));
        } finally {
            input.disabled = false;
            upload.textContent = "Upload";
        }
    };

    async function download(item, row) {
        const button = row.querySelector(".download");
        const status = row.querySelector('[role="status"]');
        const signal = downloads.signal;
        button.disabled = true;
        status.textContent = "Downloading…";
        try {
            const blob = await downloadBlob("/documents/" + item.id + "/download", signal);
            if (signal.aborted) return;
            if (blob.size !== item.size_bytes || blob.type !== item.content_type) {
                status.textContent = "Download did not match the listed file. Try again.";
                return;
            }
            const link = document.createElement("a");
            link.download = item.filename;
            const objectUrl = URL.createObjectURL(blob);
            link.href = objectUrl;
            link.click();
            setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
            status.textContent = "Download started.";
        } catch (failure) {
            if (signal.aborted) return;
            status.textContent = "";
            context.handleError(failure);
        } finally {
            button.disabled = false;
        }
    }

    function card(item) {
        const row = template.content.firstElementChild.cloneNode(true);
        row.querySelector("h2").textContent = item.filename;
        row.querySelector(".metadata-line").textContent = describe(item.size_bytes, item.content_type);
        row.querySelector(".download").onclick = () => download(item, row);
        row.querySelector(".delete").onclick = () => deletion.open(item);
        return row;
    }

    return {
        load: list.refresh,
        clear() {
            clearSelection();
            deletion.clear();
            list.clear();
        },
    };
}
