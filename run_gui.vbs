' Запускает gui.py через pythonw.exe без консольного окна.
' Кладите этот файл в ту же папку, где лежат script.py, config.json и gui.py.
Set fso = CreateObject("Scripting.FileSystemObject")
scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
CreateObject("WScript.Shell").Run "pythonw """ & scriptDir & "\gui.py""", 0, False
