# open-knowledge

Converts every document in a folder into Google's [Open Knowledge Format](https://github.com/open-knowledge-format/open-knowledge-format), so that agents can read what is in Word, Excel, PowerPoint and PDF files. That format is plain Markdown with a few lines at the top that say what a file is and where it came from.

The result goes in a `.context` folder, in the same layout as the originals, which are never changed. Hooks keep it current and structured correctly. Ordinary code does all of it, and no model is called.

    Bakery/                          Bakery/.context/
      suppliers/                       index.md
        oven quote.pdf                 suppliers/
        flour.csv                        index.md
                                         oven quote.pdf.md
                                         flour.csv.md

To have a README written for every folder as well, see [recursive-research](https://github.com/htank898/recursive-research). It reads these copies.

## Use it

It comes with [context-engine](../../README.md), and also loads by itself with `claude --plugin-dir context-engine/parts/open-knowledge`.

That is all. When a session starts in a project that has Word, Excel, PowerPoint, PDF or similar files, the hook converts everything and keeps it current from then on. The first time can take a few minutes, because it also installs the packages that read documents.

To leave some files out, put names or path patterns in `.contextignore` at the top of the folder, one per line. A line with `*` turns it off for that project. In a git repository, add `.context/` to `.gitignore` unless you want the copies committed.

`/open-knowledge` does the same for any other folder, or run the command yourself:

    python3 scripts/context.py ~/Documents/Bakery            # make it, or bring it up to date
    python3 scripts/context.py ~/Documents/Bakery --plan     # what it would cover. Changes nothing
    python3 scripts/context.py ~/Documents/Bakery --check    # current and structured correctly? Exits with 1 if not
    python3 scripts/context.py ~/Documents/Bakery --clean    # remove everything it wrote

It needs Python 3.10 or later. The first run puts the packages that read documents (about 250 MB) in `~/.dot-context/python`, exactly those that `requirements.txt` names, and stops if a download does not match its checksum.

## What the hooks do

They leave a `.context` folder alone that came with a download or from another tool, until you run the command on it yourself.

| When | What happens |
| --- | --- |
| A session starts in the folder | Everything new or changed is converted, and Claude is told to read `.context` first, which documents could not be converted, and what is there that does not belong. If the conversion itself fails, you see why |
| Claude tries to read a PDF | It is sent to the copy, which is updated first if the file changed. Asking for named pages still works |
| Claude tries to read a Word, Excel or PowerPoint file | Claude Code refuses these itself, before a hook can step in. Right after, a hook updates the copy and tells Claude to read that instead |
| Claude reads a copy | It is updated first if the original changed. No permission is asked if the session is in the same folder tree and the file is one this tool wrote |
| Claude writes or edits in `.context` | Blocked, and pointed to the original |
| Claude finishes | `.context` is put in order again, whatever a shell command did to it or to the originals. If there is a new file in it that does not belong, Claude is sent back once to move it |

**Structured correctly** means that `.context` holds one copy per document and one `index.md` per folder and nothing else, that each copy matches its original and was not edited, and that the frontmatter is right. Files that this tool did not write are reported, never deleted. Two folders in it belong to other plugins and are left alone: `memories`, for an agent's own notes ([agent-memory](../agent-memory/README.md)), and `recursive-research`, for the READMEs that Claude writes ([recursive-research](https://github.com/htank898/recursive-research)). The top `index.md` lists the topics and the glossary it found, and the pages here use its descriptions and tags. Those are Claude's words, passed on for as long as the file has not changed since.

A shell command can still open an original. Searching a context folder kept outside the project follows the usual permission rules.

## Reading only the context folder

Out of the box, only documents such as Word files and PDFs are read through their copies. With this in `.claude/context-engine.json`, or in `~/.claude/context-engine.json` for all your projects, text files are too, so that `.context` is the one place Claude reads:

    { "open-knowledge": { "only": true } }

| Claude tries to | What happens |
| --- | --- |
| Read a document or text file outside `.context` | Refused, and pointed to the copy. The copy is made or updated first, so a file that was added a moment ago is not a dead end |
| Search outside `.context` | Refused, and pointed to the same folder in `.context`. A search limited to code, such as `--include="*.py"`, goes on |
| Show or search originals with a shell command such as `cat`, `head`, `sed` or `grep` | The same |
| Read code, settings or a picture, which have no copy, or a document that can't be converted | Nothing changes |
| Look at pages of a PDF, by asking for them by number | Nothing changes, because a copy has only the text |
| Edit or write an original | Nothing changes. Changes belong there, and the copy follows |

It is there to keep the context small, not to keep anything secret. A script, `find -exec` or a program that Claude writes can still read an original. In this mode a project with only text files gets a `.context` folder as well.

## Open Knowledge Format

The context folder is a bundle in version 0.3 of the format, so other tools that read it can use it. Each copy starts like this:

    ---
    type: PDF Document
    title: "oven quote.pdf"
    description: "Starts: \"Oven quote from Bright Kitchens. Total 14,200 dollars, valid to 31 Jan.\""
    sources:
      - id: original
        resource: "../../suppliers/oven%20quote.pdf"
        title: "oven quote.pdf"
        last_modified: "2026-11-02T09:30:00Z"
    generated: { by: "open-knowledge/0.2.0", at: "2026-12-30T14:21:50Z" }
    ---

The description is how the document starts, or the names of a workbook's sheets. If recursive-research has described the file, it is that description instead, and `tags` has its subjects. `generated` is when the contents were last copied. There is never a `verified` entry, because nobody has checked the copy. Keys that you add at the top of the first `index.md`, such as `license`, are kept.

## What gets copied

| Files | What happens |
| --- | --- |
| `.docx` `.pptx` `.xlsx` `.pdf` `.msg` `.epub` | Copied |
| `.doc` `.ppt` `.xls` `.rtf` `.odt` and similar | Copied, if LibreOffice is installed |
| `.md` `.txt` `.csv` `.html` and similar | Copied, so that everything is in one place |
| Code, pictures, audio, video, scanned PDFs | Listed in `index.md`, not copied |
| Likely secrets, such as `*.key` and `credentials*` | Listed as not read. They are recognized by file name only |
| Hidden files, links, `node_modules` and similar, anything git ignores | Skipped |

- Copies hold the text. Pictures and charts stay in the original.
- Word headers, comments and text boxes are added at the end of the copy. Excel copies keep cell addresses and formulas.

## SharePoint, OneDrive and other synced folders

OneDrive does not document any rule that skips names starting with a dot, and only an administrator can exclude a folder by name, with a [Windows policy](https://learn.microsoft.com/en-us/sharepoint/use-group-policy). So in a folder synced by OneDrive, SharePoint, iCloud Drive, Dropbox or Google Drive, the context folder is kept outside, in `~/.dot-context`, where nothing uploads it. To share it with everyone who has the library, start with `--share`, which puts `.context` inside.

Files that are only in the cloud are listed, but not read, because reading would download them. `--download` reads them too. Afterwards they can go back to the cloud, and the copies stay valid until the file changes.

## Coming from dot-context or recursive-research

This tool was called dot-context. It carries on with what that made, without converting anything again. The folders `.context/.dot-context` and `~/.dot-context` and the marker at the top of each copy keep the old name, because recursive-research finds the copies by it.

Until its version 0.4, recursive-research made the `.context` folder. This one carries on with what is there the next time a session starts in the folder. Descriptions that Claude wrote for each file are replaced, because no model is involved any more. A `.recursive-researchignore` file is still followed if there is no `.contextignore`.

## Test

    python3 -m venv /tmp/dev && /tmp/dev/bin/pip install --no-deps --require-hashes -r requirements.txt
    /tmp/dev/bin/pip install python-docx pyyaml reportlab
    /tmp/dev/bin/python -m unittest discover ../../../tests/open-knowledge
