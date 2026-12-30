"""recursive-research: document a folder tree from the bottom up, one fresh Claude session per folder."""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import convert, files, layout, okf, readme, tree, writer

FORMAT = 1  # raise it when a change to the prompts should rewrite every README
START_CHARS, END_CHARS, MAX_HEADINGS = 6000, 1500, 60
BATCH_CHARS, BATCH_FILES = 120_000, 40
BELOW_CHARS = 80_000
MAX_READ = 5_000_000
NOT_YET, NEW = "Not described yet.", "New. Not described yet."


class Stale(Exception):
    """Raised by --check when a README or copy would change."""


class Run:
    """One pass over the tree. mode is "full", "sync" (no Claude) or "check" (no Claude, and nothing is written)."""

    def __init__(self, where, mode, claude=None, fresh=False, download=False):
        self.where, self.root, self.mode, self.claude = where, where.root, mode, claude
        self.check, self.fresh, self.download = mode == "check", fresh, download
        self.state_path = where.state / "cache.json"
        self.state = {"folders": {}, "unreadable": {}, "seen": {}}
        self.seen, self.behind = {}, []
        if self.state_path.is_file():
            self.state.update(json.loads(files.read(self.state_path)))
        self.answers, self.warnings, self.stale = {}, [], []
        self.lock = threading.Lock()

    def go(self, jobs):
        top = tree.scan(self.where, self.download)
        if self.state["seen"] and not (top.files or top.folders):
            raise ValueError(f"{self.root} is empty now. If it is a synced folder, check that it is connected.")
        self.clear_leftovers(top)
        folders = list(tree.walk(top))
        # A level starts only when the level below it is finished, so a folder always sees finished notes.
        for depth in range(max(f.depth for f in folders), -1, -1):
            level = [f for f in folders if f.depth == depth]
            with ThreadPoolExecutor(jobs) as pool:
                tasks = [pool.submit(self.document, f) for f in level]
                try:
                    for task in tasks:
                        task.result()
                except BaseException:
                    pool.shutdown(cancel_futures=True)
                    raise
        if not self.check:
            kept = {f.rel for f in folders}
            self.state["folders"] = {k: v for k, v in self.state["folders"].items() if k in kept}
            self.state["unreadable"] = {self.rel(f.path): f.note for folder in folders for f in folder.files
                                        if f.copy and f.note}
            self.state["seen"] = self.seen
            self.save()
        return folders

    def rel(self, path):
        return path.relative_to(self.root).as_posix()

    def clear_leftovers(self, top):
        for path in top.leftovers:
            if self.check:
                self.stale.append(f"{path.relative_to(self.where.out)} is left over from a file that is gone")
            elif not self.where.mirror and convert.is_copy(path) and convert.is_edited(path):
                self.warnings.append(f"{self.rel(path)}: its original is gone, but it has been edited, so it was kept")
            else:
                path.unlink()
                if self.where.mirror:
                    _remove_empty(path.parent, self.where.out)

    def document(self, folder):
        shown = folder.rel or "."
        try:
            for file in folder.files:
                if file.copy:
                    self.copy(file)
            if any(below.rel not in self.answers for below in folder.folders):
                raise Stale("a folder beneath it is out of date")
            answer, wrote = self.words(folder)
            self.answers[folder.rel] = answer
            notes = {f.rel: self.answers[f.rel]["one_line"] for f in tree.walk(folder) if f is not folder}
            behind = folder.rel in self.behind and folder.rel in self.state["folders"]
            path = folder.readme
            if self.where.mirror:
                said = {f["name"]: f["description"] for f in answer["files"]}
                for file in folder.files:
                    if file.copy and not file.note:
                        wrote |= self.label(file, said.get(file.name))
                top = folder.depth == 0
                text = okf.index(folder, answer, notes, _paths(folder), str(self.root) if top else "", behind)
                if top:
                    text = okf.bundle(folder, answer, answer["one_line"] != NOT_YET) + text
            else:
                text = readme.combine(folder.own, readme.render(folder, answer, notes, _paths(folder), behind))
            if path.is_symlink():
                with self.lock:
                    self.warnings.append(f"{path.relative_to(self.where.out)}: is a link, so it was left alone")
            elif not path.exists() or files.read(path) != text:
                if self.check:
                    raise Stale("its README is out of date")
                path.parent.mkdir(parents=True, exist_ok=True)
                files.write(path, text)
                wrote = True
        except Stale as e:
            with self.lock:
                self.stale.append(f"{shown}: {e}")
            return
        if not self.check and (wrote or self.mode == "full"):
            with self.lock:
                print(f"{'wrote' if wrote else 'unchanged'}  {shown}", flush=True)

    def label(self, file, description):
        """Bring the frontmatter of one copy up to date. True if that changed the file."""
        text = okf.concept(file, None if description in (NOT_YET, NEW) else description)
        if files.read(file.copy) == text:
            return False
        if self.check:
            raise Stale(f"the frontmatter of {file.copy.name} is out of date")
        files.write(file.copy, text)
        return True

    def copy(self, file):
        rel = self.rel(file.path)
        source = self.digest(file)
        if source is None:
            file.note = tree.CLOUD_NOTE
            if file.copy.is_file() and not self.check:
                file.copy.unlink()  # it shows an older version
            return
        # In a context folder, an edit to a copy is a mistake that would mislead the next reader, so it is undone.
        if convert.is_current(file.copy, source) and not (self.where.mirror and convert.is_edited(file.copy)):
            return
        if file.cloud:  # its contents are known, but the copy is gone
            file.note = tree.CLOUD_NOTE
            return
        if self.check:
            if rel not in self.state["unreadable"]:
                raise Stale(f"{file.name} has no current Markdown copy")
            file.note = self.state["unreadable"][rel]
            return
        try:
            convert.write_copy(file.path, file.copy, source, overwrite=self.where.mirror)
        except convert.ConvertError as e:
            file.note = f"Not read. The file {e}."
            if self.where.mirror:
                file.copy.unlink(missing_ok=True)
            with self.lock:
                self.warnings.append(f"{rel}: {e}")

    def digest(self, file):
        """The file's digest, worked out again only if its size or time changed. None if that would download it."""
        rel, info = self.rel(file.path), file.path.stat()
        stamp = [info.st_size, info.st_mtime_ns]
        old = self.state["seen"].get(rel)
        if old and old[:2] == stamp:
            value = old[2]
        elif file.cloud:
            return None
        else:
            value = files.file_digest(file.path)
        with self.lock:
            self.seen[rel] = [*stamp, value]
        return value

    def last_words(self, folder):
        """What Claude said last time, fitted to what is there now. Ordinary code, so it can run at any moment."""
        old = self.state["folders"].get(folder.rel)
        if not old:
            self.behind.append(folder.rel)
            return {"one_line": NOT_YET, "summary": "Claude has not described this folder yet.",
                    "files": [{"name": f.name, "description": NOT_YET} for f in folder.files if not f.note],
                    "where": []}
        said = {f["name"]: f["description"] for f in old["answer"]["files"]}
        described, told, changed = old.get("described", {}), [], False
        for file in folder.files:
            if file.note:
                changed |= file.name in said
                continue
            text = said.pop(file.name, None)
            if text is None:
                text = NEW
            elif self.digest(file) != described.get(file.name):
                text += " (Changed since this was written.)"
            else:
                told.append({"name": file.name, "description": text})
                continue
            changed = True
            told.append({"name": file.name, "description": text})
        gone = set(old.get("folders", [])) != {f.name for f in folder.folders}
        if changed or gone or set(said) - {f.name for f in folder.files}:
            self.behind.append(folder.rel)
        paths = _paths(folder)
        return {**old["answer"], "files": told, "where": [w for w in old["answer"]["where"] if w["path"] in paths]}

    def words(self, folder):
        """Claude's words for one folder, asked for only when what the folder holds has changed."""
        if self.mode == "sync":
            return self.last_words(folder), False
        old = {} if self.fresh else self.state["folders"].get(folder.rel, {})
        new = {"batches": {}}
        asked = False
        paths = _paths(folder)
        listed, groups = readme.group(folder.files)
        read = [f for f in listed if not f.note]
        names = [f.name for f in read]
        batches = _batches(read)
        described = []
        if len(batches) > 1:
            for batch in batches:
                prompt = "FILES\n\n" + "\n\n".join(text for _, text in batch)
                key = files.digest(f"{FORMAT}\n{prompt}")
                if key not in old.get("batches", {}):
                    asked = True
                    answer = self.ask(folder, prompt, writer.FILES, [n for n, _ in batch], paths)
                    new["batches"][key] = answer["files"]
                else:
                    new["batches"][key] = old["batches"][key]
                described += new["batches"][key]
            shown = "FILES (already described)\n\n" + "\n".join(f"- {d['name']}: {d['description']}" for d in described)
            shown += '\n\nReturn an empty list for "files".'
            names = []
        else:
            shown = "FILES\n\n" + ("\n\n".join(text for batch in batches for _, text in batch) or "None.")

        prompt = _prompt(folder, shown, [f for f in listed if f.note], groups, self.answers)
        key = files.digest(f"{FORMAT}\n{prompt}")
        if old.get("key") == key:
            answer = old["answer"]
        else:
            asked = True
            if old.get("answer"):
                last = json.dumps(old["answer"], ensure_ascii=False)
                prompt += f"\n\nYOUR EARLIER ANSWER (keep its wording wherever it is still right)\n\n{last}"
            answer = self.ask(folder, prompt, writer.FOLDER, names, paths)
            answer["files"] = described or answer["files"]
        new.update(key=key, answer=answer, folders=[f.name for f in folder.folders],
                   described={f.name: self.digest(f) for f in read})
        with self.lock:
            self.state["folders"][folder.rel] = new
            if asked:
                self.save()
        return answer, asked

    def ask(self, folder, prompt, schema, names, paths):
        if self.check:
            raise Stale("its contents have changed")
        answer, problems = writer.ask(self.claude, prompt, schema, names, paths)
        with self.lock:
            self.warnings += [f"{folder.rel or '.'}: {p}" for p in problems]
        return answer

    def save(self):
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        if self.where.mirror and self.where.out.parent != self.root:
            files.write(self.where.state / "source", str(self.root))
        files.write(self.state_path, json.dumps(self.state, ensure_ascii=False, indent=1, sort_keys=True) + "\n")


