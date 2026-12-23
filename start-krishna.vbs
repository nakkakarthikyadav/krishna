' Starts Krishna voice in the background. No window stays open.
' Double-click start-krishna.bat once first to test and see the log.
Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
sh.CurrentDirectory = fso.GetParentFolderName(WScript.ScriptFullName)
On Error Resume Next
sh.Run "pyw -3 voice.py", 0, False
If Err.Number <> 0 Then
  Err.Clear
  sh.Run "pythonw voice.py", 0, False
End If
