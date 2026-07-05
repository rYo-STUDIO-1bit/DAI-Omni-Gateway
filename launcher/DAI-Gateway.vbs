' DAI Omni-Gateway — silent launcher (no console flash).
' Double-click target for the Desktop/Start Menu shortcuts.
Set shell = CreateObject("WScript.Shell")
scriptDir = Left(WScript.ScriptFullName, InStrRev(WScript.ScriptFullName, "\"))
shell.Run "powershell -NoProfile -ExecutionPolicy Bypass -File """ & scriptDir & "dai.ps1"" -Start", 0, False
