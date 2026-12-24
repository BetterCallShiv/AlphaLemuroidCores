import argparse
import datetime
import hashlib
import io
import json
import os
import pathlib
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile

ABI_ELF_SPECS = {
    "arm64-v8a": (2, 183),
    "armeabi-v7a": (1, 40),
    "x86": (1, 3),
    "x86_64": (2, 62),
}

ALL_ABIS = ("arm64-v8a", "armeabi-v7a", "x86", "x86_64")
MIN_SO_BYTES = 64 * 1024
USER_AGENT = "AlphaLemuroidCores-Updater/2.0"
MAX_PR_BODY_CHARS = 58000
DEFAULT_REPO = "BetterCallShiv/AlphaLemuroidCores"
MANIFEST_FILE_NAME = "cores_manifest.json"
MANIFEST_PATH = pathlib.Path(MANIFEST_FILE_NAME)
MANIFEST_SCHEMA = 1
TAG_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

BUILDBOT_NAME_OVERRIDES = {
    "melonds": "melondsds",
}

UPSTREAM_REPOS = {
    "azahar": "azahar-emu/azahar",
    "swanstation": "libretro/swanstation",
    "dolphin": "libretro/dolphin",
    "vita3k": "WizzardSK/vita3k-libretro",
    "armsx2": "ARMSX2/ARMSX2",
    "nano_j2me": "lucinhu/nano_j2me",
    "a5200": "libretro/a5200",
    "atari800": "libretro/libretro-atari800",
    "bluemsx": "libretro/blueMSX-libretro",
    "citra": "libretro/citra",
    "desmume": "TASEmulators/desmume",
    "dosbox_pure": "schellingb/dosbox-pure",
    "fbneo": "libretro/FBNeo",
    "fceumm": "libretro/libretro-fceumm",
    "flycast": "flyinghead/flycast",
    "gambatte": "libretro/gambatte-libretro",
    "gearcoleco": "drhelius/Gearcoleco",
    "gearsystem": "drhelius/Gearsystem",
    "genesis_plus_gx": "libretro/Genesis-Plus-GX",
    "handy": "libretro/libretro-handy",
    "mame2003_plus": "libretro/mame2003-plus-libretro",
    "mednafen_ngp": "libretro/beetle-ngp-libretro",
    "mednafen_pce_fast": "libretro/beetle-pce-fast-libretro",
    "mednafen_supergrafx": "libretro/beetle-supergrafx-libretro",
    "mednafen_vb": "libretro/beetle-vb-libretro",
    "mednafen_wswan": "libretro/beetle-wswan-libretro",
    "melonds": "JesseTG/melonds-ds",
    "mgba": "mgba-emu/mgba",
    "mupen64plus_next_gles3": "libretro/mupen64plus-libretro-nx",
    "opera": "libretro/opera-libretro",
    "pcsx_rearmed": "libretro/pcsx_rearmed",
    "picodrive": "libretro/picodrive",
    "pokemini": "libretro/PokeMini",
    "ppsspp": "hrydgard/ppsspp",
    "prosystem": "libretro/prosystem-libretro",
    "snes9x": "libretro/snes9x",
    "stella": "stella-emu/stella",
    "vecx": "libretro/libretro-vecx",
    "virtualjaguar": "libretro/virtualjaguar-libretro",
    "yabasanshiro": "libretro/yabause",
}

DOWNLOADABLE_CORES = (
    "azahar",
    "swanstation",
    "dolphin",
    "vita3k",
    "armsx2",
    "nano_j2me",
    "a5200",
    "atari800",
    "bluemsx",
    "citra",
    "desmume",
    "dosbox_pure",
    "fbneo",
    "fceumm",
    "flycast",
    "gambatte",
    "gearcoleco",
    "gearsystem",
    "genesis_plus_gx",
    "handy",
    "mame2003_plus",
    "mednafen_ngp",
    "mednafen_pce_fast",
    "mednafen_supergrafx",
    "mednafen_vb",
    "mednafen_wswan",
    "melonds",
    "mgba",
    "mupen64plus_next_gles3",
    "opera",
    "pcsx_rearmed",
    "picodrive",
    "pokemini",
    "ppsspp",
    "prosystem",
    "snes9x",
    "stella",
    "vecx",
    "virtualjaguar",
    "yabasanshiro",
)

DOWNLOADABLE_ABIS = {
    "dolphin": ("arm64-v8a", "x86_64"),
    "vita3k": ("arm64-v8a", "x86_64"),
    "armsx2": ("arm64-v8a",),
    "nano_j2me": ("arm64-v8a", "armeabi-v7a", "x86", "x86_64"),
    "citra": ("arm64-v8a", "x86_64"),
}

