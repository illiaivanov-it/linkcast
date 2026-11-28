# Build with build-exe.ps1. One file, no console window, no admin manifest.
a = Analysis(
    ["LinkCast.pyw"],
    datas=[("viewer", "viewer")],  # served by host/server.py from sys._MEIPASS
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    name="LinkCast",
    console=False,
    upx=False,
)
