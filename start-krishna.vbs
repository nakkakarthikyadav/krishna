' Starts Krishna voice in a visible window, with the chat page in your browser.
' The window shows the log. Close the window to stop Krishna.
Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
sh.CurrentDirectory = fso.GetParentFolderName(WScript.ScriptFullName)
sh.Run "cmd /c start-krishna.bat", 1, False
