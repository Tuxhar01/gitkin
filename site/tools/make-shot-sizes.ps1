# Writes 640w and 960w JPEG variants next to each source screenshot (run from site/).
# Usage: powershell -File tools/make-shot-sizes.ps1
Add-Type -AssemblyName System.Drawing
$names = "after-active-conversation", "after-commit-drawer", "after-history-panel", "after-voice-speaking", "after-voice-investigating", "after-voice-listening"
$codec = [System.Drawing.Imaging.ImageCodecInfo]::GetImageEncoders() | Where-Object { $_.MimeType -eq "image/jpeg" }
$params = New-Object System.Drawing.Imaging.EncoderParameters(1)
$params.Param[0] = New-Object System.Drawing.Imaging.EncoderParameter([System.Drawing.Imaging.Encoder]::Quality, [long]80)
foreach ($n in $names) {
  $src = Join-Path "public/shots" "$n.jpg"
  $img = [System.Drawing.Image]::FromFile((Resolve-Path $src))
  foreach ($w in 640, 960) {
    $h = [int][Math]::Round($img.Height * $w / $img.Width)
    $bmp = New-Object System.Drawing.Bitmap $w, $h
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
    $g.DrawImage($img, 0, 0, $w, $h)
    $g.Dispose()
    $out = Join-Path (Resolve-Path "public/shots") "$n-$w.jpg"
    $bmp.Save($out, $codec, $params)
    $bmp.Dispose()
  }
  $img.Dispose()
}
