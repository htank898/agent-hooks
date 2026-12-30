echo --% >/dev/null; : ' | Out-Null
<#'
# Finds Python and starts run.py with it. This file is both a shell script and a PowerShell script, because Claude Code
# runs hooks with sh on macOS and Linux, and on Windows with Git Bash or, without that, with PowerShell.
# Its lines have to end the Unix way, also on Windows. The .gitattributes next to it sees to that.
engine="${CLAUDE_PLUGIN_ROOT:-$CLAUDE_PROJECT_DIR/.claude/hooks/context-engine}"
if [ -z "$WINDIR" ] && command -v python3 >/dev/null; then
    exec python3 -B "$engine/run.py"
fi
# On Windows, python3 and python can be stand-ins that only point to the Store, so each is tried first.
for try in python3 python "py -3"; do
    if $try -c "import sys; sys.exit(sys.version_info < (3, 9))" </dev/null >/dev/null 2>&1; then
        exec $try -B "$engine/run.py"
    fi
done
echo "context-engine needs Python 3.10 or later, and found none. Install it from python.org, and start Claude Code again." >&2
exit 1
#>
$engine = if ($env:CLAUDE_PLUGIN_ROOT) { $env:CLAUDE_PLUGIN_ROOT } else { "$env:CLAUDE_PROJECT_DIR/.claude/hooks/context-engine" }
foreach ($try in 'python3', 'python', 'py -3') {
    $name, $rest = $try -split ' '
    $rest = @($rest | Where-Object { $_ })
    if (-not (Get-Command $name -CommandType Application -ErrorAction SilentlyContinue)) { continue }
    $null | & $name @rest -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>$null | Out-Null
    if ($LASTEXITCODE -eq 0) {
        & $name @rest -B "$engine/run.py"
        [Environment]::Exit($LASTEXITCODE)  # after a plain exit, PowerShell itself would end with 1
    }
}
[Console]::Error.WriteLine('context-engine needs Python 3.10 or later, and found none. Install it from python.org, and start Claude Code again.')
[Environment]::Exit(1)
