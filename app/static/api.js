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
    if (response.status !== 204) {
        return response.json();
    }
}

export async function api(path, method = "GET", data) {
    const headers = {};
    if (method !== "GET") {
        const token = await request("/auth/csrf");
        headers["X-CSRF-Token"] = token.csrf_token;
    }
    if (data !== undefined) {
        headers["Content-Type"] = "application/json";
    }
    return request(path, { method, headers, body: JSON.stringify(data) });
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
