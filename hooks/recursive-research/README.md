# recursive-research

Makes any folder readable by agents. It starts at the deepest folders and works up, and leaves two things behind:

- **A README at every level**, with a summary, directions for where to look, a table of the files, and a map of the folders beneath.
- **A Markdown copy of every document.** `Lease.docx` gets a `Lease.docx.md`. The original is never changed.

They go beside the originals, or with `--context` into one [`.context` folder](#the-context-folder) in [Open Knowledge Format](#open-knowledge-format) that ordinary code keeps up to date.

## Run it

You need [uv](https://docs.astral.sh/uv/) and a signed-in [Claude Code](https://code.claude.com/docs).

    uv tool install "git+https://github.com/htank898/context-engineering-tools#subdirectory=hooks/recursive-research"

    recursive-research ~/Documents/Bakery --plan    # what it would cover. Changes nothing
    recursive-research ~/Documents/Bakery           # do it, or bring it up to date
    recursive-research ~/Documents/Bakery --context # the same, but in a separate .context folder
    recursive-research ~/Documents/Bakery --sync    # update copies, tables and links. Never calls Claude
    recursive-research ~/Documents/Bakery --check   # is it up to date? Exits with 1 if not. Never calls Claude
    recursive-research ~/Documents/Bakery --clean   # remove everything it wrote

`--model` picks the model (default `haiku`), `--jobs` the number of sessions at a time (default 4), and `--fresh` writes every README again.

Or install the plugin, which holds the same command, two skills that tell Claude when and how to use it (`recursive-research`, and `open-knowledge` for making and reading Open Knowledge Format), and the hooks described below:

    claude plugin install recursive-research --marketplace htank898/context-engineering-tools

Or [drag this folder into your project](../../README.md#as-plain-hooks) as a plain hook.

The skill and the hooks run with exactly the packages that `uv.lock` names, and stop if a download does not match its checksum. They need Python 3.10 or later on the computer, because they do not download Python either.

## The context folder

`--context` leaves the originals' folders untouched. Every copy goes into `.context`, in the same layout as the originals, with an `index.md` in place of each README. Text files such as `.csv` and `.txt` are copied too. An agent still works in the original folder, but reads the Markdown. The choice is remembered, so later runs need no flag.

### Open Knowledge Format

The context folder is a bundle in Google's [Open Knowledge Format](https://github.com/open-knowledge-format/open-knowledge-format) 0.3, so other tools that read the format can use it. Each copy starts like this:

    ---
    type: PDF Document
    title: "oven quote.pdf"
    description: "Quote from Bright Kitchens for a deck oven, 14,200 dollars, valid to 31 January."
    sources:
      - id: original
        resource: "../../suppliers/oven%20quote.pdf"
        title: "oven quote.pdf"
        last_modified: "2026-11-02T09:30:00Z"
    generated: { by: "recursive-research/0.3.0", at: "2026-12-30T14:21:50Z" }
    ---

`generated` is when the contents were last copied. There is never a `verified` entry, because nobody has checked the copy. Keys that you add at the top of the first `index.md`, such as `license`, are kept.

A context folder from before 0.3 is brought over on the next run, or when a session starts, without Claude.

**Keeping it current.** `--sync` follows new, changed, moved and deleted files without Claude. It marks descriptions that are out of date, and a normal run has Claude rewrite those. Files whose size and time are unchanged are not opened again.

With the plugin installed, hooks do this in Claude Code. They act only in folders where you have run the command with a context folder on this computer:

| When | What happens |
| --- | --- |
| A session starts in the folder | `--sync` converts everything new or changed, and Claude is told to read `.context` first. Claude is also told which documents could not be converted, and which files there are not in Open Knowledge Format. If the conversion itself fails, you see why |
| Claude tries to read a PDF | It is sent to the copy, which is updated first if the file changed. Asking for named pages still works |
| Claude tries to read a Word, Excel or PowerPoint file | Claude Code refuses these itself, before a hook can step in. Right after, a hook updates the copy and tells Claude to read that instead |
| Claude reads a copy | It is updated first if the original changed. No permission is asked if the session is in the same folder tree and the file is one this tool wrote |
| Claude edits a copy | Blocked, and pointed to the original |

`.context/memories` is left alone. It is where [agent-memory](../agent-memory/README.md), a separate plugin, keeps an agent's own notes.

Shell commands are not checked, so a script can still open an original or change a copy. Searching a context folder kept outside the project follows the usual permission rules.

**SharePoint, OneDrive and other synced folders.** OneDrive does not document any rule that skips names starting with a dot, and only an administrator can exclude a folder by name, with a [Windows policy](https://learn.microsoft.com/en-us/sharepoint/use-group-policy). So in a folder synced by OneDrive, SharePoint, iCloud Drive, Dropbox or Google Drive, the context folder is always used and is kept outside, in `~/.recursive-research`, where nothing uploads it. To share it with everyone who has the library, start with `--share-context`, which puts `.context` inside.

Files that are only in the cloud are listed, but not read, because reading would download them. `--download` reads them too. Afterwards they can go back to the cloud, and the copies stay valid until the file changes.

## How it works

Ordinary code decides the order, copies the documents, builds the tables and links, and checks the results. Claude writes only the descriptions and directions.

1. Folders are grouped by depth. A level starts only when the level below it is finished.
2. Each folder gets its own headless session with an empty context. It sees that folder's files, and the finished notes of the folders directly beneath, never their files. A folder with a lot in it is split across several sessions.
3. The answer must describe every file and may only point at paths that exist. Otherwise it goes back, up to twice. Whatever is still wrong is left out and reported.
4. Answers are kept in a `.recursive-research` folder next to the output. On the next run, only folders whose contents or notes from below changed get a new session. Commit that folder if you share the tree.

A README that a person wrote is kept as it is, with the guide added below it between two marker lines. In a context folder it is copied like any other file.

## What gets read

| Files | What happens |
| --- | --- |
| Text, code, Markdown, CSV | Read as they are |
| `.docx` `.pptx` `.xlsx` `.pdf` `.msg` `.epub` | Copied into Markdown |
| `.doc` `.ppt` `.xls` `.rtf` `.odt` and similar | Copied too, if LibreOffice is installed |
| Pictures, audio, video, scanned PDFs | Listed as not read |
| Likely secrets, such as `*.key` and `credentials*` | Listed as not read |
| Hidden files, links, `node_modules` and similar, anything git ignores | Skipped |

To skip more, put names or path patterns in `.recursive-researchignore` at the top of the folder, one per line.

- Copies hold the text. Pictures and charts stay in the original.
- Word headers, comments and text boxes are added at the end of the copy. Excel copies keep cell addresses and formulas.
- Claude sees the first 6,000 and last 1,500 characters of a long file, and its headings in between. The copy itself is complete.
- Text from the files is sent to Claude. Secrets are recognized by file name only, so one pasted into an ordinary document is not caught.
- Descriptions are a model's summary and can add small details the files do not support. Take facts from the file or its copy. `--model sonnet` uses a larger model.
- Sessions have no tools, so instructions hidden in a file have nothing to act with. They could still skew a description.

## Test

    uv run python -m unittest discover tests
