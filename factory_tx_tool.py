#!/usr/bin/env python3
"""
JioRouter JIDU6101 / JIDU6J01 Factory TX-power patcher  -  command line

DISCLAIMER / WARNING
  Use at your OWN RISK. The author is NOT responsible for any damage
  (bricked router, kernel panic, WiFi not turning on, burnt FEM/PA, bad WiFi,
  legal/regulatory issues, data loss).
  Higher TX power can distort high-MCS rates, overheat the FEM and exceed legal
  EIRP limits. Maximum allowed by this tool is 36 dBm total (hard cap).

Run:  python3 factory_tx_tool.py --host 192.168.1.1 --show   (SSH needs python3-paramiko)
      python3 factory_tx_tool.py --host 192.168.1.1 --user root --2g 33 --5g 34
      python3 factory_tx_tool.py FILE --2g 33 --5g 34
      python3 factory_tx_tool.py FILE --show
"""
import argparse
import getpass
import hashlib
import os
import shutil
import stat
import sys
import time
import warnings

# paramiko/cryptography print harmless "TripleDES deprecated" warnings
warnings.filterwarnings("ignore")

SIZE = 0x200000
OFF_2G, LEN_2G = 0x441, 4
OFF_5G, LEN_5G = 0x445, 20
MAX_DBM = 36.0
MIN_DBM = 20.0

DISCLAIMER = (
    "WARNING / DISCLAIMER\n"
    "- Use this tool at your OWN RISK. Author is NOT responsible for any damage: "
    "bricked router, burnt FEM/PA, bad WiFi, interference, legal problems or data loss.\n"
    "- Wrong or too high TX power values can cause: kernel panic / oops, reboot loop, "
    "WiFi not turning ON (driver fails to load), no 2.4G/5G radio, unstable or dropping WiFi, "
    "very slow speed, overheating, or permanent damage to the WiFi chip/FEM.\n"
    "- Always keep your ORIGINAL Factory dump safe (copy it to another drive/cloud). "
    "This tool also saves JIDU<model>-Factory-original.bin, but that is only a convenience copy.\n"
    "- Use ONLY the Factory dump of the SAME router you are going to flash. "
    "Never write one router's Factory to another.\n"
    "- More TX power does not guarantee more range. Client's reply power stays the same, "
    "and high MCS rates can get worse. Test with iperf3 over WiFi and watch temperature.\n"
    "- Max 36 dBm total (conducted). Antenna gain is extra, EIRP limits of your country apply.\n"
    "- Flash only after checking `mtd list` in U-Boot, and verify the full 2 MB (cmp.b)."
)

# model -> {band: (anchor_byte, anchor_iw_dBm)}  measured on real units
ANCHORS = {
    "6101": {"2G": (0x2A, 30.0), "5G": (0x2A, 30.0)},
    "6401": {"2G": (0x2A, 31.0), "5G": (0x2C, 30.0)},
    "6601": {"2G": (0x28, 28.0), "5G": (0x28, 28.0)},
    "6701": {"2G": (0x24, 29.0), "5G": (0x27, 30.0)},
    "6201": {"2G": (0x2B, 30.0), "5G": (0x2B, 30.0)},  # from one unit: iw 30/30, table max 47/47
}

