"use strict";
// Before anything is painted: which computer is this? The style sheet shows the one button that fits. Everything else is in khubin.js.
{
  const root = document.documentElement, ua = navigator.userAgent;
  const here = /Android|iPhone|iPad|iPod/.test(ua) || (navigator.maxTouchPoints > 1 && (/Mac/.test(ua) || (/Linux/.test(ua) && matchMedia("(pointer: coarse)").matches))) ? "phone"      // an iPad calls itself a Mac, an Android tablet a Linux computer
    : /Mac OS X/.test(ua) ? "mac" : /Windows/.test(ua) ? "windows" : /Linux|X11/.test(ua) && !/CrOS/.test(ua) ? "ubuntu" : "";
  root.classList.add("js");
  // The browser inside LINE and Facebook on Android enlarges all letters by the phone's own setting. The big lines are exactly as wide as the page: they must not grow with them.
  root.style.fontSize = "100px";
  const grown = parseFloat(getComputedStyle(root).fontSize) / 100;
  root.style.fontSize = "";
  if (grown > 1.01) root.style.setProperty("--grown", grown);
  // khubin.js did not come, or this browser cannot read it: then no buttons that do nothing
  addEventListener("error", (e) => { if (/khubin\.js/.test((e.target && e.target.src) || e.filename || "") && !document.querySelector("#air")) root.classList.remove("js"); }, true);
  if (here) root.dataset.os = here;                     // of any other computer we know nothing: it sees all four files
  if (/Edg\//.test(ua)) root.dataset.edge = "";         // Edge likes to hold back a file that it does not know
  if (here === "windows" && navigator.userAgentData && navigator.userAgentData.getHighEntropyValues)
    navigator.userAgentData.getHighEntropyValues(["architecture"]).then(({ architecture }) => { if (architecture === "arm") root.dataset.os = "arm"; }, () => {});
}
