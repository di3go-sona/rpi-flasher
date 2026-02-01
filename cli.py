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
from rich.console import Console
from rich.table import Table
from rich.progress import Progress, SpinnerColumn, DownloadColumn, TransferSpeedColumn, TimeRemainingColumn, BarColumn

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

CONSOLE = Console()

def create_progress(transient=False):
    return Progress(
        SpinnerColumn(),
        "[progress.description]{task.description}",
        BarColumn(),
        DownloadColumn(),
        TransferSpeedColumn(),
        TimeRemainingColumn(),
        console=CONSOLE,
        transient=transient,
    )

def get_progress_callback(task_id, progress):
    def callback(current, total):
        progress.update(task_id, completed=current, total=total)
    return callback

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
            CONSOLE.print(f"[yellow]![/yellow] File already exists at {download_path}")
            if not click.confirm("Overwrite?"):
                return
        
        CONSOLE.print(f"[cyan]→[/cyan] Downloading from {url}")
        
        with create_progress() as progress:
            task = progress.add_task(f"[cyan]Downloading", total=None)
            Downloader.download(url, download_path, get_progress_callback(task, progress))
            
        CONSOLE.print(f"[green]✓[/green] Downloaded to {download_path}")
    
    except Exception as e:
        CONSOLE.print(f"[red]✗[/red] Error: {e}")
        sys.exit(1)

def prepare_image(image_path, url, verbose):
    """Helper to get a local image path from either a local path or URL"""
    if url:
        filename = url.split('/')[-1]
        download_path = os.path.join(TMP_FOLDER, filename)
        
        if not os.path.exists(download_path):
            CONSOLE.print(f"[cyan]→[/cyan] Downloading {filename}...")
            
            # Ensure dir exists
            os.makedirs(os.path.dirname(download_path), exist_ok=True)

            with create_progress() as progress:
                task = progress.add_task(f"[cyan]Downloading", total=None)
                Downloader.download(url, download_path, get_progress_callback(task, progress))
            
            CONSOLE.print(f"[green]✓[/green] Downloaded to {download_path}")
        else:
            CONSOLE.print(f"[cyan]→[/cyan] Using cached image: {download_path}")
        
        image_path = download_path

    # Extract if needed
    if image_path.endswith('.xz'):
        extracted_path = image_path.replace('.xz', '')
        if not os.path.exists(extracted_path):
            CONSOLE.print(f"[cyan]→[/cyan] Extracting {os.path.basename(image_path)}...")
            
            with create_progress() as progress:
                # File size unknown usually for lzma stream unless we seek
                task = progress.add_task(f"[cyan]Extracting", total=None) 
                ArchiveManager.extract_xz(image_path, extracted_path, get_progress_callback(task, progress))
            
            CONSOLE.print(f"[green]✓[/green] Extracted to {extracted_path}")
        else:
             if verbose:
                CONSOLE.print(f"[cyan]→[/cyan] Using extracted image: {extracted_path}")
            
        return extracted_path
    
    return image_path


@click.command()
@click.option('--image', type=click.Path(exists=True), help='Path to local image file')
@click.option('--url', help='URL to download image from')
@click.option('--template', 'template_paths', multiple=True, help='Template name (builtin) or path')
@click.option('--config', 'config_path', type=click.Path(exists=True), required=True, help='Path to configuration YAML file')
@click.option('--output', type=click.Path(), help='Output path for processed image')
@click.option('-v', '--verbose', is_flag=True, help='Verbose output')
def build(image, url, template_paths, config_path, output, verbose):
    """Build a configured DietPi image"""
    try:
        # Load configuration from values file
        project_config = ProjectConfig.from_yaml(config_path)
        config = project_config.values
        global_config = project_config.global_config
        
        # Determine effective URL (CLI flag overrides config)
        effective_url = url if url else global_config.url

        if image and url:
            CONSOLE.print("[red]✗[/red] Cannot specify both --image and --url")
            sys.exit(1)
            
        if not image and not effective_url:
            CONSOLE.print("[red]✗[/red] Either --image, --url, or a url in config must be specified")
            sys.exit(1)
        
        # If image is provided, ignore URL. Otherwise use effective URL
        use_url = None if image else effective_url
        base_image = prepare_image(image, use_url, verbose)
        
        if verbose:
            CONSOLE.print(f"[cyan]→[/cyan] Configuring image")
        
        def log(msg):
            # Always show important steps
            if "Applying template" in msg:
                CONSOLE.print(f"[cyan]→[/cyan] {msg}")
            # Always show success
            elif "Successfully" in msg:
                CONSOLE.print(f"[green]✓[/green] {msg}")
            # Other details only in verbose
            elif verbose: 
                CONSOLE.print(f"[cyan]→[/cyan] {msg}")

        # Pick first template if multiple provided, or default
        effective_templates = list(template_paths) if template_paths else global_config.templates
        
        final_path = ImageProcessor.configure_image(
            base_image, 
            config, 
            output_path=output,
            templates=effective_templates,
            log_callback=log
        )
        
        CONSOLE.print(f"[green]✓[/green] Configured image at {final_path}")
    
    except Exception as e:
        CONSOLE.print(f"[red]✗[/red] Error: {e}")
        if verbose:
            import traceback
            traceback.print_exc()
        sys.exit(1)


