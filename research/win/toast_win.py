"""A notification of Windows from a program that has no package: for when there is no bar to say it with.

Windows only shows notifications of programs that it knows by an id. One entry in the person's own part of the registry is enough for
that; Firefox does the same for copies that nobody has installed (widget/windows/ToastNotification.cpp). An installer that puts the
same id on its shortcut in Start makes the entry unnecessary, but does no harm to it.
"""
from __future__ import annotations

from xml.sax.saxutils import escape

import com
from com import INT, PTR, Hstring, IInspectable, method

ID = "TandemDesktop.Tandem"                         # the same as in the installer, and as SetCurrentProcessExplicitAppUserModelID in the bar's process


class IXmlDocument(IInspectable):
    IID = "f7f3a506-1e87-42d6-bcfb-b8c809fa5494"
    __slots__ = ()


class IXmlDocumentIO(IInspectable):
    IID = "6cd0e74e-ee65-4489-9ebf-ca43e87ba637"
    __slots__ = ()
    LoadXml = method(6, PTR)


class IToastNotification(IInspectable):
    IID = "997e2675-059e-4e60-8b06-1760917c8b80"
    __slots__ = ()


class IToastNotificationFactory(IInspectable):
    IID = "04124b20-82c6-4229-b109-fd9ed4662b53"
    __slots__ = ()
    CreateToastNotification = method(6, PTR, gives=lambda: IToastNotification)


class IToastNotifier(IInspectable):
    IID = "75927b93-03f3-41ec-91d3-6e5bac1b38e7"
    __slots__ = ()
    Show = method(6, PTR)
    get_Setting = method(8, gives=INT)


class IToastNotificationManagerStatics(IInspectable):
    IID = "50ac103f-d235-4598-bbef-98fe4d1a3ad4"
    __slots__ = ()
    CreateToastNotifierWithId = method(7, PTR, gives=lambda: IToastNotifier)


def register(name: str, icon: str) -> None:
    """Tell Windows who we are. `icon`: the full path of a .png or .ico file."""
    import winreg
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, rf"Software\Classes\AppUserModelId\{ID}") as key:
        winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_EXPAND_SZ, name)
        winreg.SetValueEx(key, "IconUri", 0, winreg.REG_EXPAND_SZ, icon)


def content(title: str, text: str) -> str:
    lines = "".join(f"<text>{escape(t)}</text>" for t in (title, text) if t)
    return f'<toast><visual><binding template="ToastGeneric">{lines}</binding></visual></toast>'


def show(title: str, text: str) -> bool:
    """False when the person has switched notifications off. Raises ComError when it cannot be shown at all."""
    com.begin(com.MULTITHREADED)
    document = com.activate("Windows.Data.Xml.Dom.XmlDocument")
    with Hstring(content(title, text)) as xml:
        document.query(IXmlDocumentIO).LoadXml(xml)
    toast = com.factory("Windows.UI.Notifications.ToastNotification", IToastNotificationFactory).CreateToastNotification(document.query(IXmlDocument))
    with Hstring(ID) as id_:
        notifier = com.factory("Windows.UI.Notifications.ToastNotificationManager", IToastNotificationManagerStatics).CreateToastNotifierWithId(id_)
    notifier.Show(toast)
    return notifier.get_Setting() == 0