def _paths(folder, prefix=""):
    """Every path under folder that Claude may give directions to, and the file it opens.

    Files that were not read are only in the tables."""
    found = {prefix + file.best.name: file.best for file in folder.files if not file.note}
    for below in folder.folders:
        path = f"{prefix}{below.name}/"
        found |= {path: below.readme} | _paths(below, path)
    return found


def _batches(read):
    batches, size = [], 0
    for file in read:
        text = f"=== {file.name}\n{_excerpt(file)}"
        if not batches or size + len(text) > BATCH_CHARS or len(batches[-1]) >= BATCH_FILES:
            batches.append([])
            size = 0
        batches[-1].append((file.name, text))
        size += len(text)
    return batches


def _excerpt(file):
    if file.best != file.path:
        text = convert.body(file.best)
    else:
        text = files.read_text(file.path, MAX_READ)
    return _shorten(text)


def _shorten(text):
    if len(text) <= START_CHARS + END_CHARS:
        return text
    middle = text[START_CHARS:-END_CHARS]
    headings = [line for line in middle.splitlines() if line.startswith("#")][:MAX_HEADINGS]
    gap = f"[... {len(middle)} characters not shown"
    gap += ". Headings in that part:\n" + "\n".join(headings) + "\n...]" if headings else " ...]"
    return f"{text[:START_CHARS]}\n{gap}\n{text[-END_CHARS:]}"


