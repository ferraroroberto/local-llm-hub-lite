# Local pre-ship verification gate.
#
# Runs the same checks the CI workflow runs, so a green local run
# means a green CI run (modulo runner OS quirks). Use before pushing
# to `main` or before opening a PR.
#
# Steps:
#   1. byte-compile every .py file under src/, app_web/, tray/, scripts/
#   2. static ratchet: no new duplicate block (jscpd via npx) or unused
#      import/variable (ruff F401,F841) or curated ruff bug (B) / security (S, S113
#      strict) finding beyond .static-ratchet-baseline.json.
#      Whole tree, never routed; exit 3 (a detector could not run) is NOT
#      CONFIRMED and fails, never a pass or a skip.
#   3. docs ratchet: README.md within its size budget and no new history marker
#      (issue reference, dated or changelog heading) in README.md / docs/**/*.md
#      beyond .docs-ratchet-baseline.json. Whole tree, never routed; exit 3
#      (a file could not be read) is NOT CONFIRMED and fails.
#   4. comment ratchet: no new issue-number reference in a src/ app_web/
#      scripts/ tray/ launchers/ comment or docstring beyond
#      .comment-ratchet-baseline.json. Exit 3 (a file could not be read) is
#      NOT CONFIRMED and fails.
#   5. structure ratchet: no new file over 1,000 lines, function over 100 lines
#      or directory over 40 modules, no baselined one grown, and the root
#      folders inside the `service` shape (.fleet.toml), against
#      .structure-ratchet-baseline.json. Any non-zero exit fails, so exit 3
#      (git unusable, an unparseable file, an unknown shape) is NOT CONFIRMED
#      and never a pass.
#   6. instruction ratchet: no rise in a weekly-prompt-audit rule hit per
#      instruction file (CLAUDE.md, AGENTS.md, rules, skills) and no file past
#      its size cap, against .instruction-ratchet-baseline.json. Whole tree,
#      never routed. Any non-zero exit fails, so exit 3 (git unusable, an
#      unreadable file) is NOT CONFIRMED and never a pass.
#   7. doc references ratchet: no README.md / CLAUDE.md / docs/**/*.md reference
#      to a repo path, `python -m` module, relative link or loopback port that
#      does not exist, beyond .doc-refs-ratchet-baseline.json. Whole tree, never
#      routed. Any non-zero exit fails, so exit 3 (git unusable, an unreadable
#      file) is NOT CONFIRMED and never a pass.
#   8. dead code ratchet: no function, class or method that nothing in the tracked
#      Python tree refers to, beyond .dead-code-ratchet-baseline.json. Whole tree,
#      never routed (deleting the last caller in one file strands a definition in
#      another). Any non-zero exit fails, so exit 3 (git unusable, a file that does
#      not parse) is NOT CONFIRMED and never a pass.
#   9. conventions ratchet: no rise in a fleet-convention hit (no-window,
#      logging-not-print, no-drive-path) per file beyond
#      .conventions-ratchet-baseline.json. Whole tree, never routed. Any
#      non-zero exit fails, so exit 3 (git unusable, a file that does not
#      parse) is NOT CONFIRMED and never a pass.
#   9b. runtime write ratchet: no rise in write targets resolving under a code
#      folder (src, app_web, tray, scripts) per file beyond
#      .runtime-write-ratchet-baseline.json. Whole tree, never routed. Any
#      non-zero exit fails, so exit 3 (a new target it cannot resolve) is NOT
#      CONFIRMED and never a pass.
#   9c. usage track ratchet: no rise in untracked controls, untracked sheets or
#      built ids in app_web/static beyond .usage-track-ratchet-baseline.json, and
#      the usage log wired. Whole tree, never routed. Any non-zero exit fails, so
#      exit 3 (a file that cannot be read or closed) is NOT CONFIRMED and never a
#      pass.
#   9d. UX surface ratchet: no unmarked surface root, unmapped id, stale or
#      duplicate map entry or dangling link in app_web/static beyond
#      .ratchets/ux-surface.json, a map that renders, and no committed page. Whole
#      tree, never routed. Any non-zero exit fails, so exit 3 (a file that cannot be
#      read or closed) is NOT CONFIRMED and never a pass.
#   9e. request budget ratchet: no rise in a fixed-rate browser poll that reaches the
#      server, poll under 2 s, undeclared fast server loop, directory scan in a request
#      handler, submit to the shared default pool, or a web app without the request-timing
#      middleware, beyond .request-budget-ratchet-baseline.json. Whole tree, never
#      routed. Any non-zero exit fails, so exit 3 (a file that cannot be read or closed)
#      is NOT CONFIRMED and never a pass.
#   9f. windows-only ratchet: no test that touches a Windows-only API without the
#      `windows_only` marker the Mac nightly excludes, beyond
#      .windows-only-ratchet-baseline.json. Whole tree, never routed. Any non-zero
#      exit fails, so exit 3 (a test module that cannot be read or parsed) is
#      NOT CONFIRMED and never a pass.
#   9f2. probe fake ratchet: no declared process, port or listener probe module without a
#      test faking Windows, macOS and Linux beyond .ratchets/probe-fake.json, and no probe
#      change without a change to a test reaching it (diff against origin/main, never
#      baselined). A probe-touching diff prints `MAC_NIGHTLY: unverified`. Any non-zero
#      exit fails, so exit 3 (no merge base, a file that cannot be read or parsed) is
#      NOT CONFIRMED and never a pass.
#   9g. port host ratchet: no port or machine-local host literal in a tracked script
#      or code file outside the config resolver (src/host_profile.py), beyond
#      .ratchets/port-host.json. Whole tree, never routed. Any non-zero exit fails,
#      so exit 3 (git unusable, a file that cannot be read or parsed) is NOT
#      CONFIRMED and never a pass.
#   9h. install standard ratchet: the three installer modules are vendored at the
#      scaffold's content, [install.migrate] parses and docs/install.md has its Install,
#      Update and Migrate sections, beyond .ratchets/install-standard.json. Any non-zero
#      exit fails, so exit 3 (a file that cannot be read) is NOT CONFIRMED and never a pass.
#   9i. clean tree ratchet: a disposable hub boot (scripts/smoke_hub.py, on a free port
#      with a scratch models config, no backend) adds, changes or deletes no path in
#      the work tree beyond .ratchets/clean-tree.json. Whole tree, never routed. Any
#      non-zero exit fails, so exit 3 (the smoke failed to start, git unusable) is NOT
#      CONFIRMED and never a pass.
#   9j. personal data ratchet: no absolute local path, personal email address,
#      owner handle used as a value or term from the machine-local list beyond
#      .ratchets/personal-data.json (empty). Whole tree, never routed. Any non-zero
#      exit fails, so exit 3 (a rule with no term list to read, a file that cannot be
#      read) is NOT CONFIRMED and never a pass.
#  10. `pytest -q` (unit tests, no GPU / no real CLIs); stages 10-11 run inside
#      the runtime write probe (--snapshot before, --probe after), which fails on
#      any untracked or ignored file they leave under a code folder.
#  11. e2e, routed by scripts/classify_e2e.py against the [e2e] table in
#      .fleet.toml: nothing for a diff with no browser surface, the smoke
#      target for inert assets, a surface slice or the full suite otherwise.
#      An unclassified path, an empty diff or a router failure runs the
#      full suite and prints why. A full-tier run writes the JUnit XML that
#      .fleet.toml [e2e] junit_xml names, and a green one is copied to the
#      primary checkout.
#
# Stops on the first failure. The last stdout line is `GATE-RESULT: PASS` or
# `GATE-RESULT: FAIL`; never pipe the gate when its exit code matters, and a
# caller that must pipe asserts on that line (a run without it is not a pass).
#
# -Classifier   router script to ask (default scripts\classify_e2e.py); a
#               seam so the fail-safe paths can be exercised with a stub.
# -RouteOnly    print the e2e routing decision and exit, running no stage.

