/* Run against local Compose after start_ai.ps1. Only synthetic data is uploaded. */
import assert from "node:assert/strict";
import { createRequire } from "node:module";
const require = createRequire(new URL("../frontend/package.json", import.meta.url));
const { chromium } = require("playwright");
const browser = await chromium.launch({ channel: process.env.AG_BROWSER_CHANNEL || "msedge" });
const page = await browser.newPage({viewport: {width: 1380, height: 914}});
const pdf = process.env.AG_TEST_PDF === "1";
const filename = "Aurora-" + Date.now() + (pdf ? ".pdf" : ".txt");
const policy = "Project Aurora policy. The refund deadline is 37 days after delivery. Customers must keep the original receipt.";
let content = Buffer.from(policy);
if (pdf) {
  const fixture = await browser.newPage();
  await fixture.setContent("<p>" + policy + "</p>");
  content = await fixture.pdf();
  await fixture.close();
}
page.setDefaultTimeout(60000);
page.on("pageerror", err => console.error(err.message));
page.on("response", r => { if (r.status() >= 400) console.error(r.status(), new URL(r.url()).pathname); });
try {
  await page.goto("http://127.0.0.1:5173/knowledge");
  await page.getByLabel("Username").fill("demo-admin");
  await page.getByLabel("Password").fill("demo-change-me");
  await page.getByRole("button", {name:"Sign in",exact:true}).click();
  await page.getByText("qwen-local · Local", {exact:false}).first().waitFor();
  await page.locator('input[type=file]').setInputFiles({
    name: filename, mimeType: pdf ? "application/pdf" : "text/plain",
    buffer: content
  });
  await page.getByRole("button", {name:"Remove " + filename}).waitFor();
  await page.getByLabel("Question",{exact:true}).fill("What is the refund deadline for Project Aurora?");
  const reply = page.waitForResponse(r => r.url().endsWith("/knowledge/ask"), { timeout:120000 });
  await page.getByRole("button", {name:/Ask model/}).click();
  const response = await reply;
  assert.equal(response.status(),200);
  const result = await response.json();
  console.log("Local model returned", result.answer);
  assert.ok(result.generated && result.sources[0].name === filename);
  await page.locator(".kb-answer").waitFor();
  for (const [width,height] of [[1380,914],[390,844]]) {
    await page.setViewportSize({width,height});
    await page.evaluate(async () => {
      await new Promise(resolve => requestAnimationFrame(resolve));
      await Promise.all(document.getAnimations().filter(a => a instanceof CSSTransition).map(a => a.finished.catch(() => {})));
    });
    if (process.env.AG_PREVIEW_DIR) await page.screenshot({path:process.env.AG_PREVIEW_DIR + "/knowledge-" + width + ".png", fullPage:true});
    const overflow = await page.evaluate(()=>document.documentElement.scrollWidth - innerWidth);
    assert.ok(overflow <= 2, "Page overflow " + overflow);
  }
  assert.match(result.answer,/37/);
  console.log("Desktop and phone passed.");
} finally {
  const button = page.getByRole("button", {name:"Remove " + filename});
  if (await button.isVisible()) {
    page.once("dialog", dialog => dialog.accept());
    const deleted = page.waitForResponse(r => r.request().method() === "DELETE");
    await button.click();
    assert.equal((await deleted).status(), 204);
    await button.waitFor({state:"detached"});
  }
  await browser.close();
}
