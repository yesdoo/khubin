"""Fetches every page that the dossier rests on and looks for the words that matter. A page that has changed shows here first.

    python3 -I check_sources.py [part of a name]          prints one line per source; ends with 1 when something is not there any more
"""
from __future__ import annotations

import base64
import html
import re
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor

GH = "https://raw.githubusercontent.com/"
CR = GH + "chromium/chromium/159.0.8154.113/"
API = "https://learn.microsoft.com/en-us/windows/win32/api/"
WIN = "https://learn.microsoft.com/en-us/windows/win32/"
FF = GH + "mozilla-firefox/firefox/"
PT = GH + "microsoft/PowerToys/main/src/"
TERM = GH + "microsoft/terminal/main/src/"

# name, address, words (regular expressions; "!" in front: must not be there)
SOURCES: list[tuple[str, str, list[str]]] = [
    # ---- browsers and the programs made of them
    ("chrome-stable", "https://chromiumdash.appspot.com/fetch_releases?channel=Stable&platform=Windows&num=3", [r"159\.0\.8154\.\d+"]),
    ("chrome-uia-on", CR + "ui/accessibility/platform/ax_platform.h", [r"uia_provider_enabled_[^;]*= true;"]),
    ("chrome-uia-blog", "https://developer.chrome.com/blog/windows-uia-support-update", [r"\b138\b", r"UI Automation"]),
    ("chrome-uia-policy", CR + "components/policy/resources/templates/policy_definitions/Accessibility/UiAutomationProviderEnabled.yaml", [r"125-146"]),
    ("chrome-first-question", CR + "ui/accessibility/platform/ax_platform_node_win.cc", [r"NotifyAPIObserverForPropertyRequest\(property_id\)", r"require information gated behind the kInlineTextBoxes"]),
    ("chrome-modes", CR + "content/browser/accessibility/browser_accessibility_state_impl.cc",
     [r"kAXModeBasic \| ui::AXMode::kExtendedProperties", r"kAXModeBasic \| ui::AXMode::kInlineTextBoxes"]),
    ("chrome-hidden-tabs", CR + "content/common/features.cc", [r"kProgressiveAccessibilityPhase2,\s+base::FEATURE_DISABLED_BY_DEFAULT"]),
    ("chrome-complete", CR + "ui/accessibility/ax_mode.h", [r"kAXModeComplete\(AXMode::kNativeAPIs \|\s*AXMode::kWebContents \|\s*AXMode::kInlineTextBoxes \|\s*AXMode::kExtendedProperties\)"]),
    ("chrome-point", CR + "ui/accessibility/platform/browser_accessibility_manager.cc", [r"BrowserAccessibilityManager::CachingAsyncHitTest"]),
    ("chromium-140", GH + "chromium/chromium/140.0.7339.207/ui/accessibility/accessibility_features.cc", [r'kUiaProvider, "UiaProvider", base::FEATURE_DISABLED_BY_DEFAULT']),
    ("chromium-141", GH + "chromium/chromium/141.0.7390.125/ui/accessibility/accessibility_features.cc", [r'kUiaProvider,(?: "UiaProvider",)? base::FEATURE_ENABLED_BY_DEFAULT']),
    ("chromium-142", GH + "chromium/chromium/142.0.7444.175/ui/accessibility/accessibility_features.cc", [r"kUiaProvider,(?: \"UiaProvider\",)? base::FEATURE_ENABLED_BY_DEFAULT"]),
    ("chromium-old-wake", GH + "chromium/chromium/138.0.7204.251/content/browser/renderer_host/legacy_render_widget_host_win.cc", [r"kIdScreenReaderHoneyPot|OnScreenReaderHoneyPotQueried"]),
    ("electron-releases", "https://releases.electronjs.org/releases.json", [r'"version":"38\.8\.6"', r'"version":"43\.10\.1"']),
    ("electron-38-support", GH + "electron/electron/v38.8.6/shell/browser/api/electron_api_app.cc", [r"IsAccessibilitySupportEnabled\(\) \{[^}]*kAXModeComplete"]),
    ("electron-43-support", GH + "electron/electron/v43.10.1/shell/browser/api/electron_api_app.cc", [r"IsAccessibilitySupportEnabled\(\) \{[^}]*kAXModeComplete"]),
    ("firefox-uia-on", FF + "main/modules/libpref/init/StaticPrefList.yaml", [r"name: accessibility\.uia\.enable\s+type: uint32_t\s+value: 2"]),
    ("firefox-145", FF + "FIREFOX_145_0_RELEASE/modules/libpref/init/StaticPrefList.yaml", [r"name: accessibility\.uia\.enable\s+type: uint32_t\s+(?:#if.*?\n\s*)?value: 2"]),
    ("firefox-144", FF + "FIREFOX_144_0_RELEASE/modules/libpref/init/StaticPrefList.yaml", [r"name: accessibility\.uia\.enable\s+type: uint32_t\s+#ifdef NIGHTLY_BUILD\s+value: 2\s+#else\s+value: 0"]),
    ("firefox-name", FF + "main/accessible/generic/ApplicationAccessible.h", [r"void PlatformName\(nsAString& aName\) const \{ aName\.AssignLiteral\(\"Gecko\"\); \}"]),
    ("firefox-name-uia", FF + "main/accessible/windows/uia/uiaRawElmProvider.cpp", [r"case UIA_FrameworkIdPropertyId:[^}]*app->PlatformName\(name\)"]),
    ("firefox-waits", FF + "main/accessible/windows/msaa/Compatibility.cpp", [r"kSuppressTimeout = 1500", r"Windows 11 22H2"]),
    # ---- other kinds of programs
    ("qt-uia", GH + "qt/qtbase/dev/src/plugins/platforms/windows/uiautomation/qwindowsuiaaccessibility.cpp", [r"accessibility\(\)->setActive\(true\)"]),
    ("qt-frameless", GH + "qt/qtbase/dev/src/plugins/platforms/windows/qwindowswindow.cpp", [r"style = WS_POPUP;\s*// no border"]),
    ("java-bridge", "https://docs.oracle.com/en/java/javase/27/access/enabling-testing-java-access-bridge.html", [r"jabswitch", r"(?i)disabled by default|by default, .{0,40}(?:not enabled|disabled)"]),
    ("libreoffice", GH + "LibreOffice/core/master/vcl/win/window/salframe.cxx", [r"lParam32 == OBJID_CLIENT", r"!UiaRootObjectId"]),
    ("flutter", GH + "flutter/flutter/master/engine/src/flutter/shell/platform/windows/flutter_window.cc", [r"UIA is currently disabled by default", r"#ifdef FLUTTER_ENGINE_USE_UIA"]),
    ("gtk", "https://blog.gtk.org/2025/05/12/an-accessibility-update/", [r"AccessKit", r"4\.18"]),
    ("winui-switch", GH + "microsoft/microsoft-ui-xaml/main/dxaml/xcp/dxaml/lib/ToggleSwitchAutomationPeer_Partial.cpp", [r"AutomationControlType_Button", r'L"ToggleSwitch"']),
    ("winui-menu-tick", GH + "microsoft/microsoft-ui-xaml/main/dxaml/xcp/dxaml/lib/ToggleMenuFlyoutItemAutomationPeer_Partial.cpp", [r"PatternInterface_Toggle", r"AutomationControlType_MenuItem"]),
    ("winui-number", GH + "microsoft/microsoft-ui-xaml/main/controls/dev/NumberBox/NumberBoxAutomationPeer.cpp", [r"AutomationControlType::Spinner"]),
    ("winui-number-field", GH + "microsoft/microsoft-ui-xaml/main/controls/dev/NumberBox/NumberBox.xaml", [r'<TextBox x:Name="InputBox"']),
    ("nvda-uia", GH + "nvaccess/nvda/master/source/UIAHandler/__init__.py", [r"Microsoft\.UI\.Content\.DesktopChildSiteBridge", r"\(16, 0, 15000\)", r"\"TermControl\""]),
    # ---- UI Automation itself
    ("uia-connect", API + "uiautomationclient/nf-uiautomationclient-iuiautomation2-get_connectiontimeout", [r"default connection timeout value is two seconds"]),
    ("uia-answer", API + "uiautomationclient/nf-uiautomationclient-iuiautomation2-get_transactiontimeout", [r"default transaction timeout value is 20 seconds"]),
    ("uia-focus", API + "uiautomationclient/nf-uiautomationclient-iuiautomation2-get_autosetfocus", [r"set focus to the element before performing the action"]),
    ("uia-threads", WIN + "winauto/uiauto-threading", [r"should not own any windows", r"Multithreaded Apartment \(MTA\)"]),
    ("uia-pixels", WIN + "winauto/uiauto-screenscaling", [r"(?i)physical (?:screen )?coordinates"]),
    ("uia-uiaccess", WIN + "winauto/uiauto-securityoverview", [r"uiAccess", r"(?i)digital signature|digitally signed|be signed", r"(?i)Program ?Files"]),
    ("uia-remote", "https://learn.microsoft.com/en-us/uwp/api/windows.ui.uiautomation.core.coreautomationremoteoperation?view=winrt-28000", [r"10\.0\.20348\.0"]),
    ("comtypes", "https://pypi.org/pypi/comtypes/json", [r'"version":\s*"1\.5\.1"', r'"requires_python":\s*">=3\.10"']),
    ("comtypes-cache", GH + "enthought/comtypes/1.5.1/comtypes/client/_code_cache.py", [r"%TEMP%\\+comtypes_cache", r"gen_dir"]),
    # ---- windows
    ("enumwindows-order", CR + "ui/aura/native_window_occlusion_tracker_win.h", [r"As we iterate through the\s+(?:// )?hwnds in z-order"]),
    ("findwindowex-order", API + "winuser/nf-winuser-findwindowexw", [r"next child window in the Z order"]),
    ("enumwindows-start", "https://webrtc.googlesource.com/src/+/refs/heads/main/modules/desktop_capture/cropping_window_capturer_win.cc?format=TEXT", [r"EnumWindows because the latter excludes certain system windows"]),
    ("frame-bounds", API + "winuser/nf-winuser-getwindowrect", [r"Extended Frame Bounds are not adjusted for DPI"]),
    ("cloaked", API + "dwmapi/ne-dwmapi-dwmwindowattribute", [r"DWM_CLOAKED_APP", r"DWM_CLOAKED_SHELL"]),
    ("title", API + "winuser/nf-winuser-getwindowtextw", [r"without becoming unresponsive"]),
    ("foreground", API + "winuser/nf-winuser-setforegroundwindow", [r"calling process received the last input event", r"No menus are active", r"flashes the taskbar button"]),
    ("input-elevated", API + "winuser/nf-winuser-sendinput", [r"subject to UIPI"]),
    ("foreground-allow", API + "winuser/nf-winuser-allowsetforegroundwindow", [r"ASFW_ANY"]),
    ("foreground-poke", PT + "modules/fancyzones/FancyZonesLib/WindowUtils.cpp", [r"SendInput\(ARRAYSIZE\(inputs\), inputs, sizeof\(INPUT\)\);", r"SetForegroundWindow\(window\)"]),
    ("popups-have-titles", GH + "microsoft/microsoft-ui-xaml/main/dxaml/xcp/core/core/elements/Popup.cpp", [r"SetWindowText\(m_windowedPopupWindow, strPopupHostUIAName", r"PopupWindowSiteBridge"]),
    ("popups", PT + "modules/fancyzones/FancyZonesLib/FancyZonesWindowProcessing.cpp", [r"NonProcessablePopupWindow", r"start menu, notification popup, tray window"]),
    ("store-frame", PT + "modules/cmdpal/ext/Microsoft.CmdPal.Ext.WindowWalker/Components/Window.cs", [r"ApplicationFrameHost\.exe", r'"Windows\.UI\.Core\."']),
    ("window-id", PT + "modules/Workspaces/WorkspacesLib/WindowUtils.cpp", [r"SHGetPropertyStoreForWindow", r"PKEY_AppUserModel_ID"]),
    # ---- programs
    ("apps-folder", "https://learn.microsoft.com/en-us/windows/configuration/store/find-aumid", [r"(?i)shell:AppsFolder"]),
    ("apps-folder-code", PT + "modules/Workspaces/WorkspacesLib/AppUtils.cpp", [r"FOLDERID_AppsFolder", r"BHID_EnumItems"]),
    ("web-app-id", PT + "modules/Workspaces/WorkspacesLib/PwaHelper.cpp", [r"Chrome\._crx_", r"64-character budget"]),
    ("terminal-window", "https://learn.microsoft.com/en-us/windows/terminal/command-line-arguments", [r"--window", r"\bnew\b"]),
    ("default-browser", CR + "chrome/browser/shell_integration_win.cc", [r"AssocQueryString\(ASSOCF_IS_PROTOCOL"]),
    ("default-browser-store", FF + "main/browser/components/shell/docs/set-default.md", [r"UserChoice Lockdown", r"UCPD"]),
    ("shell-apartment", API + "shellapi/nf-shellapi-shellexecuteexw", [r"COM single-threaded apartment \(STA\)"]),
    ("dangerous", API + "shlwapi/nf-shlwapi-associsdangerous", [r"(?i)dangerous"]),
    ("jobs", API + "winnt/ns-winnt-jobobject_basic_limit_information", [r"JOB_OBJECT_LIMIT_SILENT_BREAKAWAY_OK", r"create child processes that are not associated with the job"]),
    # ---- terminals
    ("console-owner", TERM + "interactivity/win32/windowio.cpp", [r"SetConsoleWindowOwner", r"GetRootProcess\(\)"]),
    ("terminal-tabs", TERM + "interactivity/base/InteractivityFactory.cpp", [r'L"PseudoConsoleWindow"']),
    ("terminal-uia", TERM + "cascadia/TerminalControl/TermControlAutomationPeer.cpp", [r'L"TermControl"', r"AutomationControlType::Text"]),
    ("terminal-caret", TERM + "types/ScreenInfoUiaProviderBase.cpp", [r"return a degenerate range at the cursor position"]),
    ("attach-console", "https://learn.microsoft.com/en-us/windows/console/attachconsole", [r"(?i)attached to at most one console"]),
    ("console-close", "https://learn.microsoft.com/en-us/windows/console/handlerroutine", [r"sends to all processes attached to a console when the user closes the console"]),
    ("console-list", "https://learn.microsoft.com/en-us/windows/console/getconsoleprocesslist", [r"(?i)processes attached to the current console"]),
    # ---- login, notifications, versions, machines
    ("run-key", WIN + "setupapi/run-and-runonce-registry-keys", [r"260 characters"]),
    ("startup-settings", "https://support.microsoft.com/en-us/windows/experience/startup-boot/configure-startup-applications-in-windows", [r"Startup"]),
    ("startup-approved", GH + "electron/electron/main/shell/browser/browser_win.cc", [r"StartupApproved\\Run"]),
    ("toast-firefox", FF + "main/widget/windows/ToastNotification.cpp", [r"PortableToast", r'u"IconUri"_ns', r'u"DisplayName"_ns']),
    ("windows-versions", "https://learn.microsoft.com/en-us/windows/release-health/windows11-release-information", [r"26H2", r"26300", r"26200", r"28000"]),
    ("windows-26h2", "https://learn.microsoft.com/en-us/windows/whats-new/whats-new-windows-11-version-26h2", [r"(?i)taskbar"]),
    ("windows-10-end", "https://learn.microsoft.com/en-us/lifecycle/products/windows-10-home-and-pro", [r"October 14, 2025"]),
    ("python-clock", GH + "python/cpython/3.13/Doc/whatsnew/3.13.rst", [r"QueryPerformanceCounter"]),
    ("python-clock-zero", GH + "python/cpython/3.13/Python/pytime.c", [r"QueryPerformanceCounter\(&now\);\s+LONGLONG ticksll = now\.QuadPart;", r"if \(py_get_win_perf_counter\(tp, info, raise_exc\) < 0\)"]),
    ("python-sleep", GH + "python/cpython/3.13/Doc/library/time.rst", [r"high-resolution\s+timer"]),
    ("waiting-exactly", API + "timeapi/nf-timeapi-timebeginperiod", [r"window-owning process becomes fully occluded"]),
    ("python-pipes", GH + "python/cpython/3.13/Doc/library/os.rst", [r"versionchanged:: 3\.12\s+Added support for pipes on Windows"]),
    ("github-arm", GH + "actions/runner-images/main/images/windows/Windows11-VS2026-Arm64-Readme.md", [r"26200", r"159\.0\.8154", r"3\.13"]),
    ("github-2025", GH + "actions/runner-images/main/images/windows/Windows2025-Readme.md", [r"26100", r"159\.0\.8154"]),
]


