from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional

import httpx
import typer
from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table

from jelly_organizer.config import Settings
from jelly_organizer.executor import ExecutionError
from jelly_organizer.models import LibrarySnapshot, TransactionRecord, ValidatedPlan
from jelly_organizer.service import OrganizerService

app = typer.Typer(
    name="jelly-organizer",
    help="Local AI-assisted Jellyfin media organizer with deterministic safety guardrails.",
    no_args_is_help=True,
)
console = Console()


def _make_service(
    media_root: Optional[Path] = None,
    data_dir: Optional[Path] = None,
    model: Optional[str] = None,
    ollama_host: Optional[str] = None,
) -> OrganizerService:
    overrides: dict[str, object] = {}
    if media_root is not None:
        overrides["media_root"] = media_root
    if data_dir is not None:
        overrides["data_dir"] = data_dir
    if model is not None:
        overrides["ollama_model"] = model
    if ollama_host is not None:
        overrides["ollama_host"] = ollama_host
    settings = Settings(**overrides)
    return OrganizerService(settings)


def _render_snapshot(snapshot: LibrarySnapshot) -> None:
    console.print(
        f"[bold]Compliant movies:[/bold] {len(snapshot.movies_compliant)}  |  "
        f"[bold]Shows tracked:[/bold] {len(snapshot.shows_existing)}  |  "
        f"[bold]Anomalies found:[/bold] {snapshot.total_anomalies}"
    )

    for warn in snapshot.scanner_warnings:
        console.print(f"[yellow]Warning:[/yellow] {warn}")

    if snapshot.total_anomalies == 0:
        console.print("[green]Everything in movies/ and shows/ already matches the convention.[/green]")
        return

    table = Table(title="Detected Items Needing Attention", show_lines=True)
    table.add_column("Kind", style="cyan", no_wrap=True)
    table.add_column("Path", style="white", overflow="fold")
    table.add_column("Contents", style="dim", overflow="fold")

    for item in snapshot.movies_anomalies + snapshot.shows_anomalies:
        contents_text = "\n".join(item.contents[:8])
        if len(item.contents) > 8:
            contents_text += f"\n... (+{len(item.contents) - 8} more)"
        table.add_row(item.kind, escape(item.path), escape(contents_text) if contents_text else "-")

    console.print(table)


def _render_plan(plan: ValidatedPlan) -> None:
    console.print(Panel(plan.summary or "(no summary)", title="Proposed Plan", border_style="blue"))

    if plan.operations:
        table = Table(title=f"Planned Operations ({len(plan.operations)})", show_lines=True)
        table.add_column("#", justify="right", style="dim", no_wrap=True)
        table.add_column("Action", no_wrap=True)
        table.add_column("Source", style="yellow", overflow="fold")
        table.add_column("Destination", style="green", overflow="fold")
        table.add_column("Reason", style="dim", overflow="fold")

        for idx, op in enumerate(plan.operations, start=1):
            action_style = "cyan" if op.op == "move_file" else "magenta"
            table.add_row(
                str(idx),
                f"[{action_style}]{op.op}[/{action_style}]",
                escape(op.src),
                escape(op.dst),
                escape(op.reason),
            )

        console.print(table)
    else:
        console.print("[green]No file moves or renames needed.[/green]")

    if plan.auto_added_sidecars:
        console.print(
            f"[cyan]Auto-paired {len(plan.auto_added_sidecars)} subtitle sidecar(s) "
            "to keep subtitles with their videos.[/cyan]"
        )

    if plan.warnings:
        console.print("\n[bold yellow]Warnings:[/bold yellow]")
        for w in plan.warnings:
            console.print(f"  - [yellow]{w}[/yellow]")

    if plan.rejected:
        console.print("\n[bold red]Blocked by Safety Guardrails:[/bold red]")
        for issue in plan.rejected:
            op_desc = f" ({issue.operation.src} -> {issue.operation.dst})" if issue.operation else ""
            console.print(f"  - [red]{issue.message}{op_desc}[/red]")


def _render_undo_preview(record: TransactionRecord) -> None:
    console.print(
        Panel(
            f"Run ID: [bold]{record.run_id}[/bold]\n"
            f"Timestamp: {record.timestamp}\n"
            f"Prompt: {record.prompt}\n"
            f"Summary: {record.summary}",
            title="Undo Preview",
            border_style="yellow",
        )
    )
    table = Table(title=f"Operations to Reverse ({len(record.executed_ops)})", show_lines=True)
    table.add_column("Action", no_wrap=True)
    table.add_column("Current Path", style="yellow", overflow="fold")
    table.add_column("Restore To", style="green", overflow="fold")

    for op in reversed(record.executed_ops):
        table.add_row(op.op, escape(op.dst), escape(op.src))
    console.print(table)