param(
    [string]$Classifier = "scripts\classify_e2e.py",
    [switch]$RouteOnly
)

$ErrorActionPreference = "Stop"

# gate-verdict:begin
# The last stdout line of every gate run is GATE-RESULT: PASS or FAIL. A pipe
# (`... | tail`) reports its last command's exit code, so a red gate can read
# green; the verdict line is what a piped caller asserts on. The trap reports a
# terminating error on stdout first (under "Stop" it would otherwise reach
# stderr only). Exit codes are unchanged: 0 on a pass, the failing stage's code
# on a failed stage, 1 on a missing .venv or an unhandled error.
function Write-GateResult($verdict) {
    Write-Host "GATE-RESULT: $verdict"
}

function Complete-Gate([int]$Code) {
    Write-GateResult $(if ($Code -eq 0) { "PASS" } else { "FAIL" })
    exit $Code
}

trap {
    Write-Host ""
    Write-Host "[FAIL] the gate aborted on an unhandled error:" -ForegroundColor Red
    Write-Host ("       {0}" -f $_.Exception.Message) -ForegroundColor Red
    Complete-Gate 1
}

function Step($label, $block) {
    Write-Host ""
    Write-Host "▶ $label" -ForegroundColor Cyan
    & $block
    if ($LASTEXITCODE -ne 0) {
        Write-Host "❌ $label failed (exit $LASTEXITCODE)" -ForegroundColor Red
        Complete-Gate $LASTEXITCODE
    }
    Write-Host "✅ $label" -ForegroundColor Green
}
# gate-verdict:end

