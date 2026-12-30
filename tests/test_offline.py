"""Tests for the built-in offline natural-language planner."""

import pytest

from jarvis_hud.actions import assess_command
from jarvis_hud.offline import clean_prompt, offline_plan


def plan_one(prompt):
    result = offline_plan(prompt)
    assert result is not None, f"offline planner did not understand: {prompt!r}"
    message, actions = result
    assert message
    assert len(actions) == 1
    return actions[0]


@pytest.mark.parametrize(
    ("prompt", "app"),
    [
        ("open firefox", "firefox"),
        ("Open Firefox.", "firefox"),
        ("launch visual studio code", "visual studio code"),
        ("start spotify", "spotify"),
        ("open my browser", "browser"),
        ("open a new terminal", "terminal"),
        ("open the terminal window", "terminal"),
        ("hey jarvis, can you open firefox please?", "firefox"),
        ("Jarvis, please open the firefox app", "firefox"),
        ("I want you to launch obs studio", "obs studio"),
    ],
)
def test_open_app(prompt, app):
    action = plan_one(prompt)
    assert action.kind == "open_app"
    assert action.params["app"] == app


@pytest.mark.parametrize(
    ("prompt", "url"),
    [
        ("open github.com", "https://github.com"),
        ("open https://example.com/docs?q=1", "https://example.com/docs?q=1"),
        ("visit youtube", "https://www.youtube.com"),
        ("open youtube in browser", "https://www.youtube.com"),
        ("go to localhost:3000", "http://localhost:3000"),
        ("browse 192.168.1.1/admin", "https://192.168.1.1/admin"),
        ("open gmail", "https://mail.google.com"),
        ("open google maps", "https://maps.google.com"),
        ("open the website example.org", "https://example.org"),
        ("github.com", "https://github.com"),
        ("open https://youtu.be/dQw4w9WgXcQ", "https://youtu.be/dQw4w9WgXcQ"),
    ],
)
def test_open_url(prompt, url):
    action = plan_one(prompt)
    assert action.kind == "open_url"
    assert action.params["url"] == url


@pytest.mark.parametrize(
    ("prompt", "query"),
    [
        ("play lofi hip hop on YouTube", "lofi hip hop"),
        ("play the song Shape of You on youtube", "Shape of You"),
        ("play youtube video rust tutorial", "rust tutorial"),
        ("play video games on youtube", "video games"),
        ("watch MrBeast on yt", "MrBeast"),
        ("search youtube for rust tutorials", "rust tutorials"),
        ("search for lofi on youtube", "lofi"),
        ("find lofi in yt", "lofi"),
        ("youtube: jazz", "jazz"),
        ("yt lofi beats", "lofi beats"),
        ("youtube", None),
        ("play youtube", None),
        ("play rock and roll on youtube", "rock and roll"),
        ("play lofi in the browser", "lofi"),
    ],
)
def test_youtube(prompt, query):
    action = plan_one(prompt)
    if query is None:
        assert action.kind == "open_url"
        assert action.params["url"] == "https://www.youtube.com"
    else:
        assert action.kind == "youtube_play"
        assert action.params["query"] == query


def test_play_youtube_url_opens_url_directly():
    action = plan_one("play https://www.youtube.com/watch?v=dQw4w9WgXcQ")
    assert action.kind == "open_url"
    assert action.params["url"] == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"


@pytest.mark.parametrize(
    ("prompt", "query"),
    [
        ("google rust async tutorial", "rust async tutorial"),
        ("search for best pizza near me", "best pizza near me"),
        ("search the web for PyQt6 tutorials", "PyQt6 tutorials"),
        ("look up python pathlib", "python pathlib"),
        ("lookup linux mint", "linux mint"),
    ],
)
def test_web_search(prompt, query):
    action = plan_one(prompt)
    assert action.kind == "open_url"
    assert action.params["url"].startswith("https://www.google.com/search?q=")
    assert query.replace(" ", "+") in action.params["url"]


def test_create_empty_folder():
    action = plan_one("create folder ~/projects/demo")
    assert action.kind == "create_structure"
    assert action.params == {"path": "~/projects/demo", "structure": {}}


def test_create_folder_called_in_place():
    action = plan_one("create a folder called demo in ~/projects")
    assert action.params == {"path": "~/projects/demo", "structure": {}}


def test_create_folder_using_place_alias():
    action = plan_one("make a folder named demo in my projects folder")
    assert action.params == {"path": "~/projects/demo", "structure": {}}


def test_create_folder_with_labeled_sections():
    action = plan_one(
        "create folder ~/projects/demo with folders src, tests and files README.md, src/main.py"
    )
    assert action.params["path"] == "~/projects/demo"
    assert action.params["structure"] == {
        "src": {"main.py": ""},
        "tests": {},
        "README.md": "",
    }


