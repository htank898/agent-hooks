# Project template with context-engine

A starting point for a project whose context stays current and readable for agents. [context-engine](https://github.com/htank898/context-engineering-tools/tree/main/context-engine) is already inside, in `.claude/skills/context-engine`, so there is nothing to install.

## Start

1. Choose **Use this template** on GitHub, and clone your new repository. You need Python 3.10 or later and Claude Code 2.1.295 or later.
2. Open the folder in Claude Code and trust it. The plugin does not load before that.
3. Type `/context-engine:approve all`. Skills are blocked until you approve them, including the ones that come with this.
4. Put your files in, in any layout. Word, Excel, PowerPoint and PDF files are fine.
5. To have every folder described, ask Claude to run recursive-research on this project. That sends text from the files to Claude. After this first time it stays up to date by itself.

Then replace this README with your own.

## What is in it

    .claude/
      context-engine.json        settings. Empty means the defaults
      skills/context-engine/     the plugin
    .context/                    made by the plugin, and not committed

Agents start at `.context/index.md`.

## Update

Install the plugin, and Claude Code uses that newer copy in place of the one in here:

    claude plugin install context-engine --marketplace htank898/context-engineering-tools

A cloud session at claude.ai/code may not load the copy in this project, because it can't show the question whether you trust it.
