"""Optional reproducible download of the public Travel Mapping archive."""

import tempfile
import zipfile
from pathlib import Path

import requests

from .exits import DIRECTORY

REVISION = "c7b9dc597ede04da2da06d23d8af43fa25f879cb"


def fetch():
    url = f"https://codeload.github.com/TravelMapping/HighwayData/zip/{REVISION}"
    DIRECTORY.mkdir(parents=True, exist_ok=True)
    with (
        tempfile.TemporaryFile() as archive,
        requests.get(url, stream=True, timeout=120) as response,
    ):
        response.raise_for_status()
        for block in response.iter_content(1024 * 1024):
            archive.write(block)
        with zipfile.ZipFile(archive) as files:
            for name in files.namelist():
                if ("/usai/" in name and name.endswith(".wpt")) or name.endswith(
                    "/_systems/usai.csv"
                ):
                    (DIRECTORY / Path(name).name).write_bytes(files.read(name))


if __name__ == "__main__":
    fetch()
