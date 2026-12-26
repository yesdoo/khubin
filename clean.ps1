New-Item -Path 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\OOBE' -Force | Out-Null
Set-ItemProperty 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\OOBE' DisablePrivacyExperience 1 -Type DWord
foreach ($round in 1..3) { Get-Process | Where-Object { $_.ProcessName -match '^(WWAHost|CloudExperienceHost.*|UserOOBEBroker|.*OOBE.*)$' } | Stop-Process -Force -ErrorAction SilentlyContinue; Start-Sleep 2 }
Start-Process powershell -WindowStyle Hidden -ArgumentList '-NoProfile','-Command','while (1) { Get-Process wsl -ErrorAction SilentlyContinue | Stop-Process -Force; Start-Sleep -Milliseconds 300 }'
Add-Type -AssemblyName System.Windows.Forms; [System.Windows.Forms.SendKeys]::SendWait('{ESC}'); Start-Sleep 1
Add-Type @'
using System; using System.Text; using System.Runtime.InteropServices;
public class W { public delegate bool F(IntPtr h, IntPtr l); [DllImport("user32")] public static extern bool EnumWindows(F f, IntPtr l);
[DllImport("user32", CharSet=CharSet.Unicode)] public static extern int GetWindowText(IntPtr h, StringBuilder s, int n); [DllImport("user32")] public static extern bool ShowWindow(IntPtr h, int c);
[DllImport("user32")] public static extern bool IsWindowVisible(IntPtr h);
public static void Clean() { EnumWindows((h,l)=>{ var s=new StringBuilder(256); GetWindowText(h,s,256); if (IsWindowVisible(h) && s.ToString().Contains("hosted-compute-agent")) ShowWindow(h,6); return true; }, IntPtr.Zero); } }
'@
[W]::Clean()
exit 0
