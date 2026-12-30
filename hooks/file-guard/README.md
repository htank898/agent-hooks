# file-guard

Claude Code hooks that keep a workspace in the folder layout you choose. A new file in the wrong place is refused before it is written, with the places it could go instead. Everything is path matching. No model is called.

## Install

    claude plugin install file-guard --marketplace htank898/context-engineering-tools

Or [drag this folder into your project](../../README.md#as-plain-hooks) as a plain hook. To try the plugin from a local copy: `claude --plugin-dir ./hooks/file-guard`

It needs `python3` 3.9 or later and no packages. Blocking an edit when the hook itself crashes needs Claude Code 2.1.295 or later.

## Choose a layout

Nothing is enforced until a project has a `.claude/file-guard.json`. Run `/file-guard:file-layout`, or write it yourself:

    { "layout": "ace" }

| Layout | What it enforces |
| --- | --- |
| `ace` | [Nick Milo's ACE](https://blog.linkingyourthinking.com/notes/ace-folder-framework) for Obsidian. `Atlas`, `Calendar` and `Efforts`, with each effort under `On`, `Ongoing`, `Simmering` or `Sleeping`. |
| `para` | [Tiago Forte's PARA](https://fortelabs.com/the-p-a-r-a-method-a-universal-system-for-organizing-digital-information-75a9da8bfb37/). `Projects`, `Areas`, `Resources` and `Archives`, each holding subfolders and no loose files. |
| `johnny-decimal` | [Johnny Decimal](https://johnnydecimal.com/documentation/saving-files). `10-19 Area/11 Category/11.01 ID/`, with numbers that match their parent and are used once. Files only in ID folders. |
| `zettelkasten` | [Timestamped notes](https://zettelkasten.de/introduction/) side by side, such as `202006110955 Title.md`. Other files go in `Attachments`. |
| `data-science` | [Cookiecutter Data Science](https://cookiecutter-data-science.drivendata.org/). Data by stage, numbered notebooks, and raw data that can be added but not changed. |

Optional settings:

    {
      "layout": "ace",
      "root": "vault",
      "rename": { "On": "On fire", "Simmering": "Heating up" },
      "also": ["Inbox/", "Home.md"],
      "ignore": ["*.canvas", "Exports/*"]
    }

`root` is the folder the layout covers. `rename` uses your own names for its folders. `also` allows more files and folders at the top level. `ignore` leaves names or paths alone anywhere.

## Your own layout

Put an object in `layout` instead of a name. This one allows TypeScript in `src`, one level deep, and anything in `docs`:

    {
      "layout": {
        "files": ["package.json", "tsconfig.json"],
        "folders": {
          "src": { "about": "the code", "files": ["*.ts"], "folders": {} },
          "docs": { "about": "documentation" }
        }
      }
    }

Leave out `files` or `folders` to allow anything there. The top of [layout.py](scripts/layout.py) describes the rest, and the files in [layouts](layouts) are examples.

## What runs when

| Hook | What it does |
| --- | --- |
| SessionStart | Tells Claude the layout, and records what is already outside it. |
| PreToolUse on Write, Edit and NotebookEdit | Refuses a new file in the wrong place, and any change to a read-only one. |
| PreToolUse on Write, Edit and Bash | Asks you before Claude changes the settings. |
| Stop and SubagentStop | Checks the whole workspace, including files made through the shell or another tool. |

Files and folders that were already out of place never block anything, and new files can still go in those folders. If something is still out of place after two tries, the hook lets Claude stop and shows it to you.

Hidden files, `README.md`, `CLAUDE.md`, `AGENTS.md`, `LICENSE` and anything git ignores are allowed everywhere.

## Outside an agent

    python scripts/check.py ~/vault --layout para    # try a layout on a folder without changing anything
    python scripts/check.py ~/vault                  # check against its own settings; exits 1 if anything is outside
    python -m pytest ../../tests/file-guard

## Limits

- It checks names and places, not whether a note is in the *right* project or area.
- A shell command that moves or changes files is only checked when Claude finishes. Changed raw data is reported then, but the hook can't bring it back.
- Settings are read from the folder Claude was started in, so start it there.