# e2e-timing:begin
# Timing source for the e2e audit (.fleet.toml [e2e] junit_xml): the JUnit XML
# of the last full-tier browser run. A linked worktree is removed after its PR,
# so a green run is also copied to the primary checkout, written aside and moved
# into place so a reader never sees half a file. E2E_JUNIT_PUBLISH=0 keeps it
# local. A copy that fails warns and never fails the gate: it checks nothing.
$e2eJunit = "data/logs/e2e-junit.xml"

function Publish-E2eJunit([string]$Report) {
    if ($env:E2E_JUNIT_PUBLISH -eq "0") { return }
    try {
        $common = git rev-parse --path-format=absolute --git-common-dir
        if ($LASTEXITCODE -ne 0 -or -not $common) { throw "git could not name the primary checkout" }
        $source = [IO.Path]::GetFullPath((Join-Path (Get-Location).Path $Report))
        $target = [IO.Path]::GetFullPath((Join-Path (Split-Path $common -Parent) $Report))
        if ($source -eq $target) { return }
        New-Item -ItemType Directory -Force (Split-Path $target -Parent) | Out-Null
        Copy-Item -LiteralPath $source -Destination "$target.$PID.tmp" -Force
        Move-Item -LiteralPath "$target.$PID.tmp" -Destination $target -Force
        Write-Host "e2e timing copied to $target" -ForegroundColor DarkGray
    } catch {
        Write-Host "[WARN] e2e timing not copied to the primary checkout: $($_.Exception.Message)" -ForegroundColor Yellow
    }
}
# e2e-timing:end

$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    Write-Host "❌ .venv\Scripts\python.exe not found at $Python" -ForegroundColor Red
    Complete-Gate 1
}

# Ask the router what the diff needs. Every way of not getting a usable answer
# (non-zero exit, no E2E_TIER line, an unknown tier, no target) resolves to the
# full suite with the reason printed -- uncertainty never narrows what runs.
function Get-E2ERoute {
    $route = @{ Tier = "full"; Target = "tests/e2e"; Browsers = "chromium"; Reason = "" }
    $out = & $Python $Classifier
    $code = $LASTEXITCODE
    if ($code -ne 0) {
        $route.Reason = "router failed (exit $code) -- running the full suite (fail-safe)"
        return $route
    }
    $kv = @{}
    foreach ($line in $out) {
        if ($line -match '^(E2E_[A-Z_]+)=(.*)$') { $kv[$matches[1]] = $matches[2] }
    }
    $tier = $kv["E2E_TIER"]
    if (-not $tier) {
        $route.Reason = "router gave no E2E_TIER verdict -- running the full suite (fail-safe)"
    } elseif ($tier -notin @("skip", "static", "surface", "full")) {
        $route.Reason = "router gave unknown tier '$tier' -- running the full suite (fail-safe)"
    } elseif ($tier -ne "skip" -and -not $kv["E2E_PYTEST_TARGET"]) {
        $route.Reason = "router gave tier '$tier' without a pytest target -- running the full suite (fail-safe)"
    } else {
        $route.Tier = $tier
        $route.Target = $kv["E2E_PYTEST_TARGET"]
        $route.Browsers = $kv["E2E_BROWSERS"]
        $route.Reason = $kv["E2E_REASON"]
    }
    return $route
}

$e2e = Get-E2ERoute
if ($RouteOnly) {
    Write-Host "E2E_ROUTE tier=$($e2e.Tier) target=$($e2e.Target) browsers=$($e2e.Browsers)"
    Write-Host "E2E_ROUTE reason=$($e2e.Reason)"
    exit 0
}

Step "byte-compile" {
    & $Python -m compileall -q src app_web tray scripts
}

Step "static ratchet" {
    # The wrapper maps the script's exit 3 to NOT CONFIRMED
    # (tests/unit/ratchets/test_static_ratchet_gate.py pins it); call it, never
    # fleet_ratchets.static_ratchet directly.
    & $Python -m scripts.gates.static_ratchet_gate
}

