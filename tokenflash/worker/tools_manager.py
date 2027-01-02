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

from tokenflash.utils.compat_importlib import pkg_resources
from tokenflash.utils import platform
from tokenflash.worker.backend_dependency_manager import BackendDependencyManager

logger = logging.getLogger(__name__)


BUILTIN_GGUF_PARSER_VERSION = "v0.32.0"
BUILTIN_FASTFETCH_VERSION = "2.25.0.1"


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
        self.third_party_bin_path = Path(
            pkg_resources.files("tokenflash.third_party").joinpath("bin")
        )
        self.versions_file = self.third_party_bin_path / "versions.json"
        self._current_tools_version = {}
        if self.versions_file.is_file():
            try:
                self._current_tools_version = json.loads(
                    self.versions_file.read_text(encoding="utf-8")
                )
            except (OSError, ValueError) as exc:
                logger.warning("Failed to load versions.json: %s", exc)

        self._os = system if system else platform.system()
        self._arch = arch if arch else platform.arch()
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
        self._dependency_manager = BackendDependencyManager(
            backend=backend, version=version, model_env=model_env
        )

    def prepare_tools(self):
        """
        Prepare prebuilt binary tools.
        """
        logger.debug("Preparing dependency tools")
        logger.debug(f"OS: {self._os}, Arch: {self._arch}")
        self.download_gguf_parser()
        self.download_fastfetch()

    def _validate_tools(self):
        """Only publish or export a complete, version-matched pair of tools."""
        try:
            versions = json.loads(self.versions_file.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ValueError("Missing or invalid tool versions.json.") from exc
        for name, version in (
            ("gguf-parser", BUILTIN_GGUF_PARSER_VERSION),
            ("fastfetch", BUILTIN_FASTFETCH_VERSION),
        ):
            exe = name + (".exe" if self._os == "windows" else "")
            target = self.third_party_bin_path / name / exe
            if (
                not isinstance(versions, dict)
                or versions.get(exe) != version
                or not target.is_file()
                or not target.stat().st_size
            ):
                raise ValueError(f"Dependency tools require {exe} {version}.")
        return versions

    @contextmanager
    def _stage_tools(self):
        """Publish only after all artifacts are present. Keep a working cache on error."""
        root = self.third_party_bin_path
        root.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root.parent) as directory:
            staged = copy(self)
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
            self._current_tools_version = versions

    def refresh_tools(self):
        """The CLI may run on a disconnected host with a preloaded cache."""
        if not self._download_base_url:
            if (self._os, self._arch) != (platform.system(), platform.arch()):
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

    def save_archive(self, archive_path: str):
        """
        Save all downloaded tools as a tar archive.
        """
        # Ensure the directory exists
        target_dir = os.path.dirname(archive_path)
        if target_dir and not os.path.exists(target_dir):
            os.makedirs(target_dir)

        # Remove extension from archive_path for make_archive. e.g., .tar.gz
        base_name = os.path.splitext(os.path.splitext(archive_path)[0])[0]

        logger.info(f"Saving dependency tools to {archive_path}")
        shutil.make_archive(base_name, "gztar", self.third_party_bin_path)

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
            suffix = ".exe" if self._os == "windows" else ""
            required = {
                "versions.json",
                f"gguf-parser/gguf-parser{suffix}",
                f"fastfetch/fastfetch{suffix}",
            }
            with tarfile.open(archive_path, "r:*") as archive:
                for member in archive:
                    name = Path(member.name).as_posix()
                    if name not in required or not member.isfile():
                        continue
                    target = staged.third_party_bin_path / name
                    target.parent.mkdir(exist_ok=True)
                    with archive.extractfile(member) as src, target.open("xb") as dst:
                        shutil.copyfileobj(src, dst)
                    if name != "versions.json":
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
        url_path = f"tokenflash/gguf-parser-go/releases/download/{version}/gguf-parser-{platform_name}{suffix}"

        logger.info(f"Downloading gguf-parser-{platform_name} '{version}'")
        self._download_file(url_path, target_file)

        if self._os != "windows":
            st = os.stat(target_file)
            os.chmod(target_file, st.st_mode | stat.S_IEXEC)

        # Update versions.json
        self._update_versions_file(file_name, version)

    def _get_gguf_parser_platform_name(self) -> str:
        platform_name = ""
        if self._os == "darwin":
            platform_name = "darwin-universal"
        elif self._os == "linux" and self._arch == "amd64":
            platform_name = "linux-amd64"
        elif self._os == "linux" and self._arch == "arm64":
            platform_name = "linux-arm64"
        elif self._os == "windows" and self._arch == "amd64":
            platform_name = "windows-amd64"
        elif self._os == "windows" and self._arch == "arm64":
            platform_name = "windows-arm64"
        else:
            raise Exception(f"Unsupported platform: {self._os} {self._arch}")

        return platform_name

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

        url_path = f"tokenflash/fastfetch/releases/download/{version}/fastfetch-{platform_name}.zip"

        self._download_file(url_path, tmp_file)
        self._extract_file(tmp_file, fastfetch_tmp_dir)

        extracted_fastfetch = fastfetch_tmp_dir.joinpath(
            f"fastfetch-{platform_name}",
            "usr",
            "bin",
            "fastfetch",
        )
        if self._os == "windows":
            extracted_fastfetch = fastfetch_tmp_dir.joinpath(
                "fastfetch.exe",
            )

        if os.path.exists(extracted_fastfetch):
            shutil.copy(extracted_fastfetch, target_file)
        else:
            raise Exception("failed to find fastfetch binary in extracted archive")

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

    @staticmethod
    def _extract_file(file_path, target_dir):
        """Extract a file to the target directory."""
        try:
            with zipfile.ZipFile(file_path, 'r') as zip_ref:
                zip_ref.extractall(target_dir)
        except zipfile.BadZipFile as e:
            raise Exception(f"error extracting {file_path}: {e}")
        except Exception as e:
            raise Exception(f"error extracting {file_path}: {e}")