@cli.command()
@click.option('--image', type=click.Path(exists=True), help='Path to local image file')
@click.option('--url', help='URL to download image from')
@click.option('--template', 'template_paths', multiple=True, help='Template name (builtin) or path')
@click.option('--config', 'config_path', type=click.Path(exists=True), required=True, help='Path to configuration YAML file')
@click.option('--dev', required=False, help='Device path to flash to (e.g., /dev/disk4)')
@click.option('--output', type=click.Path(), help='Output path for processed image (optional)')
@click.option('-v', '--verbose', is_flag=True, help='Verbose output')
@click.option('-y', '--yes', is_flag=True, help='Skip confirmation prompt')
def flash(image, url, template_paths, config_path, dev, output, verbose, yes):
    """Build and flash a configured DietPi image to a device"""
    try:
        # Load configuration from values file
        project_config = ProjectConfig.from_yaml(config_path)
        config = project_config.values
        global_config = project_config.global_config
        
        # Determine effective URL (CLI flag overrides config)
        effective_url = url if url else global_config.url

        if image and url:
            CONSOLE.print("[red]✗[/red] Cannot specify both --image and --url")
            sys.exit(1)
            
        if not image and not effective_url:
            CONSOLE.print("[red]✗[/red] Either --image, --url, or a url in config must be specified")
            sys.exit(1)

        effective_dev = dev if dev else global_config.device
        if not effective_dev:
             CONSOLE.print("[red]✗[/red] Device must be specified via --dev or config")
             sys.exit(1)
        
        if not yes:
            CONSOLE.print(f"[yellow]![/yellow] This will overwrite all data on {effective_dev}")
            if not click.confirm("Continue?"):
                return
        
        # If image is provided, ignore URL. Otherwise use effective URL
        use_url = None if image else effective_url
        base_image = prepare_image(image, use_url, verbose)
        
        if verbose:
            CONSOLE.print(f"[cyan]→[/cyan] Configuring image")
            
        def log(msg):
            # Always show important steps
            if "Applying template" in msg:
                CONSOLE.print(f"[cyan]→[/cyan] {msg}")
            # Always show success
            elif "Successfully" in msg:
                CONSOLE.print(f"[green]✓[/green] {msg}")
            # Other details only in verbose
            elif verbose: 
                CONSOLE.print(f"[cyan]→[/cyan] {msg}")
             
        # Pick first template if multiple provided, or default
        effective_templates = list(template_paths) if template_paths else global_config.templates

        final_path = ImageProcessor.configure_image(
            base_image, 
            config, 
            output_path=output,
            templates=effective_templates,
            log_callback=log
        )
        
        if verbose:
            CONSOLE.print(f"[cyan]→[/cyan] Unmounting device partitions")
        DiskManager.unmount(effective_dev)
        if verbose:
            CONSOLE.print(f"[green]✓[/green] Device unmounted")
        
        try:
            if verbose:
                CONSOLE.print(f"[cyan]→[/cyan] Flashing to {effective_dev}")
            
            with create_progress(transient=True) as progress:
                # Use total size from file
                total = os.path.getsize(final_path)
                task = progress.add_task(f"[cyan]Flashing", total=total)
                DiskManager.flash(final_path, effective_dev, get_progress_callback(task, progress))
                
            CONSOLE.print(f"[green]✓[/green] Successfully flashed to {effective_dev}")
        
        except PermissionError:
            CONSOLE.print(f"[yellow]→[/yellow] Root privileges required for flashing to {effective_dev}")
            CONSOLE.print(f"[cyan]→[/cyan] Requesting sudo access...")
            
            # Ensure sudo access before starting progress bar to avoid UI conflict
            subprocess.run(['sudo', '-v'], check=True)

            # Usign sudo dd as a sink for the byte stream
            # This allows us to track progress in Python while writing with privileges
            dd_command = [
                'sudo', 'dd',
                f'of={effective_dev}',
                'bs=4M',
                'conv=fsync'
            ]
            
            if verbose:
                CONSOLE.print(f"[cyan]→[/cyan] Flashing with elevated privileges...")
            
            # Start a new persistent progress bar
            with create_progress() as progress:
                total_size = os.path.getsize(final_path)
                task = progress.add_task(f"[cyan]Flashing", total=total_size)
                
                with open(final_path, 'rb') as src_file:
                    # Start dd process listening on stdin
                    process = subprocess.Popen(
                        dd_command, 
                        stdin=subprocess.PIPE, 
                        stderr=subprocess.PIPE
                    )

                    try:
                        copied = 0
                        while True:
                            chunk = src_file.read(4 * 1024 * 1024)
                            if not chunk:
                                break
                            
                            process.stdin.write(chunk)
                            process.stdin.flush()
                            copied += len(chunk)
                            progress.update(task, completed=copied)
                        
                        # Close stdin to signal EOF to dd and wait for finish (fsync)
                        process.stdin.close()
                        process.wait()
                        
                        if process.returncode == 0:
                            # Ensure 100%
                            progress.update(task, completed=total_size)
                            CONSOLE.print(f"[green]✓[/green] Successfully flashed to {effective_dev}")
                        else:
                            # Read stderr for error message
                            stderr = process.stderr.read().decode('utf-8', errors='replace')
                            raise Exception(f"Flash failed with exit code {process.returncode}: {stderr}")

                    except BrokenPipeError:
                        stderr = process.stderr.read().decode('utf-8', errors='replace')
                        raise Exception(f"Flash process interrupted: {stderr}")
                    except Exception as e:
                        # Ensure we don't leave zombie dd
                        process.kill()
                        raise e
                    finally:
                        if process.stdout: process.stdout.close()
                        if process.stderr: process.stderr.close()
    
    except Exception as e:
        CONSOLE.print(f"[red]✗[/red] Error: {e}")
        if verbose:
            import traceback
            traceback.print_exc()
        sys.exit(1)

if __name__ == '__main__':
    cli()
