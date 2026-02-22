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

class TaskStatus:
    def __init__(self, description: str):
        self.description = description
        self.status = CONSOLE.status(f"[cyan]{description}...", spinner="dots")

    def __enter__(self):
        self.status.start()
        return self.status

    def __exit__(self, exc_type, exc_value, traceback):
        self.status.stop()
        if exc_type is None:
            CONSOLE.print(f"[green]✓[/green] {self.description}")
        else:
            CONSOLE.print(f"[red]✗[/red] {self.description} failed")


class TaskProgress:
    def __init__(self, transient: bool = False):
        self.progress = Progress(
            SpinnerColumn(),
            "[progress.description]{task.description}",
            BarColumn(),
            DownloadColumn(),
            TransferSpeedColumn(),
            TimeRemainingColumn(),
            console=CONSOLE,
            transient=transient,
        )

    def __enter__(self):
        self.progress.start()
        return self.progress

    def __exit__(self, exc_type, exc_value, traceback):
        self.progress.stop()

    @staticmethod
    def create_callback(task_id, progress: Progress) -> Callable[[int, int], None]:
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