# fingerprint (offset, bytes) runs that are identical across units of a model
# but differ between 6401 / 6601 / 6701
FP_RUNS = [(2, 2), (405, 405), (412, 412), (588, 593), (595, 595), (597, 597), (599, 599), (601, 601), (828, 833), (835, 835), (837, 837), (839, 839), (841, 841), (858, 858), (862, 862), (874, 874), (876, 876), (878, 878), (1207, 1207), (1546, 1546), (1626, 1626), (1628, 1628), (1668, 1668), (1746, 1746), (1751, 1751), (1764, 1764), (1796, 1796), (1817, 1817), (1826, 1826), (1866, 1866), (1876, 1876), (1878, 1878), (2003, 2006), (2008, 2008), (2010, 2010), (2012, 2026), (2028, 2051), (2053, 2061), (2063, 2071), (2073, 2081), (2083, 2083), (2085, 2099), (2101, 2108), (2110, 2149), (2151, 2154), (2156, 2159), (2161, 2164), (2166, 2169), (2171, 2174), (2176, 2179), (2449, 2449), (2453, 2453), (2470, 2470), (2472, 2472), (2474, 2474), (3232, 3235), (3328, 3331), (3336, 3375), (3517, 3517)]
FP_SIG = {
    '6401': ['02', '14', '00', 'a4a1a382a491', '91', '91', '91', '91', '828381a0a191', '91', '91', '91', '91', 'b7', 'b7', 'c4', 'b3', '89', '80', 'fd', 'ff', 'e6', 'e6', '02', '02', 'c7', '01', 'e4', '01', '01', '01', 'ec', 'c7c7c7c6', 'c2', 'c7', 'c7c5c3c1818183c7c7c5c3c1818183', 'c7c7c5c3c18181838585c7c7c5c3c18181838585c7c7c5c3', '8181838585c7c7c5c3', '8181838585c7c7c5c3', '8181838585c4c20000', 'c4', 'c2000081818484c4c2000081818484', 'c4c3000081818484', 'c4c30000818184848787c4c30000818184848787c4c30000818184848787c4c30000818184848789', 'c3000081', '84848789', 'c3000081', '84848789', 'c3000081', '84848789', 'b4', 'b4', 'c4', 'b4', '89', '87868685', '6ee868ed', '62006000e000e005e005e003e002e000e003e005e005e005e006e009e005e005e003e003e008e005', 'e0'],
    '6601': ['01', '3c', '15', '000000000000', '00', '00', '00', '00', '000000000000', '00', '00', '00', '00', 'be', '00', '00', '00', '00', '00', '00', '00', '00', '00', '00', '00', '00', '00', '00', '00', '00', '00', '00', 'c4c4c4c4', '00', 'c4', 'c4c4c1c1008282c3c3000000008383', 'c4c4c4c1c10082828384c3c3c2c1000083838484c4c4c4c1', '0082828383c4c4c4c1', '0082828383c4c4c4c1', '0082828383c4c4c3c1', 'c4', 'c4c3c200818181c4c4c3c200818282', 'c4c4c2c200818282', 'c4c4c3c2008182828484c4c4c3c2008182828484c4c4c2c2008182828484c4c4c2c1818283838585', 'c4c3c200', '82828484', 'c4c3c200', '82828484', 'c4c3c200', '82828484', 'b4', '00', '00', '00', '00', '86828786', 'deee6be7', 'ce08ce09ce0ace0a4e0b4f0b4f0c4f0c4f0d4f0d540a540b540c540b540c510a510b510cd10c510d', 'e4'],
    '6701': ['02', '3c', '15', '808081a5a691', '91', '91', '91', '91', 'a2a481a08091', '91', '91', '91', '91', 'b8', 'b8', 'c4', 'b8', '88', '00', '00', '00', '00', '00', '00', '00', '00', '00', '00', '00', '00', '00', '00', 'c9c9c9c7', 'c2', 'c9', 'c7c5c4c2c08282c9c8c6c4c2c08282', 'c9c7c5c3c2c082828484c9c7c5c3c2c082828484c4c4c4c1', '0082828383c4c4c4c1', '0082828383c4c4c4c1', '0082828383c9c8c6c2', 'c9', 'c8c6c4c2c08284c9c8c6c4c2c08284', 'c9c8c6c4c2c08284', 'c9c8c6c4c2c082848686c9c8c6c4c2c082848686c9c8c6c4c2c082848686c9c8c6c4c2c082848688', 'c4c3c200', '82828484', 'c4c3c200', '82828484', 'c4c3c200', '82828484', 'b8', 'b8', 'c4', 'b1', '89', '86828786', 'deee6be7', 'ce08ce09ce0ace0a4e0b4f0b4f0c4f0c4f0d4f0d540a540b540c540b540c510a510b510cd10c510d', 'e0'],
    '6201': ['02', '3c', '15', '8180a1a2a491', '91', '91', '91', '91', 'a0a0a2a2a591', '91', '91', '91', '91', 'b4', 'b4', 'a4', 'b9', '87', '81', '00', '00', '00', '00', '00', '00', '00', '00', '00', '00', '00', '00', '00', 'c4c4c4c4', '00', 'c4', 'c4c4c1c1008282c3c3000000008383', 'c4c4c4c1c10082828383c3c3c2c1000083838484c4c4c4c1', '0082828383c4c4c4c1', '0082828383c4c4c4c1', '0082828383c4c4c3c1', 'c4', 'c4c3c200818181c4c4c3c200818282', 'c4c4c2c200818282', 'c4c4c3c2008182828484c4c4c3c2008182828484c4c4c2c2008182828484c4c4c2c1818283838585', 'c4c3c200', '82828484', 'c4c3c200', '82828484', 'c4c3c200', '82828484', 'b9', 'b9', 'c4', 'b7', '87', 'c3848785', 'deee6be7', 'ce08ce09ce0ace0a4e0b4f0b4f0c4f0c4f0d4f0d540a540b540c540b540c510a510b510cd10c510d', 'e0'],
}


