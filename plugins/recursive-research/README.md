# recursive-research

Makes any folder readable by agents. It starts at the deepest folders and works up, and leaves two things behind:

- **A README at every level**, with a summary, directions for where to look, a table of the files, and a map of the folders beneath.
- **A Markdown copy of every document.** `Lease.docx` gets a `Lease.docx.md` beside it. The original is never changed.

## Run it

You need [uv](https://docs.astral.sh/uv/) and a signed-in [Claude Code](https://code.claude.com/docs).

    uv tool install "git+https://github.com/htank898/context-engineering-tools#subdirectory=plugins/recursive-research"

    recursive-research ~/Documents/Bakery --plan    # what it would cover. Changes nothing
    recursive-research ~/Documents/Bakery           # do it, or bring it up to date
    recursive-research ~/Documents/Bakery --check   # is it up to date? Exits with 1 if not. Never calls Claude
    recursive-research ~/Documents/Bakery --clean   # remove everything it wrote

`--model` picks the model (default `haiku`), `--jobs` the number of sessions at a time (default 4), and `--fresh` writes every README again.

Or install the plugin, which holds the same command and a skill that tells Claude when and how to use it:

    /plugin marketplace add htank898/context-engineering-tools
    /plugin install recursive-research@context-engineering-tools

## How it works

Ordinary code decides the order, copies the documents, builds the tables and links, and checks the results. Claude writes only the descriptions and directions.

1. Folders are grouped by depth. A level starts only when the level below it is finished.
2. Each folder gets its own headless session with an empty context. It sees that folder's files, and the finished notes of the folders directly beneath, never their files. A folder with a lot in it is split across several sessions.
3. The answer must describe every file and may only point at paths that exist. Otherwise it goes back, up to twice. Whatever is still wrong is left out and reported.
4. Answers are kept in `.recursive-research/`. On the next run, only folders whose contents or notes from below changed get a new session. Commit that folder if you share the tree.

A README that a person wrote is kept as it is, with the guide added below it between two marker lines.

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
