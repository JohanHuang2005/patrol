from pathlib import Path

import pytest
from patrol.codex_tui import (
    app_server_config_args,
    build_tui_command,
    codex_environment,
    profile_name,
)


def test_tui_command_preserves_codex_arguments_and_adds_only_remote() -> None:
    assert build_tui_command(
        "codex",
        ["-p", "local-reverse", "-C", "/workspace", "hello"],
        "ws://127.0.0.1:4512",
    ) == [
        "codex",
        "--remote",
        "ws://127.0.0.1:4512",
        "-p",
        "local-reverse",
        "-C",
        "/workspace",
        "hello",
    ]


def test_no_profile_or_override_keeps_app_server_default_config(tmp_path: Path) -> None:
    assert app_server_config_args(["-C", "/workspace"], codex_home=tmp_path) == []


def test_profile_is_applied_to_the_app_server_without_rewriting_codex_home(
    tmp_path: Path,
) -> None:
    (tmp_path / "local-reverse.config.toml").write_text(
        'model_provider = "local"\n'
        'model = "gpt-test"\n'
        "[model_providers.local]\n"
        'name = "Local"\n'
        'base_url = "http://127.0.0.1:4141/v1"\n'
        'wire_api = "responses"\n',
        encoding="utf-8",
    )

    assert app_server_config_args(
        [
            "-p",
            "local-reverse",
            "-m",
            "gpt-override",
            "-c",
            'model_reasoning_effort="xhigh"',
        ],
        codex_home=tmp_path,
    ) == [
        "-c",
        'model_provider="local"',
        "-c",
        'model="gpt-test"',
        "-c",
        (
            'model_providers={"local"={"name"="Local",'
            '"base_url"="http://127.0.0.1:4141/v1","wire_api"="responses"}}'
        ),
        "-c",
        'model="gpt-override"',
        "-c",
        'model_reasoning_effort="xhigh"',
    ]


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        (["-p", "one"], "one"),
        (["--profile", "two"], "two"),
        (["--profile=three"], "three"),
        (["hello"], None),
    ],
)
def test_profile_name_matches_codex_cli_forms(args: list[str], expected: str | None) -> None:
    assert profile_name(args) == expected


def test_wrapper_rejects_a_second_remote_endpoint() -> None:
    with pytest.raises(ValueError, match="owns --remote"):
        build_tui_command(
            "codex",
            ["--remote", "ws://127.0.0.1:9999"],
            "ws://127.0.0.1:4513",
        )


def test_connection_is_visible_to_codex_and_all_commands_it_launches(tmp_path: Path) -> None:
    connection = tmp_path / "connection.json"
    environment = codex_environment({"PATH": "/bin"}, connection)

    assert environment["PATROL_CODEX_CONNECTION"] == str(connection.resolve())
