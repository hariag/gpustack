import hashlib
import json
from contextlib import contextmanager
from copy import copy
import tarfile
import tempfile
import logging
import os
from pathlib import Path
import shutil
import stat
import time
from typing import Optional, Dict
import zipfile
import requests

from tokenflash.third_party import (
    BUILTIN_FASTFETCH_VERSION,
    BUILTIN_GGUF_PARSER_VERSION,
    resolve_tools,
    tool_paths,
    tools_root,
    validate_tools,
)
from tokenflash.utils import platform

logger = logging.getLogger(__name__)


class ToolsManager:
    """
    ToolsManager is responsible for managing prebuilt binary tools including the following:
    - `fastfetch`
    - `gguf-parser`

    """

    def __init__(
        self,
        tools_download_base_url: str = None,
        data_dir: Optional[str] = None,
        bin_dir: Optional[str] = None,
        pipx_path: Optional[str] = None,
        system: Optional[str] = None,
        arch: Optional[str] = None,
    ):
        self._os = system or platform.system()
        self._arch = arch or platform.arch()
        self._cache = tools_root() / "bin"
        self.third_party_bin_path = resolve_tools(self._os, self._arch)
        self._bundled = self.third_party_bin_path != self._cache
        self.versions_file = self.third_party_bin_path / "versions.json"
        self._current_tools_version = {}
        if self.versions_file.is_file():
            try:
                self._current_tools_version = json.loads(
                    self.versions_file.read_text(encoding="utf-8")
                )
            except (OSError, ValueError) as exc:
                logger.warning("Failed to load versions.json: %s", exc)

        self._download_base_url = tools_download_base_url
        self._data_dir = data_dir
        self._bin_dir = bin_dir
        self._pipx_path = pipx_path

        # Initialize backend dependency manager
        self._dependency_manager = None

    def init_dependency_manager(
        self, backend: str, version: str, model_env: Dict[str, str]
    ):
        """
        Init dependency_manager for custom backend version and dependencies.
        No need for other scenarios.
        """
        from tokenflash.worker.backend_dependency_manager import (
            BackendDependencyManager,
        )

        self._dependency_manager = BackendDependencyManager(
            backend=backend, version=version, model_env=model_env
        )

    def prepare_tools(self):
        """
        Prepare prebuilt binary tools.
        """
        logger.debug("Preparing dependency tools")
        logger.debug(f"OS: {self._os}, Arch: {self._arch}")
        if self._bundled:
            self._current_tools_version = self._validate_tools()
            return
        self.download_gguf_parser()
        self.download_fastfetch()
        self._current_tools_version = self._validate_tools()

    def _validate_tools(self):
        return validate_tools(
            self.third_party_bin_path, self._os, self._arch, bundled=self._bundled
        )

    @contextmanager
    def _stage_tools(self):
        """Publish only after all artifacts are present. Keep a working cache on error."""
        root = self._cache
        root.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root.parent) as directory:
            staged = copy(self)
            staged._bundled = False
            staged.third_party_bin_path = Path(directory) / "bin"
            staged.third_party_bin_path.mkdir()
            staged.versions_file = staged.third_party_bin_path / "versions.json"
            staged._current_tools_version = {}
            yield staged
            versions = staged._validate_tools()
            previous = Path(directory) / "previous"
            if root.exists():
                root.replace(previous)
            try:
                staged.third_party_bin_path.replace(root)
            except OSError:
                if previous.exists():
                    previous.replace(root)
                raise
            self._bundled = False
            self.third_party_bin_path = root
            self.versions_file = root / "versions.json"
            self._current_tools_version = versions

    def refresh_tools(self):
        """The CLI may run on a disconnected host with a preloaded cache."""
        if not self._download_base_url:
            if not self._bundled and (self._os, self._arch) != (
                platform.system(),
                platform.arch(),
            ):
                raise ValueError("Cross-platform downloads require a tool mirror.")
            try:
                self._current_tools_version = self._validate_tools()
            except ValueError as exc:
                raise ValueError(
                    f"{exc} Use --load-archive or TOKENFLASH_TOOLS_DOWNLOAD_BASE_URL."
                ) from exc
            return
        with self._stage_tools() as staged:
            staged.prepare_tools()
            # A mirror carries the same release payloads as the installed package.
            # Keep their checksums and notices when exporting the refreshed pair.
            for name in ("tools.json", "LICENSE-fastfetch", "LICENSE-gguf-parser"):
                source = self._release_dir / name
                if source.is_file():
                    shutil.copyfile(source, staged.third_party_bin_path / name)

    @property
    def _release_dir(self) -> Path:
        if self._os not in {"linux", "windows", "darwin"} or self._arch not in {
            "amd64",
            "arm64",
        }:
            raise ValueError(f"Unsupported platform: {self._os} {self._arch}")
        return tools_root() / "bundled" / f"{self._os}-{self._arch}"

    def _verify_download(self, name: str, path: Path):
        try:
            metadata = json.loads((self._release_dir / "tools.json").read_bytes())
            expected = metadata["sources"][name]["sha256"]
        except (OSError, KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"Missing release checksum for {name}.") from exc
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(f"Release checksum mismatch for {name}.")

    def save_archive(self, archive_path: str):
        """
        Save all downloaded tools as a tar archive.
        """
        self._validate_tools()
        archive_path = Path(archive_path)
        if archive_path.resolve().is_relative_to(self.third_party_bin_path.resolve()):
            raise ValueError("Export tools outside the installed tools directory.")
        archive_path.parent.mkdir(parents=True, exist_ok=True)
        with tarfile.open(archive_path, "w:gz") as archive:
            for name in self._archive_members():
                path = self.third_party_bin_path / name
                if path.is_file():
                    archive.add(path, arcname=name, recursive=False)

    def _archive_members(self):
        # Only known tool files are eligible. Never export the surrounding cache.
        return [
            "versions.json",
            "tools.json",
            "LICENSE-fastfetch",
            "LICENSE-gguf-parser",
            *(item.as_posix() for item in tool_paths(self._os).values()),
        ]

    def load_archive(self, archive_path: str):
        """
        Load downloaded tools from a tar archive.
        """
        if not os.path.isfile(archive_path):
            raise FileNotFoundError(f"Archive file not found: {archive_path}")

        logger.info("Loading dependency tools from %s", archive_path)
        with self._stage_tools() as staged:
            # Exported tools are plain files under the two tool directories.
            # Extract only those files, including on Python 3.11.
            required = set(self._archive_members())
            with tarfile.open(archive_path, "r:*") as archive:
                for member in archive:
                    name = Path(member.name).as_posix()
                    if name not in required or not member.isfile():
                        continue
                    target = staged.third_party_bin_path / name
                    target.parent.mkdir(exist_ok=True)
                    with archive.extractfile(member) as src, target.open("xb") as dst:
                        shutil.copyfileobj(src, dst)
                    if "/" in name:
                        target.chmod(0o755)
                    required.remove(name)

    def download_gguf_parser(self):
        version = BUILTIN_GGUF_PARSER_VERSION
        gguf_parser_dir = self.third_party_bin_path.joinpath("gguf-parser")
        os.makedirs(gguf_parser_dir, exist_ok=True)

        file_name = "gguf-parser"
        suffix = ""
        if self._os == "windows":
            suffix = ".exe"
            file_name += suffix
        target_file = gguf_parser_dir.joinpath(file_name)
        if (
            os.path.isfile(target_file)
            and self._current_tools_version.get(file_name) == version
        ):
            logger.debug(f"{file_name} already exists, skipping download")
            return

        platform_name = self._get_gguf_parser_platform_name()
        url_path = f"hariag/gguf-parser-go/releases/download/{version}-tokenflash.1/gguf-parser-{platform_name}{suffix}"

        logger.info(f"Downloading gguf-parser-{platform_name} '{version}'")
        self._download_file(url_path, target_file)
        self._verify_download(file_name, target_file)

        if self._os != "windows":
            st = os.stat(target_file)
            os.chmod(target_file, st.st_mode | stat.S_IEXEC)

        # Update versions.json
        self._update_versions_file(file_name, version)

    def _get_gguf_parser_platform_name(self) -> str:
        return self._release_dir.name

    def download_fastfetch(self):
        version = BUILTIN_FASTFETCH_VERSION
        fastfetch_dir = self.third_party_bin_path.joinpath("fastfetch")
        fastfetch_tmp_dir = fastfetch_dir.joinpath("tmp")

        platform_name = self._get_fastfetch_platform_name()

        file_name = "fastfetch"
        if self._os == "windows":
            file_name += ".exe"
        target_file = os.path.join(fastfetch_dir, file_name)
        if (
            os.path.isfile(target_file)
            and self._current_tools_version.get(file_name) == version
        ):
            logger.debug(f"{file_name} already exists, skipping download")
            return

        logger.info(f"Downloading fastfetch-{platform_name} '{version}'")

        tmp_file = os.path.join(fastfetch_tmp_dir, f"fastfetch-{platform_name}.zip")
        if os.path.exists(fastfetch_tmp_dir):
            shutil.rmtree(fastfetch_tmp_dir)
        os.makedirs(fastfetch_tmp_dir, exist_ok=True)

        url_path = f"hariag/fastfetch/releases/download/{version}-tokenflash.1/fastfetch-{platform_name}.zip"

        self._download_file(url_path, tmp_file)
        self._verify_download(file_name, Path(tmp_file))
        member = (
            "fastfetch.exe"
            if self._os == "windows"
            else f"fastfetch-{platform_name}/usr/bin/fastfetch"
        )
        with zipfile.ZipFile(tmp_file) as archive:
            with archive.open(member) as src, open(target_file, "wb") as dst:
                shutil.copyfileobj(src, dst)

        if self._os != "windows":
            st = os.stat(target_file)
            os.chmod(target_file, st.st_mode | stat.S_IEXEC)

        # Clean up.
        if os.path.exists(fastfetch_tmp_dir):
            shutil.rmtree(fastfetch_tmp_dir)

        # Update versions.json
        self._update_versions_file(file_name, version)

    def _update_versions_file(self, tool_name: str, version: str):
        updated_versions = self._current_tools_version.copy()
        updated_versions[tool_name] = version

        try:
            with open(self.versions_file, 'w', encoding='utf-8') as file:
                json.dump(updated_versions, file, indent=4)
                self._current_tools_version[tool_name] = version
        except Exception as e:
            logger.error(f"Failed to update versions.json: {e}")

    def _get_fastfetch_platform_name(self) -> str:
        platform_name = ""
        if self._os == "darwin":
            platform_name = "macos-universal"
        elif self._os == "linux" and self._arch == "amd64":
            platform_name = "linux-amd64"
        elif self._os == "linux" and self._arch == "arm64":
            platform_name = "linux-aarch64"
        elif self._os == "windows":
            platform_name = "windows-amd64"
        else:
            raise Exception(f"unsupported platform: {self._os} {self._arch}")

        return platform_name

    def _download_file(
        self,
        url_path: str,
        target_path: str,
        base_url: str = None,
        headers: Optional[Dict[str, str]] = None,
    ):
        """Download a file from the URL to the target path."""
        if not base_url and not self._download_base_url:
            raise RuntimeError(
                "Dependency tools are unavailable. Supply an offline archive via "
                "'tokenflash download-tools --load-archive' or configure "
                "TOKENFLASH_TOOLS_DOWNLOAD_BASE_URL for the trusted artifact mirror."
            )

        final_base_url = base_url or self._download_base_url
        url = f"{final_base_url}/{url_path}"

        max_retries = 5
        retries = 0
        while retries < max_retries:
            try:
                with requests.get(
                    url,
                    stream=True,
                    timeout=30,
                    headers=headers,
                ) as response:
                    response.raise_for_status()
                    with open(target_path, 'wb') as f:
                        for chunk in response.iter_content(chunk_size=8192):
                            f.write(chunk)
                break
            except Exception as e:
                retries += 1
                if retries >= max_retries:
                    raise Exception(f"Error downloading from {url}: {e}")
                else:
                    logger.debug(
                        f"Attempt {retries} failed: {e}. Retrying in 2 seconds..."
                    )
                    time.sleep(2)
