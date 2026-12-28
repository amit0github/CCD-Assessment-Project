const statusText = document.querySelector("#status");
const responseText = document.querySelector("#response");
const retry = document.querySelector("#retry");

async function checkHealth() {
    retry.disabled = true;
    statusText.dataset.state = "checking";
    statusText.textContent = "Checking the API…";
    responseText.textContent = "—";

    try {
        const response = await fetch("/health", {
            cache: "no-store",
            signal: AbortSignal.timeout(5000),
        });
        responseText.textContent = `HTTP ${response.status}`;
        if (response.status !== 200 || (await response.json()).status !== "ok") {
            throw new Error("Unexpected health response");
        }
        statusText.dataset.state = "online";
        statusText.textContent = "API online";
    } catch {
        statusText.dataset.state = "error";
        statusText.textContent = "API unavailable";
    } finally {
        retry.disabled = false;
    }
}

retry.addEventListener("click", checkHealth);
checkHealth();
