# -*- coding: utf-8 -*-
"""仅生成一个全量包。暂留 -update.zip 后缀让旧客户端识别。"""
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

    runtime = APP / '_internal'
    if not any(runtime.glob('python3*.dll')):
        raise SystemExit('缺少运行库，请重新构建')
    out = DIST / f'nijitama-toolbox-v{ver}-update.zip'
    tmp = out.with_suffix('.zip.part')
    with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        z.write(APP / 'nijitama-toolbox.exe', 'nijitama-toolbox.exe')
        for file in runtime.rglob('*'):
            if file.is_file():
                z.write(file, file.relative_to(APP))
        for name in DOCS:
            z.write(ROOT / 'docs' / name, 'docs/' + name)
        z.write(ROOT / 'CHANGELOG.md', 'docs/CHANGELOG.md')
        z.writestr('docs/release-version.txt', ver)
    tmp.replace(out)
    print(f'全量包 {out.name}  {out.stat().st_size / 1048576:.1f} MB')


if __name__ == "__main__":
    main()
