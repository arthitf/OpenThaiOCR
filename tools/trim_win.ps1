# Remove parts of the packaged app that OpenThai OCR does not use (CPU-only OpenVINO, PyMuPDF layout models)
param([string]$Root)
$names = @('openvino_intel_npu_*', 'openvino_intel_gpu_plugin*', 'openvino_tensorflow_frontend*',
           'openvino_tensorflow_lite_frontend*', 'openvino_pytorch_frontend*', 'openvino_paddle_frontend*',
           'openvino_jax_frontend*', 'openvino_gguf_frontend*', 'openvino.lib', 'cache.json')
$files = Get-ChildItem $Root -Recurse -File -Include $names | Where-Object { $_.FullName -match '\\openvino\\' }
$mb = 0
foreach ($f in $files) { $mb += $f.Length / 1MB; Write-Output ("  removed {0} ({1:N1} MB)" -f $f.Name, ($f.Length / 1MB)) }
$files | Remove-Item -Force
foreach ($d in @('openvino\frontend\pytorch', 'openvino\frontend\tensorflow', 'openvino\frontend\paddle',
                 'openvino\frontend\jax', 'pymupdf\layout')) {
  $p = Join-Path $Root "_internal\$d"
  if (Test-Path $p) {
    $mb += (Get-ChildItem $p -Recurse -File | Measure-Object Length -Sum).Sum / 1MB
    Remove-Item $p -Recurse -Force
    Write-Output "  removed folder $d"
  }
}
Write-Output ("  trimmed total {0:N0} MB" -f $mb)
exit 0
