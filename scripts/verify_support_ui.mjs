/* Live UI verification against the local compose stack. Run with Node from the project root. */
import assert from "node:assert/strict";
import { createRequire } from "node:module";
const require = createRequire(new URL("../frontend/package.json", import.meta.url));
const { chromium } = require("playwright");
const browser = await chromium.launch({channel: process.env.AG_BROWSER_CHANNEL || "msedge"});
const origin = "http://127.0.0.1:5173";
try {
  for (const [name, width, height] of [["desktop", 1440, 940], ["phone", 390, 844]]) {
    const page = await browser.newPage({viewport: {width, height}});
    page.setDefaultNavigationTimeout(60000);
    const errors = [];
    page.on("pageerror", e => errors.push(e.message));
    page.on("response", r => { if(r.url().startsWith(origin + "/api/") && r.status() >= 500) errors.push(r.status()+" "+r.url()); });
    await page.goto(origin);
    const login = async (user, password) => {
      await page.getByLabel("Username").fill(user);
      await page.getByLabel("Password").fill(password);
      await page.getByRole("button", {name:"Sign in",exact:true}).click();
      await page.getByRole("heading", {name:"Security overview"}).waitFor();
    };
    await login("soban","soban123");
    await page.getByRole("link",{name:"Investigation timeline"}).click();
    await page.getByText(/Local agent .*Redirect payout/).first().waitFor();
    await page.goto(origin+"/approvals");
    await page.getByText(/do not have access/i).first().waitFor();
    await page.getByRole("button",{name:/Account menu/}).click();
    await page.getByRole("menuitem",{name:"Sign out"}).click();
    await page.goto(origin);
    await login("demo-admin","demo-change-me");
    const links = await page.locator('nav[aria-label="Primary"] a').evaluateAll(nodes=>nodes.map(n=>n.pathname));
    assert.equal(new Set(links).size, 15);
    for (const path of links) {
      if (new URL(page.url()).pathname !== path) {
        if (width < 720) await page.getByRole("button", {name:"Open navigation"}).click();
        await page.locator('nav[aria-label="Primary"] a[href="'+path+'"]').click();
        await page.waitForURL(url => url.pathname === path);
      }
      await page.locator("main").waitFor();
      await page.waitForLoadState("networkidle");
      assert.ok(await page.locator("main").innerText(), path+" empty");
      if (path === "/" && process.env.AG_PREVIEW_DIR) {
        await page.screenshot({path:process.env.AG_PREVIEW_DIR + "/agentguard-" + name + ".png"});
      }
      const overflow = await page.evaluate(()=>document.documentElement.scrollWidth - innerWidth);
      if (overflow > 2) errors.push(path+" overflow "+overflow+"px");
    }
    assert.deepEqual(errors, []);
    console.log(name+": login, viewer denial, investigation trace, logout and all "+links.length+" sidebar pages passed.");
    await page.close();
  }
} finally { await browser.close(); }
