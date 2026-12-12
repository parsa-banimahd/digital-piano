import os
from pathlib import Path
import shutil
import subprocess
import sys
import tkinter as tk
from tkinter import filedialog, messagebox


def main():
    root = tk.Tk()
    root.title("Digital Piano Setup")
    root.resizable(False, False)
    root.configure(padx=20, pady=20)
    destination = tk.StringVar(value=str(Path(os.environ["LOCALAPPDATA"]) / "Digital Piano"))
    tk.Label(root, text="Choose an installation folder:").grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 8))
    tk.Entry(root, textvariable=destination, width=55).grid(row=1, column=0, sticky="ew", padx=(0, 8))

    def browse():
        folder = filedialog.askdirectory(parent=root, title="Choose installation folder", mustexist=True)
        if folder:
            destination.set(folder)

    def install():
        folder = destination.get().strip()
        if not folder or not Path(folder).is_absolute():
            messagebox.showerror("Digital Piano Setup", "Choose an absolute installation folder.", parent=root)
            return
        try:
            directory = Path(folder)
            directory.mkdir(parents=True, exist_ok=True)
            source = Path(sys._MEIPASS) / "Digital Piano.exe"
            executable = directory / "Digital Piano.exe"
            shutil.copy2(source, executable)
            shutil.copytree(Path(sys._MEIPASS) / "licenses", directory / "licenses", dirs_exist_ok=True)
            script = (
                "$shell = New-Object -ComObject WScript.Shell; "
                "$shortcut = $shell.CreateShortcut("
                "[System.IO.Path]::Combine($env:APPDATA, 'Microsoft', 'Windows', 'Start Menu', 'Programs', 'Digital Piano.lnk')); "
                "$shortcut.TargetPath = $env:PIANO_INSTALL_EXECUTABLE; "
                "$shortcut.WorkingDirectory = [System.IO.Path]::GetDirectoryName($shortcut.TargetPath); "
                "$shortcut.Save()"
            )
            environment = os.environ.copy()
            environment["PIANO_INSTALL_EXECUTABLE"] = str(executable)
            subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                           check=True, creationflags=subprocess.CREATE_NO_WINDOW, env=environment)
            messagebox.showinfo("Digital Piano Setup", "Installation complete. Open Digital Piano from the Start menu.", parent=root)
            root.destroy()
        except (OSError, subprocess.CalledProcessError) as error:
            messagebox.showerror("Digital Piano Setup", f"Installation failed:\n{error}", parent=root)

    tk.Button(root, text="Browse...", command=browse).grid(row=1, column=1)
    buttons = tk.Frame(root)
    buttons.grid(row=2, column=0, columnspan=2, sticky="e", pady=(20, 0))
    tk.Button(buttons, text="Cancel", width=10, command=root.destroy).pack(side="right")
    tk.Button(buttons, text="Install", width=10, command=install).pack(side="right", padx=(0, 8))
    root.mainloop()


if __name__ == "__main__":
    main()