Step "docs ratchet" {
    # Same wrapper shape as the static ratchet: exit 3 (a file could not be
    # read) is NOT CONFIRMED and fails (tests/unit/ratchets/test_docs_ratchet_gate.py pins it).
    & $Python -m scripts.gates.docs_ratchet_gate
}

Step "comment ratchet" {
    # Same wrapper shape as the static ratchet: exit 3 (a file could not be
    # read) is NOT CONFIRMED and fails (tests/unit/ratchets/test_comment_ratchet_gate.py pins it).
    & $Python -m scripts.gates.comment_ratchet_gate
}

Step "structure ratchet" {
    # Called directly: Step fails on any non-zero exit, so exit 3 (not
    # confirmed) stops the gate like a finding does.
    & $Python -m fleet_ratchets.structure_ratchet
}

Step "instruction ratchet" {
    # Called directly, like the structure ratchet: Step fails on any non-zero
    # exit, so exit 3 (not confirmed) stops the gate like a finding does.
    & $Python -m fleet_ratchets.instruction_ratchet
}

Step "doc refs ratchet" {
    # Called directly, like the instruction ratchet: Step fails on any non-zero
    # exit, so exit 3 (not confirmed) stops the gate like a finding does.
    & $Python -m fleet_ratchets.doc_refs_ratchet
}

Step "dead code ratchet" {
    # Called directly, like the doc refs ratchet: Step fails on any non-zero
    # exit, so exit 3 (not confirmed) stops the gate like a finding does.
    & $Python -m fleet_ratchets.dead_code_ratchet
}

Step "conventions ratchet" {
    # Called directly, like the dead code ratchet: Step fails on any non-zero
    # exit, so exit 3 (not confirmed) stops the gate like a finding does
    # (tests/unit/ratchets/test_conventions_ratchet_stage.py pins it).
    & $Python -m fleet_ratchets.conventions_ratchet
}

Step "runtime write ratchet" {
    # Called directly, like the conventions ratchet: Step fails on any non-zero
    # exit, so exit 3 (a new write target it cannot resolve) stops the gate
    # like a finding does.
    & $Python -m fleet_ratchets.runtime_write_ratchet
}

Step "usage track ratchet" {
    # Called directly, like the runtime write ratchet: Step fails on any non-zero
    # exit, so exit 3 (a file that cannot be read, or JS that never closes) stops
    # the gate like a finding does.
    & $Python -m fleet_ratchets.usage_track_ratchet
}

Step "ux surface ratchet" {
    # Called directly, like the usage track ratchet: Step fails on any non-zero
    # exit, so exit 3 (a file that cannot be read, or JS that never closes) stops
    # the gate like a finding does.
    & $Python -m fleet_ratchets.ux_surface_ratchet
}

Step "design lint ratchet" {
    # Design lint: a new design-system contract finding, or a vendored UI file edited here, fails the ship; exit 3 (not confirmed) fails too.
    & $Python -m fleet_ratchets.design_lint_ratchet
}

Step "request budget ratchet" {
    # Called directly, like the ux surface ratchet: Step fails on any non-zero
    # exit, so exit 3 (a file that cannot be read, or JS that never closes) stops
    # the gate like a finding does.
    & $Python -m fleet_ratchets.request_budget_ratchet
}

Step "windows-only ratchet" {
    # Called directly, like the request budget ratchet: Step fails on any non-zero
    # exit, so exit 3 (a test module that cannot be read or parsed) stops the gate
    # like a finding does.
    & $Python -m fleet_ratchets.windows_only_ratchet
}

Step "probe fake ratchet" {
    # Called directly, like the windows-only ratchet: Step fails on any non-zero
    # exit, so exit 3 (no merge base, a file that cannot be read or parsed) stops
    # the gate like a finding does.
    & $Python -m fleet_ratchets.probe_fake_ratchet
}

Step "port host ratchet" {
    # Called directly, like the windows-only ratchet: Step fails on any non-zero
    # exit, so exit 3 (git unusable, a file that cannot be read or parsed) stops
    # the gate like a finding does.
    & $Python -m fleet_ratchets.port_host_ratchet
}

Step "install standard ratchet" {
    # Called directly, like the port host ratchet: Step fails on any non-zero
    # exit, so exit 3 (an installer module or the playbook that cannot be read)
    # stops the gate like a finding does. It reads files only.
    & $Python -m fleet_ratchets.install_standard_ratchet
}

Step "clean tree ratchet" {
    # Called directly, like the port host ratchet: Step fails on any non-zero
    # exit, so exit 3 (the smoke hub did not start, git unusable) stops the gate
    # like a finding does. It boots a scratch hub; the live :8020 hub is untouched.
    & $Python -m fleet_ratchets.clean_tree_ratchet
}

