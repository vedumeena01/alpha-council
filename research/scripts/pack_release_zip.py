"""Pack the last commit into a ZIP beside the repository. Files that Git does not track, such as accounts, stay out."""

from pathlib import Path
import subprocess

REPO = Path(__file__).resolve().parents[2]
OUT = REPO.parent / "alpha_council_complete_codebase.zip"


def create_release_zip() -> Path:
    subprocess.run(["git", "archive", "--format=zip", f"--output={OUT}", "HEAD"], cwd=REPO, check=True)
    return OUT


if __name__ == "__main__":
    print(f"Packed {create_release_zip()}")
