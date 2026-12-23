"""One Diretta MTU shared by DRUP, slim2Diretta and Tune Server (module 09 + lib helpers).
   Fake /sys/class/net and fake .link path: no root, no real NIC touched (Raspberry Pi port).
   python3 -I tests/test_diretta_network.py"""
import os, stat, subprocess, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAC1, MAC2 = "aa:bb:cc:00:00:01", "aa:bb:cc:00:00:02"


class DirettaNetwork(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory(); self.d = Path(self.t.name)
        self.bin = self.d / "bin"; self.bin.mkdir()
        for n in ("systemctl", "nmcli"):               # NetworkManager "inactive": nothing real is touched
            p = self.bin / n; p.write_text("#!/bin/bash\nexit 1\n"); p.chmod(p.stat().st_mode | stat.S_IEXEC)
        self.sys = self.d / "sysnet"; self.link = self.d / "net" / "10-diretta.link"
        self.nic("enp1s0", MAC1)

    def tearDown(self):
        self.t.cleanup()

    def nic(self, name, mac, typ="1"):
        n = self.sys / name; n.mkdir(parents=True)
        (n / "address").write_text(mac + "\n"); (n / "type").write_text(typ + "\n"); (n / "operstate").write_text("down\n")

    def sh(self, body, ua=None, dry=False):
        env = {"PATH": f"{self.bin}:{os.environ['PATH']}", "HOME": str(self.d),
               "DIRETTA_LINK_FILE": str(self.link), "DIRETTA_SYS_NET": str(self.sys)}
        env.update({f"UA_{k}": v for k, v in (ua or {}).items()})
        cmd = f'set -euo pipefail; SCRIPT_DIR={ROOT}; UNATTENDED=1; DRY_RUN={1 if dry else 0}; ' \
              f'source {ROOT}/lib/common.sh; LOG_FILE=/dev/null; {body}'
        return subprocess.run(["bash", "-c", cmd], env=env, capture_output=True, text=True, cwd=ROOT)

    def module(self, ua=None, dry=False):
        return self.sh(f"source {ROOT}/modules/09-diretta-network.sh", ua, dry)

    def mtu(self):
        for line in self.link.read_text().splitlines():
            if line.startswith("MTUBytes="): return line.split("=")[1]

    def test_module_writes_one_link_with_mtu_mac_name_and_offloads_off(self):
        r = self.module({"DIRETTA_MTU": "3"})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        txt = self.link.read_text()
        self.assertEqual(self.mtu(), "16128")
        self.assertIn(f"MACAddress={MAC1}", txt); self.assertIn("Name=eth-diretta", txt)
        self.assertIn("TCPSegmentationOffload=false", txt)

    def test_any_mtu_from_1400_to_16128(self):
        for ua, want in (({"DIRETTA_MTU": "4", "DIRETTA_MTU_VALUE": "9000"}, "9000"), ({"DIRETTA_MTU": "1400"}, "1400"),
                         ({"DIRETTA_MTU": "16128"}, "16128"), ({"DIRETTA_MTU": "4", "DIRETTA_MTU_VALUE": "08000"}, "8000")):
            self.link.unlink(missing_ok=True)
            r = self.module(ua); self.assertEqual(r.returncode, 0, r.stdout + r.stderr); self.assertEqual(self.mtu(), want)

    def test_out_of_range_mtu_is_refused(self):
        for ua in ({"DIRETTA_MTU": "1399"}, {"DIRETTA_MTU": "16129"}, {"DIRETTA_MTU": "162128"},
                   {"DIRETTA_MTU": "4", "DIRETTA_MTU_VALUE": "abc"}, {"DIRETTA_MTU": "4", "DIRETTA_MTU_VALUE": "99"}):
            self.link.unlink(missing_ok=True)
            r = self.module(ua); self.assertNotEqual(r.returncode, 0, ua); self.assertFalse(self.link.exists())   # aborts, never writes

    def test_default_is_jumbo_9014(self):
        self.assertEqual(self.module().returncode, 0); self.assertEqual(self.mtu(), "9014")

    def test_module_can_be_declined_and_dry_run_writes_nothing(self):
        self.assertEqual(self.module({"DIRETTA_NET": "N"}).returncode, 0); self.assertFalse(self.link.exists())
        r = self.module(dry=True); self.assertEqual(r.returncode, 0); self.assertFalse(self.link.exists())

    def test_rerun_keeps_value_unless_reconfigure(self):
        self.module({"DIRETTA_MTU": "3"})
        self.module({"DIRETTA_MTU": "1"}); self.assertEqual(self.mtu(), "16128")                 # kept by default
        self.module({"DIRETTA_MTU": "1", "MTU_RECONFIGURE": "Y"}); self.assertEqual(self.mtu(), "1500")

    def test_apps_reuse_the_shared_mtu_silently(self):
        self.module({"DIRETTA_MTU": "2"})
        # DRUP / slim2Diretta / Tune call it in "keep" mode: whatever they are answered, the MTU stays.
        r = self.sh('ensure_diretta_mtu_link enp1s0 keep', {"DIRETTA_MTU": "1", "MTU_RECONFIGURE": "Y"})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr); self.assertEqual(self.mtu(), "9014")
        self.assertNotIn("Reconfigure", r.stdout)

    def test_network_ensure_creates_then_reuses(self):
        r = self.sh("diretta_network_ensure", {"DIRETTA_MTU": "3"})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr); self.assertEqual(self.mtu(), "16128")
        self.assertIn("MTU 16128", r.stdout)
        r = self.sh("diretta_network_ensure", {"DIRETTA_MTU": "1"})
        self.assertEqual(self.mtu(), "16128")                                                      # reused, not re-asked

    def test_two_nics_pick_and_find_back_by_mac(self):
        self.nic("enp2s0", MAC2)
        r = self.sh("diretta_pick_iface DIRETTA_NIC_PICK", {"DIRETTA_NIC_PICK": "2"})
        self.assertEqual(r.stdout.strip().splitlines()[-1], "enp2s0")
        self.sh("diretta_network_ensure", {"DIRETTA_NIC_PICK": "2", "DIRETTA_MTU": "2"})
        self.assertIn(f"MACAddress={MAC2}", self.link.read_text())
        r = self.sh("diretta_link_iface; diretta_pick_iface DIRETTA_NIC_PICK", {"DIRETTA_NIC_PICK": "1"})
        self.assertEqual(r.stdout.split(), ["enp2s0", "enp2s0"])                                  # configured NIC wins: no new question

    def test_wireless_virtual_and_loopback_are_not_candidates(self):
        self.nic("lo", "00:00:00:00:00:00", typ="772"); self.nic("wlp3s0", "aa:bb:cc:00:00:09")
        (self.sys / "wlp3s0" / "phy80211").mkdir()
        r = self.sh("diretta_eth_ifaces")
        self.assertEqual(r.stdout.split(), ["enp1s0"])

    def test_legacy_link_mtu_is_migrated(self):
        self.link.parent.mkdir(parents=True)
        (self.link.parent / "50-audiophile-diretta-enp1s0.link").write_text("[Link]\nMTUBytes=16128\n")
        r = self.sh("ensure_diretta_mtu_link enp1s0 keep", {"DIRETTA_MTU": "1"})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr); self.assertEqual(self.mtu(), "16128")
        self.assertFalse((self.link.parent / "50-audiophile-diretta-enp1s0.link").exists())


if __name__ == "__main__":
    unittest.main()
