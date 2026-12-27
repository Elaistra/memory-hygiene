// Runs in a temporary copy of the standalone page. Keep all output in memory.
(async () => {
  const check = (ok, label) => { if (!ok) throw new Error(label); };
  const click = id => $(id).click();
  const cards = () => document.querySelectorAll(".finding").length;
  // Synchronous bytes keep the command-line browser's virtual clock independent of file I/O.
  const file = (name, text) => {
    const bytes = typeof text === "string" ? new TextEncoder().encode(text) : text;
    return {name, size: bytes.length, arrayBuffer: async () => bytes.buffer};
  };
  const read = files => loadFiles(pickedSelection(files));
  const paste = text => {
    $("paste").value = text;
    $("paste").dispatchEvent(new Event("input"));
  };
  let copied = "", downloaded = "";
  Object.defineProperty(navigator, "clipboard", {value: {writeText: async text => { copied = text; }}});
  document.execCommand = () => { throw new Error("Unexpected clipboard fallback"); };
  downloadMarkdown = text => { downloaded = text; };
  const cleared = () => {
    check($("copyPrompt").disabled && $("export").disabled && $("stampDates").hidden, "stale actions");
    check(!cards() && !$("dateFiles").children.length && !$("promptText").value, "stale notes");
  };

  click("english");
  const notes = Array.from({length: 32}, (_, i) => file(i + ".md", "# Note " + i));
  notes.push(file("z.md", "# Last\nverified: " + engine.localDate() + "\n[Link](missing.md)"));
  await read(notes);
  check(cards() === 30 && !$("more").hidden && !document.querySelector(".severity.error"), "first page");
  click("errorsOnly");
  check(cards() === 1 && $("more").hidden && $("findings").textContent.includes("z.md"), "late error");
  check($("outputScope").textContent.includes("1 of 33"), "visible count");
  click("chinese");
  check($("outputScope").textContent.includes("1 / 33"), "localized count");
  document.querySelector('#filters [data-rule="MH005"]').click();
  check(!cards() && $("more").hidden, "rule and severity intersection");
  click("copyPrompt"); click("export");
  for (const text of [copied, downloaded]) {
    check((text.match(/MH005/g) || []).length === 32 && text.includes("MH006"), "incomplete output");
  }
  click("errorsOnly"); click("more");
  check(cards() === 32 && $("more").hidden, "filtered pagination");

  click("stampDates");
  const old = [...$("dateFiles").querySelectorAll("button")].slice(0, 2);
  check(old.length === 2, "date actions unavailable");
  click("stampDates");
  copied = downloaded = "";
  old.forEach(button => button.click());
  check(!copied && !downloaded, "closing panel still active");
  click("stampDates");
  $("promptPreview").open = true;
  $("promptPreview").ontoggle();
  check($("promptText").value.includes("z.md"), "preview missing");
  const failed = read([file("broken.md", new Uint8Array([255]))]);
  cleared();
  await failed;
  check($("noticeText").textContent.includes("broken.md"), "missing file error");
  cleared();
  click("english"); click("allMd"); click("pasteTab"); click("filesTab");
  cleared();

  let release;
  const pending = loadFiles(new Promise(resolve => { release = resolve; }));
  await read([file("new.md", "- [ ] Current file")]);
  release(pickedSelection([file("old.md", "- [ ] Superseded")]));
  await pending;
  click("copyPrompt");
  check(copied.includes("Current file") && !copied.includes("Superseded"), "late selection");
  const abandoned = loadFiles(new Promise(resolve => { release = resolve; }));
  click("pasteTab");
  paste("- [ ] First paste");
  release(pickedSelection([file("late.md", "- [ ] Late file")]));
  await abandoned;
  await new Promise(resolve => setTimeout(resolve, 250));
  click("stampDates");
  const stale = [...$("dateFiles").querySelectorAll("button")];
  copied = downloaded = "";
  paste("- [ ] Second paste");
  cleared();
  click("chinese"); click("allMd"); click("copyPrompt"); click("export");
  stale.forEach(button => button.click());
  check(stale.length === 2 && !copied && !downloaded, "stale output while typing");
  await new Promise(resolve => setTimeout(resolve, 250));
  click("copyPrompt");
  check(copied.includes("Second paste") && !copied.includes("First paste"), "paste recovery");
  click("filesTab");
  cleared();
  document.body.dataset.checks = "passed";
})().catch(error => { document.body.textContent = String(error); });
