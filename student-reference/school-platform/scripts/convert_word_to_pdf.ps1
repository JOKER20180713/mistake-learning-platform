param(
    [Parameter(Mandatory = $true)][string]$SourcePath,
    [Parameter(Mandatory = $true)][string]$TargetPath
)

$ErrorActionPreference = "Stop"
$source = (Resolve-Path -LiteralPath $SourcePath).Path
$target = [IO.Path]::GetFullPath($TargetPath)
$targetDirectory = [IO.Path]::GetDirectoryName($target)
if (-not [IO.Path]::GetExtension($target).Equals(".pdf", [StringComparison]::OrdinalIgnoreCase)) {
    throw "TargetPath must be a PDF"
}
[IO.Directory]::CreateDirectory($targetDirectory) | Out-Null

$previewStem = [IO.Path]::GetFileNameWithoutExtension($target) + ".word-preview"
$html = [IO.Path]::Combine($targetDirectory, $previewStem + ".html")
$htmlAssets = [IO.Path]::Combine($targetDirectory, $previewStem + ".files")
$edgeProfile = [IO.Path]::Combine($targetDirectory, $previewStem + ".edge-profile")
$edgeCandidates = @(
    "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    "C:\Program Files\Microsoft\Edge\Application\msedge.exe"
)
$edge = $edgeCandidates | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
if (-not $edge) { throw "Microsoft Edge is required for Word PDF rendering" }

$application = $null
$document = $null
try {
    # WPS' HTML exporter uses the same renderer as its editor and materializes
    # legacy MathType/WMF objects as correctly proportioned PNG resources.
    $application = New-Object -ComObject KWPS.Application
    $application.Visible = $false
    try { $application.DisplayAlerts = 0 } catch {}
    $document = $application.Documents.Open($source, $false, $true)
    # wdFormatFilteredHTML = 10.
    $document.SaveAs2($html, 10)
} finally {
    if ($null -ne $document) {
        try { $document.Close($false) } catch {}
        [Runtime.InteropServices.Marshal]::FinalReleaseComObject($document) | Out-Null
    }
    if ($null -ne $application) {
        try { $application.Quit() } catch {}
        [Runtime.InteropServices.Marshal]::FinalReleaseComObject($application) | Out-Null
    }
    [GC]::Collect()
    [GC]::WaitForPendingFinalizers()
}

try {
    $htmlUri = ([Uri]$html).AbsoluteUri
    $edgeArgs = @(
        "--headless=new",
        "--disable-gpu",
        "--no-pdf-header-footer",
        "--user-data-dir=$edgeProfile",
        "--run-all-compositor-stages-before-draw",
        "--virtual-time-budget=5000",
        "--print-to-pdf=$target",
        $htmlUri
    )
    & $edge @edgeArgs | Out-Null
    $deadline = (Get-Date).AddMinutes(2)
    while ((-not (Test-Path -LiteralPath $target -PathType Leaf)) -and ((Get-Date) -lt $deadline)) {
        Start-Sleep -Milliseconds 500
    }
} finally {
    Remove-Item -LiteralPath $html -Force -ErrorAction SilentlyContinue
    if (Test-Path -LiteralPath $htmlAssets -PathType Container) {
        $resolvedAssets = [IO.Path]::GetFullPath($htmlAssets)
        if ($resolvedAssets.StartsWith($targetDirectory + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
            Remove-Item -LiteralPath $resolvedAssets -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
    if (Test-Path -LiteralPath $edgeProfile -PathType Container) {
        $resolvedProfile = [IO.Path]::GetFullPath($edgeProfile)
        if ($resolvedProfile.StartsWith($targetDirectory + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
            Remove-Item -LiteralPath $resolvedProfile -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
}

if (-not (Test-Path -LiteralPath $target -PathType Leaf) -or (Get-Item -LiteralPath $target).Length -le 0) {
    throw "Browser Word PDF export did not create a valid file"
}