def test_create_folder_with_postfix_folders():
    action = plan_one(
        "create folder ~/x with a src folder, tests folder and a README.md file"
    )
    assert action.params["structure"] == {"src": {}, "tests": {}, "README.md": ""}


def test_create_folder_with_nested_file_paths():
    action = plan_one("create folder ~/x with src/main.py, src/utils.py and README.md")
    assert action.params["structure"] == {
        "src": {"main.py": "", "utils.py": ""},
        "README.md": "",
    }


def test_create_folder_quoted_path_and_files():
    action = plan_one('create folder "~/My Project" with files "notes.txt", "src/app.py"')
    assert action.params["path"] == "~/My Project"
    assert action.params["structure"] == {"notes.txt": "", "src": {"app.py": ""}}


def test_create_file_with_content():
    action = plan_one(r"create file ~/notes/ideas.txt with content Buy milk\nCall mom")
    assert action.params == {
        "path": "~/notes",
        "structure": {"ideas.txt": "Buy milk\nCall mom"},
    }


def test_create_file_called_in_directory():
    action = plan_one("create a file called notes.txt in ~/Documents with content Hello world")
    assert action.params == {
        "path": "~/Documents",
        "structure": {"notes.txt": "Hello world"},
    }


def test_create_file_content_keeps_ampersands_and_commas():
    action = plan_one("create file ~/todo.txt with content salt, pepper and oil")
    assert action.params["structure"] == {"todo.txt": "salt, pepper and oil"}


def test_create_file_uses_place_alias():
    action = plan_one("create file notes.txt in documents with content hi")
    assert action.params == {"path": "~/Documents", "structure": {"notes.txt": "hi"}}


def test_create_multiple_files():
    result = offline_plan("create files ~/a.txt and ~/b.txt")
    assert result is not None
    _, actions = result
    assert [a.params["path"] for a in actions] == ["~", "~"]
    assert [a.params["structure"] for a in actions] == [{"a.txt": ""}, {"b.txt": ""}]


def test_create_python_project_template():
    action = plan_one("create a python project called todo-app in ~/projects")
    assert action.kind == "create_structure"
    assert action.params["path"] == "~/projects/todo-app"
    structure = action.params["structure"]
    assert set(structure) == {"main.py", "README.md", "requirements.txt", ".gitignore"}
    assert "Hello from todo-app!" in structure["main.py"]
    assert structure["README.md"].startswith("# todo-app")


def test_create_folder_structure_for_python_project():
    action = plan_one("create a folder structure for a python project in ~/projects/demo")
    assert action.params["path"] == "~/projects/demo"
    assert "main.py" in action.params["structure"]


def test_create_web_project_template():
    action = plan_one("create a website called portfolio in ~/projects")
    assert action.params["path"] == "~/projects/portfolio"
    assert {"index.html", "style.css", "script.js", "README.md"} <= set(
        action.params["structure"]
    )
    assert "portfolio" in action.params["structure"]["index.html"]


def test_create_web_project_with_explicit_files():
    action = plan_one(
        "create a website called portfolio in ~/projects with index.html, style.css, script.js"
    )
    assert action.params["structure"] == {"index.html": "", "style.css": "", "script.js": ""}


def test_create_react_project_template():
    action = plan_one("create a react app called dashboard in ~/code")
    structure = action.params["structure"]
    assert action.params["path"] == "~/code/dashboard"
    assert "src" in structure and "App.jsx" in structure["src"]
    assert '"name": "dashboard"' in structure["package.json"]


def test_create_node_project_template():
    action = plan_one("create a node project called api in ~/code")
    structure = action.params["structure"]
    assert "package.json" in structure and "index.js" in structure


def test_create_generic_project_template():
    action = plan_one("create a project called experiment in ~/code")
    assert action.params["structure"] == {
        "README.md": "# experiment\n\nCreated with JarvisHUD.\n",
        "src": {},
    }


def test_create_folder_in_project_with_named():
    action = plan_one('make a folder named "My Notes" in documents with files todo.txt')
    assert action.params["path"] == "~/Documents/My Notes"
    assert action.params["structure"] == {"todo.txt": ""}


def test_create_folder_with_file_content():
    action = plan_one("create folder ~/x with file notes.txt containing hello world")
    assert action.params["structure"] == {"notes.txt": "hello world"}


def test_mkdir_direct():
    action = plan_one("mkdir -p ~/a/b/c")
    assert action.params == {"path": "~/a/b/c", "structure": {}}