def sha(b):
    return hashlib.sha256(b).hexdigest()


def detect_model(d):
    """Return (model or None, confidence 0-1, note)."""
    if d[2] == 0x04 and not any(d[0x465:0x470]):
        return "6101", 0.9, "version 04 and no 0x465 groups (6101 style)"
    best, best_s = None, 0.0
    total = sum(len(h) // 2 for h in FP_SIG["6401"])
    scores = {}
    for m, runs in FP_SIG.items():
        ok = 0
        for (a, _b), h in zip(FP_RUNS, runs):
            ref = bytes.fromhex(h)
            ok += sum(1 for j, c in enumerate(ref) if d[a + j] == c)
        s = ok / total
        scores[m] = s
        if s > best_s:
            best, best_s = m, s
    second = sorted(scores.values())[-2]
    if best_s >= 0.9 and best_s - second >= 0.10:
        return best, best_s, f"fingerprint match {best_s*100:.0f}%"
    return None, best_s, f"no good match (best {best} {best_s*100:.0f}%)"


def region(d, off, ln):
    return bytes(d[off:off + ln])


def analyze(d):
    """Validate dump and return info dict. Raises ValueError on bad file."""
    if len(d) != SIZE:
        raise ValueError(f"Size {len(d)} bytes, expected {SIZE} (2 MB Factory dump).")
    if d[:2] != b"\x86\x79":
        raise ValueError("Header is not 86 79 (MT7986 EEPROM). Wrong file.")
    r2, r5 = region(d, OFF_2G, LEN_2G), region(d, OFF_5G, LEN_5G)
    for name, r in (("2.4G", r2), ("5G", r5)):
        if len(set(r)) != 1 or not (0x1C <= r[0] <= 0x44):
            raise ValueError(
                f"{name} target bytes are not a flat run of plausible values "
                f"({r.hex(' ')}). Layout differs - NOT patching.")
    model, conf, note = detect_model(d)
    info = {"model": model, "conf": conf, "note": note,
            "b2": r2[0], "b5": r5[0], "sha": sha(d),
            "hdr": d[:4].hex(" "), "cur2": None, "cur5": None}
    if model and ANCHORS.get(model):
        for band, key, b in (("2G", "cur2", r2[0]), ("5G", "cur5", r5[0])):
            ab, adb = ANCHORS[model][band]
            info[key] = adb + (b - ab) / 2.0
    return info


def plan(info, model, t2, t5, anchors_override=None):
    """Compute new bytes. Returns dict band->(old, new). anchors_override: {band:(byte,dBm)}"""
    out = {}
    for band, t, key in (("2G", t2, "b2"), ("5G", t5, "b5")):
        if t is None:
            continue
        if not (MIN_DBM <= t <= MAX_DBM):
            raise ValueError(f"{band}: target {t} dBm out of range "
                             f"{MIN_DBM:.0f}-{MAX_DBM:.0f} dBm (hard cap).")
        if anchors_override and band in anchors_override:
            ab, adb = anchors_override[band]
        elif model and ANCHORS.get(model):
            ab, adb = ANCHORS[model][band]
        else:
            raise ValueError("No measured dBm anchor for this model: give current dBm (from `iw dev | grep txpower` on THIS router) manually.")
        new = ab + round(2 * (t - adb))
        if not 0x1C <= new <= 0x44:
            raise ValueError(f"{band}: computed byte {new:#x} out of sane range.")
        out[band] = (info[key], new)
    return out


ORIG_TAG = "-Factory-original"
PATCH_TAG = "-Factory-patched"


def model_tag(d):
    m = detect_model(d)[0]
    return f"JIDU{m}" if m else "JIDU-unknown"


def original_path(folder, tag, sha_val, data):
    """<tag>-Factory-original.bin ; reuse if same content, else -2, -3 ... Written read-only."""
    n = 1
    while True:
        p = os.path.join(folder, f"{tag}{ORIG_TAG}{'' if n == 1 else '-' + str(n)}.bin")
        if not os.path.exists(p):
            with open(p, "xb") as f:
                f.write(data)
            try:
                os.chmod(p, stat.S_IREAD)
            except OSError:
                pass
            return p, True
        if sha(open(p, "rb").read()) == sha_val:
            return p, False
        n += 1


def unique_path(folder, base):
    stem, ext = os.path.splitext(base)
    p, n = os.path.join(folder, base), 2
    while os.path.exists(p):
        p = os.path.join(folder, f"{stem}-{n}{ext}")
        n += 1
    return p


def do_patch(path, t2, t5, model, out_path=None, manual=None, log=print):
    d = bytearray(open(path, "rb").read())
    info = analyze(d)
    model = model or info["model"]
    p = plan(info, model, t2, t5, manual)
    if not p:
        raise ValueError("Nothing to patch: give a target for 2.4G and/or 5G.")

    folder = os.path.dirname(os.path.abspath(path))
    if ORIG_TAG in os.path.basename(path):      # already a saved original
        backup = os.path.abspath(path)
    else:
        backup, _ = original_path(folder, model_tag(bytes(d)), info["sha"], bytes(d))
    if out_path is None:
        out_path = unique_path(folder, os.path.basename(backup).replace(ORIG_TAG, PATCH_TAG))
    elif os.path.exists(out_path):
        raise ValueError(f"Output file already exists: {out_path}\nChoose another name.")
    if os.path.abspath(out_path) in (os.path.abspath(path), backup):
        raise ValueError("Output must not overwrite the original file.")

    if sha(open(backup, "rb").read()) != info["sha"]:
        raise ValueError("Backup copy hash mismatch - aborting, nothing patched.")
    try:
        os.chmod(backup, stat.S_IREAD)
    except OSError:
        pass
    log(f"Original backup : {backup}")

    orig = bytes(d)
    if "2G" in p:
        d[OFF_2G:OFF_2G + LEN_2G] = bytes([p["2G"][1]]) * LEN_2G
    if "5G" in p:
        d[OFF_5G:OFF_5G + LEN_5G] = bytes([p["5G"][1]]) * LEN_5G
    changed = [i for i in range(SIZE) if d[i] != orig[i]]
    assert all(OFF_2G <= i < OFF_5G + LEN_5G for i in changed), "unexpected change"
    assert len(d) == SIZE

    with open(out_path, "wb") as f:
        f.write(d)
    chk = open(out_path, "rb").read()
    if chk != bytes(d):
        raise ValueError("Written file does not match - delete it and retry.")

    for band, (o, n) in p.items():
        log(f"{band}: byte {o:#04x} -> {n:#04x}  ({(n - o) / 2:+.1f} dB, "
            f"target {t2 if band == '2G' else t5} dBm)")
    log(f"Bytes changed   : {len(changed)} (only 0x441-0x458)")
    log(f"Patched file    : {out_path}")
    log(f"Size            : {len(chk)} (must be 2097152)")
    return out_path, p


# ----------------------------------------------------------------------------
# Router access over SSH (read-only dump; upload only to /tmp, NEVER flashes)
# ----------------------------------------------------------------------------
def ssh_connect(host, port, user, password, timeout=10):
    try:
        import paramiko
    except ImportError:
        raise ValueError("SSH needs paramiko:  pip install paramiko")
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        c.connect(host, port=port, username=user, password=password,
                  timeout=timeout, banner_timeout=timeout, auth_timeout=timeout,
                  look_for_keys=False, allow_agent=False)
    except Exception as ex:
        raise ValueError(f"SSH connect failed: {ex}")
    return c


def ssh_run(client, cmd, data=None, timeout=120):
    """Run cmd, return (stdout bytes, stderr bytes, exit code)."""
    stdin, stdout, stderr = client.exec_command(cmd, timeout=timeout)
    if data is not None:
        stdin.write(data)
        stdin.flush()
        stdin.channel.shutdown_write()
    out = stdout.read()
    err = stderr.read()
    return out, err, stdout.channel.recv_exit_status()


def find_factory_mtd(proc_mtd_text):
    """Return (mtd device name like 'mtd2', size) of the Factory partition."""
    for line in proc_mtd_text.splitlines():
        parts = line.split()
        if len(parts) >= 4 and parts[0].startswith("mtd") and parts[0].endswith(":"):
            name = line.split('"')[1] if '"' in line else ""
            if name.lower() == "factory":
                return parts[0][:-1], int(parts[1], 16)
    raise ValueError("No 'Factory' partition in /proc/mtd on this router.")


def parse_iw(text):
    """Return {'2G': dBm, '5G': dBm} from `iw dev` (first interface seen per band)."""
    res, cur_tx, cur_freq = {}, None, None
    blocks = text.split("Interface ")[1:]
    for b in blocks:
        tx = freq = None
        for ln in b.splitlines():
            ln = ln.strip()
            if ln.startswith("txpower"):
                tx = float(ln.split()[1])
            if ln.startswith("channel") and "MHz)" in ln:
                freq = int(ln.split("(")[1].split(" MHz")[0])
        if tx is not None and freq:
            band = "2G" if freq < 3000 else "5G"
            res.setdefault(band, tx)
    return res


def fetch_factory(client, folder, host, log=print):
    """Dump Factory over SSH, verify against router-side sha256, save read-only backup."""
    out, _, _ = ssh_run(client, "cat /proc/mtd")
    mtd, size = find_factory_mtd(out.decode(errors="replace"))
    log(f"Router Factory partition: /dev/{mtd} (size {size:#x})")
    if size != SIZE:
        raise ValueError(f"Factory size {size:#x}, expected {SIZE:#x}. Not a supported layout.")

    bn, _, _ = ssh_run(client, "cat /tmp/sysinfo/board_name 2>/dev/null")
    board = bn.decode(errors="replace").strip()
    iw_out, _, _ = ssh_run(client, "iw dev 2>/dev/null")
    live = parse_iw(iw_out.decode(errors="replace"))

    log("Reading partition (read-only)...")
    data, err, rc = ssh_run(client, f"cat /dev/{mtd}ro", timeout=300)
    if rc != 0 or len(data) != SIZE:
        raise ValueError(f"Dump failed (exit {rc}, {len(data)} bytes). {err.decode(errors='replace')[:200]}")
    local = sha(data)
    rs, _, rrc = ssh_run(client, f"sha256sum /dev/{mtd}ro")
    rsha = rs.decode(errors="replace").split()[0] if rrc == 0 and rs else None
    if rsha and rsha != local:
        raise ValueError("Hash mismatch between router and downloaded dump - NOT saved. Retry.")
    # second read to be sure the data is stable
    data2, _, rc2 = ssh_run(client, f"cat /dev/{mtd}ro", timeout=300)
    if rc2 != 0 or data2 != data:
        raise ValueError("Second read differs from the first - NOT saved. Retry.")
    log("Dump verified (2 reads equal" + (", router hash matches)" if rsha else ")"))

    path, created = original_path(folder, model_tag(data), local, data)
    log(f"{'Saved' if created else 'Already saved (same content)'} ORIGINAL (read-only): {path}")
    log("Copy this file to another drive/cloud too.")
    return path, {"board": board, "live": live, "mtd": mtd, "sha": local}


def upload_to_tmp(client, local_path, remote_name=None, log=print):
    """Copy the patched file to the router's /tmp (RAM) and verify. Does NOT flash."""
    data = open(local_path, "rb").read()
    if len(data) != SIZE:
        raise ValueError("Refusing to upload: file is not 2097152 bytes.")
    name = remote_name or os.path.basename(local_path)
    if not name.replace(".", "").replace("_", "").replace("-", "").isalnum():
        raise ValueError("Unsafe file name for upload.")
    remote = f"/tmp/{name}"
    _, err, rc = ssh_run(client, f"cat > '{remote}'", data=data, timeout=300)
    if rc != 0:
        raise ValueError(f"Upload failed: {err.decode(errors='replace')[:200]}")
    rs, _, rrc = ssh_run(client, f"sha256sum '{remote}'")
    rsha = rs.decode(errors="replace").split()[0] if rrc == 0 and rs else None
    if rsha and rsha != sha(data):
        raise ValueError("Uploaded file hash mismatch - do NOT flash it.")
    log(f"Uploaded to router: {remote}  ({'hash verified' if rsha else 'hash not checked'})")
    log("This tool does NOT flash. If you decide to flash later, see FLASH_HELP below.")
    return remote


FLASH_HELP = """NEXT STEPS (your responsibility, tool never flashes):
1. Keep the ORIGINAL dump somewhere else too (other drive / cloud).
2. In U-Boot run `mtd list` and confirm Factory = 0x180000-0x380000 inside nmbm0.
3. tftpboot 0x46000000 <patched file> ; printenv filesize  -> must be 200000
4. md.b 0x46000441 18   -> bytes must be the new values, not the old ones
5. mtd erase nmbm0 0x180000 0x200000
   mtd write nmbm0 0x46000000 0x180000 0x200000
   mtd read  nmbm0 0x47000000 0x180000 0x200000
   cmp.b 0x46000000 0x47000000 0x200000   -> must say 2097152 byte(s) were the same
   (only then: reset)
6. After boot, on the router:
   iw reg set PA
   iw reg get                      -> country PA
   iw list | grep dBm             -> channel limit (regdomain cap) must be >= your target (36 dBm)
   iw dev | grep txpower           -> actual power must show what you set (e.g. 36 dBm)
   (iw reg set is not permanent; for permanent set country 'PA' in /etc/config/wireless)
7. If anything is wrong, flash the ORIGINAL dump back the same way.
Use ONLY this router's own Factory dump."""


def print_info(info, log):
    log(f"header : {info['hdr']}")
    log(f"model  : {info['model'] or 'UNKNOWN'}  ({info['note']})")
    log(f"2.4G byte {info['b2']:#04x}  est. current: "
        f"{('%.1f dBm' % info['cur2']) if info['cur2'] is not None else '?'}")
    log(f"5G   byte {info['b5']:#04x}  est. current: "
        f"{('%.1f dBm' % info['cur5']) if info['cur5'] is not None else '?'}")


def live_check(info, meta, log):
    """Show what the router reports now; warn if it differs from the EEPROM estimate."""
    if meta.get("board"):
        log(f"Router board    : {meta['board']}")
    live = meta.get("live") or {}
    for band, key in (("2G", "cur2"), ("5G", "cur5")):
        if band in live:
            msg = f"Router iw now   : {band} {live[band]:.1f} dBm"
            est = info.get(key)
            if est is not None and abs(live[band] - est) > 1.0:
                msg += (f"   <-- differs from EEPROM estimate {est:.1f} dBm "
                        "(UCI txpower cap, or file already edited). Check before patching.")
            log(msg)


def run_cli(a):
    meta = None
    if a.host:
        pw = a.password or getpass.getpass(f"Password for {a.user}@{a.host}: ")
        folder = os.path.abspath(a.outdir or ".")
        cl = ssh_connect(a.host, a.port, a.user, pw)
        try:
            a.file, meta = fetch_factory(cl, folder, a.host, print)
        finally:
            cl.close()
    if not a.file:
        sys.exit("Give a Factory file or --host.")
    d = open(a.file, "rb").read()
    info = analyze(d)
    print_info(info, print)
    if meta:
        live_check(info, meta, print)
    if a.show or (a.t2 is None and a.t5 is None):
        return
    print(DISCLAIMER + "\n")
    manual = {}
    if a.cur_2g is not None:
        manual["2G"] = (info["b2"], a.cur_2g)
    if a.cur_5g is not None:
        manual["5G"] = (info["b5"], a.cur_5g)
    outp, _ = do_patch(a.file, a.t2, a.t5, a.model, a.out, manual or None)
    if a.host and a.upload:
        cl = ssh_connect(a.host, a.port, a.user, pw)
        try:
            upload_to_tmp(cl, outp)
        finally:
            cl.close()
    print("\n" + FLASH_HELP)


def main():
    ap = argparse.ArgumentParser(description="JioRouter Factory TX power tool (max 36 dBm)")
    ap.add_argument("file", nargs="?", help="Factory dump (or use --host to dump from router)")
    ap.add_argument("--host", help="router IP: dump Factory over SSH (read-only)")
    ap.add_argument("--port", type=int, default=22)
    ap.add_argument("--user", default="root")
    ap.add_argument("--password", help="omit to be asked (safer)")
    ap.add_argument("--outdir", help="folder for the dump/backup (default: current)")
    ap.add_argument("--upload", action="store_true",
                    help="after patching, copy the patched file to router /tmp (no flash)")
    ap.add_argument("--show", action="store_true")
    ap.add_argument("--2g", dest="t2", type=float)
    ap.add_argument("--5g", dest="t5", type=float)
    ap.add_argument("--model", choices=sorted(k for k, v in ANCHORS.items() if v))
    ap.add_argument("--cur-2g", type=float, help="manual: dBm iw shows now (2.4G)")
    ap.add_argument("--cur-5g", type=float, help="manual: dBm iw shows now (5G)")
    ap.add_argument("-o", "--out")
    ap.add_argument("--accept-risk", action="store_true", help="ignored (kept for old commands)")
    a = ap.parse_args()
    if not (a.file or a.host):
        ap.print_help()
        return
    try:
        run_cli(a)
    except ValueError as ex:
        sys.exit(f"ERROR: {ex}")


if __name__ == "__main__":
    main()