GITHUB_RELEASE_OVERRIDES = {
    "armsx2": {
        "repo": "BetterCallShiv/ARMSX2",
        "tag": "android-latest",
        "assets": {
            "arm64-v8a": "armsx2_libretro_android-arm64-v8a.zip",
        },
    },
    "nano_j2me": {
        "repo": "BetterCallShiv/nano_j2me",
        "tag": "android-latest",
        "assets": {
            "arm64-v8a": "nano_j2me_libretro_android-arm64-v8a.zip",
            "armeabi-v7a": "nano_j2me_libretro_android-armeabi-v7a.zip",
            "x86": "nano_j2me_libretro_android-x86.zip",
            "x86_64": "nano_j2me_libretro_android-x86_64.zip",
        },
    },
}


def github_headers():
    headers = {"Accept": "application/vnd.github+json", "User-Agent": USER_AGENT}
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def http_get(url, headers=None):
    req_headers = {"User-Agent": USER_AGENT}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers)
    with urllib.request.urlopen(req, timeout=60) as resp:
        return resp.read()


def load_git_symlink_paths():
    try:
        out = subprocess.check_output(["git", "ls-files", "-s"], stderr=subprocess.DEVNULL, text=True)
    except Exception:
        return set()
    links = set()
    for line in out.splitlines():
        meta, _, path = line.partition("\t")
        if meta.startswith("120000 "):
            links.add(pathlib.PurePosixPath(path).as_posix())
    return links


GIT_SYMLINKS = set()


def is_symlink_path(path):
    return path.is_symlink() or pathlib.PurePath(path).as_posix() in GIT_SYMLINKS


def real_dest_paths(paths):
    return [p for p in paths if not is_symlink_path(p)]


def discover_bundled_cores():
    root = pathlib.Path(".")
    downloadable_set = set(DOWNLOADABLE_CORES)
    return sorted(
        d.name.removeprefix("lemuroid_core_")
        for d in root.iterdir()
        if d.is_dir()
        and d.name.startswith("lemuroid_core_")
        and d.name.removeprefix("lemuroid_core_") not in downloadable_set
    )


def extract_so_from_zip_bytes(zip_bytes):
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        so_entries = [n for n in zf.namelist() if not n.endswith("/") and n.endswith(".so")]
        if not so_entries:
            raise ValueError("No .so binary found inside zip archive")
        return zf.read(so_entries[0])


def read_existing_so_sha256(path, is_zip):
    if not path.is_file():
        return None
    if is_zip:
        with zipfile.ZipFile(path) as zf:
            so_entries = [n for n in zf.namelist() if not n.endswith("/") and n.endswith(".so")]
            if not so_entries:
                return None
            return hashlib.sha256(zf.read(so_entries[0])).hexdigest()
    return hashlib.sha256(path.read_bytes()).hexdigest()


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


def write_raw_so(dest_paths, so_bytes):
    for dest_path in dest_paths:
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = dest_path.with_suffix(".so.tmp")
        tmp_path.write_bytes(so_bytes)
        tmp_path.replace(dest_path)


