param(
    [Parameter(Mandatory = $true)][string]$Deck,
    [Parameter(Mandatory = $true)][string]$OutDir
)

$ErrorActionPreference = "Stop"
$deckPath = (Resolve-Path -LiteralPath $Deck).Path
$outPath = [System.IO.Path]::GetFullPath($OutDir)
New-Item -ItemType Directory -Force -Path $outPath | Out-Null
$pngPath = Join-Path $outPath "png"
New-Item -ItemType Directory -Force -Path $pngPath | Out-Null
$pdfPath = Join-Path $outPath (([System.IO.Path]::GetFileNameWithoutExtension($deckPath)) + ".pdf")
$app = $null
$presentation = $null
try {
    $app = New-Object -ComObject PowerPoint.Application
    $app.DisplayAlerts = 1
    $presentation = $app.Presentations.Open($deckPath, $true, $false, $false)
    $slideCount = $presentation.Slides.Count
    # ppSaveAsPDF = 32; save a PDF copy of the actual read-only deck.
    $presentation.SaveAs($pdfPath, 32)
    $presentation.Export($pngPath, "PNG", 1600, 900)
    $record = [ordered]@{
        status = "passed"
        renderer = "PowerPoint.Application COM"
        application_name = [string]$app.Name
        version = $app.Version
        slide_count = $slideCount
        pdf = $pdfPath
        png_directory = $pngPath
        exported_at_utc = [DateTime]::UtcNow.ToString("o")
    }
    $record | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $outPath "powerpoint-render.json") -Encoding UTF8
}
catch {
    $record = [ordered]@{ status = "failed"; renderer = "PowerPoint.Application COM"; error = $_.Exception.Message }
    $record | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $outPath "powerpoint-render.json") -Encoding UTF8
    Write-Error $_
    exit 1
}
finally {
    if ($null -ne $presentation) {
        $presentation.Close()
        [void][Runtime.InteropServices.Marshal]::ReleaseComObject($presentation)
    }
    if ($null -ne $app) {
        $app.Quit()
        [void][Runtime.InteropServices.Marshal]::ReleaseComObject($app)
    }
    [GC]::Collect()
    [GC]::WaitForPendingFinalizers()
}