def _prompt(folder, shown, unread, groups, answers):
    parts = [f"FOLDER: {folder.name}"]
    if folder.own.strip():
        parts.append(f"EXISTING README, written by a person\n\n{_shorten(folder.own)}")
    parts.append(shown)
    if unread or groups:
        lines = [f"- {f.name}: {f.note}" for f in unread] + [f"- {n} {suffix} files" for suffix, n in groups.items()]
        parts.append("OTHER FILES, contents not shown (do not list them under files)\n\n" + "\n".join(lines))
    paths = [f.best.name for f in folder.files if not f.note]
    if folder.folders:
        # With very many folders beneath, drop detail from all of them rather than leave some out.
        for detail in (2, 1, 0):
            below = [_below(f, answers[f.rel], detail) for f in folder.folders]
            if sum(map(len, below)) <= BELOW_CHARS:
                break
        parts.append("FOLDERS BENEATH, with their finished notes\n\n" + "\n\n".join(below))
        for f in folder.folders:
            paths.append(f"{f.name}/")
            if detail == 2:
                paths += [f"{f.name}/{w['path']}" for w in answers[f.rel]["where"]]
    parts.append("PATHS\n\n" + "\n".join(dict.fromkeys(paths)))
    return "\n\n".join(parts)


def _below(folder, answer, detail):
    text = f"=== {folder.name}/\n{answer['one_line']}"
    if detail:
        text += f"\n{answer['summary']}"
    if detail == 2:
        text += "".join(f"\n- {w['need']}: {folder.name}/{w['path']}" for w in answer["where"])
    return text


