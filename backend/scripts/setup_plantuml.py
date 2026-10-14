"""Download the pinned PlantUML jar into backend/tools/ and verify its checksum.

    python scripts/setup_plantuml.py

PlantUML needs Java 11 or newer. Graphviz is optional: without it, ArchDraft uses PlantUML's
built-in pure-Java layout engine.
"""

import hashlib
import shutil
import ssl
import subprocess
import sys
import urllib.request

import certifi

from archdraft import config

VERSION = "1.2026.8"
URL = f"https://github.com/plantuml/plantuml/releases/download/v{VERSION}/plantuml-{VERSION}.jar"
SHA256 = "5e1ecfa8ecd32c90b03bbf3b1eb6f020943f98ab0fcf4032be31a0002ee2c462"


def main() -> int:
    target = config.plantuml_jar()
    if target.is_file() and hashlib.sha256(target.read_bytes()).hexdigest() == SHA256:
        print(f"PlantUML {VERSION} already installed at {target}")
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        print(f"Downloading PlantUML {VERSION} (about 30 MB) …")
        partial = target.with_suffix(".part")
        # certifi's CA bundle: the python.org macOS installer ships without system certificates.
        context = ssl.create_default_context(cafile=certifi.where())
        with (
            urllib.request.urlopen(URL, timeout=120, context=context) as response,
            partial.open("wb") as out,
        ):
            shutil.copyfileobj(response, out)
        digest = hashlib.sha256(partial.read_bytes()).hexdigest()
        if digest != SHA256:
            partial.unlink()
            print(f"error: checksum mismatch ({digest}); download discarded", file=sys.stderr)
            return 1
        partial.replace(target)
        print(f"Installed {target}")

    java = shutil.which("java")
    if not java:
        print("warning: Java was not found on PATH. Install Java 11+ to render diagrams.")
        return 0
    version = subprocess.run(
        [java, "-jar", str(target), "-version"], capture_output=True, text=True, timeout=60
    )
    print(version.stdout.splitlines()[0] if version.stdout else version.stderr.strip())
    return 0


if __name__ == "__main__":
    sys.exit(main())
