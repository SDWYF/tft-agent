$ErrorActionPreference = "Stop"
$compiler = Join-Path $env:WINDIR "Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if (-not (Test-Path -LiteralPath $compiler)) { throw "Missing .NET Framework x64 C# compiler." }
$oldTemp = $env:TEMP
$oldTmp = $env:TMP
Push-Location -LiteralPath $PSScriptRoot
try {
    $env:TEMP = $PSScriptRoot
    $env:TMP = $PSScriptRoot
    if (Get-Process -Name TFTProcessAudio,Probe -ErrorAction SilentlyContinue) {
        throw "A recorder or probe is still running. Keep its executable unchanged."
    }
    & $compiler /platform:x64 /codepage:65001 /nologo /optimize+ /out:Probe.exe ProcessLoopback.cs Probe.cs
    if ($LASTEXITCODE -ne 0) { throw "Probe build failed." }
    & $compiler /platform:x64 /codepage:65001 /nologo /optimize+ /r:System.Web.Extensions.dll /out:TFTProcessAudio.exe ProcessLoopback.cs Capture.cs Program.cs
    if ($LASTEXITCODE -ne 0) { throw "Recorder build failed." }
} finally {
    $env:TEMP = $oldTemp
    $env:TMP = $oldTmp
    Pop-Location
}
