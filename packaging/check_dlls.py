"""Fails if anything in the package imports the Visual C++ runtime (or another non-system DLL) that the
package does not ship itself. Build runners have the VC++ redistributable installed, practice PCs often
do not, so a missing msvcp140.dll would only show up at the customer.

Usage: python check_dlls.py <stage dir>
"""
import sys
from pathlib import Path

import pefile

# DLLs every Windows 10/11 has; api-ms-win-* / ext-ms-* are API sets resolved by the loader
SYSTEM = {
    "kernel32", "user32", "gdi32", "advapi32", "shell32", "ole32", "oleaut32", "ws2_32", "comdlg32", "comctl32",
    "shlwapi", "version", "winmm", "imm32", "dwmapi", "uxtheme", "setupapi", "cfgmgr32", "crypt32", "bcrypt",
    "ncrypt", "secur32", "iphlpapi", "dbghelp", "psapi", "powrprof", "userenv", "winhttp", "wininet", "mswsock",
    "ntdll", "rpcrt4", "opengl32", "d3d11", "d3d12", "dxgi", "dcomp", "dwrite", "d2d1", "windowscodecs",
    "propsys", "mfplat", "mf", "mfreadwrite", "mfuuid", "avrt", "mmdevapi", "ksuser", "hid", "msimg32",
    "netapi32", "wtsapi32", "dnsapi", "normaliz", "credui", "wldap32", "oleacc", "uiautomationcore",
    "ucrtbase", "msvcrt", "combase", "shcore", "winspool.drv", "dxcore", "directml", "ntdll", "cryptbase",
    "bcryptprimitives", "kernelbase", "sechost", "wintrust", "imagehlp", "glu32", "msacm32", "evr", "strmiids",
    "mfsensorgroup", "avicap32", "msvfw32", "dbgeng", "pdh", "wevtapi", "authz", "nvcuda", "msi", "virtdisk", "hhctrl.ocx",
}


def name(dll: str) -> str:
    n = dll.lower()
    return n[:-4] if n.endswith(".dll") else n


def main(stage: Path) -> int:
    files = [p for p in stage.rglob("*") if p.suffix.lower() in {".exe", ".dll", ".pyd"}]
    shipped = {name(p.name) for p in files}
    missing = {}
    for f in files:
        try:
            pe = pefile.PE(str(f), fast_load=True)
            pe.parse_data_directories([pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"],
                                       pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT"]])
        except pefile.PEFormatError:
            continue
        entries = getattr(pe, "DIRECTORY_ENTRY_IMPORT", []) + getattr(pe, "DIRECTORY_ENTRY_DELAY_IMPORT", [])
        for entry in entries:
            dep = name(entry.dll.decode(errors="replace"))
            if dep.startswith(("api-ms-win-", "ext-ms-")) or dep in SYSTEM or dep in shipped:
                continue
            missing.setdefault(dep, []).append(str(f.relative_to(stage)))
    for dep, users in sorted(missing.items()):
        print(f"not shipped: {dep}.dll  (needed by {', '.join(sorted(users)[:4])}{' …' if len(users) > 4 else ''})")
    print(f"checked {len(files)} files, {len(missing)} missing dependencies")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
