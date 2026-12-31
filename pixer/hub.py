"""Zero-dependency Pixer Community ("Pixer Hub") core engine and CLI."""

from __future__ import annotations

import argparse
import ast
import contextlib
import hashlib
import importlib.metadata
import importlib.util
import io
import json
import math
import os
import re
import shlex
import shutil
import socket
import stat
import struct
import subprocess
import sys
import tempfile
import time
import types
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import zipfile
import zlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable, Iterator, Mapping, Optional, Sequence, TextIO, Union

if __name__ == "__main__":
    _repo_root = str(Path(__file__).resolve().parents[1])
    if _repo_root not in sys.path:
        sys.path.insert(0, _repo_root)

import pixer
import pixer_upload as _pixer
from pixer import FIRMWARE, FRAME_BYTES, Pixer, PixerError, changed_box, nowplaying
from pixer.hal import PANEL_HEIGHT, PANEL_WIDTH, SimRenderer
from pixer.render import RenderResult, has_pillow

try:
    import fcntl
except ImportError:
    fcntl = None

__all__ = [
    "ALLOWED_ASSET_EXTS",
    "ALLOWED_REQUIRES",
    "AppContext",
    "AppManifest",
    "CatalogEntry",
    "CatalogError",
    "CheckReport",
    "ConfigField",
    "DEFAULT_CATALOG_URL",
    "FORBIDDEN_FILENAMES",
    "HubError",
    "HubPaths",
    "InstalledApp",
    "InstalledStore",
    "MANIFEST_FILENAME",
    "MAX_FILES",
    "MAX_FILE_BYTES",
    "MAX_TOTAL_BYTES",
    "MAX_ZIP_BYTES",
    "ManifestError",
    "PIXERTOOL_VERSION",
    "RenderError",
    "SecurityError",
    "TrustError",
    "TrustStore",
    "build_catalog",
    "check_app",
    "ensure_trusted",
    "fetch_artifact",
    "fetch_preview",
    "format_cron_line",
    "install_app",
    "load_catalog",
    "load_manifest",
    "main",
    "pack_app_zip",
    "parse_catalog_entry",
    "parse_manifest",
    "remove_app",
    "resolve_catalog_source",
    "run_app_render",
    "run_installed_app",
    "safe_extract_zip",
    "scaffold_app",
    "scan_python_advisories",
    "validate_app_dir",
]

MANIFEST_FILENAME = "pixer-app.json"
DEFAULT_CATALOG_URL = "https://chyiyaqing.github.io/PixerTool/index.json"
PIXERTOOL_VERSION = "0.2.0"
BUILD_STAGES = ("all", "pack", "render", "assemble")
_ALLOWED_ZIP_COMPRESSIONS = frozenset({zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED})
_LEADING_SEMVER_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)")

MAX_ZIP_BYTES = 5 * 1024 * 1024
MAX_TOTAL_BYTES = 5 * 1024 * 1024
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_FILES = 200
MAX_CATALOG_BYTES = 5 * 1024 * 1024
FETCH_TIMEOUT_SECONDS = 30.0
FIXED_ZIP_DATE = (2026, 1, 1, 0, 0, 0)

ALLOWED_ASSET_EXTS = frozenset(
    {".py", ".json", ".txt", ".md", ".png", ".jpg", ".jpeg", ".ttf", ".otf", ".csv", ".svg"}
)
FORBIDDEN_FILENAMES = frozenset(
    {"setup.py", "pyproject.toml", "pixer.py", "pixer_upload.py", "pixer_firmware.py", "pixer_web.py"}
)
ALLOWED_REQUIRES = frozenset({"pillow"})
ALLOWED_ORIENTATIONS = ("landscape", "portrait")
CONFIG_FIELD_TYPES = ("string", "integer", "number", "boolean")
ALLOWED_WORKER_ENV = ("PATH", "LANG", "LC_ALL", "TZ", "HOME", "TMPDIR")

_ADVISORY_IMPORTS = frozenset(
    {"subprocess", "ctypes", "socket", "http", "urllib", "ftplib", "smtplib", "webbrowser"}
)
_ADVISORY_CALLS = frozenset({"eval", "exec", "__import__", "compile"})

_PY39_STDLIB_NAMES = frozenset(
    {
        "abc", "aifc", "argparse", "array", "ast", "asynchat", "asyncio", "asyncore",
        "atexit", "audioop", "base64", "bdb", "binascii", "binhex", "bisect", "builtins",
        "bz2", "calendar", "cgi", "cgitb", "chunk", "cmath", "cmd", "code", "codecs",
        "codeop", "collections", "colorsys", "compileall", "concurrent", "configparser",
        "contextlib", "contextvars", "copy", "copyreg", "cProfile", "crypt", "csv",
        "ctypes", "curses", "dataclasses", "datetime", "dbm", "decimal", "difflib", "dis",
        "distutils", "doctest", "email", "encodings", "ensurepip", "enum", "errno",
        "faulthandler", "fcntl", "filecmp", "fileinput", "fnmatch", "formatter",
        "fractions", "ftplib", "functools", "gc", "getopt", "getpass", "gettext", "glob",
        "graphlib", "grp", "gzip", "hashlib", "heapq", "hmac", "html", "http", "imaplib",
        "imghdr", "imp", "importlib", "inspect", "io", "ipaddress", "itertools", "json",
        "keyword", "lib2to3", "linecache", "locale", "logging", "lzma", "mailbox",
        "mailcap", "marshal", "math", "mimetypes", "mmap", "modulefinder", "msilib",
        "msvcrt", "multiprocessing", "netrc", "nis", "nntplib", "nt", "ntpath", "numbers",
        "operator", "optparse", "os", "ossaudiodev", "parser", "pathlib", "pdb", "pickle",
        "pickletools", "pipes", "pkgutil", "platform", "plistlib", "poplib", "posix",
        "posixpath", "pprint", "profile", "pstats", "pty", "pwd", "py_compile", "pyclbr",
        "pydoc", "queue", "quopri", "random", "re", "readline", "reprlib", "resource",
        "rlcompleter", "runpy", "sched", "secrets", "select", "selectors", "shelve",
        "shlex", "shutil", "signal", "site", "smtpd", "smtplib", "sndhdr", "socket",
        "socketserver", "spwd", "sqlite3", "ssl", "stat", "statistics", "string",
        "stringprep", "struct", "subprocess", "sunau", "symbol", "symtable", "sys",
        "sysconfig", "syslog", "tabnanny", "tarfile", "telnetlib", "tempfile", "termios",
        "test", "textwrap", "threading", "time", "timeit", "tkinter", "token", "tokenize",
        "trace", "traceback", "tracemalloc", "tty", "turtle", "turtledemo", "types",
        "typing", "unicodedata", "unittest", "urllib", "uu", "uuid", "venv", "warnings",
        "wave", "weakref", "webbrowser", "winreg", "winsound", "wsgiref", "xdrlib", "xml",
        "xmlrpc", "zipapp", "zipfile", "zipimport", "zlib", "zoneinfo",
    }
)
_SHADOW_BLOCKLIST = frozenset(
    {
        name.lower()
        for name in (
            _PY39_STDLIB_NAMES
            | frozenset(getattr(sys, "stdlib_module_names", ()))
            | frozenset(
                {
                    "pixer",
                    "pixer_upload",
                    "pixer_firmware",
                    "pixer_web",
                    "pil",
                    "sitecustomize",
                    "usercustomize",
                }
            )
        )
    }
)

_APP_ID_RE = re.compile(r"\A[a-z0-9][a-z0-9-]{1,38}\Z")
_SEMVER_RE = re.compile(r"\A\d+\.\d+\.\d+\Z")
_TAG_RE = re.compile(r"\A[a-z0-9][a-z0-9-]{0,23}\Z")
_SHA256_RE = re.compile(r"\A[0-9a-f]{64}\Z")
_CONFIG_NAME_RE = re.compile(r"\A[a-zA-Z_][a-zA-Z0-9_-]{0,47}\Z")
_HOSTNAME_RE = re.compile(r"\A[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*\Z")
_SPDX_RE = re.compile(r"\A[A-Za-z0-9.+ -]{1,40}\Z")
_INT_STR_RE = re.compile(r"\A[+-]?\d+\Z")
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"

_MANIFEST_KEYS = frozenset(
    {
        "schema_version",
        "id",
        "name",
        "version",
        "summary",
        "description",
        "author",
        "license",
        "entry",
        "min_pixertool",
        "requires",
        "network",
        "orientation",
        "refresh_minutes",
        "preview_at",
        "config",
        "tags",
    }
)


class HubError(PixerError):
    """Base error for Pixer Hub operations."""


class ManifestError(HubError):
    """Raised when an app manifest or config specification is invalid."""


class SecurityError(HubError):
    """Raised when an archive, path, hash, or network boundary check fails."""


class TrustError(HubError):
    """Raised when attempting to execute an app whose hash is not trusted."""


class CatalogError(HubError):
    """Raised when loading, parsing, or querying a catalog fails."""


class RenderError(HubError):
    """Raised when an app fails to render a valid frame."""


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _normalized_collision_key(rel_path: str) -> str:
    return unicodedata.normalize("NFC", rel_path).casefold()


def _check_path_collisions(rel_paths: Iterable[str], *, dir_paths: Iterable[str] = ()) -> None:
    seen_dirs: dict[tuple[str, ...], str] = {}
    seen_files: dict[tuple[str, ...], str] = {}

    for dir_path in dir_paths:
        parts = dir_path.split("/")
        norm_parts = tuple(_normalized_collision_key(part) for part in parts)
        for depth in range(1, len(parts) + 1):
            dir_key = norm_parts[:depth]
            dir_exact = "/".join(parts[:depth])
            existing_dir = seen_dirs.get(dir_key)
            if existing_dir is not None and existing_dir != dir_exact:
                raise SecurityError(f"case/Unicode directory collision: {existing_dir!r} vs {dir_exact!r}")
            seen_dirs[dir_key] = dir_exact

    for rel_path in rel_paths:
        parts = rel_path.split("/")
        norm_parts = tuple(_normalized_collision_key(part) for part in parts)
        for depth in range(1, len(parts)):
            dir_key = norm_parts[:depth]
            dir_exact = "/".join(parts[:depth])
            if dir_key in seen_files:
                raise SecurityError(
                    f"path collision between file {seen_files[dir_key]!r} and directory {dir_exact!r}"
                )
            existing_dir = seen_dirs.get(dir_key)
            if existing_dir is not None and existing_dir != dir_exact:
                raise SecurityError(f"case/Unicode directory collision: {existing_dir!r} vs {dir_exact!r}")
            seen_dirs[dir_key] = dir_exact

        if norm_parts in seen_dirs:
            raise SecurityError(
                f"path collision between directory {seen_dirs[norm_parts]!r} and file {rel_path!r}"
            )
        existing_file = seen_files.get(norm_parts)
        if existing_file is not None:
            raise SecurityError(f"case/Unicode path collision: {existing_file!r} vs {rel_path!r}")
        seen_files[norm_parts] = rel_path


def _parse_semver(version: str) -> tuple[int, int, int]:
    match = _LEADING_SEMVER_RE.match(version.strip())
    if not match:
        raise ManifestError(f"invalid semver version: {version!r}")
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def _current_pixertool_version() -> str:
    try:
        dist_version = importlib.metadata.version("pixertool")
    except importlib.metadata.PackageNotFoundError:
        return PIXERTOOL_VERSION
    if _LEADING_SEMVER_RE.match(dist_version.strip()):
        return dist_version.strip()
    return PIXERTOOL_VERSION


def _check_min_pixertool(manifest: AppManifest) -> None:
    current = _current_pixertool_version()
    if _parse_semver(manifest.min_pixertool) > _parse_semver(current):
        raise HubError(
            f"app {manifest.id!r} requires pixertool >= {manifest.min_pixertool}, "
            f"but current version is {current}"
        )


def _make_tree_writable(root: Path) -> None:
    if root.is_symlink() or not root.exists():
        return
    if root.is_dir():
        with contextlib.suppress(OSError):
            os.chmod(root, 0o700)
        for current, dirs, files in os.walk(root, topdown=True, followlinks=False):
            cur_path = Path(current)
            for dname in dirs:
                dpath = cur_path / dname
                if not dpath.is_symlink():
                    with contextlib.suppress(OSError):
                        os.chmod(dpath, 0o700)
            for fname in files:
                fpath = cur_path / fname
                if not fpath.is_symlink():
                    with contextlib.suppress(OSError):
                        os.chmod(fpath, 0o600)
    else:
        with contextlib.suppress(OSError):
            os.chmod(root, 0o600)


def _rmtree_writable(root: Path) -> None:
    if root.is_symlink() or not root.exists():
        return
    _make_tree_writable(root)
    shutil.rmtree(root)


