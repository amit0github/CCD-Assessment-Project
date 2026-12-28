const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { chromium } = require("playwright");

const [origin, directory] = process.argv.slice(2);
const loginPassword = "FictionalLoginOnly42!";
const title = "BrowserSearchOnly <b>sample</b>";
const files = ["Photo.jpg", "Scan.png", "Report.pdf"];

async function account(page, email, register) {
    await page.goto(origin + (register ? "/register" : "/login"));
    await page.getByLabel("Email").fill(email);
    await page.getByLabel("Password", { exact: true }).fill(loginPassword);
    if (register) {
        await page.getByRole("button", { name: "Register" }).click();
        await page.getByText(/Registration processed/).waitFor();
        await page.getByLabel("Email").fill(email);
        await page.getByLabel("Password", { exact: true }).fill(loginPassword);
    }
    await page.getByRole("button", { name: "Sign in" }).click();
    await page.getByText(email, { exact: true }).waitFor();
}

async function signOut(page) {
    await page.getByRole("button", { name: "Sign out" }).click();
    await page.getByText("You have signed out.").waitFor();
}

async function createCredential(page) {
    await page.getByRole("button", { name: "Add credential" }).click();
    await page.getByLabel("Title").fill(title);
    await page.getByLabel("Username").fill("demo-user");
    await page.getByLabel("Category (optional)").fill("Work");
    await page.getByText("Password generator").click();
    await page.getByRole("button", { name: "Generate" }).click();
    await page.getByText(/Estimated strength/).waitFor();
    const generated = await page.locator("#password").inputValue();
    assert.equal(generated.length, 20);
    await page.getByRole("button", { name: "Save credential" }).click();
    await page.getByText("Credential saved.").waitFor();
    await page.getByText(title, { exact: true }).waitFor();
    assert.equal(await page.locator("#records b").count(), 0);
    assert.equal(await page.locator(".password").textContent(), "••••••••");
    await page.locator("#category").selectOption("Work");
    await page.getByLabel("Search", { exact: true }).fill("missing");
    await page.getByRole("button", { name: "Search" }).click();
    await page.getByText("No matching credentials.").waitFor();
    await page.getByLabel("Search", { exact: true }).fill("BrowserSearchOnly");
    await page.getByRole("button", { name: "Search" }).click();
    await page.getByText(title, { exact: true }).waitFor();
    await page.getByRole("button", { name: "Reveal" }).click();
    await page.getByRole("button", { name: "Copy" }).waitFor();
    assert.ok((await page.locator(".password").textContent()) === generated);
    await page.getByRole("button", { name: "Edit" }).click();
    await page.getByLabel("Title").fill("Edited sample");
    await page.locator("#password").fill("BrowserVaultOnly42!");
    await page.getByRole("button", { name: "Save credential" }).click();
    await page.getByText("Edited sample").waitFor();
    await page.getByRole("button", { name: "Reveal" }).click();
    await page.getByRole("button", { name: "Copy" }).waitFor();
    assert.ok((await page.locator(".password").textContent()) === "BrowserVaultOnly42!");
    await page.getByRole("link", { name: "Documents" }).click();
    await page.getByText("No documents yet.").waitFor();
    await page.goBack();
    await page.getByText("Edited sample").waitFor();
    assert.equal(await page.locator(".password").textContent(), "••••••••");
    console.log("PASS generation, strength, search, reveal, edit and masking");
}

async function upload(page, name) {
    await page.locator("#file").setInputFiles(path.join(directory, name));
    await page.getByRole("button", { name: "Upload" }).click();
    await page.getByRole("heading", { name, exact: true }).waitFor();
    assert.equal(await page.locator("#file").inputValue(), "");
}

async function download(page, name) {
    const pending = page.waitForEvent("download");
    await page.locator("li").filter({ hasText: name }).getByText("Download").click();
    const download = await pending;
    assert.equal(download.suggestedFilename(), name);
    const actual = fs.readFileSync(await download.path());
    assert.ok(actual.equals(fs.readFileSync(path.join(directory, name))));
    await download.delete();
}

async function remove(page, name, type) {
    const row = page.locator("li").filter({ hasText: name });
    await row.getByRole("button", { name: "Delete" }).click();
    assert.equal(await page.locator("#confirmation strong").textContent(), name);
    await page.getByRole("button", { name: "Cancel" }).click();
    await row.waitFor();
    await row.getByRole("button", { name: "Delete" }).click();
    await page.getByRole("button", { name: "Delete " + type }).click();
    await row.waitFor({ state: "hidden" });
    await page.getByText(new RegExp(type + " deleted", "i")).waitFor();
}

async function run(browser, width) {
    const page = await browser.newPage({ viewport: { width, height: 844 } });
    const owner = "owner" + width + "@example.com";
    const other = "second" + width + "@example.com";
    const errors = [];
    const writes = [];
    page.setDefaultTimeout(8000);
    page.on("pageerror", error => errors.push(error.name));
    page.on("request", request => {
        if (request.method() !== "GET") writes.push(request.headers()["x-csrf-token"] !== undefined);
        if (request.url().includes("BrowserSearchOnly")) errors.push("Search text in URL");
    });
    try {
        await page.goto(origin);
        await page.getByText("API online").waitFor();
        await page.getByText("HTTP 200").waitFor();
        await page.getByRole("link", { name: "API documentation" }).click();
        await page.getByText("/health", { exact: true }).first().waitFor();
        await account(page, owner, true);
        await createCredential(page);
        await page.getByRole("link", { name: "Documents" }).click();
        await page.locator("#file").setInputFiles({
            name: "Invalid.png", mimeType: "image/png", buffer: Buffer.from("invalid"),
        });
        await page.getByRole("button", { name: "Upload" }).click();
        await page.getByText(/Invalid document/).waitFor();
        for (const name of files) await upload(page, name);
        await page.reload();
        for (const name of files) await download(page, name);
        console.log("PASS invalid upload recovery and byte-identical JPEG, PNG and PDF downloads");
        await signOut(page);
        await account(page, other, true);
        await page.getByText("No credentials yet.").waitFor();
        await page.getByRole("link", { name: "Documents" }).click();
        await page.getByText("No documents yet.").waitFor();
        assert.equal(await page.locator("#records li").count(), 0);
        await signOut(page);
        await account(page, owner, false);
        await page.getByText("Edited sample").waitFor();
        await remove(page, "Edited sample", "credential");
        await page.getByRole("link", { name: "Documents" }).click();
        for (const name of files) await remove(page, name, "document");
        await page.reload();
        await page.getByText("No documents yet.").waitFor();
        assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
        assert.ok(await page.evaluate(() => !localStorage.length && !sessionStorage.length && !document.cookie));
        await signOut(page);
        await page.goto(origin + "/vault");
        await page.getByText(/Your session has ended/).waitFor();
        assert.ok(writes.length > 0 && writes.every(Boolean));
        assert.deepEqual(errors, []);
        console.log("PASS account isolation, confirmed deletion, logout and protected access");
    } finally {
        await page.context().close();
    }
}

async function main() {
    if (!/^http:\/\/127\.0\.0\.1:\d+$/.test(origin)) throw new Error("Use the local test runner");
    const browser = await chromium.launch({ executablePath: process.env.CLOUDVAULT_CHROMIUM });
    try {
        console.log("Chromium", browser.version());
        for (const width of [1280, 390]) {
            console.log("Viewport", width, "x 844");
            await run(browser, width);
        }
    } finally {
        await browser.close();
    }
}

main().catch(error => {
    console.error(error);
    process.exitCode = 1;
});