def _remove_empty(folder, top):
    while folder != top and not any(folder.iterdir()):
        folder.rmdir()
        folder = folder.parent


def plan(where, download):
    folders = list(tree.walk(tree.scan(where, download)))
    every = [f for folder in folders for f in folder.files]
    kinds = {kind: [f for f in every if f.kind == kind] for kind in ("text", "convert", "binary", "secret")}
    print(f"{len(folders)} folders, {max(f.depth for f in folders) + 1} levels deep. "
          "A first run starts one Claude session per folder, and more for a folder with a lot in it.")
    print(f"{len(kinds['text'])} text files to read, {len(kinds['convert'])} documents to copy into Markdown, "
          f"{len(kinds['binary'])} other files to list by name.")
    print(describe(where))
    cloud = sum(f.cloud for f in every)
    if cloud:
        print(f"{cloud} files are only in the cloud. They are listed but not read, unless you add --download.")
    if kinds["secret"]:
        print("Not read, because they look like secrets:")
        print("\n".join(f"  {f.path.relative_to(where.root)}" for f in kinds["secret"]))


def describe(where):
    if not where.mirror:
        return "READMEs and copies go beside the originals. To keep them apart, use --context."
    service = layout.sync_service(where.root)
    if service and where.out.parent != where.root:
        return f"The context folder is {where.out}. It is outside this folder, so {service} does not upload it."
    return f"The context folder is {where.out}." + (f" {service} uploads it with the rest." if service else "")


def clean(where):
    """Remove everything this tool wrote. What people wrote stays."""
    top = tree.scan(where)
    folders = list(tree.walk(top))
    copies = [f.copy for folder in folders for f in folder.files if f.copy and f.copy.is_file()]
    copies += [p for p in top.leftovers if convert.is_copy(p)]
    for copy in copies:
        if convert.is_copy(copy) and (where.mirror or not convert.is_edited(copy)):
            copy.unlink()
        else:
            print(f"kept {copy.relative_to(where.out)}, which has been edited")
    pages = [f.readme for f in folders] + [p for p in top.leftovers if p not in copies]
    for path in pages:
        if not path.is_file() or path.is_symlink():
            continue
        text = files.read(path)
        own = "" if where.mirror else readme.own_text(text)
        if own.strip():
            files.write(path, own)
        elif readme.is_ours(text):
            path.unlink()
    shutil.rmtree(where.state, ignore_errors=True)
    if where.mirror and where.out.is_dir():
        for folder in sorted((p for p in where.out.rglob("*") if p.is_dir()), reverse=True):
            if not any(folder.iterdir()):
                folder.rmdir()
        if any(where.out.iterdir()):
            print(f"kept {where.out}, which holds files this tool did not write")
        else:
            where.out.rmdir()