def _parse_iso8601_utc(value: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ManifestError("preview_at must be a non-empty ISO-8601 UTC timestamp")
    raw = value.strip()
    if "T" not in raw and " " not in raw:
        raise ManifestError(f"preview_at must include date and time: {value!r}")
    normalized = raw[:-1] + "+00:00" if raw.endswith(("Z", "z")) else raw
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise ManifestError(f"invalid ISO-8601 timestamp {value!r}: {exc}") from None
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ManifestError(f"preview_at must include a timezone offset or 'Z': {value!r}")
    return dt.astimezone(timezone.utc)


def _validate_safe_rel_posix(raw_path: str, *, kind: str = "path") -> str:
    if not isinstance(raw_path, str) or not raw_path:
        raise SecurityError(f"{kind} must be a non-empty string")
    if "\x00" in raw_path or any(ord(ch) < 32 for ch in raw_path):
        raise SecurityError(f"{kind} contains control characters: {raw_path!r}")
    if "\\" in raw_path:
        raise SecurityError(f"{kind} must not contain backslashes: {raw_path!r}")
    if raw_path.startswith("/") or raw_path.endswith("/"):
        raise SecurityError(f"{kind} must be a relative path without leading/trailing slash: {raw_path!r}")
    parts = raw_path.split("/")
    if ":" in parts[0]:
        raise SecurityError(f"{kind} must not contain a drive letter or scheme: {raw_path!r}")
    for part in parts:
        if part in ("", ".", ".."):
            raise SecurityError(f"{kind} contains forbidden path segment: {raw_path!r}")
    return raw_path


def _validate_entry(entry: str) -> tuple[str, str]:
    if not isinstance(entry, str) or not entry:
        raise ManifestError("entry must be a non-empty string")
    if entry.count(":") > 1:
        raise ManifestError(f"invalid entry specification: {entry!r}")
    if ":" in entry:
        rel_path, func_name = entry.split(":", 1)
    else:
        rel_path, func_name = entry, "render"
    try:
        _validate_safe_rel_posix(rel_path, kind="entry path")
    except SecurityError as exc:
        raise ManifestError(str(exc)) from None
    if not rel_path.endswith(".py"):
        raise ManifestError(f"entry file must end with .py: {rel_path!r}")
    if not func_name or not func_name.isidentifier() or func_name.startswith("_"):
        raise ManifestError(f"entry function must be a public Python identifier: {func_name!r}")
    return rel_path, func_name


def _validate_hostname(host: str) -> str:
    if not isinstance(host, str) or not host or len(host) > 253:
        raise ManifestError(f"invalid network hostname: {host!r}")
    try:
        host.encode("ascii")
    except UnicodeEncodeError:
        raise ManifestError(f"network hostname must be ASCII: {host!r}") from None
    if any(ch.isspace() for ch in host) or "/" in host or ":" in host or not _HOSTNAME_RE.fullmatch(host):
        raise ManifestError(f"invalid network hostname: {host!r}")
    return host.lower()


@dataclass(frozen=True)
class ConfigField:
    name: str
    field_type: str
    default: object
    help_text: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not _CONFIG_NAME_RE.fullmatch(self.name):
            raise ManifestError(f"invalid config field name: {self.name!r}")
        if self.field_type not in CONFIG_FIELD_TYPES:
            raise ManifestError(f"config field {self.name!r} type must be one of {', '.join(CONFIG_FIELD_TYPES)}")
        if not isinstance(self.help_text, str):
            raise ManifestError(f"config field {self.name!r} help_text must be a string")
        if self.field_type == "string":
            if not isinstance(self.default, str):
                raise ManifestError(f"config field {self.name!r} default must be a string")
        elif self.field_type == "boolean":
            if not isinstance(self.default, bool):
                raise ManifestError(f"config field {self.name!r} default must be a boolean")
        elif self.field_type == "integer":
            if not _is_int(self.default):
                raise ManifestError(f"config field {self.name!r} default must be an integer")
        elif self.field_type == "number":
            if not _is_number(self.default):
                raise ManifestError(f"config field {self.name!r} default must be a finite number")
            object.__setattr__(self, "default", float(self.default))

    def coerce(self, raw: str) -> object:
        if not isinstance(raw, str):
            raise ManifestError(f"override for {self.name!r} must be a string")
        if self.field_type == "string":
            return raw
        stripped = raw.strip()
        if self.field_type == "integer":
            if not _INT_STR_RE.fullmatch(stripped):
                raise ManifestError(f"config {self.name!r} expects an integer, got {raw!r}")
            return int(stripped)
        if self.field_type == "number":
            try:
                parsed = float(stripped)
            except ValueError:
                raise ManifestError(f"config {self.name!r} expects a number, got {raw!r}") from None
            if not math.isfinite(parsed):
                raise ManifestError(f"config {self.name!r} expects a finite number, got {raw!r}")
            return parsed
        lowered = stripped.lower()
        if lowered in ("true", "1", "yes", "on"):
            return True
        if lowered in ("false", "0", "no", "off"):
            return False
        raise ManifestError(f"config {self.name!r} expects a boolean, got {raw!r}")

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "type": self.field_type,
            "default": self.default,
            "help": self.help_text,
        }


@dataclass(frozen=True)
class AppManifest:
    schema_version: int
    id: str
    name: str
    version: str
    summary: str
    author: str
    license: str
    description: str = ""
    entry: str = "app.py:render"
    min_pixertool: str = "0.1.0"
    requires: tuple[str, ...] = ()
    network: tuple[str, ...] = ()
    orientation: str = "landscape"
    refresh_minutes: Optional[int] = None
    preview_at: str = "2026-01-01T09:00:00Z"
    config: tuple[ConfigField, ...] = ()
    tags: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not _is_int(self.schema_version) or self.schema_version != 1:
            raise ManifestError(f"schema_version must be 1, got {self.schema_version!r}")
        if not isinstance(self.id, str) or not _APP_ID_RE.fullmatch(self.id):
            raise ManifestError(f"invalid app id: {self.id!r}")
        if not isinstance(self.name, str) or not self.name.strip() or len(self.name) > 60:
            raise ManifestError("name must be a non-empty string of at most 60 characters")
        if not isinstance(self.version, str) or not _SEMVER_RE.fullmatch(self.version):
            raise ManifestError(f"version must be semver X.Y.Z, got {self.version!r}")
        if not isinstance(self.summary, str) or not self.summary.strip() or len(self.summary) > 120:
            raise ManifestError("summary must be a non-empty string of at most 120 characters")
        if not isinstance(self.description, str) or len(self.description) > 1000:
            raise ManifestError("description must be a string of at most 1000 characters")
        if not isinstance(self.author, str) or not self.author.strip() or len(self.author) > 64:
            raise ManifestError("author must be a non-empty string of at most 64 characters")
        if not isinstance(self.license, str) or not self.license.strip() or not _SPDX_RE.fullmatch(self.license):
            raise ManifestError(f"invalid SPDX license identifier: {self.license!r}")
        _validate_entry(self.entry)
        if not isinstance(self.min_pixertool, str) or not _SEMVER_RE.fullmatch(self.min_pixertool):
            raise ManifestError(f"min_pixertool must be semver X.Y.Z, got {self.min_pixertool!r}")

        req_tuple = tuple(self.requires)
        if len(set(req_tuple)) != len(req_tuple):
            raise ManifestError("requires must not contain duplicates")
        for dep in req_tuple:
            if not isinstance(dep, str) or dep not in ALLOWED_REQUIRES:
                raise ManifestError(f"unsupported dependency in requires: {dep!r}")
        object.__setattr__(self, "requires", req_tuple)

        net_tuple = tuple(_validate_hostname(h) for h in self.network)
        if len(set(net_tuple)) != len(net_tuple):
            raise ManifestError("network must not contain duplicate hostnames")
        object.__setattr__(self, "network", net_tuple)

        if self.orientation not in ALLOWED_ORIENTATIONS:
            raise ManifestError(f"orientation must be one of {', '.join(ALLOWED_ORIENTATIONS)}")
        if self.refresh_minutes is not None and not (_is_int(self.refresh_minutes) and self.refresh_minutes >= 1):
            raise ManifestError("refresh_minutes must be None or an integer >= 1")
        _parse_iso8601_utc(self.preview_at)

        cfg_tuple = tuple(self.config)
        seen_cfg: set[str] = set()
        for field in cfg_tuple:
            if not isinstance(field, ConfigField):
                raise ManifestError("config entries must be ConfigField instances")
            if field.name in seen_cfg:
                raise ManifestError(f"duplicate config field: {field.name!r}")
            seen_cfg.add(field.name)
        object.__setattr__(self, "config", cfg_tuple)

        tag_tuple = tuple(self.tags)
        if not (1 <= len(tag_tuple) <= 6):
            raise ManifestError("tags must contain between 1 and 6 items")
        if len(set(tag_tuple)) != len(tag_tuple):
            raise ManifestError("tags must not contain duplicates")
        for tag in tag_tuple:
            if not isinstance(tag, str) or not _TAG_RE.fullmatch(tag):
                raise ManifestError(f"invalid tag: {tag!r}")
        object.__setattr__(self, "tags", tag_tuple)

    def entry_parts(self) -> tuple[str, str]:
        return _validate_entry(self.entry)

    def parse_preview_time(self) -> datetime:
        return _parse_iso8601_utc(self.preview_at)

    def resolve_config(self, overrides: Mapping[str, str] = types.MappingProxyType({})) -> dict[str, object]:
        fields = {field.name: field for field in self.config}
        resolved: dict[str, object] = {field.name: field.default for field in self.config}
        for key, raw_value in overrides.items():
            if key not in fields:
                raise ManifestError(f"unknown config option {key!r} for app {self.id!r}")
            resolved[key] = fields[key].coerce(raw_value)
        return resolved

    def to_dict(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "id": self.id,
            "name": self.name,
            "version": self.version,
            "summary": self.summary,
            "description": self.description,
            "author": self.author,
            "license": self.license,
            "entry": self.entry,
            "min_pixertool": self.min_pixertool,
            "requires": list(self.requires),
            "network": list(self.network),
            "orientation": self.orientation,
            "refresh_minutes": self.refresh_minutes,
            "preview_at": self.preview_at,
            "config": [field.to_dict() for field in self.config],
            "tags": list(self.tags),
        }


def _parse_str_list(value: object, field_name: str) -> tuple[str, ...]:
    if isinstance(value, (str, bytes, bytearray)) or not isinstance(value, Sequence):
        raise ManifestError(f"{field_name} must be a list of strings")
    result = tuple(value)
    if not all(isinstance(item, str) for item in result):
        raise ManifestError(f"every item in {field_name} must be a string")
    return result


def _parse_config_fields(raw: object) -> tuple[ConfigField, ...]:
    if raw is None:
        return ()
    fields: list[ConfigField] = []
    if isinstance(raw, Mapping):
        for name, spec in raw.items():
            if not isinstance(spec, Mapping):
                raise ManifestError(f"config field {name!r} must be an object")
            ftype = spec.get("type", spec.get("field_type"))
            if "default" not in spec:
                raise ManifestError(f"config field {name!r} requires a 'default' value")
            help_text = spec.get("help", spec.get("help_text", ""))
            fields.append(ConfigField(name=str(name), field_type=str(ftype), default=spec["default"], help_text=help_text))
        return tuple(fields)
    if isinstance(raw, (str, bytes, bytearray)) or not isinstance(raw, Sequence):
        raise ManifestError("config must be a list of field objects or a mapping")
    for idx, item in enumerate(raw):
        if not isinstance(item, Mapping):
            raise ManifestError(f"config[{idx}] must be an object")
        name = item.get("name")
        ftype = item.get("type", item.get("field_type"))
        if "default" not in item:
            raise ManifestError(f"config[{idx}] requires a 'default' value")
        help_text = item.get("help", item.get("help_text", ""))
        fields.append(ConfigField(name=name, field_type=ftype, default=item["default"], help_text=help_text))
    return tuple(fields)


def parse_manifest(data: Mapping[str, object], *, expected_id: Optional[str] = None) -> AppManifest:
    if not isinstance(data, Mapping):
        raise ManifestError("manifest must be a JSON object")
    unknown = set(data.keys()) - _MANIFEST_KEYS
    if unknown:
        raise ManifestError(f"unknown manifest keys: {', '.join(sorted(map(str, unknown)))}")
    for required in ("schema_version", "id", "name", "version", "summary", "author", "license", "tags"):
        if required not in data:
            raise ManifestError(f"missing required manifest field: {required!r}")
    manifest = AppManifest(
        schema_version=data["schema_version"],
        id=data["id"],
        name=data["name"],
        version=data["version"],
        summary=data["summary"],
        description=data.get("description", ""),
        author=data["author"],
        license=data["license"],
        entry=data.get("entry", "app.py:render"),
        min_pixertool=data.get("min_pixertool", "0.1.0"),
        requires=_parse_str_list(data.get("requires", ()), "requires"),
        network=_parse_str_list(data.get("network", ()), "network"),
        orientation=data.get("orientation", "landscape"),
        refresh_minutes=data.get("refresh_minutes", None),
        preview_at=data.get("preview_at", "2026-01-01T09:00:00Z"),
        config=_parse_config_fields(data.get("config", ())),
        tags=_parse_str_list(data["tags"], "tags"),
    )
    if expected_id is not None and manifest.id != expected_id:
        raise ManifestError(f"manifest id {manifest.id!r} does not match directory name {expected_id!r}")
    return manifest


def load_manifest(app_dir: Path, *, expected_id: Optional[str] = None) -> AppManifest:
    manifest_path = app_dir / MANIFEST_FILENAME
    if not manifest_path.is_file():
        raise ManifestError(f"missing {MANIFEST_FILENAME} in {app_dir}")
    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ManifestError(f"failed to parse {manifest_path}: {exc}") from None
    return parse_manifest(raw, expected_id=expected_id)


@dataclass(frozen=True)
class AppContext:
    config: Mapping[str, object]
    now: datetime
    width: int
    height: int
    preview: bool
    assets_dir: Path
    data_dir: Path

    def __post_init__(self) -> None:
        object.__setattr__(self, "config", types.MappingProxyType(dict(self.config)))

    def now_playing(self) -> Optional[nowplaying.NowPlaying]:
        """What this computer is playing or has paused, or None. A fixed sample in the preview."""
        return nowplaying.SAMPLE if self.preview else nowplaying.read()


@dataclass(frozen=True)
class CatalogEntry:
    manifest: AppManifest
    zip_path: str
    zip_sha256: str
    preview_path: str
    preview_sha256: str
    files: Mapping[str, str]
    advisories: tuple[str, ...] = ()
    source_url: str = ""

    def __post_init__(self) -> None:
        _validate_safe_rel_posix(self.zip_path, kind="zip_path")
        _validate_safe_rel_posix(self.preview_path, kind="preview_path")
        if not isinstance(self.zip_sha256, str) or not _SHA256_RE.fullmatch(self.zip_sha256):
            raise CatalogError(f"invalid zip_sha256: {self.zip_sha256!r}")
        if not isinstance(self.preview_sha256, str) or not _SHA256_RE.fullmatch(self.preview_sha256):
            raise CatalogError(f"invalid preview_sha256: {self.preview_sha256!r}")
        if not isinstance(self.files, Mapping) or not self.files:
            raise CatalogError("catalog entry files must be a non-empty mapping")
        cleaned_files: dict[str, str] = {}
        for rel_path, digest in self.files.items():
            _validate_safe_rel_posix(rel_path, kind="file path")
            if not isinstance(digest, str) or not _SHA256_RE.fullmatch(digest):
                raise CatalogError(f"invalid file sha256 for {rel_path!r}: {digest!r}")
            cleaned_files[rel_path] = digest
        object.__setattr__(self, "files", types.MappingProxyType(dict(sorted(cleaned_files.items()))))
        object.__setattr__(self, "advisories", tuple(self.advisories))

    def to_dict(self) -> dict[str, object]:
        return {
            "manifest": self.manifest.to_dict(),
            "zip_path": self.zip_path,
            "zip_sha256": self.zip_sha256,
            "preview_path": self.preview_path,
            "preview_sha256": self.preview_sha256,
            "files": dict(self.files),
            "advisories": list(self.advisories),
            "source_url": self.source_url,
        }


