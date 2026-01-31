#!/usr/bin/env python3
"""
RPI Flasher CLI - A command-line tool for managing Raspberry Pi DietPi images
"""

import os
import sys
import click
import yaml
import lzma
import shutil
import requests
import tempfile
import subprocess
from pathlib import Path
from rich.console import Console
from rich.table import Table
from rich.progress import Progress, SpinnerColumn, DownloadColumn, TransferSpeedColumn, TimeRemainingColumn, BarColumn

from configbuild import (
    Image, 
    ImageConfig, 
    Tools, 
    DIETPI_ISO_URL, 
    TEMPLATES_FOLDER, 
    TMP_FOLDER,
    CONSOLE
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
        Tools.print_available_images()
    except Exception as e:
        CONSOLE.print(f"[red]✗[/red] Error: {e}")
        sys.exit(1)


@cli.command()
def devices():
    """List connected storage devices"""
    try:
        Tools.print_disks()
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
            # Read first line to get target path
            with open(template_file, 'r') as f:
                first_line = f.readline().strip()
                target_file = "Unknown"
                if first_line.startswith('#'):
                    # Extract path from comment like "# /dietpi.txt"
                    target_file = first_line.lstrip('#').strip()
            
            table.add_row(
                template_file.stem,  # Name without .j2 extension
                str(template_file),
                target_file
            )
        
        CONSOLE.print(table)
    except Exception as e:
        CONSOLE.print(f"[red]✗[/red] Error: {e}")
        sys.exit(1)


@cli.command()
@click.option('--url', required=True, help='URL to download image from')
@click.option('--output', type=click.Path(), help='Local path to save the image (optional, defaults to temp folder)')
def download(url, output):
    """Download a DietPi image from URL"""
    try:
        if output:
            download_path = output
        else:
            # Extract filename from URL
            filename = url.split('/')[-1]
            download_path = os.path.join(TMP_FOLDER, filename)
        
        # Ensure parent directory exists
        os.makedirs(os.path.dirname(os.path.abspath(download_path)), exist_ok=True)
        
        if os.path.exists(download_path):
            CONSOLE.print(f"[yellow]![/yellow] File already exists at {download_path}")
            if not click.confirm("Overwrite?"):
                CONSOLE.print("[yellow]![/yellow] Download cancelled")
                return
        
        CONSOLE.print(f"[cyan]→[/cyan] Downloading from {url}")
        
        response = requests.get(url, stream=True)
        
        if response.status_code == 200:
            total_size = int(response.headers.get('content-length', 0))
            
            with Progress(
                SpinnerColumn(),
                "[progress.description]{task.description}",
                BarColumn(),
                DownloadColumn(),
                TransferSpeedColumn(),
                TimeRemainingColumn(),
                console=CONSOLE,
            ) as progress:
                task = progress.add_task(f"[cyan]Downloading", total=total_size)
                
                with open(download_path, 'wb') as file:
                    for chunk in response.iter_content(chunk_size=8192):
                        file.write(chunk)
                        progress.update(task, advance=len(chunk))
            
            CONSOLE.print(f"[green]✓[/green] Downloaded to {download_path}")
        else:
            raise Exception(f"Failed to download. Status code: {response.status_code}")
    
    except Exception as e:
        CONSOLE.print(f"[red]✗[/red] Error: {e}")
        sys.exit(1)


@cli.command()
@click.option('--image', type=click.Path(exists=True), help='Path to local image file')
@click.option('--url', help='URL to download image from')
@click.option('--template', 'template_paths', multiple=True, help='Template name (builtin) or path (can be specified multiple times)')
@click.option('--values', type=click.Path(exists=True), required=True, help='Path to values YAML file')
@click.option('--output', type=click.Path(), help='Output path for processed image')
@click.option('-v', '--verbose', is_flag=True, help='Verbose output')
def build(image, url, template_paths, values, output, verbose):
    """Build a configured DietPi image"""
    try:
        # Validate inputs
        if not image and not url:
            CONSOLE.print("[red]✗[/red] Either --image or --url must be specified")
            sys.exit(1)
        
        if image and url:
            CONSOLE.print("[red]✗[/red] Cannot specify both --image and --url")
            sys.exit(1)
        
        # Load configuration from values file
        config = ImageConfig.from_yaml(values)
        
        # Download if URL is provided
        if url:
            if verbose:
                CONSOLE.print(f"[cyan]→[/cyan] Downloading image from {url}")
            
            filename = url.split('/')[-1]
            download_path = os.path.join(TMP_FOLDER, filename)
            
            if not os.path.exists(download_path):
                response = requests.get(url, stream=True)
                if response.status_code == 200:
                    total_size = int(response.headers.get('content-length', 0))
                    
                    with Progress(
                        SpinnerColumn(),
                        "[progress.description]{task.description}",
                        BarColumn(),
                        DownloadColumn(),
                        TransferSpeedColumn(),
                        TimeRemainingColumn(),
                        console=CONSOLE,
                    ) as progress:
                        task = progress.add_task(f"[cyan]Downloading", total=total_size)
                        
                        with open(download_path, 'wb') as file:
                            for chunk in response.iter_content(chunk_size=8192):
                                file.write(chunk)
                                progress.update(task, advance=len(chunk))
                    
                    if verbose:
                        CONSOLE.print(f"[green]✓[/green] Downloaded to {download_path}")
                else:
                    raise Exception(f"Failed to download. Status code: {response.status_code}")
            elif verbose:
                CONSOLE.print(f"[green]✓[/green] Image already downloaded at {download_path}")
            
            image = download_path
        
        # Create Image instance
        img = Image(config=config)
        img._download_path = image
        
        # Extract if needed
        if image.endswith('.xz'):
            if verbose:
                CONSOLE.print(f"[cyan]→[/cyan] Extracting image")
            img.extract(verbose=verbose)
        else:
            img._extracted_path = image
        
        # Process the image
        if verbose:
            CONSOLE.print(f"[cyan]→[/cyan] Processing image")
        
        if output:
            img._processed_path = output
        
        img.process(verbose=verbose)
        
        CONSOLE.print(f"[green]✓[/green] Built image: {img._processed_path}")
    
    except Exception as e:
        CONSOLE.print(f"[red]✗[/red] Error: {e}")
        if verbose:
            import traceback
            traceback.print_exc()
        sys.exit(1)


@cli.command()
@click.option('--image', type=click.Path(exists=True), help='Path to local image file')
@click.option('--url', help='URL to download image from')
@click.option('--template', 'template_paths', multiple=True, help='Template name (builtin) or path (can be specified multiple times)')
@click.option('--values', type=click.Path(exists=True), required=True, help='Path to values YAML file')
@click.option('--dev', required=True, help='Device path to flash to (e.g., /dev/disk4)')
@click.option('--output', type=click.Path(), help='Output path for processed image (optional)')
@click.option('-v', '--verbose', is_flag=True, help='Verbose output')
@click.option('-y', '--yes', is_flag=True, help='Skip confirmation prompt')
def flash(image, url, template_paths, values, dev, output, verbose, yes):
    """Build and flash a configured DietPi image to a device"""
    try:
        # Validate inputs
        if not image and not url:
            CONSOLE.print("[red]✗[/red] Either --image or --url must be specified")
            sys.exit(1)
        
        if image and url:
            CONSOLE.print("[red]✗[/red] Cannot specify both --image and --url")
            sys.exit(1)
        
        # Confirm before flashing
        if not yes:
            CONSOLE.print(f"[yellow]![/yellow] This will overwrite all data on {dev}")
            if not click.confirm("Continue?"):
                CONSOLE.print("[yellow]![/yellow] Flash cancelled")
                return
        
        # Load configuration from values file
        config = ImageConfig.from_yaml(values)
        
        # Download if URL is provided
        if url:
            if verbose:
                CONSOLE.print(f"[cyan]→[/cyan] Downloading image from {url}")
            
            filename = url.split('/')[-1]
            download_path = os.path.join(TMP_FOLDER, filename)
            
            if not os.path.exists(download_path):
                response = requests.get(url, stream=True)
                if response.status_code == 200:
                    total_size = int(response.headers.get('content-length', 0))
                    
                    with Progress(
                        SpinnerColumn(),
                        "[progress.description]{task.description}",
                        BarColumn(),
                        DownloadColumn(),
                        TransferSpeedColumn(),
                        TimeRemainingColumn(),
                        console=CONSOLE,
                    ) as progress:
                        task = progress.add_task(f"[cyan]Downloading", total=total_size)
                        
                        with open(download_path, 'wb') as file:
                            for chunk in response.iter_content(chunk_size=8192):
                                file.write(chunk)
                                progress.update(task, advance=len(chunk))
                    
                    if verbose:
                        CONSOLE.print(f"[green]✓[/green] Downloaded to {download_path}")
                else:
                    raise Exception(f"Failed to download. Status code: {response.status_code}")
            elif verbose:
                CONSOLE.print(f"[green]✓[/green] Image already downloaded at {download_path}")
            
            image = download_path
        
        # Create Image instance
        img = Image(config=config)
        img._download_path = image
        
        # Extract if needed
        if image.endswith('.xz'):
            if verbose:
                CONSOLE.print(f"[cyan]→[/cyan] Extracting image")
            img.extract(verbose=verbose)
        else:
            img._extracted_path = image
        
        # Process the image
        if verbose:
            CONSOLE.print(f"[cyan]→[/cyan] Processing image")
        
        if output:
            img._processed_path = output
        
        img.process(verbose=verbose)
        
        # Unmount any mounted partitions
        if verbose:
            CONSOLE.print(f"[cyan]→[/cyan] Unmounting device partitions")
        img._unmount_partitions(dev)
        
        # Flash to device - handle permission errors
        try:
            if verbose:
                CONSOLE.print(f"[cyan]→[/cyan] Flashing to {dev}")
            img.flash(dev, verbose=verbose)
            CONSOLE.print(f"[green]✓[/green] Successfully flashed to {dev}")
        
        except PermissionError:
            # Need sudo privileges - re-execute with sudo
            CONSOLE.print(f"[yellow]![/yellow] Root privileges required for flashing to {dev}")
            CONSOLE.print(f"[cyan]→[/cyan] Requesting sudo access...")
            
            # Build the sudo command to run dd
            if not os.path.exists(img._processed_path):
                raise Exception(f"Processed image not found: {img._processed_path}")
            
            # Use sudo dd to flash the image
            dd_command = [
                'sudo', 'dd',
                f'if={img._processed_path}',
                f'of={dev}',
                'bs=4M',
                'status=progress',
                'conv=fsync'
            ]
            
            if verbose:
                CONSOLE.print(f"[cyan]→[/cyan] Running: {' '.join(dd_command)}")
            
            result = subprocess.run(dd_command)
            
            if result.returncode == 0:
                CONSOLE.print(f"[green]✓[/green] Successfully flashed to {dev}")
            else:
                raise Exception(f"Flash failed with exit code {result.returncode}")
    
    except Exception as e:
        CONSOLE.print(f"[red]✗[/red] Error: {e}")
        if verbose:
            import traceback
            traceback.print_exc()
        sys.exit(1)


if __name__ == '__main__':
    cli()
