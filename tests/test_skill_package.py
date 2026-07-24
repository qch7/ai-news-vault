from pathlib import Path

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SKILL_ROOT = PROJECT_ROOT / "skills" / "ai-news"


def test_standalone_folder_is_an_installable_ai_news_skill() -> None:
    skill_text = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
    _, frontmatter, body = skill_text.split("---", 2)
    metadata = yaml.safe_load(frontmatter)

    assert metadata["name"] == "ai-news"
    assert "OpenAI News" in metadata["description"]
    assert "Claude Blog" in metadata["description"]
    assert "uv run --project scripts ai-news" in body
    assert not (SKILL_ROOT / "tests").exists()
    assert not (SKILL_ROOT / "output").exists()
    assert not (SKILL_ROOT / "runtime").exists()


def test_skill_agent_metadata_and_portable_config() -> None:
    agent_metadata = yaml.safe_load(
        (SKILL_ROOT / "agents" / "openai.yaml").read_text(encoding="utf-8")
    )
    skill_config = yaml.safe_load(
        (SKILL_ROOT / "scripts" / "config.yaml").read_text(encoding="utf-8")
    )

    assert "$ai-news" in agent_metadata["interface"]["default_prompt"]
    assert skill_config["output"]["dir"] == "output"
    assert skill_config["output"]["save_html"] is False
    assert skill_config["language"] == "en"
    assert skill_config["auto_pass"] is True


def test_root_gitignore_does_not_exclude_bundled_skill_config() -> None:
    gitignore = (PROJECT_ROOT / ".gitignore").read_text(encoding="utf-8")

    assert "/config.yaml" in gitignore.splitlines()
    assert "config.yaml" not in {
        line for line in gitignore.splitlines() if not line.startswith("/")
    }


def test_public_example_config_is_portable() -> None:
    example_path = PROJECT_ROOT / "config.example.yaml"
    example_text = example_path.read_text(encoding="utf-8")
    example_config = yaml.safe_load(example_text)

    assert "D:/" not in example_text
    assert "C:/" not in example_text
    assert example_config["output"]["dir"] == "output"
    assert example_config["output"]["save_html"] is False
    assert example_config["language"] == "en"
    assert example_config["auto_pass"] is False


def test_standalone_scripts_match_main_cli_package() -> None:
    source_package = PROJECT_ROOT / "ai_news_vault"
    bundled_package = SKILL_ROOT / "scripts" / "ai_news_vault"
    source_files = {path.name for path in source_package.glob("*.py")}
    bundled_files = {path.name for path in bundled_package.glob("*.py")}

    assert bundled_files == source_files
    for filename in source_files:
        assert (bundled_package / filename).read_bytes() == (source_package / filename).read_bytes()
