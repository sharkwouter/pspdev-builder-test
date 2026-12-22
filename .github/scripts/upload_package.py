#!/usr/bin/env python3
import os
import sys
import subprocess
from dataclasses import dataclass

import requests


RELEASE = "testing"
GITHUB_API_URL = "https://api.github.com/repos/"
GITHUB_UPLOAD_URL = "https://uploads.github.com/repos/"


@dataclass
class ReleaseAsset:
    name: str
    download_url: str
    asset_id: str


def get_package_name(file_name: str) -> str:
    return file_name.rsplit("-", 3)[0]


def get_release_id(token: str) -> str:
    release_id = ""
    current_page = 1
    entries_per_page = 30

    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2026-03-10",
        "Authorization": f"Bearer {token}",
    }
    url = f"{GITHUB_API_URL}/releases"

    while not release_id:
        params = {
            "page": current_page,
            "per_page": entries_per_page,
        }
        response = requests.get(url=url, headers=headers, params=params)
        response.raise_for_status()

        releases = response.json()
        for release in releases:
            if release["tag_name"] == RELEASE:
                release_id = release["id"]
                break

        if not release_id:
            if len(releases) == entries_per_page:
                current_page += 1
            else:
                raise Exception(f"Release ID for release {RELEASE} not found!")
    return release_id


def get_release_assets(token: str, release_id: str) -> list[ReleaseAsset]:
    current_page = 1
    entries_per_page = 30
    all_assets_fetched = False

    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2026-03-10",
        "Authorization": f"Bearer {token}",
    }
    url = f"{GITHUB_API_URL}/releases/{release_id}/assets"

    while not all_assets_fetched:
        params = {
            "page": current_page,
            "per_page": entries_per_page,
        }
        response = requests.get(url=url, headers=headers, params=params)
        response.raise_for_status()

        release_assets = []
        release_assets_json = response.json()
        for entry in release_assets_json:
            release_assets.append(
                ReleaseAsset(
                    name=entry["name"],
                    download_url=entry["browser_download_url"],
                    asset_id=entry["id"],
                )
            )
        if len(release_assets_json) != entries_per_page:
            all_assets_fetched = True
        else:
            current_page += 1
    return release_assets


def download_db_files(token: str, release_assets: list[ReleaseAsset]) -> None:
    """
    If db files exist in the release we download them, otherwise we don't care
    """
    headers = {
        "Authorization": f"Bearer {token}",
    }
    for asset in release_assets:
        if asset.name in [f"{RELEASE}.db", f"{RELEASE}.files"]:
            response = requests.get(url=asset.download_url, headers=headers)
            response.raise_for_status()
            with open(f"{asset.name}.tar.gz", "wb") as file:
                file.write(response.content)


def get_package_files() -> list[str]:
    try:
        result = subprocess.run(
            ["makepkg", "--packagelist"], check=True, capture_output=True
        )
    except subprocess.CalledProcessError as e:
        raise Exception(
            f"Getting package list failed with output:\n{e.stdout.decode("utf-8")}\nError:\n{e.stderr.decode("utf-8")}"
        ) from e

    packages = []
    for line in result.stdout.splitlines():
        packages.append(os.path.basename(line.decode("utf-8").strip()))
    return packages


def update_repo_files(package_files: list[str]) -> None:
    subprocess.run(["repo-add", f"{RELEASE}.db.tar.gz", *package_files], check=True)


def update_release(
    token: str,
    release_id: str,
    release_assets: list[ReleaseAsset],
    package_files: list[str],
):
    headers_delete = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2026-03-10",
        "Authorization": f"Bearer {token}",
    }
    headers_upload = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2026-03-10",
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/octet-stream",
    }
    url_upload = f"{GITHUB_UPLOAD_URL}/releases/{release_id}/assets"
    url_delete = f"{GITHUB_API_URL}/releases/assets"

    # Upload packages
    for package in package_files:
        with open(package, "rb") as file:
            response = requests.post(
                url=url_upload,
                headers=headers_upload,
                params={"name": package},
                data=file.read(),
            )
            response.raise_for_status()

    # Remove database files
    for asset in release_assets:
        if asset.name in [f"{RELEASE}.db", f"{RELEASE}.files"]:
            response = requests.delete(
                url=f"{url_delete}/{asset.asset_id}", headers=headers_delete
            )
            response.raise_for_status()

    # Upload new database files
    with open(f"{RELEASE}.db.tar.gz", "rb") as file:
        response = requests.post(
            url=url_upload,
            headers=headers_upload,
            params={"name": f"{RELEASE}.db"},
            data=file.read(),
        )

    with open(f"{RELEASE}.files.tar.gz", "rb") as file:
        response = requests.post(
            url=url_upload,
            headers=headers_upload,
            params={"name": f"{RELEASE}.files"},
            data=file.read(),
        )

    # Delete previous releases of packages
    package_names = [
        get_package_name(p) for p in package_files
    ]  # Get the package name of each package
    for asset in release_assets:
        if asset.name in package_files:
            continue
        if asset.name.endswith(".db") or asset.name.endswith(".files"):
            continue
        if get_package_name(file_name=asset.name) in package_names:
            response = requests.delete(
                url=f"{url_delete}/{asset.asset_id}", headers=headers_delete
            )
            response.raise_for_status()


def main() -> None:
    if len(sys.argv) != 2:
        print(f"usage: {sys.argv[0]} package_directory")
        sys.exit(1)
    package_dir = sys.argv[1]
    os.chdir(path=package_dir)

    if not (token := os.environ.get("GITHUB_TOKEN")):
        print("Please set GITHUB_TOKEN")
        sys.exit(2)

    if repo := os.environ.get("GITHUB_REPOSITORY"):
        global GITHUB_API_URL
        GITHUB_API_URL += repo
        global GITHUB_UPLOAD_URL
        GITHUB_UPLOAD_URL += repo
    else:
        print("Please set GITHUB_REPOSITORY")
        sys.exit(3)

    release_id = get_release_id(token=token)
    release_assets = get_release_assets(token=token, release_id=release_id)
    download_db_files(token=token, release_assets=release_assets)
    package_files = get_package_files()
    update_repo_files(package_files=package_files)
    update_release(
        token=token,
        release_id=release_id,
        release_assets=release_assets,
        package_files=package_files,
    )


if __name__ == "__main__":
    main()