def git_last_modified_iso(path):
    try:
        out = subprocess.check_output(
            ["git", "log", "-1", "--format=%cI", "--", str(path)],
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
        return out or None
    except Exception:
        return None


def fetch_azahar_release():
    return json.loads(
        http_get(
            "https://api.github.com/repos/azahar-emu/azahar/releases/latest",
            github_headers(),
        ).decode("utf-8")
    )


def release_zip_name(core, abi):
    return f"{core}_libretro_android-{abi}.zip"


def default_release_tag():
    return datetime.datetime.now(datetime.timezone.utc).strftime("cores-%Y%m%d-%H%M")


def validate_tag(tag):
    if not tag or ".." in tag or not TAG_PATTERN.match(tag):
        raise ValueError(f"Invalid release tag: {tag!r}")
    return tag


def build_release_base_url(repo, tag):
    return f"https://github.com/{repo}/releases/download/{validate_tag(tag)}/"


def is_safe_flat_filename(name):
    return (
        isinstance(name, str)
        and bool(name)
        and name not in (".", "..")
        and "/" not in name
        and "\\" not in name
        and ":" not in name
        and name == pathlib.PurePosixPath(name).name
    )


def ensure_output_dir_outside_repo(output_dir):
    resolved = pathlib.Path(output_dir).resolve()
    for root in (pathlib.Path(__file__).resolve().parent.parent, pathlib.Path.cwd().resolve()):
        if resolved == root or root in resolved.parents:
            raise ValueError(f"Output directory must be outside the repository: {resolved}")
    return resolved


def load_previous_release(repo, prev_release_dir):
    if prev_release_dir:
        prev_dir = pathlib.Path(prev_release_dir)
        if not prev_dir.is_dir():
            raise FileNotFoundError(f"Previous release directory not found: {prev_dir}")
        manifest_file = prev_dir / MANIFEST_FILE_NAME
        if not manifest_file.is_file():
            raise FileNotFoundError(f"Previous manifest not found: {manifest_file}")
        data = json.loads(manifest_file.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("cores"), dict) or not data["cores"]:
            raise RuntimeError(f"Invalid previous manifest: {manifest_file}")
        return data, {}, None

    api_url = f"https://api.github.com/repos/{repo}/releases/latest"
    try:
        release = json.loads(http_get(api_url, github_headers()).decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise
    assets_by_name = {
        a["name"]: a
        for a in release.get("assets", [])
        if a.get("name") and a.get("browser_download_url")
    }
    manifest_asset = assets_by_name.get(MANIFEST_FILE_NAME)
    if not manifest_asset:
        raise RuntimeError(f"Latest release '{release.get('tag_name')}' has no {MANIFEST_FILE_NAME} asset")
    data = json.loads(http_get(manifest_asset["browser_download_url"]).decode("utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("cores"), dict) or not data["cores"]:
        raise RuntimeError(f"Invalid manifest in release '{release.get('tag_name')}'")
    return data, assets_by_name, release.get("tag_name")


def verify_zip_against_artifact(core, abi, zip_bytes, expected_artifact):
    so_bytes = extract_so_from_zip_bytes(zip_bytes)
    validate_so(so_bytes, abi)
    actual_sha = hashlib.sha256(so_bytes).hexdigest()
    expected_sha = expected_artifact.get("sha256")
    if not expected_sha or actual_sha.lower() != expected_sha.lower():
        raise RuntimeError(
            f"{core} ({abi}): previous release checksum mismatch ({actual_sha[:12]} != {str(expected_sha)[:12]})"
        )
    expected_so_size = expected_artifact.get("soSize")
    if expected_so_size and len(so_bytes) != expected_so_size:
        raise RuntimeError(
            f"{core} ({abi}): previous release soSize mismatch ({len(so_bytes)} != {expected_so_size})"
        )
    expected_dl_size = expected_artifact.get("downloadSize")
    if expected_dl_size and len(zip_bytes) != expected_dl_size:
        raise RuntimeError(
            f"{core} ({abi}): previous release downloadSize mismatch ({len(zip_bytes)} != {expected_dl_size})"
        )


def carry_over_zip(core, abi, prev_artifact, prev_release_dir, prev_assets_by_name, dest_path):
    prev_filename = prev_artifact.get("urlPath")
    if not is_safe_flat_filename(prev_filename):
        raise RuntimeError(f"{core} ({abi}): unsafe previous release filename {prev_filename!r}")
    if prev_release_dir:
        src_path = pathlib.Path(prev_release_dir) / prev_filename
        if not src_path.is_file():
            raise RuntimeError(f"{core} ({abi}): missing previous release file {src_path}")
        zip_bytes = src_path.read_bytes()
    else:
        asset = prev_assets_by_name.get(prev_filename)
        if not asset:
            raise RuntimeError(f"{core} ({abi}): missing asset '{prev_filename}' in previous GitHub release")
        zip_bytes = http_get(asset["browser_download_url"])
    verify_zip_against_artifact(core, abi, zip_bytes, prev_artifact)
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest_path.with_suffix(".zip.tmp")
    tmp_path.write_bytes(zip_bytes)
    tmp_path.replace(dest_path)


def verify_release_completeness(prev_cores, manifest, release_dir):
    cores = manifest.get("cores", {})
    for core, prev_entry in sorted(prev_cores.items()):
        new_entry = cores.get(core)
        if not isinstance(new_entry, dict):
            raise RuntimeError(f"Incomplete release: missing core '{core}'")
        new_abis = new_entry.get("abis", {})
        for abi in sorted(prev_entry.get("abis", {}).keys()):
            artifact = new_abis.get(abi)
            if not isinstance(artifact, dict):
                raise RuntimeError(f"Incomplete release: missing {core} ({abi})")
            asset_path = release_dir / artifact["urlPath"]
            if not asset_path.is_file():
                raise RuntimeError(f"Incomplete release: missing file {asset_path}")


def fetch_azahar_targets(release):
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
            "kind": "downloadable",
            "abi": "arm64-v8a",
            "url": asset["browser_download_url"],
            "source_label": f"azahar-emu/azahar {tag}",
            "asset_name": release_zip_name("azahar", "arm64-v8a"),
            "is_zip": True,
            "inner_name": "libazahar_libretro_android.so",
            "release": release,
        }
    ]


def fetch_github_release_override_targets(core, override):
    repo = override["repo"]
    tag = override["tag"]
    try:
        release = json.loads(
            http_get(
                f"https://api.github.com/repos/{repo}/releases/tags/{tag}",
                github_headers(),
            ).decode("utf-8")
        )
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            print(f"  Skipping {core}: release '{tag}' not published on {repo} yet (HTTP 404)")
            return []
        raise
    assets_by_name = {a.get("name"): a for a in release.get("assets", []) if a.get("name")}
    targets = []
    for abi, asset_name in override["assets"].items():
        asset = assets_by_name.get(asset_name)
        if not asset:
            raise RuntimeError(f"Asset '{asset_name}' not found in {repo} release '{tag}'")
        targets.append(
            {
                "core": core,
                "kind": "downloadable",
                "abi": abi,
                "url": asset["browser_download_url"],
                "source_label": f"{repo} {tag}",
                "asset_name": release_zip_name(core, abi),
                "is_zip": True,
                "inner_name": f"lib{core}_libretro_android.so",
                "release": release,
            }
        )
    return targets


def fetch_downloadable_buildbot_targets(core):
    bb_name = BUILDBOT_NAME_OVERRIDES.get(core, core)
    return [
        {
            "core": core,
            "kind": "downloadable",
            "abi": abi,
            "url": f"https://buildbot.libretro.com/nightly/android/latest/{abi}/{bb_name}_libretro_android.so.zip",
            "source_label": "libretro buildbot nightly",
            "asset_name": release_zip_name(core, abi),
            "is_zip": True,
            "inner_name": f"lib{core}_libretro_android.so",
        }
        for abi in DOWNLOADABLE_ABIS.get(core, ALL_ABIS)
    ]


def fetch_bundled_buildbot_targets(core):
    bb_name = BUILDBOT_NAME_OVERRIDES.get(core, core)
    so_name = f"lib{core}_libretro_android.so"
    return [
        {
            "core": core,
            "kind": "bundled",
            "abi": abi,
            "url": f"https://buildbot.libretro.com/nightly/android/latest/{abi}/{bb_name}_libretro_android.so.zip",
            "source_label": "libretro buildbot nightly",
            "dest_paths": [
                pathlib.Path(f"lemuroid_core_{core}/src/main/jniLibs/{abi}/{so_name}"),
                pathlib.Path(f"bundled-cores/src/main/jniLibs/{abi}/{so_name}"),
            ],
            "is_zip": False,
            "inner_name": so_name,
        }
        for abi in ALL_ABIS
    ]


MAX_MANIFEST_CHANGES = 8


def extract_release_change_lines(body):
    lines = []
    for raw in (body or "").splitlines():
        text = raw.strip()
        if not text or text.startswith("![") or text.startswith("---") or text.startswith("```"):
            continue
        while text and text[0] in "#*-•>":
            text = text[1:].strip()
        if not text or len(text) < 3:
            continue
        if len(text) > 140:
            text = text[:137].rstrip() + "..."
        lines.append(text)
        if len(lines) >= MAX_MANIFEST_CHANGES:
            break
    return lines


def build_release_changelog(core, repo, release):
    body = (release.get("body") or "").replace("\r\n", "\n").strip()
    url = release.get("html_url") or f"https://github.com/{repo}/releases"
    changes = [f"{sha[:7]} {subject.strip()}" for sha, subject in re.findall(r"(?m)^- ([0-9a-f]{7,40}) (.+)$", body)]
    if len(body) > 4000:
        body = body[:4000].rstrip() + "\n\n...(truncated, see full release notes)"
    return {
        "core": core,
        "repo": repo,
        "heading": f"{core} ({repo})",
        "url": url,
        "changes": [line if len(line) <= 140 else line[:137].rstrip() + "..." for line in changes][:MAX_MANIFEST_CHANGES],
        "sources": re.findall(r"https://github\.com/[^\s/]+/[^\s/]+/commit/[0-9a-f]{40}", body),
        "markdown": f"[Release]({url})\n\n{body}",
    }


def fetch_upstream_changelog(core, since_iso, azahar_release=None):
    repo = UPSTREAM_REPOS.get(core)
    if not repo:
        return None
    if core == "azahar" and azahar_release:
        tag = azahar_release.get("tag_name", "latest")
        url = azahar_release.get("html_url", f"https://github.com/{repo}/releases")
        body = (azahar_release.get("body") or "").strip()
        if len(body) > 4000:
            body = body[:4000].rstrip() + "\n\n...(truncated — see full release notes)"
        return {
            "core": core,
            "repo": repo,
            "heading": f"{core} ({tag})",
            "url": url,
            "changes": extract_release_change_lines(azahar_release.get("body") or ""),
            "markdown": f"[Release {tag}]({url})\n\n{body}" if body else f"[Release {tag}]({url})",
        }

    commits = []
    used_since = False
    try:
        if since_iso:
            q = urllib.parse.urlencode({"since": since_iso, "per_page": 25})
            commits = json.loads(
                http_get(f"https://api.github.com/repos/{repo}/commits?{q}", github_headers()).decode("utf-8")
            )
            used_since = True
        if not commits:
            q = urllib.parse.urlencode({"per_page": 10})
            commits = json.loads(
                http_get(f"https://api.github.com/repos/{repo}/commits?{q}", github_headers()).decode("utf-8")
            )
            used_since = False
    except Exception as exc:
        return {
            "core": core,
            "repo": repo,
            "heading": f"{core} ({repo})",
            "url": f"https://github.com/{repo}/commits",
            "changes": [],
            "markdown": f"Could not fetch commits from `{repo}` ({exc}). See [upstream commits](https://github.com/{repo}/commits).",
        }

    lines = []
    changes = []
    if used_since and since_iso:
        lines.append(f"Commits in [`{repo}`](https://github.com/{repo}/commits) since `{since_iso[:10]}`:")
    else:
        lines.append(f"Latest commits in [`{repo}`](https://github.com/{repo}/commits):")
    lines.append("")
    for item in commits[:20]:
        sha = item.get("sha", "")[:7]
        html_url = item.get("html_url", f"https://github.com/{repo}/commit/{sha}")
        commit_info = item.get("commit", {})
        subject = (commit_info.get("message") or "").splitlines()[0].strip()
        if len(subject) > 120:
            subject = subject[:117] + "..."
        date = (commit_info.get("committer", {}).get("date") or "")[:10]
        author = commit_info.get("author", {}).get("name") or ""
        lines.append(f"- [`{sha}`]({html_url}) {subject} ({author}, {date})")
        if subject and len(changes) < MAX_MANIFEST_CHANGES:
            changes.append(f"{sha} {subject}")
    if len(commits) > 20:
        lines.append(f"- ...and more — see [all commits](https://github.com/{repo}/commits)")

    return {
        "core": core,
        "repo": repo,
        "heading": f"{core} ({repo})",
        "url": f"https://github.com/{repo}/commits",
        "changes": changes,
        "markdown": "\n".join(lines),
    }


def resolve_selected_cores(scope, cores_arg, bundled_cores):
    downloadable_set = set(DOWNLOADABLE_CORES)
    bundled_set = set(bundled_cores)
    if cores_arg and cores_arg.strip() and cores_arg.strip().lower() != "all":
        requested = [c.strip() for c in cores_arg.split(",") if c.strip()]
        selected_downloadable = [c for c in requested if c in downloadable_set]
        selected_bundled = [c for c in requested if c in bundled_set]
        unknown = [c for c in requested if c not in downloadable_set and c not in bundled_set]
        if unknown:
            raise ValueError(f"Unknown core(s): {', '.join(unknown)}")
        return selected_downloadable, selected_bundled

    if scope == "downloadable":
        return list(DOWNLOADABLE_CORES), []
    if scope == "bundled":
        return [], list(bundled_cores)
    return list(DOWNLOADABLE_CORES), list(bundled_cores)


def utc_now_iso():
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def read_existing_manifest():
    if not MANIFEST_PATH.is_file():
        return {}
    try:
        data = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        return data.get("cores", {}) if isinstance(data, dict) else {}
    except Exception:
        return {}


def normalize_iso_utc(iso_str):
    if not iso_str:
        return None
    try:
        dt = datetime.datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone(datetime.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    except Exception:
        return iso_str


def build_and_write_manifest(
    release_dir,
    base_url,
    existing_cores,
    updated_versions=None,
    updated_cores=None,
    updated_changelogs=None,
):
    updated_versions = updated_versions or {}
    updated_cores = set(updated_cores or ())
    updated_changelogs = updated_changelogs or {}
    now_iso = utc_now_iso()
    cores_map = {}

    def record_core(core, kind, abi_paths, is_zip):
        abis = {}
        latest_updated = None
        for abi, path in abi_paths:
            if not path.is_file() or is_symlink_path(path):
                continue
            with zipfile.ZipFile(path) as zf:
                so_entries = [n for n in zf.namelist() if not n.endswith("/") and n.endswith(".so")]
                if not so_entries:
                    continue
                so_bytes = zf.read(so_entries[0])
            download_size = path.stat().st_size

            try:
                validate_so(so_bytes, abi)
            except ValueError as exc:
                print(f"  Skipping invalid/placeholder {core} ({abi}) from manifest: {exc}")
                continue

            file_updated = now_iso
            if latest_updated is None or file_updated > latest_updated:
                latest_updated = file_updated

            abis[abi] = {
                "sha256": hashlib.sha256(so_bytes).hexdigest(),
                "soSize": len(so_bytes),
                "downloadSize": download_size,
                "urlPath": path.name,
                "isZip": is_zip,
            }

        if not abis:
            return
        prev = existing_cores.get(core)
        updated_at = latest_updated or now_iso
        if isinstance(prev, dict) and prev.get("updatedAt"):
            prev_abis = prev.get("abis", {})
            if all(prev_abis.get(a, {}).get("sha256") == info["sha256"] for a, info in abis.items()):
                updated_at = prev["updatedAt"]
        entry = {
            "kind": kind,
            "updatedAt": updated_at,
            "abis": dict(sorted(abis.items())),
        }
        version = updated_versions.get(core)
        if not version:
            prev = existing_cores.get(core)
            if isinstance(prev, dict) and prev.get("version"):
                prev_abis = prev.get("abis", {})
                if all(prev_abis.get(a, {}).get("sha256") == info["sha256"] for a, info in abis.items()):
                    version = prev["version"]
        if version:
            entry["version"] = version
        fresh_cl = updated_changelogs.get(core)
        if fresh_cl:
            if fresh_cl.get("url"):
                entry["changelogUrl"] = fresh_cl["url"]
            if fresh_cl.get("changes"):
                entry["changes"] = fresh_cl["changes"]
            if fresh_cl.get("sources"):
                entry["sources"] = fresh_cl["sources"]
        else:
            prev = existing_cores.get(core)
            if isinstance(prev, dict):
                prev_abis = prev.get("abis", {})
                if all(prev_abis.get(a, {}).get("sha256") == info["sha256"] for a, info in abis.items()):
                    if prev.get("changelogUrl"):
                        entry["changelogUrl"] = prev["changelogUrl"]
                    if isinstance(prev.get("changes"), list) and prev["changes"]:
                        entry["changes"] = prev["changes"][:MAX_MANIFEST_CHANGES]
                    if prev.get("sources"):
                        entry["sources"] = prev["sources"]
            if "changelogUrl" not in entry:
                repo = UPSTREAM_REPOS.get(core)
                if repo:
                    entry["changelogUrl"] = (
                        f"https://github.com/{repo}/releases"
                        if core == "azahar"
                        else f"https://github.com/{repo}/commits"
                    )
        cores_map[core] = entry

    all_cores = sorted(set(DOWNLOADABLE_CORES) | set(existing_cores.keys()))
    for core in all_cores:
        prev_abis = existing_cores.get(core, {}).get("abis", {}) if isinstance(existing_cores.get(core), dict) else {}
        abis_to_scan = sorted(set(DOWNLOADABLE_ABIS.get(core, ALL_ABIS)) | set(prev_abis.keys()))
        zip_targets = [(abi, release_dir / release_zip_name(core, abi)) for abi in abis_to_scan]
        record_core(core, "downloadable", zip_targets, is_zip=True)

    manifest = {
        "schema": MANIFEST_SCHEMA,
        "generatedAt": now_iso,
        "baseUrl": base_url,
        "cores": dict(sorted(cores_map.items())),
    }
    manifest_path = release_dir / MANIFEST_FILE_NAME
    tmp_path = manifest_path.with_suffix(".json.tmp")
    tmp_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    tmp_path.replace(manifest_path)
    print(f"Wrote {manifest_path} ({len(cores_map)} cores)")
    return manifest


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cores", default="")
    parser.add_argument("--tag", default="")
    parser.add_argument("--output-dir", default="")
    parser.add_argument("--prev-release-dir", default="")
    parser.add_argument("--repo", default=DEFAULT_REPO)
    parser.add_argument("--summary-file", default=None)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--manifest-only", action="store_true")
    args = parser.parse_args()

    GIT_SYMLINKS.update(load_git_symlink_paths())
    bundled_cores = discover_bundled_cores()
    tag = validate_tag(args.tag or default_release_tag())
    base_url = build_release_base_url(args.repo, tag)

    if args.manifest_only:
        if not args.output_dir:
            raise ValueError("--output-dir is required for --manifest-only")
        output_dir = ensure_output_dir_outside_repo(args.output_dir)
        if not output_dir.is_dir():
            raise FileNotFoundError(f"Output directory not found: {output_dir}")
        if args.prev_release_dir:
            prev_manifest, _, _ = load_previous_release(args.repo, args.prev_release_dir)
            existing_cores = prev_manifest.get("cores", {})
        else:
            existing_cores = read_existing_manifest()
        manifest = build_and_write_manifest(output_dir, base_url, existing_cores)
        if existing_cores:
            verify_release_completeness(existing_cores, manifest, output_dir)
        return 0

    output_dir = None
    if not args.dry_run:
        if not args.output_dir:
            raise ValueError("--output-dir is required unless --dry-run is set")
        output_dir = ensure_output_dir_outside_repo(args.output_dir)

    prev_release = load_previous_release(args.repo, args.prev_release_dir)
    if prev_release is None:
        msg = f"No published release found for {args.repo} yet; nothing to update.\n"
        print(msg, end="")
        if args.summary_file:
            pathlib.Path(args.summary_file).write_text(msg, encoding="utf-8")
        return 0

    prev_manifest, prev_assets_by_name, prev_tag = prev_release
    existing_cores = prev_manifest.get("cores", {})
    if prev_tag:
        print(f"Comparing against latest release: {prev_tag} ({len(existing_cores)} cores)")
    else:
        print(f"Comparing against local release directory: {args.prev_release_dir} ({len(existing_cores)} cores)")

    selected_downloadable, _ = resolve_selected_cores("downloadable", args.cores, bundled_cores)

    targets = []
    azahar_release = None
    for core in selected_downloadable:
        if core == "azahar":
            azahar_release = fetch_azahar_release()
            targets.extend(fetch_azahar_targets(azahar_release))
        elif core in GITHUB_RELEASE_OVERRIDES:
            targets.extend(fetch_github_release_override_targets(core, GITHUB_RELEASE_OVERRIDES[core]))
        else:
            targets.extend(fetch_downloadable_buildbot_targets(core))

    updated = []
    unchanged = []
    skipped = []
    core_since_iso = {}

    if output_dir is not None:
        output_dir.parent.mkdir(parents=True, exist_ok=True)
    staging_ctx = (
        tempfile.TemporaryDirectory(prefix=".release_staging_", dir=output_dir.parent)
        if output_dir is not None
        else None
    )
    try:
        staging_dir = pathlib.Path(staging_ctx.name) if staging_ctx is not None else None
        staged_updates = {}

        for target in targets:
            core = target["core"]
            abi = target["abi"]
            if core not in core_since_iso:
                prev = existing_cores.get(core)
                prev_updated = prev.get("updatedAt") if isinstance(prev, dict) else None
                core_since_iso[core] = prev_updated or None

            print(f"Checking {core} [{target['kind']}] ({abi}) from {target['url']}...")
            try:
                zip_bytes = http_get(target["url"])
            except urllib.error.HTTPError as exc:
                if exc.code == 404:
                    print(f"  Skipped (HTTP 404 on upstream for {abi})")
                    skipped.append((core, abi, "HTTP 404"))
                    continue
                raise

            so_bytes = extract_so_from_zip_bytes(zip_bytes)
            validate_so(so_bytes, abi)

            new_sha = hashlib.sha256(so_bytes).hexdigest()
            prev_entry = existing_cores.get(core)
            prev_artifact = prev_entry.get("abis", {}).get(abi) if isinstance(prev_entry, dict) else None
            old_sha = prev_artifact.get("sha256") if isinstance(prev_artifact, dict) else None

            if old_sha and old_sha.lower() == new_sha.lower():
                print(f"  Up to date ({new_sha[:12]})")
                unchanged.append((core, target["kind"], abi, target["source_label"], new_sha))
                continue

            print(f"  Update detected: {(old_sha or 'none')[:12]} -> {new_sha[:12]} ({len(so_bytes):,} bytes)")
            zip_size = len(zip_bytes)
            if staging_dir is not None:
                dest_zip = staging_dir / target["asset_name"]
                write_deterministic_zip(dest_zip, target["inner_name"], so_bytes)
                zip_size = dest_zip.stat().st_size
                staged_updates[(core, abi)] = dest_zip

            updated.append(
                {
                    "core": core,
                    "kind": target["kind"],
                    "abi": abi,
                    "source": target["source_label"],
                    "old_sha": (old_sha or "none")[:12],
                    "new_sha": new_sha[:12],
                    "so_bytes": len(so_bytes),
                    "zip_bytes": zip_size,
                }
            )

        updated_cores_ordered = list(dict.fromkeys(u["core"] for u in updated))
        changelogs = []
        for core in updated_cores_ordered:
            if core in GITHUB_RELEASE_OVERRIDES:
                release = next(t["release"] for t in targets if t["core"] == core)
                cl = build_release_changelog(core, GITHUB_RELEASE_OVERRIDES[core]["repo"], release)
            else:
                cl = fetch_upstream_changelog(core, core_since_iso.get(core), azahar_release=azahar_release)
            if cl:
                changelogs.append(cl)

        lines = ["## Core Update Summary", ""]
        if updated:
            lines.append(f"Release tag: `{tag}`")
            lines.append("")
            lines.append("| Core | Type | ABI | Source | Old SHA-256 | New SHA-256 | Unpacked |")
            lines.append("|---|---|---|---|---|---|---|")
            for u in updated:
                lines.append(
                    f"| `{u['core']}` | {u['kind']} | `{u['abi']}` | {u['source']} | "
                    f"`{u['old_sha']}` | `{u['new_sha']}` | {u['so_bytes'] / (1024 * 1024):.2f} MB |"
                )
        else:
            lines.append("All checked cores are already up to date.")

        if changelogs:
            lines.append("")
            lines.append("## Upstream Changelogs")
            for cl in changelogs:
                lines.append("")
                lines.append("<details>")
                lines.append(f"<summary><b>{cl['heading']}</b></summary>")
                lines.append("")
                lines.append(cl["markdown"])
                lines.append("")
                lines.append("</details>")

        if unchanged:
            grouped_unchanged = {}
            for core, kind, abi, source, sha in unchanged:
                grouped_unchanged.setdefault((core, kind, source), []).append((abi, sha[:12]))
            lines.append("")
            lines.append("<details>")
            lines.append(f"<summary>Unchanged ({len(grouped_unchanged)} core(s))</summary>")
            lines.append("")
            for (core, kind, source), abis_info in grouped_unchanged.items():
                abi_str = ", ".join(f"`{a}`: `{s}`" for a, s in abis_info)
                lines.append(f"- `{core}` ({kind}, {source}) — {abi_str}")
            lines.append("")
            lines.append("</details>")

        if skipped:
            lines.append("")
            lines.append("### Skipped (Unavailable Upstream)")
            for core, abi, reason in skipped:
                lines.append(f"- `{core}` (`{abi}`) — {reason}")

        summary = "\n".join(lines) + "\n"
        if len(summary) > MAX_PR_BODY_CHARS:
            summary = summary[:MAX_PR_BODY_CHARS].rstrip() + "\n\n...(truncated for GitHub PR body limit)\n"

        print("\n" + summary)

        if staging_dir is not None and updated:
            all_cores = sorted(set(DOWNLOADABLE_CORES) | set(existing_cores.keys()))
            for core in all_cores:
                prev_entry = existing_cores.get(core)
                prev_abis = prev_entry.get("abis", {}) if isinstance(prev_entry, dict) else {}
                updated_abis = {a for c, a in staged_updates if c == core}
                for abi in sorted(set(prev_abis.keys()) | updated_abis):
                    if (core, abi) in staged_updates:
                        continue
                    dest_path = staging_dir / release_zip_name(core, abi)
                    print(f"Carrying over {core} ({abi}) from previous release...")
                    carry_over_zip(core, abi, prev_abis[abi], args.prev_release_dir, prev_assets_by_name, dest_path)

            updated_versions = {}
            if azahar_release and azahar_release.get("tag_name"):
                updated_versions["azahar"] = azahar_release["tag_name"]
            updated_pairs = {(u["core"], u["abi"]) for u in updated}
            changelog_map = {cl["core"]: cl for cl in changelogs if cl.get("core")}
            manifest = build_and_write_manifest(
                staging_dir,
                base_url,
                existing_cores,
                updated_versions=updated_versions,
                updated_cores=updated_pairs,
                updated_changelogs=changelog_map,
            )
            verify_release_completeness(existing_cores, manifest, staging_dir)

            output_dir.mkdir(parents=True, exist_ok=True)
            for zip_file in sorted(staging_dir.glob("*.zip")):
                zip_file.replace(output_dir / zip_file.name)
            (staging_dir / MANIFEST_FILE_NAME).replace(output_dir / MANIFEST_FILE_NAME)

        if args.summary_file:
            pathlib.Path(args.summary_file).write_text(summary, encoding="utf-8")
    finally:
        if staging_ctx is not None:
            staging_ctx.cleanup()

    return 0


if __name__ == "__main__":
    sys.exit(main())
