"""Exercise configuration composition and IB assembly with temporary fixtures."""

import hashlib
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "scripts"))
from build_inputs import image_packages, package_list, source_config


class AssemblyTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="pogowrt assembly ")
        self.addCleanup(self.temporary.cleanup)
        self.workspace = Path(self.temporary.name)
        self.project = self.workspace / "project"
        self.write("project/configs/openwrt.config", "CONFIG_TARGET_kirkwood=y\n")
        self.write("project/configs/packages/base.list", "# shared\nflock\nkmod-fs-nfs-v4\nflock # duplicate\n\n")
        self.write("project/configs/ib-extra.config", "CONFIG_PACKAGE_luci=m\n")
        self.write("project/images/luci/packages.list", "luci\nflock\n")
        self.write("project/images/luci/disabled-services.list", "# defaults\n")
        self.openssl_config = self.write("project/configs/imagebuilder/openssl.cnf", "# Host signing configuration fixture\n[req]\ndistinguished_name=req_dn\n[req_dn]\n")

    def write(self, relative, content):
        path = self.workspace / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode() if isinstance(content, str) else content)
        return path

    def script(self, name, *arguments, extra_env=None):
        return subprocess.run(
            [sys.executable, str(PROJECT / "scripts" / name), *map(str, arguments)],
            capture_output=True, text=True,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", **(extra_env or {})},
        )

    def test_source_composition_keeps_base_installed_and_luci_compile_only(self):
        original = (self.project / "configs/openwrt.config").read_bytes()
        output = self.workspace / ".config"
        result = self.script("prepare-build-config.py", "--project", self.project, "--output", output)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("CONFIG_TARGET_kirkwood=y\n", output.read_text())
        self.assertEqual(output.read_text().count("CONFIG_PACKAGE_flock=y"), 1)
        self.assertIn("CONFIG_PACKAGE_kmod-fs-nfs-v4=y\n", output.read_text())
        self.assertIn("CONFIG_PACKAGE_luci=m\n", output.read_text())
        self.assertNotIn("CONFIG_PACKAGE_luci=y", output.read_text())
        self.assertEqual((self.project / "configs/openwrt.config").read_bytes(), original)

    def test_repository_recipes_share_the_same_base_packages(self):
        packages = package_list(PROJECT / "configs/packages/base.list")
        merged = source_config(PROJECT)
        for name in packages:
            self.assertIn(f"CONFIG_PACKAGE_{name}=y\n", merged)
            for image in ["pogowrt", "luci", "pogowrt-lab"]:
                self.assertIn(name, image_packages(PROJECT, image))
        self.assertIn("luci", image_packages(PROJECT, "luci"))
        self.assertNotIn("luci", image_packages(PROJECT, "pogowrt"))
        self.assertIn("CONFIG_PACKAGE_luci=m\n", merged)
        assignments = [line.split("=", 1)[0] for line in merged.splitlines() if line.startswith("CONFIG_")]
        self.assertEqual(len(assignments), len(set(assignments)))

    def test_assembly_passes_packages_and_preserves_overlay_permissions_and_links(self):
        self.write("project/images/luci/files/.gitkeep", "")
        self.write("project/images/luci/files/.hidden", "keep me\n")
        script = self.write("project/images/luci/files/etc/uci-defaults/90-local", "#!/bin/sh\n")
        script.chmod(0o755)
        (script.parent / "91-link").symlink_to("90-local")
        self.write("work/imagebuilder/Makefile", """.PHONY: image
image:
\t@test "$(PROFILE)" = cloudengines_pogoplugv4
\t@test "$(PACKAGES)" = 'flock kmod-fs-nfs-v4 luci'
\t@test "$(EXTRA_IMAGE_NAME)" = luci
\t@test -z "$(DISABLED_SERVICES)"
\t@test "$(CONFIG_TARGET_ROOTFS_TARGZ)" = y
\t@test -f "$(FILES)/.hidden"
\t@test -x "$(FILES)/etc/uci-defaults/90-local"
\t@test -L "$(FILES)/etc/uci-defaults/91-link"
\t@test ! -e "$(FILES)/.gitkeep"
\t@touch invoked
""")
        result = self.script("build-rootfs.py", "--project", self.project, "--workspace", self.workspace, "--image", "luci")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((self.workspace / "work/imagebuilder/invoked").exists())
        context = json.loads((self.workspace / "evidence/assembly-inputs.json").read_text())
        self.assertEqual(context["packages"], ["flock", "kmod-fs-nfs-v4", "luci"])

    def test_all_recipes_use_only_their_selected_files_and_packages(self):
        for image in ("pogowrt", "luci", "pogowrt-lab"):
            shutil.copytree(PROJECT / "images" / image,
                            self.project / "images" / image, dirs_exist_ok=True)
            with self.subTest(image=image):
                root = self.workspace / image
                builder = root / "work/imagebuilder"
                builder.mkdir(parents=True)
                (builder / "Makefile").write_text("image:\n\t@touch invoked\n")
                result = self.script("build-rootfs.py", "--project", self.project,
                                     "--workspace", root, "--image", image)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                overlay = root / "work" / f"{image}-files"
                context = json.loads((root / "evidence/assembly-inputs.json").read_text())
                self.assertEqual(context["image"], image)
                self.assertEqual(context["packages"], image_packages(self.project, image))
                self.assertNotIn("layout", context)
                self.assertNotIn("layout_directories", context)
                source = self.project / "images" / image / "files"
                expected = {p.relative_to(source) for p in source.rglob("*")
                            if p.name != ".gitkeep"}
                actual = {p.relative_to(overlay) for p in overlay.rglob("*")}
                self.assertEqual(actual, expected)
                self.assertTrue((builder / "invoked").exists())

    def test_assembly_uses_native_make_without_extension(self):
        self.write("project/images/luci/files/.gitkeep", "")
        builder = self.workspace / "work/imagebuilder"
        makefile = self.write("work/imagebuilder/Makefile", "image:\n\t@touch invoked\n")
        before = makefile.read_bytes()
        result = self.script("build-rootfs.py", "--project", self.project,
                             "--workspace", self.workspace, "--image", "luci")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((builder / "invoked").exists())
        self.assertEqual(makefile.read_bytes(), before)
        self.assertEqual({p.name for p in builder.iterdir()}, {"Makefile", "invoked", "repositories"})

    def test_assembly_preserves_recipe_owned_path(self):
        self.write("project/images/luci/files/.local-state", "recipe-owned file")
        self.write("work/imagebuilder/Makefile", "image:\n\t@touch invoked\n")
        result = self.script("build-rootfs.py", "--project", self.project,
                             "--workspace", self.workspace, "--image", "luci")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((self.workspace / "work/luci-files/.local-state").read_text(), "recipe-owned file")
        self.assertTrue((self.workspace / "work/imagebuilder/invoked").exists())

    def test_assembly_failure_retains_inputs_and_exposes_make_error(self):
        self.write("project/images/luci/files/.gitkeep", "")
        self.write("work/imagebuilder/Makefile", "image:\n\t@exit 23\n")
        result = self.script("build-rootfs.py", "--project", self.project, "--workspace", self.workspace, "--image", "luci")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Error 23", result.stderr)
        self.assertTrue((self.workspace / "evidence/assembly-inputs.json").is_file())

    def test_preparation_provides_repositories_and_openssl_config_to_make(self):
        self.write("project/images/luci/files/.gitkeep", "")
        self.write("work/imagebuilder/Makefile", """image:
\t@test -f repositories
\t@test ! -s repositories
\t@test -r "$$OPENSSL_CONF"
\t@printf '%s' "$$OPENSSL_CONF" > observed-openssl-path
""")
        result = self.script("build-rootfs.py", "--project", self.project, "--workspace", self.workspace, "--image", "luci")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        config = self.workspace / "work/imagebuilder-openssl.cnf"
        self.assertEqual(config.read_bytes(), self.openssl_config.read_bytes())
        self.assertEqual((self.workspace / "work/imagebuilder/observed-openssl-path").read_text(), str(config))
        context = json.loads((self.workspace / "evidence/assembly-inputs.json").read_text())
        self.assertEqual(context["openssl_conf"], str(config))
        self.assertEqual(context["openssl_conf_source"], str(self.openssl_config))
        report = self.script("report-repack.py", "--workspace", self.workspace, "--image", "luci")
        self.assertEqual(report.returncode, 0, report.stderr)
        rows = {row["item"]: row for row in json.loads(report.stdout)["observations"]}
        self.assertEqual(rows["IB repositories contents"]["observed"], "")
        self.assertEqual(rows["IB signing OPENSSL_CONF path"]["observed"], str(config))
        self.assertEqual((self.workspace / "evidence/inputs/host-openssl.cnf").read_bytes(), config.read_bytes())

    def test_preparation_preserves_existing_repository_definitions(self):
        self.write("project/images/luci/files/.gitkeep", "")
        repositories = self.write("work/imagebuilder/repositories", "# Existing repository definitions\n")
        custom_config = self.write("alternate/openssl.cnf", "# Explicit compatible configuration\n")
        self.write("work/imagebuilder/Makefile", "image:\n\t@true\n")
        result = self.script("build-rootfs.py", "--project", self.project, "--workspace", self.workspace, "--image", "luci", "--openssl-config", custom_config)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(repositories.read_text(), "# Existing repository definitions\n")
        self.assertEqual((self.workspace / "work/imagebuilder-openssl.cnf").read_bytes(), custom_config.read_bytes())

    def test_unreadable_openssl_configuration_exposes_copy_error(self):
        self.write("project/images/luci/files/.gitkeep", "")
        self.write("work/imagebuilder/Makefile", "image:\n\t@touch invoked\n")
        self.openssl_config.unlink()
        result = self.script("build-rootfs.py", "--project", self.project, "--workspace", self.workspace, "--image", "luci")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("FileNotFoundError", result.stderr)
        self.assertFalse((self.workspace / "work/imagebuilder/invoked").exists())

    def test_pogowrt_recipe_selects_services_and_preserves_configuration_files(self):
        shutil.copytree(PROJECT / "images/pogowrt", self.project / "images/pogowrt")
        self.write("work/imagebuilder/Makefile", """image:
\t@test "$(PACKAGES)" = 'flock kmod-fs-nfs-v4'
\t@test "$(DISABLED_SERVICES)" = 'dnsmasq odhcpd'
\t@test "$(EXTRA_IMAGE_NAME)" = pogowrt
\t@test "$(CONFIG_TARGET_ROOTFS_TARGZ)" = y
\t@test -x "$(FILES)/etc/uci-defaults/99-pogowrt-hostname"
\t@test ! -e "$(FILES)/etc/sysctl.conf"
""")
        result = self.script("build-rootfs.py", "--project", self.project, "--workspace", self.workspace, "--image", "pogowrt")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        overlay = self.workspace / "work/pogowrt-files"
        for path in (self.project / "images/pogowrt/files").rglob("*"):
            if path.is_file():
                copied = overlay / path.relative_to(self.project / "images/pogowrt/files")
                self.assertEqual(copied.read_bytes(), path.read_bytes())
        context = json.loads((self.workspace / "evidence/assembly-inputs.json").read_text())
        self.assertEqual(context["image"], "pogowrt")
        self.assertEqual(context["disabled_services"], ["dnsmasq", "odhcpd"])

    def test_pogowrt_lab_recipe_changes_only_lan_dhcp_client(self):
        base = PROJECT / "images/pogowrt"
        lab = PROJECT / "images/pogowrt-lab"
        base_files = {p.relative_to(base) for p in base.rglob("*")
                      if p.is_file() and p.name != "README.md"}
        lab_files = {p.relative_to(lab) for p in lab.rglob("*")
                     if p.is_file() and p.name != "README.md"}
        self.assertEqual(base_files, lab_files)
        network = Path("files/etc/config/network")
        for relative in base_files:
            original = (base / relative).read_bytes()
            expected = original
            if relative == network:
                old = b"        option proto 'static'\n        list ipaddr '172.16.16.1/24'"
                self.assertEqual(original.count(old), 1)
                expected = original.replace(old, b"        option proto 'dhcp'")
            self.assertEqual((lab / relative).read_bytes(), expected, str(relative))
            self.assertEqual((lab / relative).stat().st_mode & 0o777,
                             (base / relative).stat().st_mode & 0o777)
        self.assertEqual(image_packages(PROJECT, "pogowrt-lab"),
                         image_packages(PROJECT, "pogowrt"))

    def test_disabled_service_differences_are_reported_without_a_verdict(self):
        self.write("project/images/pogowrt/disabled-services.list", "dnsmasq\nodhcpd\n")
        recipe = self.write("project/images/pogowrt/files/etc/config/network", "recipe configuration\n")
        self.write("root/etc/config/network", "different configuration\n")
        self.write("root/etc/init.d/dnsmasq", "#!/bin/sh\n")
        self.write("root/etc/init.d/odhcpd", "#!/bin/sh\n")
        link = self.workspace / "root/etc/rc.d/S19dnsmasq"
        link.parent.mkdir(parents=True)
        link.symlink_to("../init.d/dnsmasq")
        result = self.script("report-rootfs.py", "--root", self.workspace / "root", "--kernel-config", self.workspace / "missing-config", "--recipe", self.project / "images/pogowrt")
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = {row["item"]: row for row in json.loads(result.stdout)["observations"]}
        self.assertEqual(rows["Disabled service startup links: dnsmasq"]["requirement"], [])
        self.assertEqual(rows["Disabled service startup links: dnsmasq"]["observed"], ["etc/rc.d/S19dnsmasq"])
        self.assertEqual(rows["Disabled service startup links: odhcpd"]["observed"], [])
        self.assertEqual(rows["Installed recipe file SHA-256: /etc/config/network"]["requirement"], hashlib.sha256(recipe.read_bytes()).hexdigest())
        self.assertNotEqual(rows["Installed recipe file SHA-256: /etc/config/network"]["requirement"], rows["Installed recipe file SHA-256: /etc/config/network"]["observed"])

    def test_missing_startup_directory_records_a_reason(self):
        self.write("project/images/pogowrt/disabled-services.list", "dnsmasq\nodhcpd\n")
        result = self.script("report-rootfs.py", "--root", self.workspace / "missing-root", "--kernel-config", self.workspace / "missing-config", "--recipe", self.project / "images/pogowrt")
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = {row["item"]: row for row in json.loads(result.stdout)["observations"]}
        for service in ["dnsmasq", "odhcpd"]:
            row = rows[f"Disabled service startup links: {service}"]
            self.assertIsNone(row["observed"])
            self.assertIsNotNone(row["unavailable_reason"])

    def test_export_preserves_source_and_zero_extends_only_copy(self):
        for length in [4096, 4097]:
            with self.subTest(length=length):
                content = b"x" * length
                original = self.write("original.squashfs", content)
                output = self.workspace / "output/root.squashfs"
                record = self.workspace / "evidence/export.json"
                result = self.script("export-rootfs.py", "--source", original, "--output", output, "--record", record)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(original.read_bytes(), content)
                self.assertEqual(output.read_bytes(), content + bytes((-length) % 4096))
                self.assertEqual(json.loads(record.read_text())["original_copy_bytes"], length)

    def test_missing_export_source_exposes_copy_error(self):
        result = self.script("export-rootfs.py", "--source", self.workspace / "missing", "--output", self.workspace / "output/root.squashfs", "--record", self.workspace / "record.json")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.workspace / "record.json").exists())

    def test_resolve_ib_artifact_metadata(self):
        metadata = {"id": 16616885482, "name": "pogov4-imagebuilder-48968862740-1.tar.zst",
                    "expired": False, "workflow_run": {"id": 48968862740}}
        path = self.write("evidence/ib-artifact.json", json.dumps(metadata))
        result = self.script("resolve-ib.py", "--artifact-id", "16616885482", "--metadata", path)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(dict(line.split("=", 1) for line in result.stdout.splitlines()),
                         {"run_id": "48968862740", "attempt": "1", "name": metadata["name"]})
        metadata["name"] = "pogov4-imagebuilder-48968862740-2.tar.zst"
        path.write_text(json.dumps(metadata))
        result = self.script("resolve-ib.py", "--artifact-id", "16616885482", "--metadata", path)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("attempt=2\n", result.stdout)

    def test_resolve_ib_rejects_wrong_input_object(self):
        valid = {"id": 42, "name": "pogov4-imagebuilder-123-1.tar.zst",
                 "expired": False, "workflow_run": {"id": 123}}
        cases = [
            ("123", valid),
            ("42,43", valid),
            ("42", {**valid, "expired": True}),
            ("42", {**valid, "name": "pogov4-images-123-1"}),
            ("42", {**valid, "name": "pogov4-evidence-123-1.tar.gz"}),
            ("42", {**valid, "name": "../pogov4-imagebuilder-123-1.tar.zst"}),
            ("42", {**valid, "workflow_run": {"id": 124}}),
            ("42", {**valid, "workflow_run": None}),
        ]
        for artifact_id, metadata in cases:
            with self.subTest(artifact_id=artifact_id, metadata=metadata):
                path = self.write("evidence/ib-artifact.json", json.dumps(metadata))
                result = self.script("resolve-ib.py", "--artifact-id", artifact_id, "--metadata", path)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")
                self.assertIn("Cannot resolve ImageBuilder input", result.stderr)

    def test_repack_report_records_selected_artifact_and_archive(self):
        name = "pogov4-imagebuilder-123-2.tar.zst"
        metadata = {"id": 42, "name": name, "expired": False, "workflow_run": {"id": 123},
                    "digest": "sha256:" + hashlib.sha256(b"ib archive").hexdigest()}
        self.write("evidence/ib-artifact.json", json.dumps(metadata))
        self.write("work/downloads/" + name, b"ib archive")
        result = self.script("report-repack.py", "--workspace", self.workspace, "--image", "luci",
                             extra_env={"IB_ARTIFACT_ID": "42", "IB_ARTIFACT_NAME": name,
                                        "SOURCE_RUN_ID": "123", "SOURCE_RUN_ATTEMPT": "2",
                                        "GITHUB_REPOSITORY": ""})
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = {row["item"]: row for row in json.loads(result.stdout)["observations"]}
        self.assertEqual(rows["IB Artifact metadata"]["observed"], metadata)
        self.assertEqual(rows["IB_ARTIFACT_ID"]["observed"], "42")
        self.assertEqual(rows["SOURCE_RUN_ATTEMPT"]["observed"], "2")
        self.assertEqual(rows["IB input archive SHA-256"]["observed"], hashlib.sha256(b"ib archive").hexdigest())
        self.assertIsNotNone(rows["IB source workflow run"]["unavailable_reason"])

    def test_repack_report_retains_differences_as_observations(self):
        original = self.write("work/imagebuilder/build_dir/target-arm_xscale_musl_eabi/linux-kirkwood_generic/root.squashfs", b"original")
        self.write("artifacts/luci/luci-root-aligned.squashfs", b"modified" + bytes(4088))
        archive = self.write("work/imagebuilder/bin/targets/kirkwood/generic/openwrt-luci-kirkwood-generic-rootfs.tar.gz", b"source archive")
        exported = self.write("artifacts/luci/luci-rootfs.tar.gz", b"different archive")
        result = self.script("report-repack.py", "--workspace", self.workspace, "--image", "luci")
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = {}
        for row in json.loads(result.stdout)["observations"]:
            self.assertEqual(set(row), {"item", "requirement", "observed", "unavailable_reason"})
            rows[row["item"]] = row
        self.assertEqual(rows["Exported rootfs original prefix"]["requirement"]["sha256"], hashlib.sha256(original.read_bytes()).hexdigest())
        self.assertEqual(rows["Exported rootfs original prefix"]["observed"]["sha256"], hashlib.sha256(b"modified").hexdigest())
        self.assertIsNotNone(rows["IB input archive"]["unavailable_reason"])
        self.assertEqual(rows["Requested image packages"]["observed"], ["flock", "kmod-fs-nfs-v4", "luci"])
        self.assertEqual(rows["Exported rootfs tar archive SHA-256"]["requirement"], hashlib.sha256(archive.read_bytes()).hexdigest())
        self.assertEqual(rows["Exported rootfs tar archive SHA-256"]["observed"], hashlib.sha256(exported.read_bytes()).hexdigest())

    def test_missing_ib_outputs_and_luci_files_still_produce_reports(self):
        self.write("evidence/assembly-inputs.json", "{}\n")
        result = self.script("report-repack.py", "--workspace", self.workspace, "--image", "luci")
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = {row["item"]: row for row in json.loads(result.stdout)["observations"]}
        self.assertIsNotNone(rows["Original rootfs bytes"]["unavailable_reason"])
        self.assertIsNotNone(rows["IB signing OPENSSL_CONF path"]["unavailable_reason"])
        result = self.script("report-rootfs.py", "--root", self.workspace / "missing-root", "--kernel-config", self.workspace / "missing-config", "--luci")
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = {row["item"]: row for row in json.loads(result.stdout)["observations"]}
        self.assertIsNotNone(rows["LuCI file: /www/cgi-bin/luci"]["unavailable_reason"])
        self.assertIn("File: /usr/sbin/uhttpd", rows)
        self.assertNotIn("Installed sd-init mode", rows)


if __name__ == "__main__":
    unittest.main()