Step "personal data ratchet" {
    # Called directly, like the clean tree ratchet: Step fails on any non-zero
    # exit, so exit 3 (no term list, a file that cannot be read) stops the gate
    # like a finding does.
    & $Python -m fleet_ratchets.personal_data_ratchet
}

Step "glossary ratchet" {
    # Called directly: any non-zero exit fails, so exit 3 (not confirmed) stops the gate.
    & $Python -m fleet_ratchets.glossary_ratchet
}

Step "security ratchet" {
    # Maintained scanners (ruff bandit codes, Semgrep, pip-audit, gitleaks) keyed into one baseline. Called
    # directly: any non-zero exit fails, so exit 3 (a listed scanner missing or silent) stops the gate.
    & $Python -m fleet_ratchets.security_ratchet
}

# Runtime write probe, first half: what already sits untracked or ignored under
# the code folders, so the probe after the test runs names only what they wrote.
$runtimeSnapshot = Join-Path ([IO.Path]::GetTempPath()) "runtime-write-snapshot-$PID.json"
Step "runtime write probe (snapshot)" {
    & $Python -m fleet_ratchets.runtime_write_ratchet --snapshot $runtimeSnapshot
}

Step "pytest (unit)" {
    & $Python -m pytest -q --ignore=tests/e2e
}

if ($e2e.Tier -eq "skip") {
    Write-Host ""
    Write-Host "▶ e2e routing: SKIP browser suite (no e2e surface touched)" -ForegroundColor Cyan
    Write-Host "   reason: $($e2e.Reason)" -ForegroundColor DarkGray
    Write-Host "✅ pytest (e2e) skipped, diff touches no e2e surface" -ForegroundColor Green
} else {
    Write-Host ""
    Write-Host "▶ e2e routing: $($e2e.Tier)" -ForegroundColor Cyan
    Write-Host "   reason: $($e2e.Reason)" -ForegroundColor DarkGray
    # A surface slice names several targets space-separated; pytest needs
    # each as its own argument.
    $e2eArgs = @($e2e.Target -split '\s+' | Where-Object { $_ }) + @("-q")
    foreach ($b in ($e2e.Browsers -split ',' | Where-Object { $_ })) {
        $e2eArgs += @("--browser", $b)
    }
    $label = if ($e2e.Browsers) { $e2e.Browsers } else { "suite-default" }
    # A slice would overwrite the whole suite's timing with a few modules'.
    if ($e2e.Tier -eq "full") { $e2eArgs += "--junitxml=$e2eJunit" }
    Step "pytest (e2e · $($e2e.Tier): $($e2e.Target), $label)" {
        & $Python -m pytest @e2eArgs
    }
    # Reached only when the stage passed: a red run's durations stay local.
    if ($e2e.Tier -eq "full") { Publish-E2eJunit $e2eJunit }

    if ($e2e.Tier -eq "static") {
        Write-Host "[SKIP] request budget on webkit - an inert-asset diff runs only the smoke target" -ForegroundColor DarkGray
    } else {
        # The Mac nightly runs the request-budget tests on WebKit, which the Chromium
        # slice above never does. 0 passed; 4 (WebKit not installed) and 5 (the repo
        # has no budget test) are "not run", printed as such and never as a pass;
        # anything else, 3 (not confirmed) included, fails the gate.
        Write-Host ""
        Write-Host "▶ request budget on webkit" -ForegroundColor Cyan
        & $Python "scripts/tools/webkit_budget_check.py"
        $webkitBudget = $LASTEXITCODE
        if ($webkitBudget -eq 0) {
            Write-Host "✅ request budget on webkit" -ForegroundColor Green
        } elseif ($webkitBudget -eq 4) {
            Write-Host "[NOT RUN] request budget on webkit - WebKit is not installed here, so the nightly's engine was not checked" -ForegroundColor Yellow
        } elseif ($webkitBudget -eq 5) {
            Write-Host "[NOT RUN] request budget on webkit - no request-budget test in this repo" -ForegroundColor Yellow
        } else {
            Write-Host "❌ request budget on webkit failed (exit $webkitBudget)" -ForegroundColor Red
            Complete-Gate 1
        }
    }
}

Step "runtime write probe" {
    # Second half: any file the unit and e2e runs left under a code folder.
    & $Python -m fleet_ratchets.runtime_write_ratchet --probe $runtimeSnapshot
}

Write-Host ""
Write-Host "🚀 all green" -ForegroundColor Green
Complete-Gate 0