@app.command()
def status(
    media_root: Optional[Path] = typer.Option(None, help="Override MEDIA_ROOT path."),
    model: Optional[str] = typer.Option(None, help="Override OLLAMA_MODEL."),
    ollama_host: Optional[str] = typer.Option(None, help="Override OLLAMA_HOST."),
) -> None:
    """Check media mount, Ollama model, and Jellyfin API connectivity."""
    service = _make_service(media_root=media_root, model=model, ollama_host=ollama_host)
    report = service.health_check()

    table = Table(title="jelly-organizer Status")
    table.add_column("Component", style="bold")
    table.add_column("State", no_wrap=True)
    table.add_column("Details")

    def _badge(ok: bool) -> str:
        return "[green]OK[/green]" if ok else "[red]ERROR[/red]"

    table.add_row("Media Root", _badge(report.media_ok), report.media_message)
    table.add_row("Ollama LLM", _badge(report.ollama_ok), report.ollama_message)
    table.add_row("Jellyfin API", _badge(report.jellyfin_ok), report.jellyfin_message)
    table.add_row(
        "Year Lookup",
        "[cyan]INFO[/cyan]",
        " -> ".join(report.metadata_providers),
    )

    txs = service.executor.list_transactions()
    active_txs = [t for t in txs if not t.undone]
    table.add_row(
        "Undo History",
        "[cyan]INFO[/cyan]",
        f"{len(active_txs)} reversible run(s), {len(txs)} total logged",
    )
    console.print(table)


@app.command()
def scan(
    media_root: Optional[Path] = typer.Option(None, help="Override MEDIA_ROOT path."),
) -> None:
    """Scan movies/ and shows/ without invoking the LLM."""
    service = _make_service(media_root=media_root)
    snapshot = service.scan()
    _render_snapshot(snapshot)


DEFAULT_FIX_PROMPT = (
    "please make sure all new shows and movies are in correctly formatted directories"
)


