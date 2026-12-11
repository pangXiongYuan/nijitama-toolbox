# -*- coding: utf-8 -*-
"""
make_release_zip.py —— 打完包之后生成两个 Release 用的 zip

用法（项目根目录，先跑完 PyInstaller）：
    python make_release_zip.py

产物：
    dist/nijitama-toolbox-v{X}-full.zip    整个 dist/nijitama-toolbox/
    dist/nijitama-toolbox-v{X}-update.zip  exe + docs/ 两份说明

update 包为什么要带 docs/：程序 load_doc() 的查找顺序是
「exe 旁边 → exe 旁边的 docs/ → 内置 _internal/docs/」，
所以把说明放进 update.zip 的 docs/ 就能盖掉内置那份，一键更新时文档跟着换。
"""
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"
APP = DIST / "nijitama-toolbox"
DOCS = ("使用说明.txt", "功能说明.md")


def main():
    import version
    ver = version.VERSION
    if not APP.exists():
        raise SystemExit("先打包：dist/nijitama-toolbox 不存在")

    full = DIST / ("nijitama-toolbox-v%s-full.zip" % ver)
    upd = DIST / ("nijitama-toolbox-v%s-update.zip" % ver)
    for p in (full, upd):
        if p.exists():
            p.unlink()

    with zipfile.ZipFile(full, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for p in APP.rglob("*"):
            if p.is_file():
                z.write(p, Path("nijitama-toolbox") / p.relative_to(APP))

    with zipfile.ZipFile(upd, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        z.write(APP / "nijitama-toolbox.exe", "nijitama-toolbox.exe")
        for name in DOCS:
            src = ROOT / "docs" / name
            if not src.exists():
                raise SystemExit("缺说明文档：%s" % src)
            z.write(src, "docs/" + name)

    print("full   %s  %.1f MB" % (full.name, full.stat().st_size / 1048576))
    print("update %s  %.2f MB" % (upd.name, upd.stat().st_size / 1048576))
    with zipfile.ZipFile(upd) as z:
        print("update 内容:", z.namelist())


if __name__ == "__main__":
    main()
