[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$PptxPath,

    [Parameter(Mandatory = $true)]
    [string]$OutDir,

    [ValidateRange(16, 4096)]
    [int]$ExportWidth = 1600,

    [ValidateRange(16, 4096)]
    [int]$ExportHeight = 900
)

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)

$script:powerPoint = $null
$script:presentations = $null
$script:presentation = $null
$script:slides = $null
$script:stagingDirectory = $null
$script:reportDirectory = $null
$script:exitCode = 1
$script:report = [ordered]@{
    schema_version = 'paper-deck-powerpoint-render/v1'
    renderer = 'powerpoint'
    status = 'fail'
    timestamp_utc = [DateTime]::UtcNow.ToString('o')
    presentation = 'presentation.pptx'
    pdf = 'presentation.pdf'
    previews_directory = 'previews'
    powerpoint_automation_version = $null
    powerpoint_file_product_version = $null
    com_prog_id = 'PowerPoint.Application'
    com_application_name = $null
    com_application_path = $null
    com_server_executable = $null
    slide_count = 0
    png_page_count = 0
    pdf_page_count = $null
    outputs = @()
    errors = @()
    warnings = @()
}

function Release-OwnedComObject {
    param([object]$Value)
    if ($null -ne $Value) {
        try {
            if ([System.Runtime.InteropServices.Marshal]::IsComObject($Value)) {
                [void][System.Runtime.InteropServices.Marshal]::FinalReleaseComObject($Value)
            }
        }
        catch {
            # Cleanup is best effort; the primary render error is more useful.
        }
    }
}

