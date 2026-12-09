"""Character subcommands — thin CLI over tools/character.py."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import typer
from hiro_commons.log import Logger
from rich.console import Console
from rich.table import Table

from ..domain.workspace import WorkspaceError
from ..domain.workspace_server_client import run_tool

# Tool imports happen inside each command body to keep ``commands/app.py``
# import cheap on fast paths like ``hiro start``.

log = Logger.get("CLI.CHARACTER")


def register(character_app: typer.Typer, console: Console) -> None:
    """Register character management commands."""

    @character_app.command("list")
    def character_list(
        workspace: Optional[str] = typer.Option(
            None, "--workspace", "-W", help="Workspace name (default: registry default)."
        ),
    ) -> None:
        """List characters in the workspace."""
        from ..tools.character import CharacterListTool

        try:
            result = run_tool(CharacterListTool(), workspace=workspace)
        except WorkspaceError as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(1) from exc

        if not result.characters:
            console.print("[dim]No characters in the index.[/dim]")
            return

        table = Table(title="Characters", show_header=True)
        table.add_column("Id", style="bold")
        table.add_column("Name")
        table.add_column("Default")
        table.add_column("Photo")
        table.add_column("Description", max_width=40)

        for c in result.characters:
            err = c.get("error")
            desc = (c.get("description") or "")[:40]
            if err:
                desc = f"[red]{err}[/red]"
            table.add_row(
                c["id"],
                c.get("name") or "—",
                "yes" if c.get("is_default") else "",
                "yes" if c.get("has_photo") else "",
                desc or "—",
            )
        console.print(table)

    @character_app.command("get")
    def character_get(
        character_id: str = typer.Argument(..., help="Character id (slug)."),
        workspace: Optional[str] = typer.Option(
            None, "--workspace", "-W", help="Workspace name (default: registry default)."
        ),
    ) -> None:
        """Show one character (including its prompt, backstory and reaching-out text)."""
        from ..tools.character import CharacterGetTool

        try:
            result = run_tool(CharacterGetTool(), character_id=character_id, workspace=workspace)
        except WorkspaceError as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(1) from exc
        except FileNotFoundError as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(1) from exc

        ch = result.character
        console.print(f"[bold]{ch['id']}[/bold] — {ch['name']}")
        console.print(f"  default:     {ch['is_default']}")
        console.print(f"  folder:      {ch['folder_path']}")
        console.print(f"  photo:       {ch.get('photo_filename') or '—'}")
        console.print(f"  description: {ch.get('description') or '—'}")
        console.print(f"  ai_profiles: {ch.get('ai_profiles')}")
        console.print(f"  voice:       {ch.get('voice_profiles')}")
        console.print(f"  emotions:    {ch.get('emotions_enabled')}")
        console.print("[dim]prompt[/dim]")
        console.print(ch.get("prompt") or "—")
        console.print("[dim]backstory[/dim]")
        console.print(ch.get("backstory") or "—")
        console.print("[dim]reaching out[/dim]")
        console.print(ch.get("reaching_out") or "—")

    @character_app.command("create")
    def character_create(
        character_id: str = typer.Argument(..., help="New character id (slug)."),
        name: str = typer.Argument(..., help="Display name."),
        workspace: Optional[str] = typer.Option(
            None, "--workspace", "-W", help="Workspace name (default: registry default)."
        ),
        description: Optional[str] = typer.Option(None, "--description", "-d"),
        prompt: Optional[str] = typer.Option(None, "--prompt", "-p", help="System prompt text."),
        backstory: Optional[str] = typer.Option(None, "--backstory", "-b"),
        reaching_out: Optional[str] = typer.Option(
            None, "--reaching-out", help="How the character starts a conversation by itself.",
        ),
        ai_profiles_json: Optional[str] = typer.Option(
            None, "--ai-profiles-json", help='JSON array of AI profile ids in order, e.g. ["hiro-chat"]',
        ),
        voice_profiles_json: Optional[str] = typer.Option(
            None, "--voice-profiles-json", help="JSON array of voice profile ids in order.",
        ),
        emotions: Optional[bool] = typer.Option(
            None, "--emotions/--no-emotions", help="Set emotions_enabled (default: false).",
        ),
        extras_json: Optional[str] = typer.Option(None, "--extras-json", help="JSON object."),
    ) -> None:
        """Create a new character."""
        from ..tools.character import CharacterCreateTool

        log.info("hiro character create", character_id=character_id)
        try:
            result = run_tool(
                CharacterCreateTool(),
                character_id=character_id,
                name=name,
                workspace=workspace,
                description=description,
                prompt=prompt,
                backstory=backstory,
                reaching_out=reaching_out,
                ai_profiles_json=ai_profiles_json,
                voice_profiles_json=voice_profiles_json,
                emotions_enabled=emotions,
                extras_json=extras_json,
            )
        except (WorkspaceError, ValueError) as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(1) from exc

        console.print(f"[green]Created character[/green] [bold]{result.character['id']}[/bold]")
        for w in result.warnings:
            console.print(f"[yellow]Warning: {w}[/yellow]")

    @character_app.command("update")
    def character_update(
        character_id: str = typer.Argument(..., help="Character id to update."),
        workspace: Optional[str] = typer.Option(
            None, "--workspace", "-W", help="Workspace name (default: registry default)."
        ),
        name: Optional[str] = typer.Option(None, "--name", "-n"),
        description: Optional[str] = typer.Option(None, "--description", "-d"),
        prompt: Optional[str] = typer.Option(None, "--prompt", "-p"),
        backstory: Optional[str] = typer.Option(None, "--backstory", "-b"),
        reaching_out: Optional[str] = typer.Option(
            None, "--reaching-out", help="How the character starts a conversation by itself.",
        ),
        ai_profiles_json: Optional[str] = typer.Option(
            None, "--ai-profiles-json", help="JSON array of AI profile ids ([] = Hiro's chat profile)."
        ),
        voice_profiles_json: Optional[str] = typer.Option(
            None, "--voice-profiles-json", help="JSON array of voice profile ids ([] = Hiro's own voice)."
        ),
        emotions: Optional[bool] = typer.Option(
            None, "--emotions/--no-emotions", help="Set emotions_enabled.",
        ),
        extras_json: Optional[str] = typer.Option(None, "--extras-json"),
    ) -> None:
        """Update character fields (only options you pass are applied)."""
        from ..tools.character import CharacterUpdateTool

        if all(
            x is None
            for x in (
                name,
                description,
                prompt,
                backstory,
                reaching_out,
                ai_profiles_json,
                voice_profiles_json,
                emotions,
                extras_json,
            )
        ):
            console.print("[yellow]No fields to update; pass at least one option.[/yellow]")
            raise typer.Exit(1)

        try:
            result = run_tool(
                CharacterUpdateTool(),
                character_id=character_id,
                workspace=workspace,
                name=name,
                description=description,
                prompt=prompt,
                backstory=backstory,
                reaching_out=reaching_out,
                ai_profiles_json=ai_profiles_json,
                voice_profiles_json=voice_profiles_json,
                emotions_enabled=emotions,
                extras_json=extras_json,
            )
        except (WorkspaceError, ValueError, FileNotFoundError) as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(1) from exc

        console.print(f"[green]Updated character[/green] [bold]{result.character['id']}[/bold]")
        for w in result.warnings:
            console.print(f"[yellow]Warning: {w}[/yellow]")

    @character_app.command("delete")
    def character_delete(
        character_id: str = typer.Argument(..., help="Character id to delete."),
        workspace: Optional[str] = typer.Option(
            None, "--workspace", "-W", help="Workspace name (default: registry default)."
        ),
    ) -> None:
        """Delete a character (not allowed for the default)."""
        from ..tools.character import CharacterDeleteTool

        log.info("hiro character delete", character_id=character_id)
        try:
            result = run_tool(CharacterDeleteTool(), character_id=character_id, workspace=workspace)
        except WorkspaceError as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(1) from exc
        except ValueError as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(1) from exc

        if result.deleted:
            console.print(f"[green]Deleted character[/green] [bold]{result.character_id}[/bold].")
        else:
            console.print(f"[yellow]Character not found:[/yellow] {result.character_id}")
            raise typer.Exit(1)

    @character_app.command("upload-photo")
    def character_upload_photo(
        character_id: str = typer.Argument(..., help="Character id."),
        photo_file: Path = typer.Argument(..., help="Path to image file.", exists=True),
        workspace: Optional[str] = typer.Option(
            None, "--workspace", "-W", help="Workspace name (default: registry default)."
        ),
    ) -> None:
        """Copy an image into the character folder as photo.<ext>."""
        import base64

        from ..tools.character import CharacterUploadPhotoTool

        try:
            # Read here, where the person named the file; the running core, the workspace's one writer, writes it
            result = run_tool(
                CharacterUploadPhotoTool(),
                character_id=character_id,
                photo_base64=base64.b64encode(photo_file.read_bytes()).decode("ascii"),
                photo_suffix=photo_file.suffix,
                workspace=workspace,
            )
        except WorkspaceError as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(1) from exc
        except (ValueError, OSError) as exc:  # an unknown character, the file unreadable
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(1) from exc

        console.print(
            f"[green]Photo updated[/green] for [bold]{result.character_id}[/bold] "
            f"→ {result.photo_filename}"
        )
