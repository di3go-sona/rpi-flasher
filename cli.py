#!/usr/bin/env python3
"""
RPI Flasher CLI - A command-line tool for managing Raspberry Pi DietPi images
"""

import os
import sys
import click
import shutil
import tempfile
import subprocess
import yaml
from pathlib import Path
from rich.table import Table

from core import (
    ImageConfig, 
    ProjectConfig,
    Downloader, 
    ArchiveManager, 
    ImageProcessor, 
    DiskManager, 
    Repository,
    TEMPLATES_FOLDER, 
    TMP_FOLDER
)
from utils import (
    CONSOLE, 
    create_progress, 
    update_progress_callback, 
    task_status, 
    log_info, 
    log_success, 
    log_error,
    log_warning
)

@click.group()
@click.version_option(version='1.0.0')
def cli():
    """RPI Flasher - A tool for building and flashing Raspberry Pi DietPi images"""
    pass

@cli.command()
def images():
    """List available DietPi images"""
    try:
        table = Table(title="Available DietPi Images")
        table.add_column("Device", no_wrap=True)
        table.add_column("Architecture")
        table.add_column("Distro")
        table.add_column("Image URL")

        for device, arch, distro, url in Repository.list_images():
            table.add_row(device, arch, distro, url)

        CONSOLE.print(table)
    except Exception as e:
        CONSOLE.print(f"[red]✗[/red] Error: {e}")
        sys.exit(1)

@cli.command()
def devices():
    """List connected storage devices"""
    try:
        table = Table(title="Connected Storage Devices")
        table.add_column("Device", no_wrap=True)
        table.add_column("Size")
        table.add_column("Model")
        table.add_column("Type")

        for name, size, dtype, path in DiskManager.list_disks():
            table.add_row(name, size, dtype, path)

        CONSOLE.print(table)

    except NotImplementedError as e:
        CONSOLE.print(f"[red]✗[/red] {e}")
        sys.exit(1)
    except Exception as e:
        CONSOLE.print(f"[red]✗[/red] Error: {e}")
        sys.exit(1)


@cli.command()
def templates():
    """List builtin templates"""
    try:
        templates_path = Path(TEMPLATES_FOLDER)
        
        if not templates_path.exists():
            CONSOLE.print(f"[red]✗[/red] Templates folder not found: {TEMPLATES_FOLDER}")
            sys.exit(1)
        
        template_files = list(templates_path.glob('*.j2'))
        
        if not template_files:
            CONSOLE.print("[yellow]![/yellow] No templates found")
            return
        
        table = Table(title="Builtin Templates")
        table.add_column("Template Name", no_wrap=True)
        table.add_column("Path")
        table.add_column("Target File")
        
        for template_file in sorted(template_files):
            with open(template_file, 'r') as f:
                content = f.read(1024) # Read first chunk
                target_file = "Unknown"
                try:
                    parts = content.split('\n---\n', 1)
                    if len(parts) >= 2:
                        frontmatter = yaml.safe_load(parts[0])
                        if frontmatter and 'path' in frontmatter:
                            target_file = frontmatter['path']
                except Exception:
                    pass
            
            table.add_row(
                template_file.stem,
                str(template_file),
                target_file
            )
        
        CONSOLE.print(table)
    except Exception as e:
        CONSOLE.print(f"[red]✗[/red] Error: {e}")
        sys.exit(1)


@cli.command()
@click.option('--url', required=True, help='URL to download image from')
@click.option('--output', type=click.Path(), help='Local path to save the image')
def download(url, output):
    """Download a DietPi image from URL"""
    try:
        filename = url.split('/')[-1]
        download_path = output if output else os.path.join(TMP_FOLDER, filename)
        
        os.makedirs(os.path.dirname(os.path.abspath(download_path)), exist_ok=True)
        
        if os.path.exists(download_path):
            log_warning(f"File already exists at {download_path}")
            if not click.confirm("Overwrite?"):
                return
        
        log_info(f"Downloading from {url}")
        
        with create_progress() as progress:
            task = progress.add_task(f"[cyan]Downloading", total=None)
            Downloader.download(url, download_path, update_progress_callback(task, progress))
            
        log_success(f"Downloaded to {download_path}")
    
    except Exception as e:
        log_error(f"Error: {e}")
        sys.exit(1)

def prepare_image(image_path: str, url: str) -> str:
    """Helper to get a local image path from either a local path or URL"""
    if url:
        filename = url.split('/')[-1]
        download_path = os.path.join(TMP_FOLDER, filename)
        
        if not os.path.exists(download_path):
            # Ensure dir exists
            os.makedirs(os.path.dirname(download_path), exist_ok=True)

            with create_progress() as progress:
                task = progress.add_task(f"[cyan]Downloading {filename}", total=None)
                Downloader.download(url, download_path, update_progress_callback(task, progress))
            
            log_success(f"Downloaded to {download_path}")
        else:
            log_info(f"Using cached image: {download_path}")
        
        image_path = download_path

    # Extract if needed
    if image_path.endswith('.xz'):
        extracted_path = image_path.replace('.xz', '')
        if not os.path.exists(extracted_path):
            with create_progress() as progress:
                # File size unknown usually for lzma stream unless we seek
                task = progress.add_task(f"[cyan]Extracting {os.path.basename(image_path)}", total=None) 
                ArchiveManager.extract_xz(image_path, extracted_path, update_progress_callback(task, progress))
            
            log_success(f"Extracted to {extracted_path}")
        else:
            log_info(f"Using extracted image: {extracted_path}")
            
        return extracted_path
    
    return image_path


