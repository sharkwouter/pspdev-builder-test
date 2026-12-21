#!/usr/bin/env python3
import os
import subprocess
from dataclasses import dataclass, field
from glob import iglob
import json


@dataclass
class Package:
    pkgname: str
    pkgver: str
    pkgrel: str
    provides: list[str] = field(default_factory=list)
    arch: list[str] = field(default_factory=list)
    depends: list[str] = field(default_factory=list)
    path: str | None = None
    repo: str | None = None
    tree: list["Package"] = field(init=False, default_factory=list)

    def __post_init__(self):
        if self.path and not self.repo:
            self.repo = os.path.basename(os.path.dirname(self.path))

    def __eq__(self, value):
        return (
            self.pkgname == value.pkgname
            and self.pkgver == value.pkgver
            and self.pkgrel == value.pkgrel
        )

    def build_dependency_tree(self, packages: list["Package"]):
        for depend in self.depends:
            for package in packages:
                if depend == package.pkgname:
                    self.tree.append(package)
                    break

    def get_recursive_dependencies(
        self, current_list: list["Package"] | None = None
    ) -> list["Package"]:
        """
        Create a list of directory names of the current package and its dependencies in the order the packages in them should be build
        The packages without dependencies are first in the list, the current package will be at the end
        :return: List of directory names
        """
        if not current_list:
            current_list = []
        elif self in current_list:
            return []

        return_value = [self]
        current_list += return_value
        for dependency in self.tree:
            return_value = (
                dependency.get_recursive_dependencies(current_list=current_list)
                + return_value
            )
        return return_value


def parse_package_info(package_path: str) -> Package | None:
    pkgname = ""
    pkgver = ""
    pkgrel = ""
    depends = []
    provides = []
    arch = []
    try:
        result = subprocess.run(
            ["makepkg", "--printsrcinfo"],
            cwd=package_path,
            check=True,
            capture_output=True,
        )
    except subprocess.CalledProcessError as e:
        raise Exception(f"Failed to run makepkg with following output: {e.output}\nstderr: {e.stderr}") from e
    for line in result.stdout.splitlines():
        line = line.strip().decode(encoding="utf-8")
        try:
            key, value = line.split(" = ")
        except ValueError:
            continue
        else:
            if key == "pkgname":
                pkgname = value
            if key == "pkgver":
                pkgver = value
            if key == "pkgrel":
                pkgrel = value
            if key == "depends":
                depends.append(value)
            if key == "makedepends":
                depends.append(value)
            if key == "provides":
                provides.append(value)
            if key == "provides":
                provides.append(value)

    return Package(
        pkgname=pkgname,
        pkgver=pkgver,
        pkgrel=pkgrel,
        provides=provides,
        arch=arch,
        depends=depends,
        path=package_path,
    )


def get_repo_packages() -> list[Package]:
    packages = []
    try:
        result = subprocess.run(["pacman", "-Sl"], check=True, capture_output=True)
    except subprocess.CalledProcessError:
        return []
    for line in result.stdout.decode(encoding="utf-8").splitlines():
        if line.count(" ") > 2:
            line = " ".join(line.split(" ", 3)[0:3])
        repo, pkgname, version = line.split(" ", 2)
        pkgver, pkgrel = version.rsplit("-", 1)
        packages.append(
            Package(
                pkgname=pkgname,
                pkgver=pkgver,
                pkgrel=pkgrel,
                repo=repo,
            )
        )
    return packages


def get_package_paths() -> list[str]:
    package_paths = []
    for file_path in iglob(
        "*/*/PKGBUILD", root_dir=os.getcwd(), recursive=True, include_hidden=False
    ):
        package_paths.append(os.path.dirname(file_path))
    return package_paths


def get_local_packages() -> list[Package]:
    packages = []
    for package_path in get_package_paths():
        packages.append(parse_package_info(package_path))
    return packages


def build_package_trees(packages: list[Package]):
    for package in packages:
        package.build_dependency_tree(packages=packages)


def main() -> None:
    repo_packages = get_repo_packages()
    local_packages = get_local_packages()
    build_package_trees(packages=local_packages)

    updated_packages = []
    for package in local_packages:
        if package in repo_packages:
            continue
        updated_packages.append(package)

    packages_to_build = []
    for package in updated_packages:
        dependencies = package.get_recursive_dependencies()
        for dependency in dependencies:
            if dependency in updated_packages and dependency not in packages_to_build:
                packages_to_build.append(dependency)

    output = []
    for package in packages_to_build:
        output.append({
            "path": package.path,
            "pkgname": package.pkgname,
            "arch": package.arch,
            "ref": os.environ["GITHUB_REF"],
        })

    print(json.dumps(output))


if __name__ == "__main__":
    main()