@app.command()
def fix(
    dry_run: bool = typer.Option(False, "--dry-run", help="Preview only; do not prompt to apply."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Apply validated plan without prompting."),
    no_refresh: bool = typer.Option(False, "--no-refresh", help="Skip Jellyfin library refresh."),
    media_root: Optional[Path] = typer.Option(None, help="Override MEDIA_ROOT path."),
    data_dir: Optional[Path] = typer.Option(None, help="Override DATA_DIR path."),
    model: Optional[str] = typer.Option(None, help="Override OLLAMA_MODEL."),
    ollama_host: Optional[str] = typer.Option(None, help="Override OLLAMA_HOST."),
) -> None:
    """Shortcut for organizing all new shows and movies into correctly formatted directories."""
    ask(
        prompt=DEFAULT_FIX_PROMPT,
        dry_run=dry_run,
        yes=yes,
        no_refresh=no_refresh,
        media_root=media_root,
        data_dir=data_dir,
        model=model,
        ollama_host=ollama_host,
    )


@app.command()
def ask(
    prompt: str = typer.Argument(..., help="Natural-language instruction for organizing media."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Preview only; do not prompt to apply."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Apply validated plan without prompting."),
    no_refresh: bool = typer.Option(False, "--no-refresh", help="Skip Jellyfin library refresh."),
    media_root: Optional[Path] = typer.Option(None, help="Override MEDIA_ROOT path."),
    data_dir: Optional[Path] = typer.Option(None, help="Override DATA_DIR path."),
    model: Optional[str] = typer.Option(None, help="Override OLLAMA_MODEL."),
    ollama_host: Optional[str] = typer.Option(None, help="Override OLLAMA_HOST."),
) -> None:
    """Ask the local AI to plan media organization, preview the diff, and apply after confirmation."""
    service = _make_service(
        media_root=media_root, data_dir=data_dir, model=model, ollama_host=ollama_host
    )

    with console.status(f"Scanning library and planning with {service.settings.ollama_model}..."):
        try:
            plan, _, _ = service.propose(prompt)
        except httpx.HTTPError as exc:
            console.print(f"[red]Ollama request failed:[/red] {exc}")
            raise typer.Exit(code=1)
        except Exception as exc:
            console.print(f"[red]Planning failed:[/red] {exc}")
            raise typer.Exit(code=1)

    _render_plan(plan)

    if not plan.operations or dry_run:
        if dry_run and plan.operations:
            console.print("\n[dim]Dry-run mode: no files were modified.[/dim]")
        return

    if not yes:
        confirmed = typer.confirm("\nApply these changes now?", default=False)
        if not confirmed:
            console.print("[yellow]Aborted. No files were modified.[/yellow]")
            return

    try:
        result = service.apply(plan, prompt=prompt, refresh_jellyfin=not no_refresh)
    except ExecutionError as exc:
        console.print(f"[red]Execution halted:[/red] {exc}")
        raise typer.Exit(code=1)

    console.print(
        f"\n[green]Applied {len(result.record.executed_ops)} operation(s).[/green] "
        f"Run ID: [bold]{result.record.run_id}[/bold] (use `jelly-organizer undo` to revert)"
    )
    if result.record.removed_empty_dirs:
        console.print(
            f"[dim]Cleaned up {len(result.record.removed_empty_dirs)} empty source folder(s).[/dim]"
        )
    jf_style = "green" if result.jellyfin_ok else "yellow"
    console.print(f"[{jf_style}]Jellyfin:[/{jf_style}] {result.jellyfin_message}")


@app.command()
def chat(
    no_refresh: bool = typer.Option(False, "--no-refresh", help="Skip Jellyfin library refresh."),
    media_root: Optional[Path] = typer.Option(None, help="Override MEDIA_ROOT path."),
    data_dir: Optional[Path] = typer.Option(None, help="Override DATA_DIR path."),
    model: Optional[str] = typer.Option(None, help="Override OLLAMA_MODEL."),
    ollama_host: Optional[str] = typer.Option(None, help="Override OLLAMA_HOST."),
) -> None:
    """Start an interactive SSH chat session to inspect, refine, and apply organization plans."""
    service = _make_service(
        media_root=media_root, data_dir=data_dir, model=model, ollama_host=ollama_host
    )
    snapshot = service.scan()
    console.print(
        Panel(
            "Type a request to generate or refine a move plan.\n"
            "Commands: [bold]apply[/bold] (execute current plan), "
            "[bold]rescan[/bold] (refresh disk state), [bold]quit[/bold] (exit).",
            title=f"jelly-organizer chat ({service.settings.ollama_model})",
            border_style="cyan",
        )
    )
    _render_snapshot(snapshot)

    history: list[dict[str, str]] | None = None
    last_plan: ValidatedPlan | None = None
    last_prompt = ""

    while True:
        try:
            user_input = console.input("\n[bold cyan]you>[/bold cyan] ").strip()
        except (EOFError, KeyboardInterrupt):
            console.print("\n[dim]Bye.[/dim]")
            break

        if not user_input:
            continue
        low = user_input.lower()
        if low in {"quit", "exit", "q"}:
            console.print("[dim]Bye.[/dim]")
            break
        if low == "rescan":
            snapshot = service.scan()
            history = None
            last_plan = None
            _render_snapshot(snapshot)
            continue
        if low == "apply":
            if last_plan is None or not last_plan.operations:
                console.print("[yellow]No pending plan with operations to apply.[/yellow]")
                continue
            if not typer.confirm("Apply the latest plan shown above?", default=False):
                console.print("[yellow]Cancelled.[/yellow]")
                continue
            try:
                result = service.apply(last_plan, prompt=last_prompt, refresh_jellyfin=not no_refresh)
            except ExecutionError as exc:
                console.print(f"[red]Execution halted:[/red] {exc}")
                continue
            console.print(
                f"[green]Applied {len(result.record.executed_ops)} operation(s).[/green] "
                f"Run ID: [bold]{result.record.run_id}[/bold]"
            )
            console.print(f"Jellyfin: {result.jellyfin_message}")
            snapshot = service.scan()
            history = None
            last_plan = None
            continue

        with console.status(f"Thinking with {service.settings.ollama_model}..."):
            try:
                last_plan, snapshot, history = service.propose(
                    user_input, history=history, snapshot=snapshot
                )
                last_prompt = user_input
            except Exception as exc:
                console.print(f"[red]Error:[/red] {exc}")
                continue

        _render_plan(last_plan)
        if last_plan.operations:
            console.print("[dim]Type 'apply' to execute, or send a follow-up to tweak the plan.[/dim]")


@app.command()
def undo(
    run_id: Optional[str] = typer.Argument(None, help="Specific Run ID to undo (defaults to latest)."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Undo without confirmation prompt."),
    no_refresh: bool = typer.Option(False, "--no-refresh", help="Skip Jellyfin library refresh."),
    media_root: Optional[Path] = typer.Option(None, help="Override MEDIA_ROOT path."),
    data_dir: Optional[Path] = typer.Option(None, help="Override DATA_DIR path."),
) -> None:
    """Undo a previously applied organization run."""
    service = _make_service(media_root=media_root, data_dir=data_dir)
    try:
        record = service.preview_undo(run_id)
    except ExecutionError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1)

    _render_undo_preview(record)
    if not yes and not typer.confirm("\nRevert these operations?", default=False):
        console.print("[yellow]Aborted. Nothing was changed.[/yellow]")
        return

    try:
        result = service.undo(run_id=record.run_id, refresh_jellyfin=not no_refresh)
    except ExecutionError as exc:
        console.print(f"[red]Undo failed:[/red] {exc}")
        raise typer.Exit(code=1)

    console.print(f"\n[green]Reverted run {result.record.run_id}.[/green]")
    jf_style = "green" if result.jellyfin_ok else "yellow"
    console.print(f"[{jf_style}]Jellyfin:[/{jf_style}] {result.jellyfin_message}")


_SUBCOMMANDS = frozenset({"fix", "ask", "chat", "undo", "status", "scan", "--help", "-h"})


def run_shortcut() -> None:
    """Entry point for `jelly-org`: forwards subcommands directly or treats bare text as `ask`."""
    args = sys.argv[1:]
    if not args or args[0] in _SUBCOMMANDS or args[0].startswith("-"):
        app()
    else:
        app(args=["ask", " ".join(args)])
