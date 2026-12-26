/* Optional UI smoke test: requires playwright and a Chromium executable. */
const {chromium}=require("playwright");
const assert=require("node:assert/strict");
const {pathToFileURL}=require("node:url");
const path=require("node:path");
const url=pathToFileURL(path.resolve(process.env.PB_HTML || path.join(__dirname,"index.html"))).href;
(async()=>{
  const browser=await chromium.launch({headless:true,...(process.env.CHROMIUM_PATH ? {executablePath:process.env.CHROMIUM_PATH} : {}),args:["--no-sandbox"]});
  try{
    const p=await browser.newPage({viewport:{width:1280,height:900},acceptDownloads:true});const errors=[];p.on("pageerror",e=>errors.push(e.message));
    await p.goto(url);await p.waitForFunction(()=>document.getElementById("rows").textContent==="8");
    assert.equal(await p.locator("#skills").textContent(),"3");
    assert.equal(await p.locator("#force").textContent(),"88%");
    await p.locator("#compare").click();assert.match(await p.locator("#comparison").textContent(),/통과/);
    await p.screenshot({path:"/tmp/pb-desktop.png",fullPage:true});
    const [download]=await Promise.all([p.waitForEvent("download"),p.locator("#export").click()]);
    const data=JSON.parse(require("node:fs").readFileSync(await download.path(),"utf8"));
    assert.equal(data.experience.samples.length,8);assert.equal(data.experience.samples[5].forceN,null);assert.equal(data.experience.source.sha256.length,64);
    await p.locator("#adapter").selectOption("jsonl");await p.locator("#run").click();await p.waitForFunction(()=>document.getElementById("rows").textContent==="8");
    assert.equal(await p.locator("#skills").textContent(),"3");
    await p.locator("#adapter").selectOption("csv");
    await p.locator("#file").setInputFiles({name:"user-log.csv",mimeType:"text/csv",buffer:Buffer.from("time_ms,held\n0,0\n100,1")});
    await p.waitForFunction(()=>document.getElementById("raw").value.includes("100,1"));await p.locator("#run").click();
    await p.waitForFunction(()=>document.getElementById("rows").textContent==="2");assert.equal(await p.locator("#skills").textContent(),"1");
    assert.match(await p.locator("#kind").textContent(),/사용자 입력/);
    await p.locator("#raw").fill("time_ms\n0\n0");await p.locator("#run").click();await p.waitForFunction(()=>document.getElementById("status").textContent.includes("변환 중단"));
    assert.equal(await p.locator("#export").isEnabled(),false);
    await p.locator("#sample").click();await p.waitForFunction(()=>document.getElementById("rows").textContent==="8");
    await p.setViewportSize({width:390,height:844});await p.screenshot({path:"/tmp/pb-mobile.png",fullPage:true});
    assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth <= innerWidth));
    assert.deepEqual(errors,[]);
    console.log("UI PASS: initial conversion, A/B comparison, JSON download, adapter switch, file upload, invalid input, mobile width, no page errors");
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
