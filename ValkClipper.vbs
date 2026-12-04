Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
baseDir = fso.GetParentFolderName(WScript.ScriptFullName)
exePath = fso.BuildPath(baseDir, "dist\ValkClipper\ValkClipper.exe")
sh.CurrentDirectory = fso.GetParentFolderName(exePath)
sh.Run """" & exePath & """", 1, False
