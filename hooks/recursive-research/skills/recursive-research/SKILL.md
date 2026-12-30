---
name: recursive-research
description: Make a folder of files readable by agents. Copies Word, Excel, PowerPoint and PDF files into Markdown and writes a README at every level, from the deepest folder up. Use when asked to document, map, index or prepare a folder for AI use, to set up or refresh a .context folder for SharePoint or other shared documents, to bring those READMEs up to date, or to find something in a folder that has them.
---

# Recursive research

If a path below still says CLAUDE_PLUGIN_ROOT, this is not installed as a plugin. Use `.claude/hooks/recursive-research` in the project instead.

The command does the work. It walks the folder in a fixed order, starts one fresh headless Claude session per folder, and rolls the notes up to the top. Do not write or edit the READMEs or the Markdown copies yourself.

    uv run --locked --isolated --no-dev --no-editable --no-python-downloads --project "${CLAUDE_PLUGIN_ROOT}" recursive-research FOLDER

It needs [uv](https://docs.astral.sh/uv/), Python 3.10 or later and a signed-in `claude` command.

## Document a folder

1. Run it with `--plan` first. This changes nothing. Tell the user how many folders it covers, since each is a Claude session on their account, and which files it takes for secrets.
2. Choose where the output goes. Add `--context` when the folder is mostly Word, Excel, PowerPoint or PDF files, or when the user does not want new files among theirs. It writes to a separate `.context` folder in Open Knowledge Format, with an `index.md` in place of each README. A synced folder (SharePoint, OneDrive and similar) always gets this, kept outside the folder so that it is not uploaded. Use `--share-context` only if the user wants it uploaded for others.
3. If `--plan` counts files that are only in the cloud, ask before adding `--download`. It can be a lot of data.
4. If something should be left out, list it in a `.recursive-researchignore` file at the top of the folder, one name or path pattern per line.
5. If the user has not already asked for the run itself, get their go-ahead. It writes many files, and sends text from the files to Claude.
6. Run it without `--plan`, in the background if there are more than about 20 folders. If it stops, fix the cause it names and run it again. Finished folders are kept.
7. Report where to start (the top `README.md`, or `index.md` in a context folder) and everything under "Worth a look".

## Keep it up to date

Run the same command again. Only folders whose contents changed get a new session. `--sync` updates the copies, tables and links without any session. `--check` says what is out of date without starting any.

## Find something in a documented folder

Start at the top `README.md`, or `index.md` in a context folder. Follow "Where to look", then the same page in the folder it points to. Open the `.md` copy of a document rather than the original. These pages are summaries, so confirm any fact in the file itself.

## Undo

`--clean` removes every README and copy the command wrote. Text that people wrote stays.
