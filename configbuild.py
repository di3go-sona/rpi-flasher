import os
import fs
import lzma
import yaml
import jinja2
import shutil
import requests
import tempfile
import platform
import subprocess
import subprocess
import rich.table

from bs4 import BeautifulSoup
from pydantic import BaseModel
from typing import Iterable
from rich.console import Console

from rich.progress import Progress, SpinnerColumn, DownloadColumn, TransferSpeedColumn, TimeRemainingColumn, BarColumn


DIETPI_ISO_URL = "https://dietpi.com/downloads/images/"
TEMPLATES_FOLDER = os.path.join(os.path.dirname(__file__), 'templates')
TMP_FOLDER = os.environ.get('TMP_FOLDER', tempfile.gettempdir())

INPUT_FOLDER = os.path.join(os.path.dirname(__file__), 'input')

CONSOLE = Console()

class ImageConfig(BaseModel):
    image_name: str
    password: str
    address: str
    mask: str
    gateway: str
    dns: str
    hostname: str

    
    @classmethod
    def from_yaml(cls, file_path):
        with open(file_path, 'r') as file:
            data = yaml.safe_load(file)
        return cls(**data)

class Image(BaseModel):
    config: ImageConfig
    
    _template_str: str
    _tmp_folder: str = None
    _download_path: str = None
    _extracted_path: str = None
    _processed_path: str = None

    def model_post_init(self, context):
        self._template_str = self._load_template()
        self._tmp_folder = TMP_FOLDER
        self._download_path = os.path.join(self._tmp_folder, self.config.image_name)
        self._extracted_path = self._download_path.replace('.xz', '')
        self._processed_path = self._extracted_path.replace('.img', f".{self.config.hostname}.img")

        os.makedirs(self._tmp_folder, exist_ok=True)

    def render_config(self, verbose=False):
        template = jinja2.Template(self._template_str)
        rendered = template.render(
            hostname=self.config.hostname,
            password=self.config.password,
            address=self.config.address,
            mask=self.config.mask,
            gateway=self.config.gateway,
            dns=self.config.dns,
            ssh_pubkey=self._get_pubkey()
        )
        
        if verbose:
            CONSOLE.print(f"[green]✓[/green] Rendered configuration for {self.config.hostname}")
        return rendered

    def download(self, verbose=False):
        if os.path.exists(self._download_path):
            if verbose:
                CONSOLE.print(f"[green]✓[/green] Image {self.config.image_name} already downloaded at {self._download_path}")
            return self._download_path

        url = DIETPI_ISO_URL + self.config.image_name
        response = requests.get(url, stream=True)
        
        if response.status_code == 200:
            total_size = int(response.headers.get('content-length', 0))
            
            if verbose:
                with Progress(
                    SpinnerColumn(),
                    "[progress.description]{task.description}",
                    BarColumn(),
                    DownloadColumn(),
                    TransferSpeedColumn(),
                    TimeRemainingColumn(),
                    console=CONSOLE,
                ) as progress:
                    task = progress.add_task(f"[cyan]Downloading {self.config.image_name}", total=total_size)
                    
                    with open(self._download_path, 'wb') as file:
                        for chunk in response.iter_content(chunk_size=8192):
                            file.write(chunk)
                            progress.update(task, advance=len(chunk))
                
                CONSOLE.print(f"[green]✓[/green] Downloaded {self.config.image_name} to {self._download_path}")
            else:
                with open(self._download_path, 'wb') as file:
                    for chunk in response.iter_content(chunk_size=8192):
                        file.write(chunk)
            
            
            return self._download_path
        else:
            raise Exception(f"Failed to download {self.config.image_name}. Status code: {response.status_code}")
    
    def extract(self, verbose=False):
        self._extracted_path = self._download_path.replace('.xz', '')
        if os.path.exists(self._extracted_path):
            if verbose:
                CONSOLE.print(f"[green]✓[/green] Image {self.config.image_name} already extracted at {self._extracted_path}")
            return self._extracted_path
        elif not os.path.exists(self._download_path):
            raise Exception(f"Image {self.config.image_name} not downloaded yet.")
        
        try:
            if verbose:
                with Progress(
                    SpinnerColumn(),
                    "[progress.description]{task.description}",
                    BarColumn(),
                    DownloadColumn(),
                    TransferSpeedColumn(),
                    TimeRemainingColumn(),
                    console=CONSOLE,
                ) as progress:
                    with lzma.open(self._download_path) as xz_file:
                        file_size = xz_file.seek(0, os.SEEK_END)
                        xz_file.seek(0)
                        task = progress.add_task(f"[cyan]Extracting {self.config.image_name}", total=file_size)
                        with open(self._extracted_path, 'wb') as out_file:
                            while True:
                                chunk = xz_file.read(8192)
                                if not chunk:
                                    break
                                out_file.write(chunk)
                                progress.update(task, advance=len(chunk))
                
                CONSOLE.print(f"[green]✓[/green] Extracted {self._download_path} to {self._extracted_path}")
            else:
                with lzma.open(self._download_path) as xz_file:
                    with open(self._extracted_path, 'wb') as out_file:
                        out_file.write(xz_file.read())
            return self._extracted_path
        
        except Exception as e:
            raise Exception(f"Error extracting {self._download_path}: {e}")
    
    def process(self, verbose=False):
        if not os.path.exists(self._extracted_path):
            raise Exception(f"Image {self.config.image_name} not extracted yet.")
        
        if os.path.exists(self._processed_path):
            os.remove(self._processed_path)
        os.makedirs(os.path.dirname(self._processed_path), exist_ok=True)
        shutil.copy(self._extracted_path, self._processed_path)

        boot_partition_offset = self._locate_boot_partition()

        with fs.open_fs(f"fat://{self._processed_path}?offset={boot_partition_offset}") as fat_fs:
            config_file_path = None
            for path in fat_fs.walk.files():
                if fat_fs.getinfo(path).is_file:
                    if path.endswith('dietpi.txt'):
                        config_file_path = path

            if config_file_path is None:
                raise Exception("dietpi.txt not found in the FAT partition.")
            
            fat_fs.remove(config_file_path)
            
            if verbose:
                CONSOLE.print(f"[cyan]→[/cyan] Writing template to {config_file_path}")
            
            with fat_fs.open(config_file_path, 'wb') as config_file:
                rendered_config = self.render_config(True)
                config_file.write(rendered_config.encode('utf-8'))
            
            if verbose:
                CONSOLE.print(f"[green]✓[/green] Written template to {config_file_path}")

        if verbose:
            CONSOLE.print(f"[green]✓[/green] Written image with configuration to {self._processed_path}")

    def flash(self, device_path, verbose=False):
        if not os.path.exists(self._processed_path):
            raise Exception(f"Image {self.config.image_name} not processed yet.")
        
        with open(self._processed_path, 'rb') as src_file:
            with open(device_path, 'wb') as dest_file:
                
                with Progress(
                    SpinnerColumn(),
                    "[progress.description]{task.description}",
                    BarColumn(),
                    TransferSpeedColumn(),
                    TimeRemainingColumn(),
                    console=CONSOLE,
                ) as progress:
                    total_size = os.path.getsize(self._processed_path)
                    task = progress.add_task(f"[cyan]Flashing to {device_path}", total=total_size)
                    
                    while True:
                        chunk = src_file.read(8192)
                        if not chunk:
                            break
                        dest_file.write(chunk)
                        progress.update(task, advance=len(chunk))
                
        
        if verbose:
            CONSOLE.print(f"[green]✓[/green] Flashed {self._processed_path} to {device_path}")

    @classmethod
    def _load_template(cls):
        template_path = os.path.join(TEMPLATES_FOLDER, 'dietpi.txt.j2')
        with open(template_path, 'r') as file:
            return file.read()

    def _locate_boot_partition(self):
        if not os.path.exists(self._extracted_path):
            raise Exception(f"Image {self.config.image_name} not extracted yet.")
        
        fat_partition_start = None
        with open(self._extracted_path, 'rb') as img_file:
            img_file.seek(0x1BE)
            for i in range(4):
                partition_entry = img_file.read(16)
                partition_type = partition_entry[4]
                if partition_type in (0x0B, 0x0C, 0x0E):
                    start_sector = int.from_bytes(partition_entry[8:12], 'little')
                    fat_partition_start = start_sector * 512
                    break
        if fat_partition_start is None:
            raise Exception("FAT partition not found in the image.")

        return fat_partition_start

    def _get_pubkey(self):
        pubkey_path = os.path.join(os.path.expanduser('~'), '.ssh', 'id_rsa.pub')
        if not os.path.exists(pubkey_path):
            raise Exception("SSH public key file not found.")
        with open(pubkey_path, 'r') as file:
            return file.read().strip()

    def _unmount_partitions(self, device_path):
        if platform.system() == "Linux":
            subprocess.run(['umount', f"{device_path}*"], check=False)
        elif platform.system() == "Darwin":  # macOS
            subprocess.run(['diskutil', 'unmountDisk', device_path], check=False)


