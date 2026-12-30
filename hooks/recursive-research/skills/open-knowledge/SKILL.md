---
name: open-knowledge
description: Turn a folder of files into an Open Knowledge Format (OKF) bundle that agents can read, keep it current, or answer questions from one. Converts Word, Excel, PowerPoint, PDF and text files to Markdown with a type, description and source on each, and writes an index.md per folder. Use when asked for OKF, Google's Open Knowledge Format or a knowledge bundle from existing files, or when a folder has an index.md with okf_version.
---

# Open Knowledge Format from a folder of files

If a path below still says CLAUDE_PLUGIN_ROOT, this is not installed as a plugin. Use `.claude/hooks/recursive-research` in the project instead.

[OKF](https://github.com/open-knowledge-format/open-knowledge-format/blob/main/SPEC.md) is a folder of Markdown files. Each has frontmatter that says what it is and where it came from, and an `index.md` in every folder lists what is there. The command below writes version 0.3 of it into a `.context` folder. Do not convert files or write the frontmatter yourself.

    uv run --locked --isolated --no-dev --no-editable --no-python-downloads --project "${CLAUDE_PLUGIN_ROOT}" recursive-research FOLDER --context

It needs [uv](https://docs.astral.sh/uv/), Python 3.10 or later and a signed-in `claude` command.

## Make a bundle

1. Run it with `--plan` added. This changes nothing. Tell the user how many folders it covers, since each is a Claude session on their account, and which files it takes for secrets.
2. If the user has not already asked for the run itself, get their go-ahead. It sends text from the files to Claude. To convert without that, use `--sync`: the bundle is still valid, but has no descriptions.
3. Run it, in the background if there are more than about 20 folders. If it says the folder has READMEs beside its files, it was set up the other way. Ask before running `--clean` to switch.
4. Report where the bundle is and everything under "Worth a look".

Run the same command again after files change. `--sync` updates everything but the descriptions, and `--check` says whether anything is out of date.

## Answer from a bundle

1. Read the top `index.md`, then follow its links down. Open only the files you need.
2. Take facts from the body of a file. Its `description` is a model's summary.
3. Name the original, under `sources`, when you say where a fact came from.
4. Nothing here has a `verified` entry, which in OKF means unverified. Say so if the user asks how far to trust it. In a bundle from elsewhere, also heed `status`, `superseded_by` and `stale_after`.

## Change it

Change the original file and run the command again. Edits to the copies are lost. The one exception is the frontmatter of the top `index.md`, where added keys such as `license` are kept.

## Hand it to someone else

Copy the `.context` folder without its `.recursive-research` and `memories` folders, under a name that does not start with a dot. Tell the user first that:

- the top `index.md` names the folder's full path on this computer
- links to the originals only work next to them
- the text of every document that was read is in there

`memories` holds an agent's private notes about the user. Never hand it over.

## What this does not do

It makes one file per document. To write new entries that are not documents, such as a metric, a database table or a playbook, use the `okf-generate` skill from the OKF project, in a folder of its own.
