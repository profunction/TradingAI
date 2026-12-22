from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

root = Path(SPECPATH).parent
analysis = Analysis(
    [str(root / "scripts/desktop.py")],
    pathex=[str(root)],
    datas=[
        (str(root / "frontend/out"), "ui"),
        (str(root / ".env.example"), "."),
        (str(root / "backend/app/decision/policy.rego"), "backend/app/decision"),
    ],
    hiddenimports=collect_submodules("uvicorn"),
)
archive = PYZ(analysis.pure)
executable = EXE(archive, analysis.scripts, [], exclude_binaries=True,
                 name="Nightbrew", upx=False, console=True)
bundle = COLLECT(executable, analysis.binaries, analysis.datas, upx=False, name="Nightbrew")
