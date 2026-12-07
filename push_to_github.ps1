param(
    [string]$RepoName = "smart-shop",
    [switch]$Public
)

$ErrorActionPreference = "Continue"
Set-Location -Path $PSScriptRoot

Write-Host "=== Smart Shop -> GitHub (One-Click Deploy) ===" -ForegroundColor Cyan

# 1. Verify git
if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    Write-Host "Git is not installed. Please install Git from https://git-scm.com/download/win" -ForegroundColor Red
    exit 1
}

# 2. Ensure GitHub CLI (gh) is available
$ghCmd = Get-Command gh -ErrorAction SilentlyContinue
if (-not $ghCmd -and (Test-Path "C:\Program Files\GitHub CLI\gh.exe")) {
    $env:Path += ";C:\Program Files\GitHub CLI"
    $ghCmd = Get-Command gh -ErrorAction SilentlyContinue
}
if (-not $ghCmd) {
    Write-Host "Installing GitHub CLI (gh) via winget..." -ForegroundColor Yellow
    winget install --id GitHub.cli -e --accept-source-agreements --accept-package-agreements
    if (Test-Path "C:\Program Files\GitHub CLI\gh.exe") {
        $env:Path += ";C:\Program Files\GitHub CLI"
    }
    $ghCmd = Get-Command gh -ErrorAction SilentlyContinue
    if (-not $ghCmd) {
        Write-Host "GitHub CLI installed, but not yet on PATH. Please double-click PUSH_TO_GITHUB.bat again." -ForegroundColor Yellow
        exit 1
    }
}

# 3. Ensure GitHub authentication
$null = gh auth status 2>&1
if ($LASTEXITCODE -ne 0) {
    Write-Host "Opening browser to sign in to GitHub..." -ForegroundColor Yellow
    gh auth login --web --git-protocol https
    if ($LASTEXITCODE -ne 0) {
        Write-Host "GitHub login failed or was cancelled." -ForegroundColor Red
        exit 1
    }
}
gh auth setup-git | Out-Null

# 4. Initialize git repository if needed
if (-not (Test-Path ".git")) {
    Write-Host "Initializing local Git repository (branch: main)..." -ForegroundColor Cyan
    git init -b main
}

# 5. Configure git user.name and user.email automatically from GitHub if missing
$gitName = git config user.name
$gitEmail = git config user.email
$ghUserRaw = gh api user
if ($LASTEXITCODE -ne 0 -or -not $ghUserRaw) {
    Write-Host "Could not fetch GitHub user profile. Please check your login." -ForegroundColor Red
    exit 1
}
$ghUser = $ghUserRaw | ConvertFrom-Json

if (-not $gitName) {
    $nameToSet = if ($ghUser.name) { $ghUser.name } else { $ghUser.login }
    git config user.name "$nameToSet"
    Write-Host "Set git user.name = $nameToSet" -ForegroundColor Gray
}
if (-not $gitEmail) {
    $emailToSet = if ($ghUser.email) { $ghUser.email } else { "$($ghUser.id)+$($ghUser.login)@users.noreply.github.com" }
    git config user.email "$emailToSet"
    Write-Host "Set git user.email = $emailToSet" -ForegroundColor Gray
}

# 6. Stage and commit changes
git add -A
$status = git status --porcelain
$hasCommits = $true
$null = git rev-parse --verify HEAD 2>&1
if ($LASTEXITCODE -ne 0) { $hasCommits = $false }

if ($status) {
    $msg = if (-not $hasCommits) {
        "Initial commit: smart-shop v1.4"
    } else {
        "Update smart-shop ($(Get-Date -Format 'yyyy-MM-dd HH:mm'))"
    }
    Write-Host "Committing changes: $msg" -ForegroundColor Cyan
    git commit -m "$msg"
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Git commit failed." -ForegroundColor Red
        exit 1
    }
} elseif (-not $hasCommits) {
    Write-Host "Nothing to commit." -ForegroundColor Yellow
    exit 1
} else {
    Write-Host "Working tree clean, pushing latest commits..." -ForegroundColor Gray
}

# 7. Create GitHub repo or push to existing remote
$originUrl = git remote get-url origin 2>$null
if (-not $originUrl) {
    $owner = $ghUser.login
    $fullRepo = "$owner/$RepoName"
    $null = gh repo view $fullRepo 2>&1
    if ($LASTEXITCODE -eq 0) {
        Write-Host "Repository $fullRepo already exists on GitHub. Linking and pushing..." -ForegroundColor Cyan
        git remote add origin "https://github.com/$fullRepo.git"
        git push -u origin main
    } else {
        $visibility = if ($Public) { "--public" } else { "--private" }
        Write-Host "Creating GitHub repository $fullRepo ($($visibility.TrimStart('-'))) and pushing..." -ForegroundColor Cyan
        gh repo create $RepoName $visibility --source=. --remote=origin --push
    }
} else {
    Write-Host "Pushing to $originUrl ..." -ForegroundColor Cyan
    git push -u origin main
}

if ($LASTEXITCODE -eq 0) {
    $finalUrl = (git remote get-url origin) -replace '\.git$', ''
    Write-Host ""
    Write-Host "SUCCESS! Your project is now on GitHub:" -ForegroundColor Green
    Write-Host "  $finalUrl" -ForegroundColor White
    Start-Process $finalUrl
} else {
    Write-Host "Push failed. Please check the output above." -ForegroundColor Red
    exit 1
}