def parse_catalog_entry(data: Mapping[str, object]) -> CatalogEntry:
    if not isinstance(data, Mapping):
        raise CatalogError("catalog entry must be an object")
    try:
        manifest = parse_manifest(data["manifest"])
    except (KeyError, ManifestError) as exc:
        raise CatalogError(f"invalid catalog entry manifest: {exc}") from None
    try:
        raw_adv = data.get("advisories", ())
        advisories = _parse_str_list(raw_adv, "advisories")
        source_url = data.get("source_url", "")
        if not isinstance(source_url, str):
            raise CatalogError("source_url must be a string")
        return CatalogEntry(
            manifest=manifest,
            zip_path=data["zip_path"],
            zip_sha256=data["zip_sha256"],
            preview_path=data["preview_path"],
            preview_sha256=data["preview_sha256"],
            files=data["files"],
            advisories=advisories,
            source_url=source_url,
        )
    except (KeyError, SecurityError, ManifestError) as exc:
        raise CatalogError(f"invalid catalog entry for {manifest.id!r}: {exc}") from None


@dataclass(frozen=True)
class CheckReport:
    app_id: str
    version: str
    ok: bool
    errors: tuple[str, ...]
    advisories: tuple[str, ...]
    preview_png: Optional[bytes]
    file_hashes: Mapping[str, str]


@dataclass(frozen=True)
class InstalledApp:
    app_id: str
    version: str
    zip_sha256: str
    install_dir: Path
    installed_at: str
    advisories: tuple[str, ...]
    catalog_source: str
    manifest: AppManifest
    files: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        cleaned_files = {str(k): str(v).lower() for k, v in self.files.items()}
        object.__setattr__(self, "files", types.MappingProxyType(dict(sorted(cleaned_files.items()))))
        object.__setattr__(self, "advisories", tuple(self.advisories))

    def to_dict(self) -> dict[str, object]:
        return {
            "app_id": self.app_id,
            "version": self.version,
            "zip_sha256": self.zip_sha256,
            "install_dir": str(self.install_dir),
            "installed_at": self.installed_at,
            "advisories": list(self.advisories),
            "catalog_source": self.catalog_source,
            "manifest": self.manifest.to_dict(),
            "files": dict(self.files),
        }


@dataclass(frozen=True)
class HubPaths:
    data_home: Path
    config_home: Path

    @classmethod
    def from_env(cls) -> HubPaths:
        data_env = os.environ.get("PIXER_HUB_HOME", "").strip()
        config_env = os.environ.get("PIXER_HUB_CONFIG", "").strip()
        data_home = Path(data_env) if data_env else (Path.home() / ".local" / "share" / "pixer" / "hub")
        config_home = Path(config_env) if config_env else (Path.home() / ".config" / "pixer" / "hub")
        return cls(data_home=data_home, config_home=config_home)

    @property
    def apps_dir(self) -> Path:
        return self.data_home / "apps"

    def app_install_dir(self, app_id: str, zip_sha256: str) -> Path:
        return self.apps_dir / app_id / zip_sha256[:12]

    def app_data_dir(self, app_id: str) -> Path:
        return self.data_home / "data" / app_id

    @property
    def trust_file(self) -> Path:
        return self.config_home / "trust.json"

    @property
    def installed_index(self) -> Path:
        return self.data_home / "installed.json"