@click.command()
@click.option('--image', type=click.Path(exists=True), help='Path to local image file')
@click.option('--url', help='URL to download image from')
@click.option('--template', 'template_paths', multiple=True, help='Template name (builtin) or path')
@click.option('--config', 'config_path', type=click.Path(exists=True), required=True, help='Path to configuration YAML file')
@click.option('--output', type=click.Path(), help='Output path for processed image')
def build(image, url, template_paths, config_path, output):
    """Build a configured DietPi image"""
    try:
        # Load configuration from values file
        project_config = ProjectConfig.from_yaml(config_path)
        config = project_config.values
        global_config = project_config.global_config
        
        # Determine effective URL (CLI flag overrides config)
        effective_url = url if url else global_config.url

        if image and url:
            log_error("Cannot specify both --image and --url")
            sys.exit(1)
            
        if not image and not effective_url:
            log_error("Either --image, --url, or a url in config must be specified")
            sys.exit(1)
        
        # If image is provided, ignore URL. Otherwise use effective URL
        use_url = None if image else effective_url
        base_image = prepare_image(image, use_url)
        
        # Pick first template if multiple provided, or default
        effective_templates = list(template_paths) if template_paths else global_config.templates
        
        final_path = ImageProcessor.configure_image(
            base_image, 
            config, 
            output_path=output,
            templates=effective_templates
        )
        
        log_success(f"Configured image at {final_path}")
    
    except Exception as e:
        log_error(f"Error: {e}")
        # import traceback
        # traceback.print_exc()
        sys.exit(1)


@cli.command()
@click.option('--image', type=click.Path(exists=True), help='Path to local image file')
@click.option('--url', help='URL to download image from')
@click.option('--template', 'template_paths', multiple=True, help='Template name (builtin) or path')
@click.option('--config', 'config_path', type=click.Path(exists=True), required=True, help='Path to configuration YAML file')
@click.option('--dev', required=False, help='Device path to flash to (e.g., /dev/disk4)')
@click.option('--output', type=click.Path(), help='Output path for processed image (optional)')
@click.option('-y', '--yes', is_flag=True, help='Skip confirmation prompt')
def flash(image, url, template_paths, config_path, dev, output, yes):
    """Build and flash a configured DietPi image to a device"""
    try:
        # Load configuration from values file
        project_config = ProjectConfig.from_yaml(config_path)
        config = project_config.values
        global_config = project_config.global_config
        
        # Determine effective URL (CLI flag overrides config)
        effective_url = url if url else global_config.url

        if image and url:
            log_error("Cannot specify both --image and --url")
            sys.exit(1)
            
        if not image and not effective_url:
            log_error("Either --image, --url, or a url in config must be specified")
            sys.exit(1)

        effective_dev = dev if dev else global_config.device
        if not effective_dev:
             log_error("Device must be specified via --dev or config")
             sys.exit(1)
        
        if not yes:
            log_warning(f"This will overwrite all data on {effective_dev}")
            if not click.confirm("Continue?"):
                return
        
        # If image is provided, ignore URL. Otherwise use effective URL
        use_url = None if image else effective_url
        base_image = prepare_image(image, use_url)
        
        # Pick first template if multiple provided, or default
        effective_templates = list(template_paths) if template_paths else global_config.templates

        final_path = ImageProcessor.configure_image(
            base_image, 
            config, 
            output_path=output,
            templates=effective_templates
        )
        
        with task_status(f"Unmounting {effective_dev}"):
            DiskManager.unmount(effective_dev)
        
        try:
            with create_progress(transient=True) as progress:
                # Use total size from file
                total = os.path.getsize(final_path)
                task = progress.add_task(f"[cyan]Flashing to {effective_dev}", total=total)
                DiskManager.flash(final_path, effective_dev, update_progress_callback(task, progress))
                
            log_success(f"Successfully flashed to {effective_dev}")
        
        except PermissionError:
            log_warning(f"Root privileges required for flashing to {effective_dev}")
            
            try:
                # Re-run the script with sudo
                log_info(f"Relaunching with sudo...")
                
                # Construct command with sudo
                cmd = ['sudo', sys.executable] + sys.argv
                
                # We need to run this interactively to allow password prompt
                ret = subprocess.call(cmd)
                
                if ret != 0:
                   sys.exit(ret)
                   
            except Exception as e:
                 log_error(f"Failed to elevate privileges: {e}")
                 sys.exit(1)
            
            # REMOVED: SUDO DD FALLBACK
            # as per user request to not use dd and just open file
    
    except Exception as e:
        log_error(f"Error: {e}")
        # import traceback
        # traceback.print_exc()
        sys.exit(1)

if __name__ == '__main__':
    cli()