def main(argv=None):
    parser = argparse.ArgumentParser(prog="recursive-research", description=__doc__)
    parser.add_argument("folder", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--plan", action="store_true", help="show what a run would cover, and change nothing")
    mode.add_argument("--sync", action="store_true", help="bring copies, tables and links up to date, without Claude")
    mode.add_argument("--check", action="store_true", help="exit with 1 if anything is out of date, without Claude")
    mode.add_argument("--clean", action="store_true", help="remove everything this tool wrote")
    mode.add_argument("--only", type=Path, metavar="FILE", help="bring the copy of one file up to date, without Claude")
    parser.add_argument("--context", action="store_true",
                        help="write to a separate .context folder in Open Knowledge Format (always used in a synced folder)")
    parser.add_argument("--share-context", action="store_true",
                        help="keep .context inside a synced folder, so that it is uploaded and shared too")
    parser.add_argument("--download", action="store_true", help="also read files that are only in the cloud")
    parser.add_argument("--fresh", action="store_true", help="write every README again, even where nothing changed")
    parser.add_argument("--model", default="haiku", help="model for the sessions (default: haiku)")
    parser.add_argument("--jobs", type=int, default=4, help="sessions at a time within one level (default: 4)")
    args = parser.parse_args(argv)
    root = args.folder.expanduser().resolve()
    if not root.is_dir():
        parser.error(f"{args.folder} is not a folder")
    if root in (Path(root.anchor), Path.home()):
        parser.error("choose a folder inside your home folder, not all of it")
    if args.jobs < 1:
        parser.error("--jobs must be at least 1")
    try:
        where = layout.choose(root, args.context, args.share_context)
        if args.plan:
            plan(where, args.download)
        elif args.check:
            return check(where)
        elif args.only:
            return only(where, args.only.expanduser().absolute())
        else:
            if not (args.clean or args.sync) and not shutil.which("claude"):
                raise layout.LayoutError("the claude command was not found. Install Claude Code and sign in first.")
            with files.lock(where.state):
                if args.clean:
                    clean(where)
                    layout.forget(where)
                    return 0
                layout.remember(where)
                if args.sync:
                    sync(where, args)
                else:
                    research(where, args)
    except (layout.LayoutError, files.Busy) as e:
        print(f"Stopped: {e}", file=sys.stderr)
        return 2
    except (writer.WriterError, OSError, ValueError) as e:
        print(f"Stopped: {e}\nFinished folders are kept, so running it again picks up from here.", file=sys.stderr)
        return 2
    return 0


def check(where):
    run = Run(where, "check")
    run.go(1)
    for line in run.stale:
        print(line)
    print("Out of date." if run.stale else "Up to date.")
    return 1 if run.stale else 0


def only(where, path):
    file = tree.find(where, path)
    if not file or not file.copy:
        raise ValueError(f"{path} is not a document this tool copies")
    file.cloud = False  # someone is opening it now, so it may be downloaded
    run = Run(where, "sync")
    run.copy(file)
    if file.note:
        print(file.note)
    elif where.mirror:
        old = run.state["folders"].get(run.rel(file.path).rpartition("/")[0], {"answer": {"files": []}})
        run.label(file, {f["name"]: f["description"] for f in old["answer"]["files"]}.get(file.name))
    return 1 if file.note else 0


def sync(where, args):
    run = Run(where, "sync", download=args.download)
    folders = run.go(args.jobs)
    print(f"{len(folders)} folders up to date, without Claude. Start at {where.start}")
    if run.behind:
        print(f"{len(run.behind)} folders have changes that Claude has not described. A run without --sync does that.")
    report(run)


def research(where, args):
    print(describe(where), flush=True)
    claude = writer.Claude(args.model)
    run = Run(where, "full", claude, args.fresh, args.download)
    folders = run.go(args.jobs)
    print(f"\n{len(folders)} folders documented with {claude.calls} Claude sessions, about ${claude.cost:.2f}. "
          f"Start at {where.start}")
    report(run)


def report(run):
    if run.warnings:
        print("\nWorth a look:\n" + "\n".join(f"  {w}" for w in run.warnings))


if __name__ == "__main__":
    sys.exit(main())
