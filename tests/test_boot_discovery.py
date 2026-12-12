"""Exercise the actual boot policy functions without executing PID1 or mounting disks."""
import pathlib
import subprocess
import tempfile
import unittest

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "files/sbin/sd-init"
POLICY = SCRIPT.read_text().split("# BEGIN boot-discovery policy", 1)[1].split("\n", 1)[1].split("# END boot-discovery policy", 1)[0]


class BootDiscoveryTest(unittest.TestCase):
    def shell(self, command, *args):
        return subprocess.run(
            ["sh", "-uc", POLICY + "\n" + command, "test", *args],
            text=True, capture_output=True, check=False,
        )

    def test_full_script_syntax(self):
        self.assertEqual(subprocess.run(["sh", "-n", SCRIPT]).returncode, 0)

    def test_media_and_uuid(self):
        for cmd, expected in [
            ("console=ttyS0,115200 rdinit=/sbin/sd-init", "usb|"),
            ("pogowrt.boot=usb", "usb|"),
            ("pogowrt.boot=mmc", "mmc|"),
            ("pogowrt.boot=mmc pogowrt.boot_uuid=abcd-012f", "mmc|ABCD-012F"),
            ("pogowrt.boot_uuid=abcd-012f", "usb|ABCD-012F"),
        ]:
            with self.subTest(cmd=cmd):
                r = self.shell('sd_init_parse_cmdline "$1" && printf "%s|%s" "$sd_init_media" "$sd_init_uuid"', cmd)
                self.assertEqual((r.returncode, r.stdout), (0, expected), r.stderr)

    def test_bad_parameters(self):
        for cmd in ("pogowrt.boot=auto", "pogowrt.boot=", "pogowrt.boot",
                    "pogowrt.boot=usb pogowrt.boot=mmc",
                    "pogowrt.boot=usb pogowrt.boot=usb",
                    "pogowrt.boot_uuid=", "pogowrt.boot_uuid=not-a-uuid",
                    "pogowrt.boot_uuid=ABCD-1234 pogowrt.boot_uuid=ABCD-1234"):
            with self.subTest(cmd=cmd):
                self.assertNotEqual(self.shell('sd_init_parse_cmdline "$1"', cmd).returncode, 0)

    def test_label_type_uuid_policy(self):
        for label, fs, uuid, selected, expected in [
            ("BOOT", "vfat", "abcd-1234", "", 0),
            ("BOOT", "vfat", "abcd-1234", "ABCD-1234", 0),
            ("BOOT", "vfat", "ABCD-1234", "0000-1111", 1),
            ("OTHER", "vfat", "ABCD-1234", "ABCD-1234", 1),
            ("BOOT", "ext4", "ABCD-1234", "", 2),
            ("BOOT", "ext4", "ABCD-1234", "0000-1111", 1),
        ]:
            with self.subTest(label=label, fs=fs, selected=selected):
                r = self.shell('sd_init_match_boot "$1" "$2" "$3" "$4"', label, fs, uuid, selected)
                self.assertEqual(r.returncode, expected, r.stderr)

    def test_transport_ancestry(self):
        with tempfile.TemporaryDirectory() as tmp:
            sys = pathlib.Path(tmp) / "sys"
            for bus in ("usb", "mmc", "scsi", "pci"):
                (sys / "bus" / bus).mkdir(parents=True)
            block = sys / "class/block"
            block.mkdir(parents=True)
            def partition(name, transport, relative, is_partition=True):
                ancestor = sys / "devices" / relative
                ancestor.mkdir(parents=True)
                (ancestor / "subsystem").symlink_to(sys / "bus" / transport)
                leaf = ancestor / "host/target/block/disk" / name
                leaf.mkdir(parents=True)
                if is_partition:
                    (leaf / "partition").write_text("1\n")
                link = block / name
                link.symlink_to(leaf)
                return link
            for name, bus, rel, expected in [
                ("sda1", "usb", "platform/usb1/1-1", "usb"),
                ("sdc2", "usb", "pci/usb2/2-3", "usb"),
                ("mmcblk1p2", "mmc", "platform/mmc_host/mmc1/card", "mmc"),
                ("sdb1", "scsi", "pci/ata/host", ""),
                ("sdd1", "scsi", "virtual/iscsi/session", ""),
            ]:
                with self.subTest(name=name):
                    r = self.shell('sd_init_partition_media "$1" "$2"', str(partition(name, bus, rel)), str(sys))
                    self.assertEqual(r.stdout.strip(), expected, r.stderr)
                    self.assertEqual(r.returncode, 0 if expected else 1)
            self.assertNotEqual(self.shell('sd_init_partition_media "$1" "$2"', str(partition("sde", "usb", "usb3", False)), str(sys)).returncode, 0)


if __name__ == "__main__":
    unittest.main()
