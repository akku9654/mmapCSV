Set shell = CreateObject("WScript.Shell")
scriptPath = CreateObject("Scripting.FileSystemObject").GetParentFolderName(WScript.ScriptFullName)
shell.CurrentDirectory = scriptPath

' 1. Check if Python is installed
On Error Resume Next
errNum = shell.Run("cmd.exe /c python --version", 0, True)
If errNum <> 0 Then
    MsgBox "Python is not installed or not in your system PATH." & vbCrLf & "Please install Python and try again.", 16, "mmapCSV Launcher Error"
    WScript.Quit 1
End If
On Error GoTo 0

' 2. Check if port 5000 is already active
errPort = shell.Run("cmd.exe /c netstat -ano | findstr LISTENING | findstr /R "":5000\>""", 0, True)
If errPort = 0 Then
    ' Port is active, server is already running, just open browser
    shell.Run "cmd.exe /c start http://127.0.0.1:5000", 0, False
    WScript.Quit 0
End If

' 3. Start Python server silently in the background
shell.Run "pythonw """ & scriptPath & "\app.py""", 0, False

' 4. Wait a moment for Flask to initialize
WScript.Sleep 1500

' 5. Open browser
shell.Run "cmd.exe /c start http://127.0.0.1:5000", 0, False