function Get-RelativeOutputRecord {
    param(
        [Parameter(Mandatory = $true)][string]$LiteralPath,
        [Parameter(Mandatory = $true)][string]$BaseDirectory,
        [Parameter(Mandatory = $true)][string]$Kind
    )
    $item = Get-Item -LiteralPath $LiteralPath
    $relative = $item.FullName.Substring($BaseDirectory.Length).TrimStart('\', '/').Replace('\', '/')
    $hash = Get-FileHash -LiteralPath $item.FullName -Algorithm SHA256
    return [ordered]@{
        path = $relative
        kind = $Kind
        size = [int64]$item.Length
        sha256 = $hash.Hash.ToLowerInvariant()
    }
}

try {
    # Resolve only the explicitly supplied presentation. No other document is
    # enumerated, opened, printed, or included in this report.
    $resolvedSource = Resolve-Path -LiteralPath $PptxPath -ErrorAction Stop
    $sourceItem = Get-Item -LiteralPath $resolvedSource.Path
    if ($sourceItem.PSIsContainer -or $sourceItem.Extension -ine '.pptx') {
        throw 'PptxPath must resolve to an existing .pptx file.'
    }
    $sourcePath = $sourceItem.FullName

    $script:reportDirectory = [System.IO.Path]::GetFullPath($OutDir)
    $previewDirectory = Join-Path $script:reportDirectory 'previews'
    [void](New-Item -ItemType Directory -Path $script:reportDirectory -Force)
    [void](New-Item -ItemType Directory -Path $previewDirectory -Force)
    $pdfPath = Join-Path $script:reportDirectory 'presentation.pdf'

    # COM objects are always fresh locals and are deterministically released in
    # finally. This prevents an earlier interrupted invocation from being reused.
    $script:powerPoint = New-Object -ComObject PowerPoint.Application
    # This ProgID may be supplied by a PowerPoint-compatible application rather
    # than Microsoft Office. Record the provider actually serving COM.
    $script:report.powerpoint_automation_version = [string]$script:powerPoint.Version
    $script:report.com_application_name = [string]$script:powerPoint.Name
    $script:report.com_application_path = [string]$script:powerPoint.Path

    $executableCandidates = @()
    if (-not [String]::IsNullOrWhiteSpace([string]$script:powerPoint.Path)) {
        $executableCandidates += Join-Path ([string]$script:powerPoint.Path) 'POWERPNT.EXE'
    }
    $knownCommand = Get-Command 'POWERPNT.EXE' -ErrorAction SilentlyContinue
    if ($null -ne $knownCommand) {
        $executableCandidates += $knownCommand.Source
    }
    try {
        # Some PowerPoint-compatible COM registrations do not expose
        # Application.Path. Query only the COM server path, never other documents.
        $classId = (Get-ItemProperty -LiteralPath 'Registry::HKEY_CLASSES_ROOT\PowerPoint.Application\CLSID').'(default)'
        if ($classId) {
            $localServer = (Get-ItemProperty -LiteralPath ("Registry::HKEY_CLASSES_ROOT\CLSID\{0}\LocalServer32" -f $classId)).'(default)'
            if ($localServer) {
                $expandedServer = [Environment]::ExpandEnvironmentVariables([string]$localServer)
                $serverMatch = [Regex]::Match($expandedServer, '^(?:"([^"]+\.exe)"|(.+?\.exe))(?:\s|$)', [Text.RegularExpressions.RegexOptions]::IgnoreCase)
                if ($serverMatch.Success) {
                    $serverPath = if ($serverMatch.Groups[1].Success) { $serverMatch.Groups[1].Value } else { $serverMatch.Groups[2].Value }
                    $executableCandidates += $serverPath.Trim('"')
                }
            }
        }
    }
    catch {
        # Automation.Version remains the truthful fallback below.
    }
    $versionFound = $false
    foreach ($executablePath in ($executableCandidates | Select-Object -Unique)) {
        if (Test-Path -LiteralPath $executablePath -PathType Leaf) {
            $versionInfo = [System.Diagnostics.FileVersionInfo]::GetVersionInfo($executablePath)
            if (-not [String]::IsNullOrWhiteSpace([string]$versionInfo.ProductVersion)) {
                $script:report.powerpoint_file_product_version = [string]$versionInfo.ProductVersion
                $versionFound = $true
                break
            }
        }
    }
    if (-not $versionFound) {
        $script:report.warnings += 'FileVersionInfo ProductVersion was unavailable; Automation.Version is retained without substitution.'
    }

    $script:presentations = $script:powerPoint.Presentations
    # Open(ReadOnly=True, Untitled=False, WithWindow=False).
    $script:presentation = $script:presentations.Open($sourcePath, -1, 0, 0)
    $script:slides = $script:presentation.Slides
    $slideCount = [int]$script:slides.Count
    if ($slideCount -lt 1) {
        throw 'The presentation has no slides.'
    }
    $script:report.slide_count = $slideCount

    # ppSaveAsPDF = 32. SaveAs precedes PNG export as required.
    $script:presentation.SaveAs($pdfPath, 32)

    $stagingName = '.powerpoint-export-' + [Guid]::NewGuid().ToString('N')
    $script:stagingDirectory = Join-Path $previewDirectory $stagingName
    [void](New-Item -ItemType Directory -Path $script:stagingDirectory -Force)
    $script:presentation.Export($script:stagingDirectory, 'PNG', $ExportWidth, $ExportHeight)

    $exportedImages = @(
        Get-ChildItem -LiteralPath $script:stagingDirectory -File |
            Where-Object { $_.Extension -ieq '.png' } |
            Sort-Object -Property @{
                Expression = {
                    if ($_.BaseName -match '(\d+)$') { [int]$Matches[1] }
                    else { [int]::MaxValue }
                }
            }, Name
    )
    if ($exportedImages.Count -ne $slideCount) {
        throw "PowerPoint exported $($exportedImages.Count) PNG files for $slideCount slides."
    }

    $normalizedImages = @()
    for ($index = 1; $index -le $slideCount; $index++) {
        $normalizedName = 'slide-{0:D2}.png' -f $index
        $normalizedPath = Join-Path $previewDirectory $normalizedName
        Copy-Item -LiteralPath $exportedImages[$index - 1].FullName -Destination $normalizedPath -Force
        $normalizedImages += Get-Item -LiteralPath $normalizedPath
    }
    $script:report.png_page_count = $normalizedImages.Count

    $pdfInfo = Get-Command 'pdfinfo' -ErrorAction SilentlyContinue
    if ($null -ne $pdfInfo) {
        $pdfInfoOutput = (& $pdfInfo.Source $pdfPath 2>&1 | Out-String)
        if ($LASTEXITCODE -ne 0) {
            throw "pdfinfo returned exit code $LASTEXITCODE for the rendered PDF."
        }
        $pageMatch = [Regex]::Match($pdfInfoOutput, '(?m)^Pages:\s+(\d+)\s*$')
        if (-not $pageMatch.Success) {
            throw 'pdfinfo did not report a physical PDF page count.'
        }
        $script:report.pdf_page_count = [int]$pageMatch.Groups[1].Value
        if ($script:report.pdf_page_count -ne $slideCount) {
            throw "Rendered PDF has $($script:report.pdf_page_count) pages for $slideCount slides."
        }
    }
    else {
        $script:report.warnings += 'pdfinfo was unavailable; the Python verifier must establish the PDF page count.'
    }

    $records = @()
    $records += Get-RelativeOutputRecord -LiteralPath $pdfPath -BaseDirectory $script:reportDirectory -Kind 'pdf'
    foreach ($image in $normalizedImages) {
        if ($image.Length -le 0) {
            throw "PowerPoint created an empty PNG: $($image.Name)"
        }
        $records += Get-RelativeOutputRecord -LiteralPath $image.FullName -BaseDirectory $script:reportDirectory -Kind 'png'
    }
    if (-not (Test-Path -LiteralPath $pdfPath -PathType Leaf) -or (Get-Item -LiteralPath $pdfPath).Length -le 0) {
        throw 'PowerPoint did not create a non-empty presentation.pdf.'
    }
    $records += Get-RelativeOutputRecord -LiteralPath $sourcePath -BaseDirectory $script:reportDirectory -Kind 'pptx'
    $script:report.outputs = $records
    $script:report.status = 'pass'
    $script:exitCode = 0
}
catch {
    $script:report.status = 'fail'
    $script:report.errors += $_.Exception.Message
    $script:exitCode = 1
}
finally {
    if ($null -ne $script:presentation) {
        try { $script:presentation.Close() } catch { }
    }
    if ($null -ne $script:powerPoint) {
        try { $script:powerPoint.Quit() } catch { }
    }
    Release-OwnedComObject $script:slides
    Release-OwnedComObject $script:presentation
    Release-OwnedComObject $script:presentations
    Release-OwnedComObject $script:powerPoint
    $script:slides = $null
    $script:presentation = $null
    $script:presentations = $null
    $script:powerPoint = $null
    [GC]::Collect()
    [GC]::WaitForPendingFinalizers()
    [GC]::Collect()
    [GC]::WaitForPendingFinalizers()

    # Delete only this invocation's own GUID staging directory. Existing preview
    # files and unrelated documents are never recursively removed.
    if ($null -ne $script:stagingDirectory -and
        $script:reportDirectory -ne $null -and
        $script:stagingDirectory.StartsWith((Join-Path $script:reportDirectory 'previews'), [StringComparison]::OrdinalIgnoreCase) -and
        (Split-Path -Leaf $script:stagingDirectory).StartsWith('.powerpoint-export-')) {
        try {
            if (Test-Path -LiteralPath $script:stagingDirectory -PathType Container) {
                Remove-Item -LiteralPath $script:stagingDirectory -Recurse -Force
            }
        }
        catch {
            $script:report.warnings += 'The invocation-specific PNG staging directory could not be removed.'
        }
    }
}

$script:report.returncode = $script:exitCode
$script:report.finished_timestamp_utc = [DateTime]::UtcNow.ToString('o')
$json = $script:report | ConvertTo-Json -Depth 8
if ($null -ne $script:reportDirectory) {
    try {
        $rendererReportPath = Join-Path $script:reportDirectory 'renderer_powerpoint.json'
        $utf8WithoutBom = New-Object System.Text.UTF8Encoding($false)
        [System.IO.File]::WriteAllText($rendererReportPath, $json + [Environment]::NewLine, $utf8WithoutBom)
    }
    catch {
        $script:report.warnings += 'renderer_powerpoint.json could not be written: ' + $_.Exception.Message
        $json = $script:report | ConvertTo-Json -Depth 8
        if ($script:exitCode -eq 0) {
            $script:report.status = 'fail'
            $script:report.returncode = 1
            $script:exitCode = 1
            $json = $script:report | ConvertTo-Json -Depth 8
        }
    }
}
[Console]::Out.WriteLine($json)
exit $script:exitCode
