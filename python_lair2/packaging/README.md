# Python Lair Packaging

## Fedora 43/44 native x86_64/aarch64 AppImage

```bash
./python_lair2/packaging/fedora/install-build-deps.sh
./python_lair2/packaging/fedora/build-appimage.sh
```

Run the build as your normal user. The dependency installer uses `sudo`
internally; do not invoke `build-appimage.sh` with `sudo`.

Expected artifacts:

```text
python_lair2/dist/Python-Lair-2.2.1-x86_64.AppImage
python_lair2/dist/Python-Lair-2.2.1-x86_64.AppImage.sha256
python_lair2/dist/Python-Lair-2.2.1-x86_64.AppImage.build-info.txt
python_lair2/dist/Python-Lair-2.2.1-x86_64.AppImage.build-python-lock.txt
```

Test an artifact with:

```bash
./python_lair2/packaging/fedora/test-appimage.sh   python_lair2/dist/Python-Lair-2.2.1-x86_64.AppImage
```

The build uses a clean virtual environment and pinned PyInstaller and
PyInstaller-hooks versions from `packaging/pyinstaller/build-requirements.txt`. Runtime PyQt6 constraints are
in `python_lair2/requirements.txt`.

Read `BUILDING.md` before creating a public release. Build-host desktop
integration must not be allowed to become an undeclared application dependency.

The shared Fedora scripts recognize releases 43 and 44. The `fedora43` and
`fedora44` directories contain compatibility wrappers only.

The source release check runs before creation of the build virtual environment.
Generated build areas and ordinary local Python caches are excluded from
working-tree hygiene failures. Cache files still fail validation if they are
actually tracked by Git.

## Universal X-series factories

Submit the same source ZIP to AppImage Factory 10X-05 or EXE Factory 8X-02 in distribution mode. The root component manifest supplies the declared identity, licence, native desktop categories, AppStream ID and resource path. The factories use root main.py, not the legacy Fedora builder or its PyInstaller spec. Suite recognition uses the existing python-lair Extension identity, with no routing, open or create capability. The legacy Fedora desktop entry remains python-lair-2.desktop; the generic factory uses the existing Suite desktop_id python-lair. Native Windows runtime qualification remains outstanding, especially Linux-specific terminal, elevated-launch and executable-permission features.
