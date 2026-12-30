"use strict";
// Before anything is painted: which computer is this? The style sheet shows the one button that fits. Everything else is in khubin.js.
{
  const root = document.documentElement, ua = navigator.userAgent;
  const here = /Android|iPhone|iPad|iPod/.test(ua) || (/Mac/.test(ua) && navigator.maxTouchPoints > 1) || (/Linux/.test(ua) && matchMedia("(pointer: coarse)").matches) ? "phone"      // an iPad calls itself a Mac, an Android tablet a Linux computer
    : /Mac OS X/.test(ua) ? "mac" : /Windows/.test(ua) ? "windows" : /Linux|X11/.test(ua) && !/CrOS/.test(ua) ? "ubuntu" : "";
  root.classList.add("js");
  // The browser inside LINE and Facebook on Android enlarges all letters by the phone's own setting. The big lines are exactly as wide as the page: they must not grow with them.
  root.style.fontSize = "100px";
  const grown = parseFloat(getComputedStyle(root).fontSize) / 100;
  root.style.fontSize = "";
  if (grown > 1.01) root.style.setProperty("--grown", grown);
  // Safari counts the width of the page twice in the size of letters when somebody enlarges the page (Cmd +)
  const twice = () => {
    root.style.fontSize = "100vw";
    const times = parseFloat(getComputedStyle(root).fontSize) / root.clientWidth / Math.max(1, grown);
    root.style.fontSize = "";
    if (times > 1.06) root.style.setProperty("--twice", times); else root.style.removeProperty("--twice");
  };
  twice();
  addEventListener("resize", twice);
  // khubin.js did not come, or this browser cannot read it: then no buttons that do nothing
  addEventListener("error", (e) => { if (/khubin\.js/.test((e.target && e.target.src) || e.filename || "") && !document.querySelector("#air")) root.classList.remove("js"); }, true);
  // Who pressed a link twice to come here (the other language, the page for a wrong address): the second press lands on this page, on the link back or on the download. It counts for nothing.
  addEventListener("click", (e) => { if (e.detail && e.timeStamp < 600 && e.target.closest("a")) { e.preventDefault(); e.stopImmediatePropagation(); } }, true);
  if (here) root.dataset.os = here;                     // of any other computer we know nothing: it sees all four files
  if (/Edg\//.test(ua)) root.dataset.edge = "";         // Edge likes to hold back a file that it does not know
  if (here === "windows" && navigator.userAgentData && navigator.userAgentData.getHighEntropyValues)
    navigator.userAgentData.getHighEntropyValues(["architecture"]).then(({ architecture }) => { if (architecture === "arm") root.dataset.os = "arm"; }, () => {});
}
