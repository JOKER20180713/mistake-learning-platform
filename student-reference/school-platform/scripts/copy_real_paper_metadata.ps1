param(
  [Parameter(Mandatory = $true)]
  [string]$SourceRoot,

  [Parameter(Mandatory = $true)]
  [string]$DestRoot,

  [string[]]$ExcludedDirs = @(
    "answer_images",
    "options_images",
    "question_images",
    "screenshots"
  ),

  [string[]]$ExcludedFilePatterns = @(
    "*(1).*"
  )
)

$ErrorActionPreference = "Stop"

$source = (Resolve-Path -LiteralPath $SourceRoot).Path
$dest = $DestRoot
if (-not [System.IO.Path]::IsPathRooted($dest)) {
  $dest = Join-Path (Get-Location).Path $dest
}
$dest = [System.IO.Path]::GetFullPath($dest)

if ($source.TrimEnd('\') -ieq $dest.TrimEnd('\')) {
  throw "SourceRoot and DestRoot cannot be the same path."
}

New-Item -ItemType Directory -Path $dest -Force | Out-Null

$excluded = @{}
foreach ($name in $ExcludedDirs) {
  if (-not [string]::IsNullOrWhiteSpace($name)) {
    $excluded[$name.ToLowerInvariant()] = $true
  }
}
$excludedFilePatterns = @($ExcludedFilePatterns)

$createdDirs = 0
$copiedFiles = 0
$skippedDirs = 0

function Get-RelativePathCompat {
  param(
    [string]$BasePath,
    [string]$TargetPath
  )

  $baseFull = [System.IO.Path]::GetFullPath($BasePath).TrimEnd('\', '/') + [System.IO.Path]::DirectorySeparatorChar
  $targetFull = [System.IO.Path]::GetFullPath($TargetPath)
  $baseUri = New-Object System.Uri($baseFull)
  $targetUri = New-Object System.Uri($targetFull)
  $relativeUri = $baseUri.MakeRelativeUri($targetUri)
  return [System.Uri]::UnescapeDataString($relativeUri.ToString()).Replace('/', [System.IO.Path]::DirectorySeparatorChar)
}

function Test-IsExcludedPath {
  param([string]$Path)

  $relative = Get-RelativePathCompat -BasePath $source -TargetPath $Path
  if ($relative -eq "." -or [string]::IsNullOrWhiteSpace($relative)) {
    return $false
  }

  foreach ($part in ($relative -split "[\\/]+")) {
    if ($excluded.ContainsKey($part.ToLowerInvariant())) {
      return $true
    }
  }
  return $false
}

Get-ChildItem -LiteralPath $source -Recurse -Directory | ForEach-Object {
  if (Test-IsExcludedPath $_.FullName) {
    $script:skippedDirs += 1
    return
  }

  $relative = Get-RelativePathCompat -BasePath $source -TargetPath $_.FullName
  $target = Join-Path $dest $relative
  if (-not (Test-Path -LiteralPath $target)) {
    New-Item -ItemType Directory -Path $target -Force | Out-Null
    $script:createdDirs += 1
  }
}

Get-ChildItem -LiteralPath $source -Recurse -File | ForEach-Object {
  if (Test-IsExcludedPath $_.FullName) {
    return
  }
  foreach ($pattern in $excludedFilePatterns) {
    if ($_.Name -like $pattern) {
      return
    }
  }

  $relative = Get-RelativePathCompat -BasePath $source -TargetPath $_.FullName
  $target = Join-Path $dest $relative
  $targetDir = Split-Path -Parent $target
  New-Item -ItemType Directory -Path $targetDir -Force | Out-Null
  Copy-Item -LiteralPath $_.FullName -Destination $target -Force
  $script:copiedFiles += 1
}

Write-Host "Source: $source"
Write-Host "Dest:   $dest"
Write-Host "Created directories: $createdDirs"
Write-Host "Skipped directories: $skippedDirs"
Write-Host "Copied files:        $copiedFiles"
