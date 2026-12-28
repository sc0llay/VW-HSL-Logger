"""
Write THIRD_PARTY_LICENSES.txt: the full licence text of everything bundled in
the exe. Run in the build environment; fails if a package has no licence text.
"""

import re
import sys
from importlib.metadata import distribution
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def packages():
    for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines():
        match = re.match(r"([A-Za-z0-9_.-]+)==", line)
        if match and ("win32" not in line or sys.platform == "win32"):
            yield match.group(1)


def licence_text(name):
    dist = distribution(name)
    texts = [
        file.locate().read_text(encoding="utf-8", errors="replace")
        for file in dist.files or []
        if re.match(r"(licen[cs]e|copying|notice)", file.name, re.I)
        and file.suffix.lower() not in (".py", ".pyc")
    ]
    static = ROOT / "licenses" / (name + ".txt")
    if not texts and static.exists():
        texts = [static.read_text(encoding="utf-8")]
    if not texts:
        sys.exit("No licence text found for %s; add licenses/%s.txt" % (name, name))
    return "%s %s" % (name, dist.version), "\n\n".join(texts)


def python_licence():
    for folder in (Path(sys.base_prefix), Path(sys.base_prefix) / "lib"):
        for path in [folder / "LICENSE.txt", *folder.glob("python3*/LICENSE.txt")]:
            if path.exists():
                return "Python " + sys.version.split()[0], path.read_text(encoding="utf-8")
    sys.exit("Python's LICENSE.txt was not found")


def main(output):
    vw_flash = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    sections = [("VW HSL Logger", (ROOT / "LICENSE").read_text(encoding="utf-8"))]
    sections.append(("VW_Flash and overview", vw_flash))
    sections.append(python_licence())
    sections += [licence_text(name) for name in packages()]
    for name in ("WebView2", "PyInstaller-hooks"):
        text = (ROOT / "licenses" / (name + ".txt")).read_text(encoding="utf-8")
        sections.append((name, text))
    rule = "=" * 78
    body = "\n\n".join("%s\n%s\n%s\n\n%s" % (rule, t, rule, x.strip()) for t, x in sections)
    Path(output).write_text(body + "\n", encoding="utf-8")
    print("Wrote %s: %s" % (output, ", ".join(title for title, _ in sections)))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "THIRD_PARTY_LICENSES.txt")
