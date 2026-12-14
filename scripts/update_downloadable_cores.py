import argparse
import hashlib
import io
import json
import os
import pathlib
import struct
import sys
import urllib.request
import zipfile

ABI_ELF_SPECS = {
    "arm64-v8a": (2, 183),
    "armeabi-v7a": (1, 40),
    "x86": (1, 3),
    "x86_64": (2, 62),
}

MIN_SO_BYTES = 64 * 1024
USER_AGENT = "AlphaLemuroidCores-Updater/1.0"


def http_get(url, headers=None):
    req_headers = {"User-Agent": USER_AGENT}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers)
    with urllib.request.urlopen(req, timeout=60) as resp:
        return resp.read()


def extract_so_from_zip_bytes(zip_bytes):
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        so_entries = [n for n in zf.namelist() if not n.endswith("/") and n.endswith(".so")]
        if not so_entries:
            raise ValueError("No .so binary found inside zip archive")
        return zf.read(so_entries[0])


def read_existing_so_sha256(zip_path):
    if not zip_path.is_file():
        return None
    with zipfile.ZipFile(zip_path) as zf:
        so_entries = [n for n in zf.namelist() if not n.endswith("/") and n.endswith(".so")]
        if not so_entries:
            return None
        return hashlib.sha256(zf.read(so_entries[0])).hexdigest()


def validate_so(so_bytes, abi):
    if len(so_bytes) < MIN_SO_BYTES:
        raise ValueError(f"{abi}: binary too small ({len(so_bytes)} bytes)")
    if len(so_bytes) < 20 or so_bytes[:4] != b"\x7fELF":
        raise ValueError(f"{abi}: invalid ELF header")
    expected_class, expected_machine = ABI_ELF_SPECS[abi]
    elf_class = so_bytes[4]
    if elf_class != expected_class:
        raise ValueError(f"{abi}: ELF class {elf_class} != expected {expected_class}")
    e_machine = struct.unpack_from("<H", so_bytes, 18)[0]
    if e_machine != expected_machine:
        raise ValueError(f"{abi}: ELF machine {e_machine} != expected {expected_machine}")
    if b"retro_run" not in so_bytes or b"retro_load_game" not in so_bytes:
        raise ValueError(f"{abi}: missing required libretro symbols")


def write_deterministic_zip(dest_path, entry_name, so_bytes):
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest_path.with_suffix(".zip.tmp")
    info = zipfile.ZipInfo(filename=entry_name, date_time=(2020, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o644 << 16
    with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        zf.writestr(info, so_bytes)
    tmp_path.replace(dest_path)


def fetch_azahar_sources():
    headers = {"Accept": "application/vnd.github+json"}
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    release = json.loads(
        http_get("https://api.github.com/repos/azahar-emu/azahar/releases/latest", headers).decode("utf-8")
    )
    tag = release.get("tag_name", "latest")
    assets = release.get("assets", [])
    matching = [
        a
        for a in assets
        if a.get("name", "").startswith("azahar-libretro-android-arm64-v8a-")
        and a.get("name", "").endswith(".zip")
    ]
    if not matching:
        raise RuntimeError(f"No arm64-v8a libretro asset found in azahar release {tag}")
    asset = matching[0]
    return [
        {
            "core": "azahar",
            "abi": "arm64-v8a",
            "url": asset["browser_download_url"],
            "source_label": f"azahar-emu/azahar {tag}",
            "dest_zip": pathlib.Path("downloadable_cores/azahar/arm64-v8a/azahar_libretro_android.so.zip"),
            "inner_name": "libazahar_libretro_android.so",
        }
    ]


def fetch_swanstation_sources():
    items = []
    for abi in ("arm64-v8a", "armeabi-v7a", "x86", "x86_64"):
        items.append(
            {
                "core": "swanstation",
                "abi": abi,
                "url": f"https://buildbot.libretro.com/nightly/android/latest/{abi}/swanstation_libretro_android.so.zip",
                "source_label": "libretro buildbot nightly",
                "dest_zip": pathlib.Path(f"downloadable_cores/swanstation/{abi}/swanstation_libretro_android.so.zip"),
                "inner_name": "libswanstation_libretro_android.so",
            }
        )
    return items


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cores", choices=["all", "azahar", "swanstation"], default="all")
    parser.add_argument("--summary-file", default=None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    targets = []
    if args.cores in ("all", "azahar"):
        targets.extend(fetch_azahar_sources())
    if args.cores in ("all", "swanstation"):
        targets.extend(fetch_swanstation_sources())

    updated = []
    unchanged = []

    for target in targets:
        core = target["core"]
        abi = target["abi"]
        dest_zip = target["dest_zip"]
        print(f"Checking {core} ({abi}) from {target['url']}...")
        zip_bytes = http_get(target["url"])
        so_bytes = extract_so_from_zip_bytes(zip_bytes)
        validate_so(so_bytes, abi)

        new_sha = hashlib.sha256(so_bytes).hexdigest()
        old_sha = read_existing_so_sha256(dest_zip)

        if old_sha == new_sha:
            print(f"  Up to date ({new_sha[:12]})")
            unchanged.append((core, abi, target["source_label"], new_sha))
            continue

        print(f"  Update detected: {(old_sha or 'none')[:12]} -> {new_sha[:12]} ({len(so_bytes):,} bytes)")
        if not args.dry_run:
            write_deterministic_zip(dest_zip, target["inner_name"], so_bytes)
        updated.append(
            {
                "core": core,
                "abi": abi,
                "source": target["source_label"],
                "old_sha": (old_sha or "none")[:12],
                "new_sha": new_sha[:12],
                "so_bytes": len(so_bytes),
                "zip_bytes": dest_zip.stat().st_size if dest_zip.is_file() else len(zip_bytes),
            }
        )

    lines = ["## Downloadable Core Update Summary", ""]
    if updated:
        lines.append("| Core | ABI | Source | Old SHA-256 | New SHA-256 | Unpacked | Zipped |")
        lines.append("|---|---|---|---|---|---|---|")
        for u in updated:
            lines.append(
                f"| `{u['core']}` | `{u['abi']}` | {u['source']} | `{u['old_sha']}` | `{u['new_sha']}` | "
                f"{u['so_bytes'] / (1024 * 1024):.2f} MB | {u['zip_bytes'] / (1024 * 1024):.2f} MB |"
            )
    else:
        lines.append("All checked downloadable cores are already up to date.")

    if unchanged:
        lines.append("")
        lines.append("### Unchanged")
        for core, abi, source, sha in unchanged:
            lines.append(f"- `{core}` (`{abi}`) — `{sha[:12]}` ({source})")

    summary = "\n".join(lines) + "\n"
    print("\n" + summary)

    if args.summary_file:
        pathlib.Path(args.summary_file).write_text(summary, encoding="utf-8")

    return 0


if __name__ == "__main__":
    sys.exit(main())
