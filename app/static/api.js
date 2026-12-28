async function request(path, options = {}) {
    const response = await fetch("/api/v1" + path, {
        credentials: "same-origin",
        cache: "no-store",
        ...options,
    });
    if (!response.ok) {
        const error = new Error("Request failed");
        error.status = response.status;
        throw error;
    }
    return response;
}

export async function api(path, method = "GET", data, headers = {}) {
    if (method !== "GET") {
        const token = await request("/auth/csrf");
        headers["X-CSRF-Token"] = (await token.json()).csrf_token;
    }
    let body = data;
    if (data !== undefined && !(data instanceof FormData)) {
        headers["Content-Type"] = "application/json";
        body = JSON.stringify(data);
    }
    const response = await request(path, { method, headers, body });
    if (response.status !== 204) {
        return response.json();
    }
}

export async function downloadBlob(path, signal) {
    const response = await request(path, { signal });
    return response.blob();
}

export function messageFor(error) {
    switch (error.status) {
        case 403:
            return "Request blocked. Reload the page and try again.";
        case 422:
            return "Check your entries and try again.";
        case 429:
            return "Too many attempts. Wait a minute before trying again.";
        case 503:
            return "Service unavailable. Try again later.";
        default:
            return "Unable to complete the request. Try again.";
    }
}