def test_mkdir_multiple_paths():
    result = offline_plan("mkdir -p ~/a ~/b")
    assert result is not None
    _, actions = result
    assert [a.params["path"] for a in actions] == ["~/a", "~/b"]


def test_mkdir_with_shell_chain_falls_back_to_shell():
    action = plan_one("mkdir -p ~/a && mkdir ~/b")
    assert action.kind == "run_command"
    assert action.params["command"] == "mkdir -p ~/a && mkdir ~/b"


def test_create_path_with_parent_traversal_is_rejected():
    # The root path is user-controlled and allowed; structure entries are not.
    result = offline_plan("create folder ~/x with files ../../etc/passwd")
    assert result is None


@pytest.mark.parametrize(
    ("prompt", "expected"),
    [
        ("install htop", "sudo apt-get install -y htop"),
        ("install htop and neofetch using apt", "sudo apt install -y htop neofetch"),
        ("uninstall htop", "sudo apt-get remove -y htop"),
        ("remove package htop", "sudo apt-get remove -y htop"),
        ("install visual studio code", "sudo apt-get install -y code"),
    ],
)
def test_install_natural_language(prompt, expected, monkeypatch):
    monkeypatch.setattr("jarvis_hud.offline.shutil.which", lambda name: "/usr/bin/apt-get" if name == "apt-get" else None)
    action = plan_one(prompt)
    assert action.kind == "run_command"
    assert action.params["command"] == expected
    assert assess_command(action.params["command"]).requires_confirmation


def test_install_with_explicit_package_manager_does_not_depend_on_detection(monkeypatch):
    monkeypatch.setattr("jarvis_hud.offline.shutil.which", lambda name: None)
    action = plan_one("install neofetch using pacman")
    assert action.params["command"] == "sudo pacman -S --noconfirm neofetch"


@pytest.mark.parametrize(
    ("prompt", "command"),
    [
        ("run sudo apt update", "sudo apt update"),
        ("execute ls -la", "ls -la"),
        ("run echo hello in a new terminal window", "echo hello"),
        ("run `echo hi`", "echo hi"),
        ("terminal: echo hi", "echo hi"),
        ("shell: docker ps", "docker ps"),
        ("open terminal and run sudo apt-get install -y neofetch", "sudo apt-get install -y neofetch"),
        ("sudo apt update", "sudo apt update"),
        ("apt install htop", "apt install htop"),
        ("pip install requests", "pip install requests"),
        ("git status", "git status"),
        ("`uname -a`", "uname -a"),
        ("run the command echo hello", "echo hello"),
    ],
)
def test_run_command(prompt, command):
    action = plan_one(prompt)
    assert action.kind == "run_command"
    assert action.params["command"] == command


def test_compound_requests():
    result = offline_plan("open firefox and play lofi on youtube")
    assert result is not None
    message, actions = result
    assert "in order" in message
    assert [a.kind for a in actions] == ["open_app", "youtube_play"]
    assert actions[0].params["app"] == "firefox"
    assert actions[1].params["query"] == "lofi"


def test_compound_create_and_create():
    result = offline_plan(
        "create folder ~/projects/demo and create file ~/projects/demo/README.md with content # Demo"
    )
    assert result is not None
    _, actions = result
    assert [a.kind for a in actions] == ["create_structure", "create_structure"]
    assert actions[0].params == {"path": "~/projects/demo", "structure": {}}
    assert actions[1].params == {
        "path": "~/projects/demo",
        "structure": {"README.md": "# Demo"},
    }


def test_compound_google_search_then_open():
    result = offline_plan("search for cats and open github.com")
    assert result is not None
    _, actions = result
    assert [a.kind for a in actions] == ["open_url", "open_url"]
    assert actions[0].params["url"].startswith("https://www.google.com/search?q=cats")
    assert actions[1].params["url"] == "https://github.com"


def test_play_rock_and_roll_is_not_split():
    action = plan_one("play rock and roll on youtube")
    assert action.params["query"] == "rock and roll"


@pytest.mark.parametrize(
    "prompt",
    [
        "",
        "   ",
        "what is the meaning of life?",
        "tell me a joke",
        "hello",
        "create folder",
    ],
)
def test_unparseable_prompts_return_none(prompt):
    assert offline_plan(prompt) is None


def test_clean_prompt_variants():
    assert clean_prompt("Hey Jarvis, can you please open firefox?") == "open firefox?"
    assert clean_prompt("I'd like you to play jazz on youtube") == "play jazz on youtube"
    assert clean_prompt("help me create folder ~/x") == "create folder ~/x"
    assert clean_prompt("  jarvis: open gmail  ") == "open gmail"