class Tools:
    
    @classmethod
    def _list_available_images(cls) -> Iterable[tuple[str, str, str, str]]:
        response = requests.get(DIETPI_ISO_URL)
        if response.status_code == 200:

            soup = BeautifulSoup(response.text, 'html.parser')
            links = soup.find_all('a')
            images = [link.get('href') for link in links if link.get('href').endswith('.img.xz')]
            for image in images:
                _image = image.replace('DietPi_', '').replace('.img.xz', '')
                
                first_split = _image.find('-')
                last_split = _image.rfind('-')
                
                device = _image[:first_split]
                distro = _image[last_split+1:]
                arch = _image[first_split+1:last_split]

                yield device, arch, distro, f"{DIETPI_ISO_URL}{image}.img.xz"

        else:
            raise Exception(f"Failed to fetch available images. Status code: {response.status_code}")
    
    @classmethod
    def list_available_images(cls) -> list[tuple[str, str, str, str]]:
        return list(cls._list_available_images())

    @classmethod
    def print_available_images(cls):
        images = cls.list_available_images()
        table = rich.table.Table(title="Available DietPi Images")
        table.add_column("Device", no_wrap=True)
        table.add_column("Architecture")
        table.add_column("Distro")
        table.add_column("Image URL")

        for device, arch, distro, url in images:
            table.add_row(device, arch, distro, url)

        CONSOLE.print(table)



    @classmethod
    def _list_disks(cls) -> Iterable[tuple[str, str, str, str]]:
        
        if platform.system() == "Darwin":  # macOS
            # Use diskutil to list physical disks
            result = subprocess.run(['diskutil', 'list'], capture_output=True, text=True)
            for line in result.stdout.split('\n'):
                if line.startswith('/dev/disk'):
                    path = line.split()[0]
                    # Get disk info
                    info = subprocess.run(['diskutil', 'info', path], capture_output=True, text=True)

                    size = "N/A"
                    name = "N/A"
                    type = "N/A"

                    for info_line in info.stdout.split('\n'):
                        if 'Disk Size' in info_line:
                            size = info_line.split(':')[1].strip().split('(')[0].strip()
                        if 'Device / Media Name' in info_line:
                            name = info_line.split(':')[1].strip()
                        if 'Device Location' in info_line:
                            type = info_line.split(':')[1].strip()
                    
                    yield name, size, type, path
        else:
            # Not implemented for other OSes
            raise NotImplementedError("Device listing is only implemented for macOS.")

    @classmethod
    def list_disks(cls) -> list[tuple[str, str, str, str]]:
        return list(cls._list_disks())
    
    @classmethod
    def print_disks(cls):
        disks = cls.list_disks()
        table = rich.table.Table(title="Connected Storage Devices")
        table.add_column("Device", no_wrap=True)
        table.add_column("Size")
        table.add_column("Model")
        table.add_column("Type")

        for device, size, model, type in disks:
            table.add_row(device, size, model, type)

        CONSOLE.print(table)

    @classmethod
    def flash_image(cls, image_config_path, device_path, verbose=False):
        image_config = ImageConfig.from_yaml(image_config_path)
        image = Image(config=image_config)
        image.download(verbose)
        image.extract(verbose)
        image.process(verbose)
        image._unmount_partitions(device_path)
        image.flash(device_path, verbose)


if __name__ == "__main__":
    

    try:
        Tools.print_available_images()
        Tools.print_disks()
        # Tools.select_device()
        # Tools.flash_image(os.path.join(INPUT_FOLDER, 'pi-alpha.yaml'), '/dev/rdisk4', verbose=True)
        # Tools.flash_image(os.path.join(INPUT_FOLDER, 'pi-beta.yaml'), '/dev/rdisk4', verbose=True)
        # Tools.flash_image(os.path.join(INPUT_FOLDER, 'pi-gamma.yaml'), '/dev/rdisk4', verbose=True)
        # Tools.flash_image(os.path.join(INPUT_FOLDER, 'pi-delta.yaml'), '/dev/rdisk4', verbose=True)
        # Tools.flash_image(os.path.join(INPUT_FOLDER, 'pi-epsilon.yaml'), '/dev/rdisk4', verbose=False)


    except Exception as e:

        CONSOLE.print(f"[red]x[/red] Error: {e}")
        raise e