@contextlib.contextmanager
def _file_lock(target: Path) -> Iterator[None]:
    target.parent.mkdir(parents=True, exist_ok=True)
    lock_path = target.parent / f".{target.name}.lock"
    fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        if fcntl is not None:
            fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        if fcntl is not None:
            fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _atomic_write_bytes(path: Path, data: bytes, *, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        os.chmod(fd, mode)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(str(tmp_path), str(path))
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def _atomic_write_json(path: Path, payload: object, *, mode: int = 0o600) -> None:
    encoded = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
    _atomic_write_bytes(path, encoded, mode=mode)


class TrustStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def _read_unlocked(self) -> dict[str, dict[str, str]]:
        if not self.path.is_file():
            return {}
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise HubError(f"corrupt trust store {self.path}: {exc}") from None
        apps = raw.get("apps", {}) if isinstance(raw, dict) else {}
        if not isinstance(apps, dict):
            raise HubError(f"corrupt trust store {self.path}: 'apps' must be an object")
        return {str(k): dict(v) for k, v in apps.items() if isinstance(v, dict)}

    def is_trusted(self, app_id: str, sha256: str) -> bool:
        entry = self._read_unlocked().get(app_id)
        return entry is not None and entry.get("zip_sha256") == sha256.lower()

    def trusted_sha256(self, app_id: str) -> Optional[str]:
        entry = self._read_unlocked().get(app_id)
        return entry.get("zip_sha256") if entry is not None else None

    def approve(self, app_id: str, sha256: str, *, version: str) -> None:
        digest = sha256.lower()
        if not _SHA256_RE.fullmatch(digest):
            raise SecurityError(f"invalid sha256 digest: {sha256!r}")
        with _file_lock(self.path):
            apps = self._read_unlocked()
            apps[app_id] = {
                "zip_sha256": digest,
                "version": version,
                "approved_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
            _atomic_write_json(self.path, {"schema_version": 1, "apps": apps}, mode=0o600)

    def revoke(self, app_id: str) -> bool:
        with _file_lock(self.path):
            apps = self._read_unlocked()
            existed = app_id in apps
            if existed:
                del apps[app_id]
                _atomic_write_json(self.path, {"schema_version": 1, "apps": apps}, mode=0o600)
            return existed


class InstalledStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def _read_unlocked(self) -> dict[str, InstalledApp]:
        if not self.path.is_file():
            return {}
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise HubError(f"corrupt installed index {self.path}: {exc}") from None
        if not isinstance(raw, dict):
            raise HubError(f"corrupt installed index {self.path}: root must be an object")
        raw_apps = raw.get("apps", {})
        if not isinstance(raw_apps, dict):
            raise HubError(f"corrupt installed index {self.path}: 'apps' must be an object")
        records: dict[str, InstalledApp] = {}
        for app_id, entry in raw_apps.items():
            if not isinstance(entry, Mapping):
                raise HubError(f"corrupt installed index: entry for {app_id!r} must be an object")
            try:
                manifest = parse_manifest(entry["manifest"], expected_id=str(app_id))
                raw_files = entry.get("files", {})
                if not isinstance(raw_files, Mapping):
                    raise ValueError(f"'files' for {app_id!r} must be an object")
                raw_advisories = entry.get("advisories", ())
                if isinstance(raw_advisories, (str, bytes, bytearray)) or not isinstance(raw_advisories, Sequence):
                    raise ValueError(f"'advisories' for {app_id!r} must be a list of strings")
                advisories = tuple(raw_advisories)
                if not all(isinstance(a, str) for a in advisories):
                    raise ValueError(f"'advisories' for {app_id!r} must contain strings")
                version = entry["version"]
                zip_sha256 = entry["zip_sha256"]
                install_dir = entry["install_dir"]
                if not isinstance(version, str) or not isinstance(zip_sha256, str) or not isinstance(install_dir, str):
                    raise TypeError(f"invalid metadata field types for {app_id!r}")
                records[str(app_id)] = InstalledApp(
                    app_id=str(app_id),
                    version=version,
                    zip_sha256=zip_sha256,
                    install_dir=Path(install_dir),
                    installed_at=str(entry.get("installed_at", "")),
                    advisories=advisories,
                    catalog_source=str(entry.get("catalog_source", "")),
                    manifest=manifest,
                    files={str(k): str(v) for k, v in raw_files.items()},
                )
            except (KeyError, TypeError, ValueError, ManifestError) as exc:
                raise HubError(f"corrupt installed index: {exc}") from None
        return records

    def list_all(self) -> list[InstalledApp]:
        records = self._read_unlocked()
        return [records[k] for k in sorted(records.keys())]

    def get(self, app_id: str) -> Optional[InstalledApp]:
        return self._read_unlocked().get(app_id)

    def put(self, record: InstalledApp) -> None:
        with _file_lock(self.path):
            records = self._read_unlocked()
            records[record.app_id] = record
            payload = {"schema_version": 1, "apps": {k: v.to_dict() for k, v in sorted(records.items())}}
            _atomic_write_json(self.path, payload, mode=0o600)

    def remove(self, app_id: str) -> Optional[InstalledApp]:
        with _file_lock(self.path):
            records = self._read_unlocked()
            removed = records.pop(app_id, None)
            if removed is not None:
                payload = {"schema_version": 1, "apps": {k: v.to_dict() for k, v in sorted(records.items())}}
                _atomic_write_json(self.path, payload, mode=0o600)
            return removed


def _validate_app_file_path(raw_path: str) -> str:
    rel = _validate_safe_rel_posix(raw_path, kind="app file path")
    parts = rel.split("/")
    basename = parts[-1]
    lower_base = basename.lower()
    if lower_base in FORBIDDEN_FILENAMES:
        raise SecurityError(f"forbidden filename in app: {rel!r}")
    suffix = Path(basename).suffix.lower()
    if suffix == ".pth":
        raise SecurityError(f".pth files are forbidden in apps: {rel!r}")
    if suffix not in ALLOWED_ASSET_EXTS and basename != "LICENSE":
        raise SecurityError(f"disallowed file extension in app: {rel!r}")
    if len(parts) == 1 and lower_base.endswith(".py"):
        stem = basename[:-3].lower()
        if stem in _SHADOW_BLOCKLIST:
            raise SecurityError(f"top-level module {rel!r} shadows Python stdlib or Pixer package")
    if len(parts) >= 2 and parts[1].lower() == "__init__.py":
        if parts[0].lower() in _SHADOW_BLOCKLIST:
            raise SecurityError(f"top-level package {parts[0]!r} shadows Python stdlib or Pixer package")
    return rel


def validate_app_dir(app_dir: Path, *, expected_id: Optional[str] = None) -> tuple[AppManifest, dict[str, str]]:
    if app_dir.is_symlink():
        raise SecurityError(f"app root directory must not be a symlink: {app_dir}")
    if not app_dir.exists() or not app_dir.is_dir():
        raise HubError(f"app directory does not exist: {app_dir}")
    file_hashes: dict[str, str] = {}
    dir_paths: list[str] = []
    total_bytes = 0

    def _walk(current: Path, rel_prefix: str) -> None:
        nonlocal total_bytes
        entries = sorted(os.scandir(current), key=lambda e: e.name)
        for entry in entries:
            rel = f"{rel_prefix}/{entry.name}" if rel_prefix else entry.name
            if entry.is_symlink():
                raise SecurityError(f"symlinks are forbidden in apps: {rel!r}")
            st = entry.stat(follow_symlinks=False)
            if stat.S_ISDIR(st.st_mode):
                if entry.name == "__pycache__":
                    continue
                checked_dir = _validate_safe_rel_posix(rel, kind="directory path")
                dir_paths.append(checked_dir)
                _walk(Path(entry.path), rel)
            elif stat.S_ISREG(st.st_mode):
                if entry.name == ".DS_Store":
                    continue
                checked_rel = _validate_app_file_path(rel)
                if len(file_hashes) + 1 > MAX_FILES:
                    raise SecurityError(f"app exceeds maximum file count ({MAX_FILES})")
                if st.st_size > MAX_FILE_BYTES:
                    raise SecurityError(f"file {checked_rel!r} exceeds MAX_FILE_BYTES ({MAX_FILE_BYTES})")
                total_bytes += st.st_size
                if total_bytes > MAX_TOTAL_BYTES:
                    raise SecurityError(f"app exceeds MAX_TOTAL_BYTES ({MAX_TOTAL_BYTES})")
                data = Path(entry.path).read_bytes()
                if len(data) > MAX_FILE_BYTES:
                    raise SecurityError(f"file {checked_rel!r} exceeds MAX_FILE_BYTES ({MAX_FILE_BYTES})")
                file_hashes[checked_rel] = _sha256_bytes(data)
            else:
                raise SecurityError(f"non-regular file is forbidden in apps: {rel!r}")

    _walk(app_dir, "")
    _check_path_collisions(file_hashes.keys(), dir_paths=dir_paths)

    if MANIFEST_FILENAME not in file_hashes:
        raise ManifestError(f"missing {MANIFEST_FILENAME} in {app_dir}")
    manifest = load_manifest(app_dir, expected_id=expected_id)
    entry_file, _ = manifest.entry_parts()
    if entry_file not in file_hashes:
        raise ManifestError(f"manifest entry file {entry_file!r} not found in {app_dir}")
    return manifest, dict(sorted(file_hashes.items()))


def pack_app_zip(app_dir: Path, out_zip: Path, *, expected_id: Optional[str] = None) -> tuple[str, dict[str, str]]:
    _, file_hashes = validate_app_dir(app_dir, expected_id=expected_id)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel_path in sorted(file_hashes.keys()):
            data = (app_dir / rel_path).read_bytes()
            info = zipfile.ZipInfo(filename=rel_path, date_time=FIXED_ZIP_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            zf.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED)
    zip_bytes = buf.getvalue()
    if len(zip_bytes) > MAX_ZIP_BYTES:
        raise SecurityError(f"packaged archive exceeds MAX_ZIP_BYTES ({MAX_ZIP_BYTES})")
    _atomic_write_bytes(out_zip, zip_bytes, mode=0o644)
    return _sha256_bytes(zip_bytes), file_hashes


def _open_exclusive_nofollow(path: Path) -> int:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    no_follow = getattr(os, "O_NOFOLLOW", 0)
    return os.open(str(path), flags | no_follow, 0o600)


def safe_extract_zip(
    zip_bytes: bytes,
    expected_zip_sha256: str,
    expected_files: Mapping[str, str],
    dest_dir: Path,
    *,
    verify_fn: Optional[Callable[[Path], None]] = None,
    readonly: bool = False,
) -> Path:
    if len(zip_bytes) > MAX_ZIP_BYTES:
        raise SecurityError(f"archive exceeds MAX_ZIP_BYTES ({MAX_ZIP_BYTES})")
    actual_zip_sha = _sha256_bytes(zip_bytes)
    if actual_zip_sha != expected_zip_sha256.lower():
        raise SecurityError(
            f"archive sha256 mismatch: expected {expected_zip_sha256.lower()}, got {actual_zip_sha}"
        )
    if not expected_files:
        raise SecurityError("expected_files must not be empty")
    if dest_dir.is_symlink():
        raise SecurityError(f"extraction destination must not be a symlink: {dest_dir}")

    dest_dir.parent.mkdir(parents=True, exist_ok=True)
    stage_dir = Path(tempfile.mkdtemp(prefix=".stage-", dir=str(dest_dir.parent)))
    os.chmod(stage_dir, 0o700)
    try:
        try:
            zf = zipfile.ZipFile(io.BytesIO(zip_bytes), "r")
        except zipfile.BadZipFile as exc:
            raise SecurityError(f"invalid zip archive: {exc}") from None

        seen_exact: set[str] = set()
        dir_paths: list[str] = []
        file_members: list[tuple[zipfile.ZipInfo, str]] = []
        declared_total = 0

        with zf:
            for info in zf.infolist():
                if info.flag_bits & 0x1:
                    raise SecurityError(f"encrypted entry forbidden in archive: {info.filename!r}")
                mode = (info.external_attr >> 16) & 0o170000
                if mode == stat.S_IFLNK:
                    raise SecurityError(f"symlink entry forbidden in archive: {info.filename!r}")
                if mode not in (0, stat.S_IFREG, stat.S_IFDIR):
                    raise SecurityError(f"special file entry forbidden in archive: {info.filename!r}")

                if info.is_dir():
                    trimmed = info.filename.rstrip("/")
                    if trimmed:
                        dir_paths.append(_validate_safe_rel_posix(trimmed, kind="archive directory"))
                    continue

                if info.compress_type not in _ALLOWED_ZIP_COMPRESSIONS:
                    raise SecurityError(
                        f"unsupported zip compression method ({info.compress_type}) for {info.filename!r}"
                    )

                rel_path = _validate_app_file_path(info.filename)
                if rel_path in seen_exact:
                    raise SecurityError(f"duplicate path in archive: {rel_path!r}")
                seen_exact.add(rel_path)

                if len(file_members) + 1 > MAX_FILES:
                    raise SecurityError(f"archive exceeds MAX_FILES ({MAX_FILES})")
                if info.file_size < 0 or info.file_size > MAX_FILE_BYTES:
                    raise SecurityError(f"archive member {rel_path!r} exceeds MAX_FILE_BYTES ({MAX_FILE_BYTES})")
                declared_total += info.file_size
                if declared_total > MAX_TOTAL_BYTES:
                    raise SecurityError(f"archive declared size exceeds MAX_TOTAL_BYTES ({MAX_TOTAL_BYTES})")
                if rel_path not in expected_files:
                    raise SecurityError(f"unexpected file in archive: {rel_path!r}")
                file_members.append((info, rel_path))

            _check_path_collisions((rel for _, rel in file_members), dir_paths=dir_paths)

            missing = set(expected_files.keys()) - seen_exact
            if missing:
                raise SecurityError(f"archive is missing expected files: {', '.join(sorted(missing))}")

            extracted_hashes: dict[str, str] = {}
            total_bytes = 0
            written_files: list[Path] = []
            for info, rel_path in file_members:
                chunks: list[bytes] = []
                member_size = 0
                try:
                    with zf.open(info, "r") as stream:
                        while True:
                            chunk = stream.read(65536)
                            if not chunk:
                                break
                            member_size += len(chunk)
                            if member_size > MAX_FILE_BYTES:
                                raise SecurityError(f"archive member {rel_path!r} exceeds MAX_FILE_BYTES")
                            total_bytes += len(chunk)
                            if total_bytes > MAX_TOTAL_BYTES:
                                raise SecurityError(f"archive exceeds MAX_TOTAL_BYTES ({MAX_TOTAL_BYTES})")
                            chunks.append(chunk)
                except (zipfile.BadZipFile, RuntimeError, zlib.error) as exc:
                    raise SecurityError(f"corrupt or unreadable zip member {rel_path!r}: {exc}") from exc
                data = b"".join(chunks)

                digest = _sha256_bytes(data)
                if digest != expected_files[rel_path].lower():
                    raise SecurityError(
                        f"file sha256 mismatch for {rel_path!r}: expected {expected_files[rel_path]}, got {digest}"
                    )

                target = stage_dir / rel_path
                target.parent.mkdir(parents=True, exist_ok=True)
                fd = _open_exclusive_nofollow(target)
                with os.fdopen(fd, "wb") as out:
                    out.write(data)
                written_files.append(target)
                extracted_hashes[rel_path] = digest

        if verify_fn is not None:
            verify_fn(stage_dir)

        if readonly:
            for target in written_files:
                os.chmod(target, 0o444)

        if dest_dir.exists():
            backup_dir = Path(tempfile.mkdtemp(prefix=".old-", dir=str(dest_dir.parent)))
            backup_dir.rmdir()
            os.replace(str(dest_dir), str(backup_dir))
            try:
                os.replace(str(stage_dir), str(dest_dir))
            except BaseException:
                os.replace(str(backup_dir), str(dest_dir))
                raise
            with contextlib.suppress(OSError):
                _rmtree_writable(backup_dir)
        else:
            os.replace(str(stage_dir), str(dest_dir))
        return dest_dir
    except BaseException:
        with contextlib.suppress(OSError):
            _rmtree_writable(stage_dir)
        raise


def scan_python_advisories(app_dir: Path) -> tuple[str, ...]:
    advisories: set[str] = set()
    py_files = sorted(
        (
            p
            for p in app_dir.rglob("*.py")
            if "__pycache__" not in p.relative_to(app_dir).parts
        ),
        key=lambda p: p.relative_to(app_dir).as_posix(),
    )
    for py_path in py_files:
        rel_path = py_path.relative_to(app_dir).as_posix()
        try:
            source = py_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise ManifestError(f"failed to read {rel_path}: {exc}") from None
        try:
            tree = ast.parse(source, filename=rel_path)
        except SyntaxError as exc:
            raise ManifestError(f"syntax error in {rel_path}:{exc.lineno}: {exc.msg}") from None

        os_aliases: set[str] = {"os"}
        direct_os_calls: dict[str, str] = {}

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    if top in _ADVISORY_IMPORTS:
                        advisories.add(f"uses {top}")
                    if alias.name == "pixer.nowplaying":
                        advisories.add("reads now playing")
                    if alias.name == "os":
                        os_aliases.add(alias.asname or "os")
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    top = node.module.split(".")[0]
                    if top in _ADVISORY_IMPORTS:
                        advisories.add(f"uses {top}")
                    if node.module == "pixer.nowplaying" or (
                        node.module == "pixer" and any(alias.name == "nowplaying" for alias in node.names)
                    ):
                        advisories.add("reads now playing")
                    if node.module == "os":
                        for alias in node.names:
                            if alias.name in ("system", "popen"):
                                direct_os_calls[alias.asname or alias.name] = alias.name

        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and node.attr in ("now_playing", "nowplaying"):  # also uncalled
                advisories.add("reads now playing")
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if isinstance(func, ast.Name):
                if func.id in _ADVISORY_CALLS:
                    advisories.add(f"calls {func.id}")
                elif func.id in direct_os_calls:
                    advisories.add(f"calls os.{direct_os_calls[func.id]}")
            elif isinstance(func, ast.Attribute):
                if func.attr == "install_firmware":
                    advisories.add("calls install_firmware")
                elif func.attr in ("system", "popen") and isinstance(func.value, ast.Name) and func.value.id in os_aliases:
                    advisories.add(f"calls os.{func.attr}")
                elif func.attr in _ADVISORY_CALLS and isinstance(func.value, ast.Name) and func.value.id == "builtins":
                    advisories.add(f"calls {func.attr}")

    return tuple(sorted(advisories))


def _block_preview_network() -> None:
    def _deny(*_args: object, **_kwargs: object) -> None:
        raise PermissionError("network access is disabled in preview mode")

    socket.socket.connect = _deny
    socket.socket.connect_ex = _deny
    socket.socket.sendto = _deny
    socket.create_connection = _deny


def _coerce_render_output(result: object) -> bytes:
    if isinstance(result, RenderResult):
        packed = result.packed
    elif isinstance(result, (bytes, bytearray, memoryview)):
        raw = bytes(result)
        if len(raw) == FRAME_BYTES and not raw.startswith((_PNG_MAGIC, b"\xff\xd8\xff")):
            packed = raw
        else:
            packed, _, _ = pixer.encode_image(raw)
    else:
        packed, _, _ = pixer.encode_image(result)
    if len(packed) != FRAME_BYTES:
        raise RenderError(f"rendered frame must be {FRAME_BYTES} bytes, got {len(packed)}")
    return packed


def _frame_to_preview_png(packed: bytes, orientation: str, *, frame: str = "") -> bytes:
    if len(packed) != FRAME_BYTES:
        raise RenderError(f"rendered frame must be {FRAME_BYTES} bytes, got {len(packed)}")
    if orientation == "portrait":
        width, height = _pixer.PORTRAIT_SIZE
    else:
        width, height = PANEL_WIDTH, PANEL_HEIGHT
    levels = _pixer.unpack_4bit(packed, width, height)
    return _pixer.gray_png(levels, width, height, frame=frame)


def _run_worker(request_path: Path) -> int:
    sys.dont_write_bytecode = True
    try:
        req = json.loads(request_path.read_text(encoding="utf-8"))
        app_id = str(req.get("app_id", "app"))
        app_dir = Path(req["app_dir"]).resolve()
        entry_file = str(req["entry_file"])
        entry_func = str(req["entry_func"])
        config = dict(req["config"])
        now = _parse_iso8601_utc(str(req["now"]))
        width = int(req["width"])
        height = int(req["height"])
        preview = bool(req["preview"])
        data_dir = Path(req["data_dir"]).resolve()
        output_path = Path(req["output_path"]).resolve()

        if preview:
            _block_preview_network()

        app_dir_str = str(app_dir)
        if app_dir_str not in sys.path:
            sys.path.append(app_dir_str)

        entry_path = (app_dir / entry_file).resolve()
        if not entry_path.is_file() or (app_dir not in entry_path.parents):
            raise RenderError(f"entry module escapes app directory or is missing: {entry_file!r}")

        safe_id = re.sub(r"[^a-zA-Z0-9_]", "_", app_id)
        module_name = f"_pixer_hub_app_{safe_id}"
        spec = importlib.util.spec_from_file_location(module_name, str(entry_path))
        if spec is None or spec.loader is None:
            raise RenderError(f"unable to load entry module: {entry_file!r}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        try:
            spec.loader.exec_module(module)
        except BaseException:
            sys.modules.pop(module_name, None)
            raise

        fn = getattr(module, entry_func, None)
        if not callable(fn):
            raise RenderError(f"entry function {entry_func!r} not found or not callable in {entry_file!r}")

        ctx = AppContext(
            config=config,
            now=now,
            width=width,
            height=height,
            preview=preview,
            assets_dir=app_dir,
            data_dir=data_dir,
        )
        packed = _coerce_render_output(fn(ctx))
        output_path.write_bytes(packed)
        return 0
    except BaseException as exc:
        sys.stderr.write(f"{type(exc).__name__}: {exc}\n")
        return 1


def run_app_render(
    app_dir: Path,
    manifest: AppManifest,
    *,
    config_overrides: Optional[Mapping[str, str]] = None,
    preview: bool = False,
    now: Optional[datetime] = None,
    data_dir: Optional[Path] = None,
    timeout: float = 60.0,
) -> bytes:
    resolved_config = manifest.resolve_config(config_overrides or {})
    if now is not None:
        render_now = now.astimezone(timezone.utc) if now.tzinfo is not None else now.replace(tzinfo=timezone.utc)
    elif preview:
        render_now = manifest.parse_preview_time()
    else:
        render_now = datetime.now(timezone.utc)

    width, height = (PANEL_HEIGHT, PANEL_WIDTH) if manifest.orientation == "portrait" else (PANEL_WIDTH, PANEL_HEIGHT)
    entry_file, entry_func = manifest.entry_parts()

    with tempfile.TemporaryDirectory(prefix="pixer-hub-worker-") as tmp_root:
        tmp_dir = Path(tmp_root)
        effective_data_dir = (tmp_dir / "data") if (preview and data_dir is None) else (data_dir or (tmp_dir / "data"))
        effective_data_dir.mkdir(parents=True, exist_ok=True)
        out_path = tmp_dir / "frame.bin"
        req_path = tmp_dir / "request.json"
        req_path.write_text(
            json.dumps(
                {
                    "app_id": manifest.id,
                    "app_dir": str(app_dir.resolve()),
                    "entry_file": entry_file,
                    "entry_func": entry_func,
                    "config": resolved_config,
                    "now": render_now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "width": width,
                    "height": height,
                    "preview": bool(preview),
                    "data_dir": str(effective_data_dir.resolve()),
                    "output_path": str(out_path.resolve()),
                }
            ),
            encoding="utf-8",
        )

        scrubbed_env = {key: os.environ[key] for key in ALLOWED_WORKER_ENV if key in os.environ}
        scrubbed_env["PYTHONDONTWRITEBYTECODE"] = "1"
        cmd = [sys.executable, "-I", "-B", str(Path(__file__).resolve()), "--_worker", str(req_path)]
        try:
            proc = subprocess.run(
                cmd,
                env=scrubbed_env,
                cwd=str(effective_data_dir),
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise RenderError(f"app {manifest.id!r} render timed out after {timeout}s") from None

        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip() or f"worker exited with status {proc.returncode}"
            raise RenderError(f"app {manifest.id!r} render failed: {detail}")
        if not out_path.is_file():
            raise RenderError(f"app {manifest.id!r} did not produce a frame")
        packed = out_path.read_bytes()
        if len(packed) != FRAME_BYTES:
            raise RenderError(f"app {manifest.id!r} produced {len(packed)} bytes, expected {FRAME_BYTES}")
        return packed


def _validate_catalog_url(url: str) -> urllib.parse.ParseResult:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme == "https":
        return parsed
    if parsed.scheme == "http" and parsed.hostname in ("localhost", "127.0.0.1", "::1"):
        return parsed
    raise SecurityError(f"remote catalog URL must use https:// (got {url!r})")


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: object,
        code: int,
        msg: str,
        headers: object,
        newurl: str,
    ) -> Optional[urllib.request.Request]:
        resolved = urllib.parse.urljoin(req.full_url, newurl)
        target_parsed = _validate_catalog_url(resolved)
        source_parsed = urllib.parse.urlparse(req.full_url)
        if source_parsed.scheme == "https" and target_parsed.scheme != "https":
            raise SecurityError(f"refusing HTTPS downgrade redirect from {req.full_url!r} to {resolved!r}")
        return super().redirect_request(req, fp, code, msg, headers, resolved)


def _read_url_bounded(url: str, *, max_bytes: int, timeout: float = FETCH_TIMEOUT_SECONDS) -> bytes:
    _validate_catalog_url(url)
    request = urllib.request.Request(url, headers={"User-Agent": "PixerHub/1.0"})
    opener = urllib.request.build_opener(_SafeRedirectHandler())
    try:
        with opener.open(request, timeout=timeout) as resp:
            chunks: list[bytes] = []
            total = 0
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise SecurityError(f"remote resource {url!r} exceeds {max_bytes} bytes")
                chunks.append(chunk)
            return b"".join(chunks)
    except urllib.error.URLError as exc:
        raise CatalogError(f"failed to fetch {url!r}: {exc}") from None


def resolve_catalog_source(explicit: Optional[str] = None) -> str:
    if explicit:
        return explicit
    env_val = os.environ.get("PIXER_HUB_CATALOG", "").strip()
    if env_val:
        return env_val
    local_default = Path("hub") / "site" / "index.json"
    if local_default.is_file():
        sys.stderr.write(f"pixer-hub: using local catalog: {local_default}\n")
        return str(local_default)
    return DEFAULT_CATALOG_URL


def load_catalog(source: str) -> tuple[list[CatalogEntry], str]:
    if source.startswith(("http://", "https://")):
        parsed = _validate_catalog_url(source)
        fetch_url = source
        if not parsed.path or parsed.path.endswith("/"):
            fetch_url = source.rstrip("/") + "/index.json"
        raw_bytes = _read_url_bounded(fetch_url, max_bytes=MAX_CATALOG_BYTES)
        base_source = fetch_url.rsplit("/", 1)[0] + "/"
    else:
        path = Path(source)
        if path.is_dir():
            index_file = path / "index.json"
            base_source = str(path.resolve())
        else:
            index_file = path
            base_source = str(path.resolve().parent)
        if not index_file.is_file():
            raise CatalogError(f"catalog index not found: {index_file}")
        if index_file.stat().st_size > MAX_CATALOG_BYTES:
            raise SecurityError(f"catalog index exceeds {MAX_CATALOG_BYTES} bytes")
        raw_bytes = index_file.read_bytes()

    try:
        data = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CatalogError(f"invalid catalog JSON: {exc}") from None

    if not isinstance(data, Mapping) or data.get("schema_version") != 1:
        raise CatalogError("catalog must be a JSON object with schema_version == 1")
    raw_apps = data.get("apps")
    if not isinstance(raw_apps, list):
        raise CatalogError("catalog 'apps' must be a list")
    entries = [parse_catalog_entry(item) for item in raw_apps]
    return entries, base_source


def fetch_artifact(base_source: str, rel_path: str, *, max_bytes: int) -> bytes:
    checked_rel = _validate_safe_rel_posix(rel_path, kind="artifact path")
    if base_source.startswith(("http://", "https://")):
        base_url = base_source if base_source.endswith("/") else base_source + "/"
        target_url = urllib.parse.urljoin(base_url, checked_rel)
        return _read_url_bounded(target_url, max_bytes=max_bytes)

    base_dir = Path(base_source).resolve()
    target = (base_dir / checked_rel).resolve()
    if target == base_dir or base_dir not in target.parents:
        raise SecurityError(f"artifact path escapes catalog directory: {rel_path!r}")
    if not target.is_file():
        raise CatalogError(f"artifact not found: {target}")
    size = target.stat().st_size
    if size > max_bytes:
        raise SecurityError(f"artifact {rel_path!r} exceeds {max_bytes} bytes")
    return target.read_bytes()


def scaffold_app(
    app_id: str,
    *,
    parent_dir: Path = Path("hub") / "apps",
    name: Optional[str] = None,
    author: str = "Pixer Community",
) -> Path:
    if not isinstance(app_id, str) or not _APP_ID_RE.fullmatch(app_id):
        raise ManifestError(f"invalid app id: {app_id!r}")
    app_dir = parent_dir / app_id
    if app_dir.exists():
        raise HubError(f"app directory already exists: {app_dir}")
    display_name = name or " ".join(part.capitalize() for part in app_id.split("-"))
    manifest = AppManifest(
        schema_version=1,
        id=app_id,
        name=display_name,
        version="0.1.0",
        summary=f"{display_name} screen for Pixer e-paper frames.",
        description=f"Starter Pixer Hub community app for {display_name}.",
        author=author,
        license="MIT",
        entry="app.py:render",
        min_pixertool="0.1.0",
        requires=(),
        network=(),
        orientation="landscape",
        refresh_minutes=60,
        preview_at="2026-01-01T09:00:00Z",
        config=(
            ConfigField(
                name="headline",
                field_type="string",
                default=display_name,
                help_text="Main card title shown on the frame.",
            ),
        ),
        tags=("starter",),
    )

    app_py = '''"""Starter Pixer Hub community app."""

from __future__ import annotations

from pixer.render import CardSpec, RenderResult, render_card


def render(ctx) -> RenderResult:
    headline = str(ctx.config.get("headline", "Hello Pixer"))
    stamp = ctx.now.strftime("%Y-%m-%d %H:%M UTC")
    spec = CardSpec(
        title=headline,
        badge="PREVIEW" if ctx.preview else "LIVE",
        body="Edit app.py to customize this e-paper screen.",
        items=(
            f"Panel: {ctx.width}x{ctx.height}",
            f"Rendered at: {stamp}",
        ),
        footer="Pixer Hub community app",
    )
    return render_card(spec, backend="bitmap")
'''

    readme_md = f"""# {display_name}

{manifest.summary}

## Local check

```bash
pixer-hub check {app_dir}
```
"""

    license_txt = f"""MIT License

Copyright (c) 2026 {author}

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT.
"""

    app_dir.mkdir(parents=True, exist_ok=False)
    (app_dir / MANIFEST_FILENAME).write_text(json.dumps(manifest.to_dict(), indent=2) + "\n", encoding="utf-8")
    (app_dir / "app.py").write_text(app_py, encoding="utf-8")
    (app_dir / "README.md").write_text(readme_md, encoding="utf-8")
    (app_dir / "LICENSE").write_text(license_txt, encoding="utf-8")
    return app_dir


def _render_deterministic_preview_png(app_dir: Path, manifest: AppManifest, *, timeout: float = 60.0) -> bytes:
    packed_first = run_app_render(app_dir, manifest, preview=True, timeout=timeout)
    packed_second = run_app_render(app_dir, manifest, preview=True, timeout=timeout)
    if _sha256_bytes(packed_first) != _sha256_bytes(packed_second):
        raise RenderError(
            f"app {manifest.id!r} preview render is non-deterministic for fixed preview_at {manifest.preview_at!r}"
        )
    png = _frame_to_preview_png(packed_first, manifest.orientation, frame=manifest.id)
    if not png.startswith(_PNG_MAGIC):
        raise RenderError("preview PNG failed magic header check")
    if len(png) > MAX_FILE_BYTES:
        raise RenderError(
            f"preview PNG for {manifest.id!r} exceeds MAX_FILE_BYTES ({len(png)} > {MAX_FILE_BYTES})"
        )
    return png


def check_app(
    app_dir: Path,
    *,
    expected_id: Optional[str] = None,
    timeout: float = 60.0,
) -> CheckReport:
    app_id = expected_id or app_dir.name
    version = ""
    errors: list[str] = []
    advisories: tuple[str, ...] = ()
    file_hashes: dict[str, str] = {}
    preview_png: Optional[bytes] = None

    try:
        manifest, file_hashes = validate_app_dir(app_dir, expected_id=expected_id)
        app_id = manifest.id
        version = manifest.version
    except HubError as exc:
        return CheckReport(
            app_id=app_id,
            version=version,
            ok=False,
            errors=(str(exc),),
            advisories=(),
            preview_png=None,
            file_hashes={},
        )

    try:
        advisories = scan_python_advisories(app_dir)
    except HubError as exc:
        errors.append(str(exc))

    if not errors:
        try:
            preview_png = _render_deterministic_preview_png(app_dir, manifest, timeout=timeout)
        except HubError as exc:
            errors.append(str(exc))

    return CheckReport(
        app_id=app_id,
        version=version,
        ok=not errors,
        errors=tuple(errors),
        advisories=advisories,
        preview_png=preview_png,
        file_hashes=types.MappingProxyType(dict(file_hashes)),
    )


def _read_pack_manifest(pack_manifest_path: Path) -> list[dict[str, object]]:
    if not pack_manifest_path.is_file():
        raise HubError(f"pack manifest not found: {pack_manifest_path} (run --stage pack first)")
    try:
        raw = json.loads(pack_manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HubError(f"invalid pack manifest {pack_manifest_path}: {exc}") from None
    if not isinstance(raw, Mapping) or raw.get("schema_version") != 1 or not isinstance(raw.get("apps"), list):
        raise HubError(f"corrupt pack manifest {pack_manifest_path}")
    return [dict(item) for item in raw["apps"] if isinstance(item, Mapping)]


def _build_stage_pack(apps_dir: Path, out_dir: Path, *, repo_url: str = "") -> list[dict[str, object]]:
    if apps_dir.is_symlink():
        raise SecurityError(f"apps directory must not be a symlink: {apps_dir}")
    if not apps_dir.is_dir():
        raise HubError(f"apps directory does not exist: {apps_dir}")
    app_dirs = sorted(
        (p for p in apps_dir.iterdir() if p.is_dir() and not p.name.startswith(".")),
        key=lambda p: p.name,
    )
    (out_dir / "apps").mkdir(parents=True, exist_ok=True)

    packed_items: list[dict[str, object]] = []
    for app_dir in app_dirs:
        manifest, _ = validate_app_dir(app_dir, expected_id=app_dir.name)
        advisories = scan_python_advisories(app_dir)
        zip_rel = f"apps/{manifest.id}-{manifest.version}.zip"
        zip_sha, file_hashes = pack_app_zip(app_dir, out_dir / zip_rel, expected_id=app_dir.name)
        source_url = f"{repo_url.rstrip('/')}/tree/main/hub/apps/{manifest.id}" if repo_url else ""
        packed_items.append(
            {
                "manifest": manifest.to_dict(),
                "zip_path": zip_rel,
                "zip_sha256": zip_sha,
                "files": file_hashes,
                "advisories": list(advisories),
                "source_url": source_url,
            }
        )

    _atomic_write_json(
        out_dir / "pack-manifest.json",
        {"schema_version": 1, "apps": packed_items},
        mode=0o644,
    )
    return packed_items


def _build_stage_render(out_dir: Path, *, timeout: float = 60.0) -> None:
    packed_items = _read_pack_manifest(out_dir / "pack-manifest.json")
    (out_dir / "previews").mkdir(parents=True, exist_ok=True)
    out_root = out_dir.resolve()

    for item in packed_items:
        manifest = parse_manifest(item["manifest"])
        zip_rel = _validate_safe_rel_posix(str(item["zip_path"]), kind="zip_path")
        zip_sha = str(item["zip_sha256"])
        expected_files = dict(item["files"])
        zip_file = (out_dir / zip_rel).resolve()
        if zip_file == out_root or out_root not in zip_file.parents or not zip_file.is_file():
            raise SecurityError(f"packed zip missing or escapes out_dir: {zip_rel!r}")
        zip_bytes = zip_file.read_bytes()

        tmp_root = Path(tempfile.mkdtemp(prefix="pixer-hub-render-"))
        try:
            isolated_dir = tmp_root / manifest.id
            safe_extract_zip(zip_bytes, zip_sha, expected_files, isolated_dir, readonly=True)
            preview_png = _render_deterministic_preview_png(isolated_dir, manifest, timeout=timeout)
        finally:
            with contextlib.suppress(OSError):
                _rmtree_writable(tmp_root)

        preview_rel = f"previews/{manifest.id}.png"
        _atomic_write_bytes(out_dir / preview_rel, preview_png, mode=0o644)


def _validate_and_reencode_preview_png(data: bytes, orientation: str, app_id: str) -> bytes:
    if len(data) > MAX_FILE_BYTES:
        raise SecurityError(f"preview PNG for {app_id!r} exceeds MAX_FILE_BYTES ({MAX_FILE_BYTES})")
    if not data.startswith(_PNG_MAGIC):
        raise SecurityError(f"preview for {app_id!r} is not a valid PNG")
    if orientation == "portrait":
        expected_dims = _pixer.PORTRAIT_SIZE
    elif orientation == "landscape":
        expected_dims = (PANEL_WIDTH, PANEL_HEIGHT)
    else:
        raise SecurityError(f"unsupported orientation {orientation!r} for {app_id!r}")

    at = len(_PNG_MAGIC)
    ihdr: Optional[bytes] = None
    idat_parts: list[bytes] = []
    seen_iend = False
    chunk_index = 0

    while at < len(data):
        if seen_iend:
            raise SecurityError(f"preview PNG for {app_id!r} has trailing bytes after IEND")
        if at + 12 > len(data):
            raise SecurityError(f"preview PNG for {app_id!r} has truncated chunk header")
        length, kind = struct.unpack(">I4s", data[at : at + 8])
        if at + 12 + length > len(data):
            raise SecurityError(f"preview PNG for {app_id!r} has truncated chunk payload")
        body = data[at + 8 : at + 8 + length]
        expected_crc = struct.unpack(">I", data[at + 8 + length : at + 12 + length])[0]
        if (zlib.crc32(kind + body) & 0xFFFFFFFF) != expected_crc:
            raise SecurityError(f"preview PNG for {app_id!r} has corrupt chunk CRC")

        if chunk_index == 0:
            if kind != b"IHDR" or length != 13:
                raise SecurityError(f"preview PNG for {app_id!r} must start with valid IHDR")
            ihdr = body
        elif kind == b"IHDR":
            raise SecurityError(f"preview PNG for {app_id!r} contains duplicate IHDR")
        elif kind == b"IDAT":
            idat_parts.append(body)
        elif kind == b"IEND":
            if length != 0:
                raise SecurityError(f"preview PNG for {app_id!r} has non-empty IEND chunk")
            seen_iend = True

        at += 12 + length
        chunk_index += 1

    if ihdr is None or not seen_iend:
        raise SecurityError(f"preview PNG for {app_id!r} is missing IHDR or IEND")
    if not idat_parts:
        raise SecurityError(f"preview PNG for {app_id!r} is missing IDAT data")

    width, height, depth, color, compression, flt, interlace = struct.unpack(">IIBBBBB", ihdr)
    if (depth, color, compression, flt, interlace) != (8, 0, 0, 0, 0):
        raise SecurityError(f"preview PNG for {app_id!r} must be 8-bit non-interlaced grayscale")
    if (width, height) != expected_dims:
        raise SecurityError(
            f"preview PNG for {app_id!r} has dimensions {width}x{height}, "
            f"expected {expected_dims[0]}x{expected_dims[1]}"
        )

    stride = width + 1
    limit = stride * height
    decompressor = zlib.decompressobj()
    try:
        rows = decompressor.decompress(b"".join(idat_parts), limit + 1)
    except zlib.error as exc:
        raise SecurityError(f"preview PNG for {app_id!r} has invalid zlib stream: {exc}") from None
    if not decompressor.eof or decompressor.unused_data or len(rows) != limit:
        raise SecurityError(f"preview PNG for {app_id!r} has truncated or oversized pixel stream")
    if any(rows[::stride]):
        raise SecurityError(f"preview PNG for {app_id!r} uses unsupported PNG row filters")

    gray = b"".join(rows[y * stride + 1 : (y + 1) * stride] for y in range(height))
    levels = gray.translate(bytes(value // 17 for value in range(256)))
    reencoded = _pixer.gray_png(levels, width, height, frame=app_id)
    if len(reencoded) > MAX_FILE_BYTES:
        raise SecurityError(
            f"re-encoded preview PNG for {app_id!r} exceeds MAX_FILE_BYTES ({MAX_FILE_BYTES})"
        )
    return reencoded


def _build_stage_assemble(
    out_dir: Path,
    *,
    template_dir: Optional[Path] = None,
    previews_dir: Optional[Path] = None,
) -> list[CatalogEntry]:
    pack_manifest_path = out_dir / "pack-manifest.json"
    packed_items = _read_pack_manifest(pack_manifest_path)
    out_root = out_dir.resolve()
    parsed_items = [(item, parse_manifest(item["manifest"])) for item in packed_items]
    expected_preview_names = {f"{manifest.id}.png" for _, manifest in parsed_items}

    source_previews = previews_dir if previews_dir is not None else (out_dir / "previews")
    if source_previews.is_symlink():
        raise SecurityError(f"previews directory must not be a symlink: {source_previews}")
    if not source_previews.exists() or not source_previews.is_dir():
        raise HubError(f"previews directory not found: {source_previews} (run --stage render first)")

    dest_previews = out_dir / "previews"
    if dest_previews.is_symlink():
        raise SecurityError(f"output previews directory must not be a symlink: {dest_previews}")

    for dir_entry in sorted(os.scandir(source_previews), key=lambda e: e.name):
        if dir_entry.is_symlink():
            raise SecurityError(f"symlink forbidden in previews directory: {dir_entry.name!r}")
        st = dir_entry.stat(follow_symlinks=False)
        if stat.S_ISDIR(st.st_mode):
            raise SecurityError(f"unexpected subdirectory in previews directory: {dir_entry.name!r}")
        if not stat.S_ISREG(st.st_mode):
            raise SecurityError(f"non-regular file forbidden in previews directory: {dir_entry.name!r}")
        if dir_entry.name not in expected_preview_names:
            raise SecurityError(f"unexpected file in previews directory: {dir_entry.name!r}")

    entries: list[CatalogEntry] = []
    canonical_previews: list[tuple[Path, bytes]] = []

    for item, manifest in parsed_items:
        zip_rel = _validate_safe_rel_posix(str(item["zip_path"]), kind="zip_path")
        zip_sha = str(item["zip_sha256"]).lower()
        zip_file = out_dir / zip_rel
        if zip_file.is_symlink():
            raise SecurityError(f"packed zip must not be a symlink: {zip_rel!r}")
        resolved_zip = zip_file.resolve()
        if resolved_zip == out_root or out_root not in resolved_zip.parents or not zip_file.is_file():
            raise SecurityError(f"packed zip missing or escapes out_dir: {zip_rel!r}")
        if zip_file.stat().st_size > MAX_ZIP_BYTES:
            raise SecurityError(f"packed zip exceeds MAX_ZIP_BYTES: {zip_rel!r}")
        actual_zip_sha = _sha256_bytes(zip_file.read_bytes())
        if actual_zip_sha != zip_sha:
            raise SecurityError(f"packed zip sha256 mismatch for {manifest.id!r}: expected {zip_sha}, got {actual_zip_sha}")

        preview_rel = f"previews/{manifest.id}.png"
        preview_src = source_previews / f"{manifest.id}.png"
        if preview_src.is_symlink():
            raise SecurityError(f"preview PNG must not be a symlink: {preview_src}")
        if not preview_src.is_file():
            raise HubError(f"preview PNG missing for {manifest.id!r}: {preview_src} (run --stage render first)")
        if preview_src.lstat().st_size > MAX_FILE_BYTES:
            raise SecurityError(f"preview PNG for {manifest.id!r} exceeds MAX_FILE_BYTES ({MAX_FILE_BYTES})")
        raw_preview = preview_src.read_bytes()
        canonical_png = _validate_and_reencode_preview_png(raw_preview, manifest.orientation, manifest.id)
        preview_sha = _sha256_bytes(canonical_png)
        canonical_previews.append((dest_previews / f"{manifest.id}.png", canonical_png))

        advisories = _parse_str_list(item.get("advisories", ()), "advisories")
        source_url = str(item.get("source_url", ""))
        entries.append(
            CatalogEntry(
                manifest=manifest,
                zip_path=zip_rel,
                zip_sha256=zip_sha,
                preview_path=preview_rel,
                preview_sha256=preview_sha,
                files=item["files"],
                advisories=advisories,
                source_url=source_url,
            )
        )

    dest_previews.mkdir(parents=True, exist_ok=True)
    for dest_path, canonical_png in canonical_previews:
        _atomic_write_bytes(dest_path, canonical_png, mode=0o644)

    index_payload = {
        "schema_version": 1,
        "apps": [entry.to_dict() for entry in entries],
    }
    _atomic_write_json(out_dir / "index.json", index_payload, mode=0o644)
    js_blob = json.dumps(index_payload, ensure_ascii=False).replace("</", "<\\/")
    _atomic_write_bytes(
        out_dir / "catalog-data.js",
        f"window.PIXER_HUB_CATALOG = {js_blob};\n".encode("utf-8"),
        mode=0o644,
    )

    if template_dir is not None and template_dir.is_dir():
        for src in sorted(template_dir.rglob("*")):
            if src.is_dir() or src.is_symlink():
                continue
            rel = src.relative_to(template_dir)
            if rel.parts[0] in ("apps", "previews") or rel.as_posix() in (
                "index.json",
                "catalog-data.js",
                "pack-manifest.json",
            ):
                continue
            dest = out_dir / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)

    pack_manifest_path.unlink(missing_ok=True)
    return entries


def build_catalog(
    apps_dir: Path,
    out_dir: Path,
    *,
    template_dir: Optional[Path] = None,
    previews_dir: Optional[Path] = None,
    repo_url: str = "",
    timeout: float = 60.0,
    stage: str = "all",
) -> list[CatalogEntry]:
    if stage not in BUILD_STAGES:
        raise HubError(f"invalid build stage {stage!r}; expected one of {', '.join(BUILD_STAGES)}")
    if stage in ("all", "pack"):
        _build_stage_pack(apps_dir, out_dir, repo_url=repo_url)
    if stage in ("all", "render"):
        _build_stage_render(out_dir, timeout=timeout)
    if stage in ("all", "assemble"):
        return _build_stage_assemble(out_dir, template_dir=template_dir, previews_dir=previews_dir)
    return []


def _find_entry(entries: Sequence[CatalogEntry], app_id: str) -> CatalogEntry:
    for entry in entries:
        if entry.manifest.id == app_id:
            return entry
    raise CatalogError(f"app {app_id!r} not found in catalog")


def fetch_preview(app_id: str, *, catalog_source: str) -> tuple[CatalogEntry, bytes]:
    entries, base_source = load_catalog(catalog_source)
    entry = _find_entry(entries, app_id)
    png_bytes = fetch_artifact(base_source, entry.preview_path, max_bytes=MAX_FILE_BYTES)
    actual_sha = _sha256_bytes(png_bytes)
    if actual_sha != entry.preview_sha256:
        raise SecurityError(
            f"preview sha256 mismatch for {app_id!r}: expected {entry.preview_sha256}, got {actual_sha}"
        )
    if not png_bytes.startswith(_PNG_MAGIC):
        raise SecurityError(f"preview for {app_id!r} is not a valid PNG")
    return entry, png_bytes


def install_app(
    app_id: str,
    *,
    catalog_source: str,
    paths: HubPaths,
    force: bool = False,
) -> InstalledApp:
    if not isinstance(app_id, str) or not _APP_ID_RE.fullmatch(app_id):
        raise HubError(f"invalid app id: {app_id!r}")
    entries, base_source = load_catalog(catalog_source)
    entry = _find_entry(entries, app_id)
    _check_min_pixertool(entry.manifest)

    app_root = paths.apps_dir / app_id
    if app_root.is_symlink():
        raise SecurityError(f"app directory must not be a symlink: {app_root}")
    install_dir = paths.app_install_dir(app_id, entry.zip_sha256)
    if install_dir.is_symlink():
        raise SecurityError(f"install directory must not be a symlink: {install_dir}")

    store = InstalledStore(paths.installed_index)
    existing = store.get(app_id)
    if (
        not force
        and existing is not None
        and existing.zip_sha256 == entry.zip_sha256
        and bool(existing.files)
        and install_dir.is_dir()
    ):
        return existing

    zip_bytes = fetch_artifact(base_source, entry.zip_path, max_bytes=MAX_ZIP_BYTES)
    verified_manifest: list[AppManifest] = []
    verified_advisories: list[tuple[str, ...]] = []

    def _verify_staged(staged_dir: Path) -> None:
        disk_manifest = load_manifest(staged_dir, expected_id=entry.manifest.id)
        if disk_manifest.to_dict() != entry.manifest.to_dict():
            raise SecurityError(
                f"catalog manifest disagrees with on-disk {MANIFEST_FILENAME} for {entry.manifest.id!r}"
            )
        entry_file, _ = disk_manifest.entry_parts()
        if entry_file not in entry.files:
            raise SecurityError(f"manifest entry file {entry_file!r} missing from archive for {entry.manifest.id!r}")
        _check_min_pixertool(disk_manifest)
        local_advisories = scan_python_advisories(staged_dir)
        merged_advisories = tuple(sorted(set(entry.advisories) | set(local_advisories)))
        verified_manifest.append(disk_manifest)
        verified_advisories.append(merged_advisories)

    safe_extract_zip(
        zip_bytes,
        entry.zip_sha256,
        entry.files,
        install_dir,
        verify_fn=_verify_staged,
        readonly=True,
    )

    disk_manifest = verified_manifest[0]
    record = InstalledApp(
        app_id=app_id,
        version=disk_manifest.version,
        zip_sha256=entry.zip_sha256,
        install_dir=install_dir,
        installed_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        advisories=verified_advisories[0],
        catalog_source=catalog_source,
        manifest=disk_manifest,
        files=entry.files,
    )
    store.put(record)

    if app_root.is_dir() and not app_root.is_symlink():
        resolved_app_root = app_root.resolve()
        for sibling in sorted(os.scandir(app_root), key=lambda e: e.name):
            if sibling.name == record.install_dir.name or sibling.name.startswith(".") or sibling.is_symlink():
                continue
            sibling_path = Path(sibling.path)
            if sibling_path.resolve().parent != resolved_app_root:
                continue
            if sibling.is_dir(follow_symlinks=False):
                with contextlib.suppress(OSError):
                    _rmtree_writable(sibling_path)
    return record


def remove_app(app_id: str, *, paths: HubPaths) -> bool:
    if not isinstance(app_id, str) or not _APP_ID_RE.fullmatch(app_id):
        raise HubError(f"invalid app id: {app_id!r}")
    app_root = paths.apps_dir / app_id
    if app_root.is_symlink():
        raise SecurityError(f"refusing to remove symlinked app directory: {app_root}")
    if app_root.exists():
        if app_root.resolve().parent != paths.apps_dir.resolve():
            raise SecurityError(f"refusing to remove path outside apps directory: {app_root}")

    store = InstalledStore(paths.installed_index)
    trust = TrustStore(paths.trust_file)
    removed_record = store.remove(app_id)
    revoked = trust.revoke(app_id)
    removed_files = False
    if app_root.exists():
        if app_root.is_dir():
            _rmtree_writable(app_root)
        else:
            app_root.unlink()
        removed_files = True
    return removed_record is not None or revoked or removed_files


def _format_trust_summary(installed: InstalledApp) -> str:
    files = sorted(
        p.relative_to(installed.install_dir).as_posix()
        for p in installed.install_dir.rglob("*")
        if p.is_file()
    )
    network = ", ".join(installed.manifest.network) if installed.manifest.network else "(none)"
    requires = ", ".join(installed.manifest.requires) if installed.manifest.requires else "(none)"
    advisories = ", ".join(installed.advisories) if installed.advisories else "(none)"
    lines = [
        f"Review before running community app: {installed.app_id} v{installed.version}",
        f"  Author:     {installed.manifest.author}",
        f"  SHA-256:    {installed.zip_sha256}",
        f"  Network:    {network}",
        f"  Requires:   {requires}",
        f"  Advisories: {advisories}",
        f"  Files ({len(files)}):  {', '.join(files)}",
        "  WARNING: Community apps execute Python code with your user account privileges.",
    ]
    return "\n".join(lines)


def ensure_trusted(
    installed: InstalledApp,
    trust_store: TrustStore,
    *,
    trust_sha256: Optional[str] = None,
    yes: bool = False,
    interactive: Optional[bool] = None,
    input_fn: Callable[[str], str] = input,
    out_stream: Optional[TextIO] = None,
) -> None:
    if trust_sha256 is not None:
        if trust_sha256.strip().lower() != installed.zip_sha256.lower():
            raise TrustError(
                f"--trust-sha256 mismatch for {installed.app_id!r}: "
                f"installed {installed.zip_sha256}, got {trust_sha256}"
            )
        if not trust_store.is_trusted(installed.app_id, installed.zip_sha256):
            trust_store.approve(installed.app_id, installed.zip_sha256, version=installed.version)
        return

    if trust_store.is_trusted(installed.app_id, installed.zip_sha256):
        return

    if yes:
        raise TrustError(
            f"app {installed.app_id!r} (sha256 {installed.zip_sha256}) is not trusted; "
            f"--yes only applies to an already-approved hash or with --trust-sha256 {installed.zip_sha256}"
        )

    is_tty = sys.stdin.isatty() if interactive is None else interactive
    if not is_tty:
        raise TrustError(
            f"app {installed.app_id!r} (sha256 {installed.zip_sha256}) is not trusted; "
            f"pass --trust-sha256 {installed.zip_sha256} or run interactively to approve"
        )

    stream = out_stream if out_stream is not None else sys.stderr
    stream.write(_format_trust_summary(installed) + "\n")
    stream.flush()
    answer = input_fn("Approve and run this app? [y/N]: ")
    if answer.strip().lower() in ("y", "yes"):
        trust_store.approve(installed.app_id, installed.zip_sha256, version=installed.version)
        return
    raise TrustError(f"execution of {installed.app_id!r} was not approved")


def _parse_set_overrides(items: Sequence[str]) -> dict[str, str]:
    overrides: dict[str, str] = {}
    for item in items:
        if "=" not in item:
            raise ManifestError(f"--set expects KEY=VALUE, got {item!r}")
        key, value = item.split("=", 1)
        if not key:
            raise ManifestError(f"--set key must not be empty: {item!r}")
        overrides[key] = value
    return overrides


def _reject_newlines(value: str, *, label: str) -> None:
    if "\n" in value or "\r" in value:
        raise HubError(f"{label} must not contain newlines")


def _check_frame_port(port: int) -> None:
    if not _is_int(port) or not 1 <= port <= 65535:
        raise HubError("port must be an integer between 1 and 65535")


def _default_cron_schedule(refresh_minutes: Optional[int]) -> str:
    if refresh_minutes is None or refresh_minutes == 60:
        return "0 * * * *"
    if 1 <= refresh_minutes < 60 and 60 % refresh_minutes == 0:
        return f"*/{refresh_minutes} * * * *"
    if refresh_minutes == 1440:
        return "0 0 * * *"
    if 60 < refresh_minutes < 1440 and refresh_minutes % 60 == 0:
        hours = refresh_minutes // 60
        if 24 % hours == 0:
            return f"0 */{hours} * * *"
    raise HubError(
        f"refresh_minutes={refresh_minutes} cannot be represented accurately as a single cron expression; "
        "pass --schedule explicitly"
    )


def format_cron_line(
    installed: InstalledApp,
    *,
    host: str,
    firmware: str = "partial",
    port: int = 6000,
    schedule: Optional[str] = None,
    set_overrides: Sequence[str] = (),
    clean: bool = False,
    flash: bool = True,
    multi_region: bool = False,
) -> str:
    if firmware not in FIRMWARE:
        raise HubError(f"firmware must be one of {', '.join(FIRMWARE)}")
    _check_frame_port(port)
    _reject_newlines(host, label="--host")
    if schedule is not None:
        _reject_newlines(schedule, label="--schedule")
        cron_expr = schedule.strip()
        if not cron_expr:
            raise HubError("--schedule must not be empty")
    else:
        cron_expr = _default_cron_schedule(installed.manifest.refresh_minutes)

    env_prefixes: list[str] = []
    for env_key in ("PIXER_HUB_HOME", "PIXER_HUB_CONFIG"):
        env_val = os.environ.get(env_key, "").strip()
        if env_val:
            _reject_newlines(env_val, label=env_key)
            env_prefixes.append(f"{env_key}={shlex.quote(env_val)}")

    parts = [
        sys.executable,
        "-m",
        "pixer.hub",
        "run",
        installed.app_id,
        "--host",
        host,
        "--firmware",
        firmware,
        "--trust-sha256",
        installed.zip_sha256,
    ]
    if port != 6000:
        parts.extend(["--port", str(port)])
    for item in set_overrides:
        _reject_newlines(item, label="--set")
        parts.extend(["--set", item])
    if clean:
        parts.append("--clean")
    if not flash:
        parts.append("--no-flash")
    if multi_region:
        parts.append("--multi-region")
    cmd_tokens = env_prefixes + [shlex.quote(part) for part in parts]
    cmd = " ".join(cmd_tokens).replace("%", r"\%")
    return f"{cron_expr} {cmd}"


def _verify_installed_integrity(installed: InstalledApp, paths: HubPaths) -> None:
    if not _APP_ID_RE.fullmatch(installed.app_id):
        raise SecurityError(f"invalid installed app id: {installed.app_id!r}")
    app_root = paths.apps_dir / installed.app_id
    if app_root.is_symlink():
        raise SecurityError(f"installed app root must not be a symlink: {app_root}")
    app_dir = installed.install_dir
    if app_dir.is_symlink():
        raise SecurityError(f"installed app directory must not be a symlink: {app_dir}")
    if not app_dir.exists() or not app_dir.is_dir():
        raise HubError(f"installed files for {installed.app_id!r} are missing at {app_dir}")

    apps_root = paths.apps_dir.resolve()
    resolved_dir = app_dir.resolve()
    if resolved_dir == apps_root or apps_root not in resolved_dir.parents:
        raise SecurityError(f"installed app directory escapes apps_dir: {app_dir}")

    if not installed.files:
        raise SecurityError(
            f"installed record for {installed.app_id!r} is missing file integrity hashes; reinstall the app"
        )

    actual_files: dict[str, str] = {}

    def _walk(current: Path, rel_prefix: str) -> None:
        entries = sorted(os.scandir(current), key=lambda e: e.name)
        for entry in entries:
            rel = f"{rel_prefix}/{entry.name}" if rel_prefix else entry.name
            if entry.is_symlink():
                raise SecurityError(f"symlink found in installed app {installed.app_id!r}: {rel!r}")
            st = entry.stat(follow_symlinks=False)
            if stat.S_ISDIR(st.st_mode):
                if entry.name == "__pycache__":
                    raise SecurityError(f"unexpected __pycache__ directory in installed app {installed.app_id!r}")
                _walk(Path(entry.path), rel)
            elif stat.S_ISREG(st.st_mode):
                if st.st_size > MAX_FILE_BYTES:
                    raise SecurityError(f"installed file {rel!r} exceeds MAX_FILE_BYTES")
                data = Path(entry.path).read_bytes()
                actual_files[rel] = _sha256_bytes(data)
            else:
                raise SecurityError(f"non-regular file found in installed app {installed.app_id!r}: {rel!r}")

    _walk(app_dir, "")

    expected_files = {k: v.lower() for k, v in installed.files.items()}
    extra = set(actual_files.keys()) - set(expected_files.keys())
    if extra:
        raise SecurityError(
            f"unexpected file(s) in installed app {installed.app_id!r}: {', '.join(sorted(extra))}"
        )
    missing = set(expected_files.keys()) - set(actual_files.keys())
    if missing:
        raise SecurityError(
            f"missing file(s) in installed app {installed.app_id!r}: {', '.join(sorted(missing))}"
        )
    for rel_path, expected_digest in sorted(expected_files.items()):
        if actual_files[rel_path] != expected_digest:
            raise SecurityError(
                f"integrity check failed for {rel_path!r} in installed app {installed.app_id!r}"
            )

    disk_manifest = load_manifest(app_dir, expected_id=installed.app_id)
    if disk_manifest.to_dict() != installed.manifest.to_dict():
        raise SecurityError(
            f"on-disk {MANIFEST_FILENAME} disagrees with installed manifest for {installed.app_id!r}"
        )


def run_installed_app(
    app_id: str,
    *,
    paths: HubPaths,
    sim_dir: Optional[Path] = None,
    host: Optional[str] = None,
    port: int = 6000,
    firmware: str = "partial",
    config_overrides: Optional[Mapping[str, str]] = None,
    every: Optional[float] = None,
    clean: bool = False,
    flash: bool = True,
    multi_region: bool = False,
    trust_sha256: Optional[str] = None,
    yes: bool = False,
    timeout: float = 60.0,
    interactive: Optional[bool] = None,
    input_fn: Callable[[str], str] = input,
    out_stream: Optional[TextIO] = None,
) -> list[str]:
    if sim_dir is None and not host:
        raise HubError("specify --sim-dir DIR or --host IP")
    if sim_dir is not None and host:
        raise HubError("specify either --sim-dir or --host, not both")
    if host is not None:
        _check_frame_port(port)
    if firmware not in FIRMWARE:
        raise HubError(f"firmware must be one of {', '.join(FIRMWARE)}")
    if every is not None and (not math.isfinite(every) or every <= 0):
        raise HubError("--every must be a positive number of seconds")

    store = InstalledStore(paths.installed_index)
    installed = store.get(app_id)
    if installed is None:
        raise HubError(f"app {app_id!r} is not installed; run 'pixer-hub install {app_id}' first")

    _check_min_pixertool(installed.manifest)
    _verify_installed_integrity(installed, paths)

    trust_store = TrustStore(paths.trust_file)
    ensure_trusted(
        installed,
        trust_store,
        trust_sha256=trust_sha256,
        yes=yes,
        interactive=interactive,
        input_fn=input_fn,
        out_stream=out_stream,
    )

    if "pillow" in installed.manifest.requires and not has_pillow():
        raise HubError(f"app {app_id!r} requires Pillow; install it with 'pip install Pillow'")

    data_dir = paths.app_data_dir(app_id)
    data_dir.mkdir(parents=True, exist_ok=True)
    results: list[str] = []

    if sim_dir is not None:
        prev_frame: Optional[bytes] = None
        with SimRenderer(sim_dir, firmware=firmware) as renderer:
            while True:
                _verify_installed_integrity(installed, paths)
                packed = run_app_render(
                    installed.install_dir,
                    installed.manifest,
                    config_overrides=config_overrides,
                    preview=False,
                    data_dir=data_dir,
                    timeout=timeout,
                )
                if multi_region:
                    update = pixer.plan(prev_frame, packed, firmware, clean, flash=flash)
                    for part in pixer._region_updates(prev_frame, packed, firmware, update):
                        if part.kind != "none":
                            res = renderer.FlushPartial(packed, part.region) if part.region else renderer.FlushFull(packed)
                            results.append(str(res.output_path))
                else:
                    box = changed_box(prev_frame, packed) if prev_frame is not None and not clean else None
                    res = renderer.FlushPartial(packed, box) if box is not None else renderer.FlushFull(packed)
                    results.append(str(res.output_path))
                prev_frame = packed
                if every is None:
                    break
                time.sleep(every)
        return results

    assert host is not None
    frame = Pixer(host, port=port, firmware=firmware)
    retry_delay = 0.0
    while True:
        _verify_installed_integrity(installed, paths)
        packed = run_app_render(
            installed.install_dir,
            installed.manifest,
            config_overrides=config_overrides,
            preview=False,
            data_dir=data_dir,
            timeout=timeout,
        )
        try:
            if retry_delay:
                # A failed connection may leave a cache that no longer matches the panel.
                update = pixer.plan(None, packed, firmware, clean, flash=flash)
                assert update.waveform is not None
                updates = (frame.send(packed, waveform=update.waveform),)
            elif multi_region:
                updates = frame.show_regions(packed, clean=clean, flash=flash)
            else:
                updates = (frame.show(packed, clean=clean, flash=flash),)
        except _pixer.RetryableNetworkError as exc:
            if every is None:
                raise
            retry_delay = max(every, 1.0, min(2 * retry_delay, 60.0))
            cause = exc.__cause__ or exc
            reason = str(cause).partition("\n")[0].rstrip(".") or type(cause).__name__
            if isinstance(exc, _pixer.ConnectTimeout):
                reason = "connection timed out"
            print(f"pixer-hub: {host}:{port}: {reason}. Retrying in {retry_delay:g}s.", file=sys.stderr)
            time.sleep(retry_delay)
            continue
        if every is not None:
            if retry_delay:
                print(f"pixer-hub: {host}:{port}: connection restored, full frame acknowledged.", file=sys.stderr)
            retry_delay = 0.0
            time.sleep(every)
            continue
        for update in updates:
            line = f"{update.kind}:{update.sent}"
            if multi_region and update.region:
                x, y, w, h = update.region
                line += f" x={x} y={y} w={w} h={h}"
            results.append(line)
        return results


def _search_entries(entries: Sequence[CatalogEntry], query: str) -> list[CatalogEntry]:
    needle = query.strip().lower()
    if not needle:
        return list(entries)
    matched: list[CatalogEntry] = []
    for entry in entries:
        m = entry.manifest
        haystack = " ".join([m.id, m.name, m.summary, m.description, m.author, " ".join(m.tags)]).lower()
        if needle in haystack:
            matched.append(entry)
    return matched


def build_parser() -> argparse.ArgumentParser:
    catalog_parent = argparse.ArgumentParser(add_help=False)
    catalog_parent.add_argument(
        "--catalog",
        default=argparse.SUPPRESS,
        help="Catalog URL, local index.json path, or local site directory",
    )

    parser = argparse.ArgumentParser(
        prog="pixer-hub",
        description="Pixer Community Hub: discover, verify, install, and run e-paper apps.",
    )
    parser.add_argument(
        "--catalog",
        default=None,
        help="Catalog URL, local index.json path, or local site directory",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_new = sub.add_parser("new", help="Scaffold a new Pixer Hub app")
    p_new.add_argument("id", help="App identifier (lowercase letters, digits, hyphens)")
    p_new.add_argument("--dir", dest="parent_dir", default="hub/apps", help="Parent directory for apps")
    p_new.add_argument("--name", default=None, help="Human-readable app name")
    p_new.add_argument("--author", default="Pixer Community", help="Author name")

    p_check = sub.add_parser("check", help="Validate and offline-preview one or all apps")
    p_check.add_argument("target", nargs="?", default=None, help="App directory (or apps root with --all)")
    p_check.add_argument("--all", action="store_true", help="Check all subdirectories under target (default hub/apps)")
    p_check.add_argument("--out-png", default=None, help="Write preview PNG for single-app check")
    p_check.add_argument("--timeout", type=float, default=60.0, help="Render timeout in seconds")

    p_build = sub.add_parser("build", help="Validate all apps and build static catalog site")
    p_build.add_argument("--apps-dir", default="hub/apps", help="Directory containing app folders")
    p_build.add_argument("--out-dir", default="hub/site", help="Output directory for static catalog")
    p_build.add_argument("--template-dir", default="hub/template", help="Optional static site template directory")
    p_build.add_argument(
        "--previews-dir",
        default=None,
        help="Optional untrusted previews input directory for --stage assemble (defaults to <out-dir>/previews)",
    )
    p_build.add_argument("--repo-url", default="", help="GitHub repository URL for source links")
    p_build.add_argument("--timeout", type=float, default=60.0, help="Per-app render timeout in seconds")
    p_build.add_argument(
        "--stage",
        choices=BUILD_STAGES,
        default="all",
        help="Build stage: all (default), pack (no code exec), render (isolated previews), assemble (no code exec)",
    )

    p_list = sub.add_parser("list", parents=[catalog_parent], help="List apps in the catalog")
    p_list.add_argument("--tag", default=None, help="Filter by tag")
    p_list.add_argument("--offline-only", action="store_true", help="Only show apps with no network access")
    p_list.add_argument("--no-pillow", action="store_true", help="Only show zero-dependency apps")
    p_list.add_argument("--json", dest="as_json", action="store_true", help="Emit JSON output")

    p_search = sub.add_parser("search", parents=[catalog_parent], help="Search catalog apps")
    p_search.add_argument("query", help="Search text")
    p_search.add_argument("--json", dest="as_json", action="store_true", help="Emit JSON output")

    p_info = sub.add_parser("info", parents=[catalog_parent], help="Show full app details")
    p_info.add_argument("id", help="App identifier")
    p_info.add_argument("--json", dest="as_json", action="store_true", help="Emit JSON output")

    p_preview = sub.add_parser("preview", parents=[catalog_parent], help="Fetch or display static preview PNG (zero code execution)")
    p_preview.add_argument("id", help="App identifier")
    p_preview.add_argument("-o", "--out", dest="out_path", default=None, help="Save preview PNG to path")
    p_preview.add_argument("--host", default=None, help="Upload preview PNG directly to Pixer frame IP")
    p_preview.add_argument("--port", type=_pixer.tcp_port, default=6000, help="Pixer frame TCP port")
    p_preview.add_argument("--firmware", choices=FIRMWARE, default="partial", help="Frame firmware mode")

    p_install = sub.add_parser("install", parents=[catalog_parent], help="Download and verify an app without running it")
    p_install.add_argument("id", help="App identifier")
    p_install.add_argument("--force", action="store_true", help="Reinstall even if already at same hash")

    p_installed = sub.add_parser("installed", help="List installed apps and trust status")
    p_installed.add_argument("--json", dest="as_json", action="store_true", help="Emit JSON output")

    p_remove = sub.add_parser("remove", help="Remove an installed app and revoke its trust")
    p_remove.add_argument("id", help="App identifier")

    p_run = sub.add_parser("run", help="Run an installed app after hash trust verification")
    p_run.add_argument("id", help="Installed app identifier")
    p_run.add_argument("--sim-dir", default=None, help="Write simulated frame PNGs to directory")
    p_run.add_argument("--host", default=None, help="Pixer frame IP address")
    p_run.add_argument("--port", type=_pixer.tcp_port, default=6000, help="Pixer frame TCP port")
    p_run.add_argument("--firmware", choices=FIRMWARE, default="partial", help="Frame firmware mode")
    p_run.add_argument("--set", dest="set_overrides", action="append", default=[], help="Config override KEY=VALUE")
    p_run.add_argument("--every", type=float, default=None,
                       help="Repeat every N seconds. Retry temporary network failures with exponential backoff.")
    p_run.add_argument("--clean", action="store_true", help="Use stock clean redraw")
    p_run.add_argument("--multi-region", action="store_true", help="Send separate changed rectangles on partial firmware")
    flash_group = p_run.add_mutually_exclusive_group()
    flash_group.add_argument("--flash", dest="flash", action="store_true", default=True, help="Allow flashing refresh when needed")
    flash_group.add_argument("--no-flash", dest="flash", action="store_false", help="Prefer flash-free updates")
    p_run.add_argument("--trust-sha256", default=None, help="Approve exact zip SHA-256 non-interactively")
    p_run.add_argument("--yes", action="store_true", help="Skip prompt only if hash is already trusted or matches --trust-sha256")
    p_run.add_argument("--timeout", type=float, default=60.0, help="Render timeout in seconds")

    p_cron = sub.add_parser("cron", help="Print a ready-to-paste crontab entry for an installed app")
    p_cron.add_argument("id", help="Installed app identifier")
    p_cron.add_argument("--host", required=True, help="Pixer frame IP address")
    p_cron.add_argument("--port", type=_pixer.tcp_port, default=6000, help="Pixer frame TCP port")
    p_cron.add_argument("--firmware", choices=FIRMWARE, default="partial", help="Frame firmware mode")
    p_cron.add_argument("--schedule", default=None, help='Cron schedule expression (e.g. "0 * * * *")')
    p_cron.add_argument("--set", dest="set_overrides", action="append", default=[], help="Config override KEY=VALUE")
    p_cron.add_argument("--clean", action="store_true", help="Include --clean flag")
    p_cron.add_argument("--multi-region", action="store_true", help="Include --multi-region flag")
    cron_flash = p_cron.add_mutually_exclusive_group()
    cron_flash.add_argument("--flash", dest="flash", action="store_true", default=True)
    cron_flash.add_argument("--no-flash", dest="flash", action="store_false")

    return parser


def _print_catalog_table(entries: Sequence[CatalogEntry], out: TextIO) -> None:
    if not entries:
        out.write("No apps found.\n")
        return
    for entry in entries:
        m = entry.manifest
        flags: list[str] = []
        if not m.network:
            flags.append("offline")
        if "pillow" in m.requires:
            flags.append("pillow")
        flag_str = f" [{' '.join(flags)}]" if flags else ""
        out.write(f"{m.id:24s} v{m.version:8s} {m.summary}{flag_str}\n")


def main(argv: Optional[Sequence[str]] = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    if len(raw_argv) == 2 and raw_argv[0] == "--_worker":
        return _run_worker(Path(raw_argv[1]))

    parser = build_parser()
    args = parser.parse_args(raw_argv)
    paths = HubPaths.from_env()
    catalog_arg = getattr(args, "catalog", None)

    try:
        if args.command == "new":
            app_dir = scaffold_app(
                args.id,
                parent_dir=Path(args.parent_dir),
                name=args.name,
                author=args.author,
            )
            sys.stdout.write(f"Created {app_dir}\n")
            return 0

        if args.command == "check":
            if args.all:
                root = Path(args.target or "hub/apps")
                if not root.is_dir():
                    raise HubError(f"apps directory does not exist: {root}")
                targets = sorted(
                    (p for p in root.iterdir() if p.is_dir() and not p.name.startswith(".")),
                    key=lambda p: p.name,
                )
                if not targets:
                    raise HubError(f"no app directories found under {root}")
                failed = 0
                for target in targets:
                    report = check_app(target, expected_id=target.name, timeout=args.timeout)
                    status = "OK" if report.ok else "FAIL"
                    adv = f" advisories={list(report.advisories)}" if report.advisories else ""
                    sys.stdout.write(f"[{status}] {report.app_id} {report.version}{adv}\n")
                    for err in report.errors:
                        sys.stderr.write(f"  ERROR ({report.app_id}): {err}\n")
                    if not report.ok:
                        failed += 1
                return 1 if failed else 0

            if not args.target:
                raise HubError("provide an app directory or pass --all")
            target = Path(args.target)
            expected = target.name if target.is_symlink() else target.resolve().name
            report = check_app(target, expected_id=expected, timeout=args.timeout)
            if report.ok:
                if args.out_png and report.preview_png is not None:
                    out_png = Path(args.out_png)
                    out_png.parent.mkdir(parents=True, exist_ok=True)
                    out_png.write_bytes(report.preview_png)
                adv = f" advisories={list(report.advisories)}" if report.advisories else ""
                sys.stdout.write(f"[OK] {report.app_id} v{report.version} ({len(report.file_hashes)} files){adv}\n")
                return 0
            for err in report.errors:
                sys.stderr.write(f"ERROR: {err}\n")
            return 1

        if args.command == "build":
            template_dir = Path(args.template_dir) if args.template_dir else None
            previews_dir = Path(args.previews_dir) if args.previews_dir else None
            entries = build_catalog(
                Path(args.apps_dir),
                Path(args.out_dir),
                template_dir=template_dir,
                previews_dir=previews_dir,
                repo_url=args.repo_url,
                timeout=args.timeout,
                stage=args.stage,
            )
            if args.stage == "pack":
                sys.stdout.write(f"Packed apps in {args.out_dir}\n")
            elif args.stage == "render":
                sys.stdout.write(f"Rendered previews in {args.out_dir}\n")
            else:
                sys.stdout.write(f"Built catalog with {len(entries)} app(s) in {args.out_dir}\n")
            return 0

        if args.command == "list":
            entries, _ = load_catalog(resolve_catalog_source(catalog_arg))
            if args.tag:
                wanted = args.tag.lower()
                entries = [e for e in entries if wanted in e.manifest.tags]
            if args.offline_only:
                entries = [e for e in entries if not e.manifest.network]
            if args.no_pillow:
                entries = [e for e in entries if "pillow" not in e.manifest.requires]
            if args.as_json:
                sys.stdout.write(json.dumps([e.to_dict() for e in entries], indent=2) + "\n")
            else:
                _print_catalog_table(entries, sys.stdout)
            return 0

        if args.command == "search":
            entries, _ = load_catalog(resolve_catalog_source(catalog_arg))
            matched = _search_entries(entries, args.query)
            if args.as_json:
                sys.stdout.write(json.dumps([e.to_dict() for e in matched], indent=2) + "\n")
            else:
                _print_catalog_table(matched, sys.stdout)
            return 0

        if args.command == "info":
            entries, _ = load_catalog(resolve_catalog_source(catalog_arg))
            entry = _find_entry(entries, args.id)
            installed = InstalledStore(paths.installed_index).get(args.id)
            trusted = TrustStore(paths.trust_file).is_trusted(args.id, installed.zip_sha256) if installed else False
            if args.as_json:
                payload = entry.to_dict()
                payload["installed"] = installed.to_dict() if installed else None
                payload["trusted"] = trusted
                sys.stdout.write(json.dumps(payload, indent=2) + "\n")
                return 0
            m = entry.manifest
            sys.stdout.write(f"{m.name} ({m.id}) v{m.version}\n")
            sys.stdout.write(f"Summary:     {m.summary}\n")
            if m.description:
                sys.stdout.write(f"Description: {m.description}\n")
            sys.stdout.write(f"Author:      {m.author}\n")
            sys.stdout.write(f"License:     {m.license}\n")
            sys.stdout.write(f"Orientation: {m.orientation}\n")
            sys.stdout.write(f"Tags:        {', '.join(m.tags)}\n")
            sys.stdout.write(f"Requires:    {', '.join(m.requires) if m.requires else '(none)'}\n")
            sys.stdout.write(f"Network:     {', '.join(m.network) if m.network else '(offline)'}\n")
            sys.stdout.write(f"Advisories:  {', '.join(entry.advisories) if entry.advisories else '(none)'}\n")
            sys.stdout.write(f"Zip SHA-256: {entry.zip_sha256}\n")
            if m.config:
                sys.stdout.write("Config:\n")
                for field in m.config:
                    sys.stdout.write(f"  - {field.name} ({field.field_type}, default={field.default!r}): {field.help_text}\n")
            if installed:
                sys.stdout.write(f"Installed:   v{installed.version} (trusted={trusted})\n")
            else:
                sys.stdout.write("Installed:   no\n")
            return 0

        if args.command == "preview":
            if not args.out_path and not args.host:
                raise HubError("specify -o PATH and/or --host IP")
            _, png_bytes = fetch_preview(args.id, catalog_source=resolve_catalog_source(catalog_arg))
            if args.out_path:
                out_file = Path(args.out_path)
                out_file.parent.mkdir(parents=True, exist_ok=True)
                out_file.write_bytes(png_bytes)
                sys.stdout.write(f"Saved preview to {out_file}\n")
            if args.host:
                frame = Pixer(args.host, port=args.port, firmware=args.firmware)
                update = frame.show(png_bytes)
                sys.stdout.write(f"Uploaded preview to {args.host}:{args.port} ({update.kind}, {update.sent} bytes)\n")
            return 0

        if args.command == "install":
            record = install_app(
                args.id,
                catalog_source=resolve_catalog_source(catalog_arg),
                paths=paths,
                force=args.force,
            )
            sys.stdout.write(f"Installed {record.app_id} v{record.version} (sha256 {record.zip_sha256})\n")
            return 0

        if args.command == "installed":
            records = InstalledStore(paths.installed_index).list_all()
            trust = TrustStore(paths.trust_file)
            if args.as_json:
                payload = [
                    {**rec.to_dict(), "trusted": trust.is_trusted(rec.app_id, rec.zip_sha256)}
                    for rec in records
                ]
                sys.stdout.write(json.dumps(payload, indent=2) + "\n")
                return 0
            if not records:
                sys.stdout.write("No apps installed.\n")
                return 0
            for rec in records:
                trusted = "trusted" if trust.is_trusted(rec.app_id, rec.zip_sha256) else "untrusted"
                sys.stdout.write(f"{rec.app_id:24s} v{rec.version:8s} {rec.zip_sha256[:12]}  [{trusted}]\n")
            return 0

        if args.command == "remove":
            removed = remove_app(args.id, paths=paths)
            if not removed:
                sys.stderr.write(f"App {args.id!r} is not installed.\n")
                return 1
            sys.stdout.write(f"Removed {args.id}\n")
            return 0

        if args.command == "run":
            overrides = _parse_set_overrides(args.set_overrides)
            outputs = run_installed_app(
                args.id,
                paths=paths,
                sim_dir=Path(args.sim_dir) if args.sim_dir else None,
                host=args.host,
                port=args.port,
                firmware=args.firmware,
                config_overrides=overrides,
                every=args.every,
                clean=args.clean,
                flash=args.flash,
                multi_region=args.multi_region,
                trust_sha256=args.trust_sha256,
                yes=args.yes,
                timeout=args.timeout,
            )
            for item in outputs:
                sys.stdout.write(f"{item}\n")
            return 0

        if args.command == "cron":
            installed = InstalledStore(paths.installed_index).get(args.id)
            if installed is None:
                raise HubError(f"app {args.id!r} is not installed; run 'pixer-hub install {args.id}' first")
            _parse_set_overrides(args.set_overrides)
            line = format_cron_line(
                installed,
                host=args.host,
                firmware=args.firmware,
                port=args.port,
                schedule=args.schedule,
                set_overrides=args.set_overrides,
                clean=args.clean,
                flash=args.flash,
                multi_region=args.multi_region,
            )
            sys.stdout.write(line + "\n")
            return 0

        raise HubError(f"unknown command: {args.command}")
    except (HubError, PixerError, OSError, ValueError) as exc:
        sys.stderr.write(f"pixer-hub: {exc}\n")
        return 1
    except KeyboardInterrupt:  # how a run with --every is stopped
        sys.stderr.write("\npixer-hub: stopped\n")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
