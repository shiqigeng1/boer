param(
    [Parameter(Position = 0, Mandatory = $true)]
    [ValidateSet('create', 'render')]
    [string]$Command,
    [string]$PlanJson,
    [string]$OutputPptx,
    [string]$InputPptx,
    [string]$OutputDir
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 2.0
$application = $null
$presentation = $null

function Release-ComObjectIfPresent {
    param([object]$Value)
    if ($null -ne $Value -and [System.Runtime.InteropServices.Marshal]::IsComObject($Value)) {
        [void][System.Runtime.InteropServices.Marshal]::FinalReleaseComObject($Value)
    }
}

function Set-ShapeText {
    param([object]$Shape, [string]$Name, [string]$Text)
    $Shape.Name = $Name
    $Shape.TextFrame.TextRange.Text = $Text
}

function Add-NativeSlide {
    param([object]$Presentation, [object]$Spec, [int]$Index)

    $layout = 2
    if ($Spec.role -eq 'title') { $layout = 1 }
    $slide = $Presentation.Slides.Add($Index, $layout)
    $title = $slide.Shapes.Placeholders.Item(1)
    Set-ShapeText -Shape $title -Name 'SlideClaim' -Text ([string]$Spec.claim)
    if ($slide.Shapes.Placeholders.Count -ge 2) {
        $bodyName = 'SupportingPoints'
        if ($Spec.role -eq 'title') { $bodyName = 'PresentationSubtitle' }
        $bodyText = [string]::Join("`r", @($Spec.bullets))
        Set-ShapeText -Shape $slide.Shapes.Placeholders.Item(2) -Name $bodyName -Text $bodyText
    }
    if ($null -ne $Spec.evidence -and -not [string]::IsNullOrWhiteSpace([string]$Spec.evidence)) {
        $footerHeight = 28.0
        $footer = $slide.Shapes.AddTextbox(1, 36.0, $Presentation.PageSetup.SlideHeight - 48.0, $Presentation.PageSetup.SlideWidth - 72.0, $footerHeight)
        Set-ShapeText -Shape $footer -Name 'EvidenceLocator' -Text ([string]$Spec.evidence)
        $footer.TextFrame.TextRange.Font.Size = 9
    }
    $figureProperty = $Spec.PSObject.Properties['figure']
    if ($null -ne $figureProperty -and $null -ne $figureProperty.Value -and -not [string]::IsNullOrWhiteSpace([string]$figureProperty.Value.path)) {
        $figurePath = $figureProperty.Value.path
        if (-not [System.IO.Path]::IsPathRooted($figurePath)) {
            $figurePath = Join-Path (Split-Path -Parent $PlanJson) $figurePath
        }
        $figurePath = (Resolve-Path -LiteralPath $figurePath).Path
        if ($null -eq $Spec.figure.position_inches -or @($Spec.figure.position_inches).Count -ne 4) {
            throw 'PowerPoint bridge figures require position_inches=[left,top,width,height].'
        }
        $position = @($Spec.figure.position_inches)
        $width = if ([double]$position[2] -gt 0) { [double]$position[2] * 72.0 } else { -1.0 }
        $height = if ([double]$position[3] -gt 0) { [double]$position[3] * 72.0 } else { -1.0 }
        $picture = $slide.Shapes.AddPicture($figurePath, 0, -1, [double]$position[0] * 72.0, [double]$position[1] * 72.0, $width, $height)
        $picture.Name = 'SourceFigure'
        Release-ComObjectIfPresent $picture
    }
    if ($null -ne $Spec.speaker_notes) {
        $notesBody = $null
        foreach ($shape in $slide.NotesPage.Shapes) {
            if ($shape.Type -eq 14 -and $shape.PlaceholderFormat.Type -eq 2) {
                $notesBody = $shape
                break
            }
        }
        if ($null -eq $notesBody) {
            $notesBody = $slide.NotesPage.Shapes.Placeholders.Item(2)
        }
        $notesBody.TextFrame.TextRange.Text = [string]$Spec.speaker_notes
        Release-ComObjectIfPresent $notesBody
    }
    Release-ComObjectIfPresent $slide
}

try {
    $application = New-Object -ComObject PowerPoint.Application
    $application.DisplayAlerts = 1

    if ($Command -eq 'create') {
        if ([string]::IsNullOrWhiteSpace($PlanJson) -or [string]::IsNullOrWhiteSpace($OutputPptx)) {
            throw 'create requires -PlanJson and -OutputPptx.'
        }
        $planPath = (Resolve-Path -LiteralPath $PlanJson).Path
        $plan = Get-Content -LiteralPath $planPath -Raw -Encoding UTF8 | ConvertFrom-Json
        $presentation = $application.Presentations.Add(0)
        $presentation.PageSetup.SlideWidth = 960.0
        $presentation.PageSetup.SlideHeight = 540.0
        if ($null -eq $plan.slides -or @($plan.slides).Count -eq 0) {
            throw 'The plan must contain at least one slide.'
        }
        $index = 1
        foreach ($spec in @($plan.slides)) {
            Add-NativeSlide -Presentation $presentation -Spec $spec -Index $index
            $index += 1
        }
        $destination = [System.IO.Path]::GetFullPath($OutputPptx)
        $presentation.SaveAs($destination, 24)
        $count = $presentation.Slides.Count
        [pscustomobject]@{ status = 'created'; slides = $count; pptx = $destination; editable = $true } | ConvertTo-Json -Compress
    }
    else {
        if ([string]::IsNullOrWhiteSpace($InputPptx) -or [string]::IsNullOrWhiteSpace($OutputDir)) {
            throw 'render requires -InputPptx and -OutputDir.'
        }
        $source = (Resolve-Path -LiteralPath $InputPptx).Path
        $renderDirectory = [System.IO.Path]::GetFullPath($OutputDir)
        if (-not (Test-Path -LiteralPath $renderDirectory)) {
            [void](New-Item -ItemType Directory -Path $renderDirectory)
        }
        $presentation = $application.Presentations.Open($source, -1, 0, 0)
        $pixelWidth = 1600
        $pixelHeight = [int][Math]::Round($pixelWidth * $presentation.PageSetup.SlideHeight / $presentation.PageSetup.SlideWidth)
        for ($index = 1; $index -le $presentation.Slides.Count; $index++) {
            $slide = $presentation.Slides.Item($index)
            $pngPath = Join-Path $renderDirectory ('slide-{0:D3}.png' -f $index)
            $slide.Export($pngPath, 'PNG', $pixelWidth, $pixelHeight)
            Release-ComObjectIfPresent $slide
        }
        $pdfPath = Join-Path $renderDirectory (([System.IO.Path]::GetFileNameWithoutExtension($source)) + '.pdf')
        $presentation.SaveAs($pdfPath, 32)
        [pscustomobject]@{
            status = 'rendered'
            slides = $presentation.Slides.Count
            pdf = $pdfPath
            png_width = $pixelWidth
            png_height = $pixelHeight
            editable_source_reopened_read_only = $true
        } | ConvertTo-Json -Compress
    }
}
catch {
    [Console]::Error.WriteLine($_.Exception.ToString())
    exit 1
}
finally {
    if ($null -ne $presentation) {
        try { $presentation.Close() } catch { [Console]::Error.WriteLine('Presentation close warning: ' + $_.Exception.Message) }
        Release-ComObjectIfPresent $presentation
    }
    if ($null -ne $application) {
        try { $application.Quit() } catch { [Console]::Error.WriteLine('PowerPoint quit warning: ' + $_.Exception.Message) }
        Release-ComObjectIfPresent $application
    }
    [GC]::Collect()
    [GC]::WaitForPendingFinalizers()
}
