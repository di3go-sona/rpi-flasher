import os
import warnings
# Suppress pkg_resources deprecation warning from fs
warnings.filterwarnings("ignore", category=UserWarning, module="fs")
import fs
import lzma
import yaml
import jinja2
import shutil
import requests
import tempfile
import platform
import subprocess
from typing import Iterable, List, Tuple, Callable, Optional, Generator
from bs4 import BeautifulSoup
from pydantic import BaseModel, Field

DIETPI_ISO_URL = "https://dietpi.com/downloads/images/"
TEMPLATES_FOLDER = os.path.join(os.path.dirname(__file__), 'templates')
TMP_FOLDER = os.environ.get('TMP_FOLDER', tempfile.gettempdir())

class GlobalConfig(BaseModel):
    url: Optional[str] = None
    device: Optional[str] = None
    templates: List[str] = []

class ImageConfig(BaseModel):
    password: str
    address: str
    mask: str
    gateway: str
    dns: str
    hostname: str

class ProjectConfig(BaseModel):
    global_config: GlobalConfig = Field(alias='global')
    values: ImageConfig

    @classmethod
    def from_yaml(cls, file_path: str) -> "ProjectConfig":
        with open(file_path, 'r') as file:
            data = yaml.safe_load(file)
        return cls(**data)

class Downloader:
    @staticmethod
    def download(url: str, dest_path: str, progress_callback: Optional[Callable[[int, int], None]] = None) -> str:
        """
        Downloads a file from a URL to a destination path.
        progress_callback: function(downloaded_bytes: int, total_bytes: int)
        """
        if os.path.exists(dest_path):
            return dest_path

        response = requests.get(url, stream=True)
        if response.status_code != 200:
            raise Exception(f"Failed to download {url}. Status code: {response.status_code}")

        total_size = int(response.headers.get('content-length', 0))
        downloaded = 0
        
        with open(dest_path, 'wb') as file:
            for chunk in response.iter_content(chunk_size=8192):
                file.write(chunk)
                downloaded += len(chunk)
                if progress_callback:
                    progress_callback(downloaded, total_size)
        
        return dest_path

class ArchiveManager:
    @staticmethod
    def extract_xz(source_path: str, dest_path: str, progress_callback: Optional[Callable[[int, int], None]] = None) -> str:
        """
        Extracts an .xz file.
        progress_callback: function(current_bytes: int, total_bytes: int)
        """
        if os.path.exists(dest_path):
            return dest_path

        if not os.path.exists(source_path):
            raise FileNotFoundError(f"Source file not found: {source_path}")
        
        try:
            with lzma.open(source_path) as xz_file:
                # Try to Estimate size
                try:
                    total_size = xz_file.seek(0, os.SEEK_END)
                    xz_file.seek(0)
                except:
                    total_size = 0 # Unknown size

                processed = 0
                with open(dest_path, 'wb') as out_file:
                    while True:
                        chunk = xz_file.read(8192)
                        if not chunk:
                            break
                        out_file.write(chunk)
                        processed += len(chunk)
                        if progress_callback:
                            progress_callback(processed, total_size)
            return dest_path
        except Exception as e:
            if os.path.exists(dest_path):
                os.remove(dest_path)
            raise Exception(f"Error extracting {source_path}: {e}")

class ConfigBuilder:
    def __init__(self, config: ImageConfig, template_path: str = None):
        self.config = config
        
        if not template_path:
             self.template_path = os.path.join(TEMPLATES_FOLDER, 'dietpi.txt.j2')
        else:
             # Try absolute/relative path first
             if os.path.exists(template_path):
                 self.template_path = template_path
             # Try in TEMPLATES_FOLDER
             elif os.path.exists(os.path.join(TEMPLATES_FOLDER, template_path)):
                 self.template_path = os.path.join(TEMPLATES_FOLDER, template_path)
             else:
                 raise FileNotFoundError(f"Template not found: {template_path} (checked local and {TEMPLATES_FOLDER})")

        self._target_path = None
        self._template_content = None
        self._parse_template()

    def _parse_template(self):
        with open(self.template_path, 'r') as file:
            content = file.read()
            
        parts = content.split('\n---\n', 1)
        if len(parts) < 2:
             raise ValueError(f"Template {self.template_path} is missing frontmatter separator '---'")
             
        frontmatter_raw = parts[0]
        self._template_content = parts[1]
        
        try:
            frontmatter = yaml.safe_load(frontmatter_raw)
            if not frontmatter or 'path' not in frontmatter:
                 raise ValueError("Frontmatter missing 'path' key")
            self._target_path = frontmatter['path'].strip().lstrip('/')
        except yaml.YAMLError as e:
             raise ValueError(f"Invalid YAML in frontmatter: {e}")

    def _get_pubkey(self) -> str:
        pubkey_path = os.path.join(os.path.expanduser('~'), '.ssh', 'id_rsa.pub')
        if not os.path.exists(pubkey_path):
            return ""
        with open(pubkey_path, 'r') as file:
            return file.read().strip()
    
    def get_target_path(self) -> str:
        return self._target_path
            
    def render(self) -> str:
        template = jinja2.Template(self._template_content)
        return template.render(
            hostname=self.config.hostname,
            password=self.config.password,
            address=self.config.address,
            mask=self.config.mask,
            gateway=self.config.gateway,
            dns=self.config.dns,
            ssh_pubkey=self._get_pubkey()
        )