def text_of(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; source check)"})
    raw = urllib.request.urlopen(request, timeout=60).read()
    text = base64.b64decode(raw).decode("utf-8", "replace") if url.endswith("format=TEXT") else raw.decode("utf-8", "replace")
    if text.lstrip()[:200].lower().startswith(("<!doctype", "<html")):
        text = html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"<(script|style)\b.*?</\1>", " ", text, flags=re.S)))
        text = re.sub(r"\s+", " ", text)
    return text


def look(source: tuple[str, str, list[str]]) -> tuple[str, list[str]]:
    name, url, words = source
    try:
        text = text_of(url)
    except Exception as e:
        return name, [repr(e)]
    return name, [w for w in words if bool(re.search(w.lstrip("!"), text)) == w.startswith("!")]


if __name__ == "__main__":
    wanted = [s for s in SOURCES if len(sys.argv) < 2 or sys.argv[1] in s[0]]
    failed = 0
    for (name, missing), (_, url, _) in zip(ThreadPoolExecutor(6).map(look, wanted), wanted):
        failed += bool(missing)
        print(f"{'NOT THERE' if missing else 'ok':10}{name:24}{url}{'   ' + str(missing) if missing else ''}", flush=True)
    print(f"{len(wanted)} sources, {failed} not as expected")
    sys.exit(bool(failed))
