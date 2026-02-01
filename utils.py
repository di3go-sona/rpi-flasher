import os
from contextlib import contextmanager
from typing import Optional, Callable, Generator
from rich.console import Console
from rich.progress import (
    Progress, 
    SpinnerColumn, 
    BarColumn, 
    DownloadColumn, 
    TransferSpeedColumn, 
    TimeRemainingColumn
)

CONSOLE = Console()

@contextmanager
def task_status(description: str):
    """
    Context manager that shows a spinner during the task 
    and replaces it with a checkmark on success.
    """
    status = CONSOLE.status(f"[cyan]{description}...", spinner="dots")
    status.start()
    try:
        yield status
        status.stop()
        CONSOLE.print(f"[green]✓[/green] {description}")
    except Exception as e:
        status.stop()
        CONSOLE.print(f"[red]✗[/red] {description} failed")
        raise e

@contextmanager
def task_progress(transient: bool = False) -> Generator[Progress, None, None]:
    """
    Context manager that yields a configured Rich Progress bar.
    """
    progress = Progress(
        SpinnerColumn(),
        "[progress.description]{task.description}",
        BarColumn(),
        DownloadColumn(),
        TransferSpeedColumn(),
        TimeRemainingColumn(),
        console=CONSOLE,
        transient=transient,
    )
    with progress:
        yield progress

def update_progress_callback(task_id, progress: Progress) -> Callable[[int, int], None]:
    """Returns a callback function for updating the progress bar."""
    def callback(current: int, total: int):
        progress.update(task_id, completed=current, total=total)
    return callback

def log_info(message: str):
    CONSOLE.print(f"[cyan]→[/cyan] {message}")

def log_success(message: str):
    CONSOLE.print(f"[green]✓[/green] {message}")

def log_error(message: str):
    CONSOLE.print(f"[red]✗[/red] {message}")

def log_warning(message: str):
    CONSOLE.print(f"[yellow]![/yellow] {message}")