class ImageProcessor:
    @staticmethod
    def configure_image(image_path: str, config: ImageConfig, output_path: str = None, templates: List[str] = None, log_callback: Callable[[str], None] = None) -> str:
        if not os.path.exists(image_path):
            raise FileNotFoundError(f"Image not found: {image_path}")

        if output_path:
             final_path = output_path
        else:
             final_path = image_path.replace('.img', f".{config.hostname}.img")
        
        if final_path != image_path:
             shutil.copy(image_path, final_path)
        
        # If no templates provided, use default
        effective_templates = templates if templates is not None and len(templates) > 0 else [None]

        for tpl in effective_templates:
            try:
                builder = ConfigBuilder(config, tpl)
                rendered_config = builder.render()
                target_file = builder.get_target_path()
                
                if log_callback:
                    log_callback(f"Applying template: {os.path.basename(builder.template_path)} -> {target_file}")

                ImageProcessor._inject_file(final_path, target_file, rendered_config, log_callback)
            except Exception as e:
                # If multiple templates, logging failure
                if log_callback:
                    log_callback(f"Error applying template {tpl}: {e}")
                # We should probably raise exception to stop process if a config fails
                raise e
        
        return final_path

    @staticmethod
    def _inject_file(image_path: str, filename: str, content: str, log_callback: Callable[[str], None] = None):
        boot_partition_offset = ImageProcessor._locate_boot_partition(image_path)
        
        with fs.open_fs(f"fat://{image_path}?offset={boot_partition_offset}") as fat_fs:
            target_path = None
            for path in fat_fs.walk.files():
                if fat_fs.getinfo(path).is_file and path.endswith(filename):
                    target_path = path
                    break

            if target_path is None:
                raise Exception(f"{filename} not found in the FAT partition.")
            
            fat_fs.remove(target_path)
            
            if log_callback:
                log_callback(f"Writing configuration to {target_path}")

            with fat_fs.open(target_path, 'wb') as config_file:
                config_file.write(content.encode('utf-8'))
            
            # Simple check if file exists
            if fat_fs.exists(target_path):
                 if log_callback:
                    log_callback(f"Successfully wrote {target_path}")


    @staticmethod
    def _locate_boot_partition(image_path: str) -> int:
        fat_partition_start = None
        with open(image_path, 'rb') as img_file:
            img_file.seek(0x1BE)
            for _ in range(4):
                partition_entry = img_file.read(16)
                partition_type = partition_entry[4]
                if partition_type in (0x0B, 0x0C, 0x0E, 0x06):
                    start_sector = int.from_bytes(partition_entry[8:12], 'little')
                    fat_partition_start = start_sector * 512
                    break
        
        if fat_partition_start is None:
             raise Exception("FAT partition not found in the image.")

        return fat_partition_start

class DiskManager:
    @staticmethod
    def list_disks() -> Generator[Tuple[str, str, str, str], None, None]:
        if platform.system() == "Darwin":
            result = subprocess.run(['diskutil', 'list'], capture_output=True, text=True)
            for line in result.stdout.split('\n'):
                if line.startswith('/dev/disk'):
                    path = line.split()[0]
                    yield DiskManager._get_disk_info_mac(path)
        else:
            raise NotImplementedError("Device listing is only implemented for macOS.")

    @staticmethod
    def _get_disk_info_mac(path: str) -> Tuple[str, str, str, str]:
        info = subprocess.run(['diskutil', 'info', path], capture_output=True, text=True)
        size = "N/A"
        name = "N/A"
        dtype = "N/A"

        for info_line in info.stdout.split('\n'):
            if 'Disk Size' in info_line:
                size = info_line.split(':')[1].strip().split('(')[0].strip()
            if 'Device / Media Name' in info_line:
                name = info_line.split(':')[1].strip()
            if 'Device Location' in info_line:
                dtype = info_line.split(':')[1].strip()
        
        return name, size, dtype, path

    @staticmethod
    def unmount(device_path: str):
        if platform.system() == "Linux":
            subprocess.run(['umount', f"{device_path}*"], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif platform.system() == "Darwin":
            subprocess.run(['diskutil', 'unmountDisk', device_path], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    @staticmethod
    def flash(source_path: str, device_path: str, progress_callback: Optional[Callable[[int, int], None]] = None):
        if not os.path.exists(source_path):
             raise FileNotFoundError(f"Source file not found: {source_path}")

        total_size = os.path.getsize(source_path)
        processed = 0
        
        # Check permissions by trying to open open for write
        try:
            with open(device_path, 'wb'):
                pass
        except PermissionError:
             raise PermissionError(f"Permission denied accessing {device_path}")
        except Exception:
             pass # Ignore other errors, let the actual write fail if needed

        with open(source_path, 'rb') as src_file:
            with open(device_path, 'wb') as dest_file:
                while True:
                    chunk = src_file.read(4 * 1024 * 1024) 
                    if not chunk:
                        break
                    dest_file.write(chunk)
                    dest_file.flush()
                    os.fsync(dest_file.fileno())
                    processed += len(chunk)
                    if progress_callback:
                        progress_callback(processed, total_size)

class Repository:
    @staticmethod
    def list_images() -> Generator[Tuple[str, str, str, str], None, None]:
        response = requests.get(DIETPI_ISO_URL)
        if response.status_code != 200:
            raise Exception(f"Failed to fetch images. Code: {response.status_code}")

        soup = BeautifulSoup(response.text, 'html.parser')
        links = soup.find_all('a')
        images = [link.get('href') for link in links if link.get('href') and link.get('href').endswith('.img.xz')]
        
        for image in images:
            clean_name = image.replace('DietPi_', '').replace('.img.xz', '')
            parts = clean_name.split('-')
            
            device = parts[0] if len(parts) > 0 else "Unknown"
            distro = parts[-1] if len(parts) > 0 else "Unknown"
            arch = parts[1] if len(parts) > 2 else "ARM"

            yield device, arch, distro, f"{DIETPI_ISO_URL}{image}"
