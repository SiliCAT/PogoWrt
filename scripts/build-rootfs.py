#!/usr/bin/env python3
"""Assemble the selected rootfs recipe using an extracted ImageBuilder."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess

from build_inputs import IMAGE_NAMES, LAYOUT_ROOTFS_DIRS, image_packages, package_list


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--image", choices=IMAGE_NAMES, required=True)
    parser.add_argument("--layout", choices=LAYOUT_ROOTFS_DIRS, default="none")
    parser.add_argument("--openssl-config", type=Path,
                        help="Override configs/imagebuilder/openssl.cnf with a LibreSSL-compatible signing configuration")
    args = parser.parse_args()
    project = args.project.resolve()
    workspace = args.workspace.resolve()
    builder = workspace / "work/imagebuilder"
    # Standalone IB omits the remote repository list, but APK still reads it.
    (builder / "repositories").touch(exist_ok=True)
    openssl_source = args.openssl_config or project / "configs/imagebuilder/openssl.cnf"
    openssl_config = workspace / "work/imagebuilder-openssl.cnf"
    shutil.copyfile(openssl_source, openssl_config)
    recipe = project / "images" / args.image
    overlay = workspace / "work" / f"{args.image}-files"
    shutil.copytree(recipe / "files", overlay,
                    symlinks=True, ignore=shutil.ignore_patterns(".gitkeep"))
    # Newly staged FILES tree; never overwrite a recipe-owned path.
    directories = LAYOUT_ROOTFS_DIRS[args.layout]
    for name in directories:
        directory = overlay / name
        directory.mkdir(mode=0o755)
        directory.chmod(0o755)
    packages = image_packages(project, args.image)
    disabled_services = package_list(recipe / "disabled-services.list")
    command = [
        "make", "image", "PROFILE=cloudengines_pogoplugv4",
        "PACKAGES=" + " ".join(packages), "FILES=" + str(overlay),
        "EXTRA_IMAGE_NAME=" + args.image,
        "DISABLED_SERVICES=" + " ".join(disabled_services),
        "CONFIG_TARGET_ROOTFS_TARGZ=y",
    ]
    evidence = workspace / "evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    (evidence / "assembly-inputs.json").write_text(json.dumps({
        "image": args.image, "layout": args.layout,
        "layout_directories": ["/" + name for name in directories],
        "profile": "cloudengines_pogoplugv4", "packages": packages,
        "disabled_services": disabled_services,
        "openssl_conf": str(openssl_config),
        "openssl_conf_source": str(openssl_source.resolve()),
        "files": str(overlay), "command": command,
    }, indent=2) + "\n")
    subprocess.run(command, cwd=builder, check=True,
                   env={**os.environ, "OPENSSL_CONF": str(openssl_config)})


if __name__ == "__main__":
    main()
