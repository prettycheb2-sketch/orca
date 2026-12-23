# Builds and installs "Muse 리모컨" for the current user. No administrator rights, no SDK.
#   powershell -ExecutionPolicy Bypass -File build.ps1 -Urls http://mac:8091/,http://127.0.0.1:8090/
param([Parameter(Mandatory)][string[]]$Urls, [string]$WebView2Version = '1.0.2903.40')
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$build = Join-Path $PSScriptRoot 'build'
$target = Join-Path $env:LOCALAPPDATA 'Programs\MuseRemoteApp'
$name = 'Muse ' + [string][char]0xB9AC + [char]0xBAA8 + [char]0xCEE8
New-Item -ItemType Directory -Force $build, $target | Out-Null
$zip = Join-Path $build 'webview2.zip'
Invoke-WebRequest "https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/$WebView2Version/microsoft.web.webview2.$WebView2Version.nupkg" -OutFile $zip -UseBasicParsing
Expand-Archive $zip (Join-Path $build 'webview2') -Force
$dlls = 'lib\net462\Microsoft.Web.WebView2.Core.dll', 'lib\net462\Microsoft.Web.WebView2.WinForms.dll', 'runtimes\win-x64\native\WebView2Loader.dll' |
  ForEach-Object { Join-Path $build "webview2\$_" }
foreach ($dll in $dlls) {
  $sig = Get-AuthenticodeSignature $dll
  if ($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Subject -notmatch 'O=Microsoft Corporation') { throw "Bad signature: $dll" }
}
Copy-Item $dlls $target -Force
$exe = Join-Path $target 'MuseRemote.exe'
& "$env:SystemRoot\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /codepage:65001 /target:winexe /platform:x64 "/out:$exe" `
  "/win32icon:$PSScriptRoot\..\icon.ico" "/win32manifest:$PSScriptRoot\app.manifest" "/reference:$($dlls[0])" "/reference:$($dlls[1])" `
  /reference:System.Windows.Forms.dll /reference:System.Drawing.dll "$PSScriptRoot\MuseRemote.cs"
if ($LASTEXITCODE) { throw 'Build failed' }
[IO.File]::WriteAllLines((Join-Path $target 'urls.txt'), $Urls)
$shell = New-Object -ComObject WScript.Shell
foreach ($folder in [Environment]::GetFolderPath('Programs'), [Environment]::GetFolderPath('Desktop')) {
  $link = $shell.CreateShortcut((Join-Path $folder 'MuseRemote.lnk'))
  $link.TargetPath = $exe
  $link.Save()
  Move-Item -LiteralPath (Join-Path $folder 'MuseRemote.lnk') -Destination (Join-Path $folder "$name.lnk") -Force
}
Write-Output $exe
