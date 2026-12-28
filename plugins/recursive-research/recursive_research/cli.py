"""recursive-research: document a folder tree from the bottom up, one fresh Claude session per folder."""
import argparse
import json
import shutil
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import convert, files, readme, tree, writer

FORMAT = 1  # raise it when a change to the prompts should rewrite every README
START_CHARS, END_CHARS, MAX_HEADINGS = 6000, 1500, 60
BATCH_CHARS, BATCH_FILES = 120_000, 40
BELOW_CHARS = 80_000
MAX_READ = 5_000_000


class Stale(Exception):
    """Raised by --check when a README or copy would change."""


class Run:
    def __init__(self, root, claude, check=False, fresh=False):
        self.root, self.claude, self.check, self.fresh = root, claude, check, fresh
        self.state_path = root / tree.STATE_DIR / "cache.json"
        self.state = {"folders": {}, "unreadable": {}}
        if self.state_path.is_file():
            self.state = json.loads(files.read(self.state_path))
        self.answers, self.warnings, self.stale = {}, [], []
        self.lock = threading.Lock()

    def go(self, jobs):
        top = tree.scan(self.root)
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
                                        if f.kind == "convert" and f.note}
            self.save()
        return folders

    def rel(self, path):
        return path.relative_to(self.root).as_posix()

    def clear_leftovers(self, top):
        for path in top.leftovers:
            if self.check:
                self.stale.append(f"{self.rel(path)} is left over from a file that is gone")
            elif convert.is_copy(path) and convert.is_edited(path):
                self.warnings.append(f"{self.rel(path)}: its original is gone, but it has been edited, so it was kept")
            else:
                path.unlink()

    def document(self, folder):
        shown = folder.rel or "."
        try:
            for file in folder.files:
                if file.kind == "convert":
                    self.copy(file)
            if any(below.rel not in self.answers for below in folder.folders):
                raise Stale("a folder beneath it is out of date")
            answer, wrote = self.words(folder)
            self.answers[folder.rel] = answer
            notes = {f.rel: self.answers[f.rel]["one_line"] for f in tree.walk(folder) if f is not folder}
            text = readme.combine(folder.own, readme.render(folder, answer, notes, bool(folder.own.strip())))
            path = folder.readme or folder.path / "README.md"
            if path.is_symlink():
                with self.lock:
                    self.warnings.append(f"{self.rel(path)}: is a link, so it was left alone")
            elif not path.exists() or files.read(path) != text:
                if self.check:
                    raise Stale("its README is out of date")
                files.write(path, text)
        except Stale as e:
            with self.lock:
                self.stale.append(f"{shown}: {e}")
            return
        if not self.check:
            with self.lock:
                print(f"{'wrote' if wrote else 'unchanged'}  {shown}", flush=True)

    def copy(self, file):
        source = files.file_digest(file.path)
        if convert.is_current(file.copy, source):
            return
        rel = self.rel(file.path)
        if self.check:
            if rel not in self.state["unreadable"]:
                raise Stale(f"{file.name} has no current Markdown copy")
            file.note = self.state["unreadable"][rel]
            return
        try:
            convert.write_copy(file.path, file.copy, source)
        except convert.ConvertError as e:
            file.note = f"Not read. The file {e}."
            with self.lock:
                self.warnings.append(f"{rel}: {e}")

    def words(self, folder):
        """Claude's words for one folder, asked for only when what the folder holds has changed."""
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
        new.update(key=key, answer=answer)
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
        self.state_path.parent.mkdir(exist_ok=True)
        files.write(self.state_path, json.dumps(self.state, ensure_ascii=False, indent=1, sort_keys=True) + "\n")


def _paths(folder, prefix=""):
    """Every path under folder that Claude may give directions to. Files that were not read are only in the tables."""
    found = set()
    found |= {prefix + file.best.name for file in folder.files if not file.note}
    for below in folder.folders:
        path = f"{prefix}{below.name}/"
        found |= {path} | _paths(below, path)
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
        with open(file.path, "rb") as f:
            data = f.read(MAX_READ)
        encoding = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8"
        text = data.decode(encoding, "replace")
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


def plan(root):
    folders = list(tree.walk(tree.scan(root)))
    every = [f for folder in folders for f in folder.files]
    kinds = {kind: [f for f in every if f.kind == kind] for kind in ("text", "convert", "binary", "secret")}
    print(f"{len(folders)} folders, {max(f.depth for f in folders) + 1} levels deep. "
          "A first run starts one Claude session per folder, and more for a folder with a lot in it.")
    print(f"{len(kinds['text'])} text files to read, {len(kinds['convert'])} documents to copy into Markdown, "
          f"{len(kinds['binary'])} other files to list by name.")
    if kinds["secret"]:
        print("Not read, because they look like secrets:")
        print("\n".join(f"  {f.path.relative_to(root)}" for f in kinds["secret"]))


def clean(root):
    """Remove everything this tool wrote. What people wrote stays."""
    top = tree.scan(root)
    folders = list(tree.walk(top))
    copies = [f.copy for folder in folders for f in folder.files if f.copy and f.copy.is_file()]
    copies += [p for p in top.leftovers if convert.is_copy(p)]
    for copy in copies:
        if convert.is_copy(copy) and not convert.is_edited(copy):
            copy.unlink()
        else:
            print(f"kept {copy.relative_to(root)}, which has been edited")
    for path in [f.readme for f in folders if f.readme] + [p for p in top.leftovers if p.exists() and p not in copies]:
        own = readme.own_text(files.read(path))
        if own.strip():
            files.write(path, own)
        else:
            path.unlink()
    shutil.rmtree(root / tree.STATE_DIR, ignore_errors=True)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="recursive-research", description=__doc__)
    parser.add_argument("folder", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--plan", action="store_true", help="show what a run would cover, and change nothing")
    mode.add_argument("--check", action="store_true", help="exit with 1 if anything is out of date, without Claude")
    mode.add_argument("--clean", action="store_true", help="remove everything this tool wrote")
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
        if args.plan:
            plan(root)
        elif args.clean:
            clean(root)
        elif args.check:
            return check(root)
        else:
            research(root, args)
    except (writer.WriterError, OSError, ValueError) as e:
        print(f"Stopped: {e}\nFinished folders are kept, so running it again picks up from here.", file=sys.stderr)
        return 2
    return 0


def check(root):
    run = Run(root, None, check=True)
    run.go(1)
    for line in run.stale:
        print(line)
    print("Out of date." if run.stale else "Up to date.")
    return 1 if run.stale else 0


def research(root, args):
    if not shutil.which("claude"):
        raise writer.WriterError("the claude command was not found. Install Claude Code and sign in first.")
    claude = writer.Claude(args.model)
    run = Run(root, claude, fresh=args.fresh)
    folders = run.go(args.jobs)
    print(f"\n{len(folders)} folders documented with {claude.calls} Claude sessions, about ${claude.cost:.2f}. "
          f"Start at {root / 'README.md'}")
    if run.warnings:
        print("\nWorth a look:\n" + "\n".join(f"  {w}" for w in run.warnings))


if __name__ == "__main__":
    sys.exit(main())
