Option Explicit
Dim fso, sh, baseDir, scriptPath, venvPythonw
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
baseDir = fso.GetParentFolderName(WScript.ScriptFullName)
scriptPath = fso.BuildPath(baseDir, "quick_region_screenshot.py")
venvPythonw = fso.BuildPath(baseDir, ".venv\Scripts\pythonw.exe")
sh.CurrentDirectory = baseDir

On Error Resume Next
If fso.FileExists(venvPythonw) Then
    sh.Run """" & venvPythonw & """ """ & scriptPath & """", 0, False
Else
    sh.Run "pythonw """ & scriptPath & """", 0, False
    If Err.Number <> 0 Then
        Err.Clear
        sh.Run "pyw """ & scriptPath & """", 0, False
    End If
End If
If Err.Number <> 0 Then
    MsgBox "Failed to launch QuickShot. Please ensure Python (pythonw/pyw) is installed.", vbExclamation, "QuickShot"
End If
On Error GoTo 0
