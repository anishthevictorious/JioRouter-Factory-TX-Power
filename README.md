# JioRouter Factory TX Power Tool

Command-line tool to read and patch the **TX power target bytes** in the `Factory` partition of JioRouter AX6000 JIDU6101/JIDU6J01 routers.

Supported: **JIDU6101** and the **JIDU6J01 family** (6201 / 6401 / 6601 / 6701).

> [!CAUTION]
> This project is not affiliated with, endorsed by, or authorized by Jio or MediaTek.
>
> This tool changes the TX power values in the router's `Factory` (WiFi EEPROM) partition. Using it is done at your own risk - wrong or too high values can cause kernel panic / oops, a reboot loop, WiFi not turning on (driver fails to load), no 2.4G/5G radio, dropping or unstable WiFi, very slow speed, overheating, or permanent damage to the WiFi chip/FEM. A bad flash can leave the router not booting. The author is not responsible for bricked routers, burnt hardware, interference, legal problems, data loss, or any other damage.

## What it does

1. Dumps the `Factory` partition from the router over SSH (read-only), or takes a dump file you already have.
2. Detects the model from the dump (6101 / 6201 / 6401 / 6601 / 6701).
3. Shows the **estimated current** dBm for 2.4 GHz and 5 GHz, and what the router reports now (`iw dev`).
4. Patches **only** bytes `0x441-0x458` (2.4G target `0x441-0x444`, 5G target `0x445-0x458`) to the dBm you ask for. **Max 36 dBm total** (hard cap).
5. Saves your original dump and writes the patched file next to it.

The tool **never flashes anything**. Flashing is done by you, from U-Boot.

## Requirements

- Python 3
- For SSH dump: `paramiko`

```
sudo apt install python3-paramiko      # Debian / Ubuntu / WSL
pip install paramiko                   # elsewhere
```

## Usage

```
# dump from router, show model and current dBm (does not patch)
python3 factory_tx_tool.py --host 192.168.1.1 --show

# dump from router and patch: 2.4G -> 33 dBm, 5G -> 34 dBm
python3 factory_tx_tool.py --host 192.168.1.1 --2g 33 --5g 34

# patch a dump file you already have
python3 factory_tx_tool.py JIDU6101-Factory-original.bin --2g 32 --5g 32

# only look at a dump
python3 factory_tx_tool.py Factory.bin --show
```

| Option | Meaning |
|---|---|
| `--host IP` | Dump Factory from this router over SSH (asks for the password) |
| `--port`, `--user`, `--password` | SSH port (22), user (`root`), password (prompted if omitted) |
| `--outdir DIR` | Folder for the dump (default: current folder) |
| `--2g N`, `--5g N` | Target total dBm (20-36). Leave out to keep a band unchanged |
| `--cur-2g N`, `--cur-5g N` | Current dBm from `iw dev` - only needed if the model is unknown |
| `--model` | Force a model |
| `--upload` | After patching, copy the patched file to the router's `/tmp` (no flash) |
| `-o FILE` | Output file name |
| `--show` | Only show info, do not patch |

With no arguments the tool just prints the help.

## Output files

Named by model, never overwritten:

- `JIDU6101-Factory-original.bin` - your original dump (read-only)
- `JIDU6101-Factory-patched.bin` - patched file


## Flashing (U-Boot, your responsibility)

Use **only the Factory dump of the same router** you are flashing. Never write one router's Factory to another.

1. In U-Boot run `mtd list` and confirm `factory 0x180000-0x380000` inside `nmbm0` (SPI-NAND).
2. Load the file:
   ```
   setenv ipaddr 192.168.1.1
   setenv serverip 192.168.1.2
   tftpboot 0x46000000 JIDU6101-Factory-patched.bin
   printenv filesize          # must be 200000
   md.b 0x46000441 18         # bytes must be the new values, not the old ones
   ```
3. Write and verify the full 2 MB:
   ```
   mtd erase nmbm0 0x180000 0x200000
   mtd write nmbm0 0x46000000 0x180000 0x200000
   mtd read  nmbm0 0x47000000 0x180000 0x200000
   cmp.b 0x46000000 0x47000000 0x200000
   ```
   Only reset after it says `Total of 2097152 byte(s) were the same`.
4. After boot, on the router:
   ```
   iw reg set PA
   iw reg get                 # country PA
   iw list | grep dBm         # channel limit (regdomain cap)
   iw dev | grep txpower      # actual power, should match what you set
   ```
   `iw reg set` is not permanent; set `option country 'PA'` in `/etc/config/wireless` to keep it.
5. If anything is wrong, flash the **original** dump back the same way.

Keep a copy of the original dump on another drive or cloud.

## How the dBm is calculated

mt76 stores the target power per chain in **0.5 dB steps**. MT7986 has 4 chains per band, so total power is about `per-chain + 6 dB`. The byte baseline differs per model, so the tool works relative to the byte already in the file:

```
new_byte = anchor_byte + round(2 * (target_dBm - anchor_dBm))
```

Anchors measured on real units (`iw dev` before any edit):

| Model | 2.4G byte / `iw` | 5G byte / `iw` |
|---|---|---|
| 6101 | `0x2a` / 30 dBm | `0x2a` / 30 dBm |
| 6201 | `0x2b` / 30 dBm | `0x2b` / 30 dBm |
| 6401 | `0x2a` / 31 dBm | `0x2c` / 30 dBm |
| 6601 | `0x28` / 28 dBm | `0x28` / 28 dBm |
| 6701 | `0x24` / 29 dBm | `0x27` / 30 dBm |

Model detection uses a fingerprint taken from two units per model (one unit for 6201). If a dump does not match with enough confidence the model is shown as `UNKNOWN` and you must give `--cur-2g` / `--cur-5g` from `iw dev | grep txpower` of that exact router.

## Limits and notes

- The current dBm shown is an estimate from the EEPROM byte. `iw` rounds to whole dBm, so +-0.5 dB is normal. If the router's `iw` value differs by more than 1 dB, a UCI `txpower` cap is probably set, or the file is already edited.
- The txpower table values in `/sys/kernel/debug/ieee80211/phyX/mt76/txpower_sku` are per chain in 0.5 dB units (e.g. 48 = 24 dBm per chain = ~30 dBm total).
- Output power is conducted power. Antenna gain is extra, and EIRP limits of your country apply. Check your local rules.
- Only the target bytes are changed. Per-unit calibration (frequency offset, per-channel deltas, MAC) stays untouched, which is why every router must use its own dump.
- Layout (`0x441` / `0x445`) was verified on the dumps above only. Other models or firmware may differ; the tool refuses to patch if the region is not a flat run of plausible values.
