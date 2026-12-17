@echo off
rem Сборка одного D2PT Grid.exe (Python на компьютере больше не нужен).
rem Файлы config.json, backup и кэш будут лежать рядом с .exe.
cd /d "%~dp0"
python -m pip install --upgrade pyinstaller requests sv-ttk
python -m PyInstaller --noconsole --onefile --name "D2PT Grid" --collect-data sv_ttk gui.py
copy /y d2pt_grid.png dist\ >nul
echo.
echo Готово: dist\D2PT Grid.exe
pause
